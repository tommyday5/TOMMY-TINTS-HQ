"""Short-lived, private photo copies for an explicitly reviewed customer PDF."""
import json
import secrets
import time
from base64 import b64decode, b64encode
from contextlib import closing
from io import BytesIO

from PIL import Image, ImageOps, UnidentifiedImageError
from cryptography.fernet import InvalidToken

from customer_request_store import connect

MAX_PHOTOS = 3
MAX_PHOTO_BYTES = 6 * 1024 * 1024
MAX_EVIDENCE_REQUEST = MAX_PHOTOS * MAX_PHOTO_BYTES + 32768
TTL = 900
_PIXELS = 25_000_000
_OUTPUT_BYTES = 650 * 1024


def prepare_photos(files, caption):
    caption = ' '.join(caption.split())
    if len(caption) > 140:
        raise ValueError("Keep the photo note to 140 characters or fewer.")
    files = [photo for photo in files if photo.filename]
    if not 1 <= len(files) <= MAX_PHOTOS:
        raise ValueError("Choose between one and three photos.")
    photos = []
    for photo in files:
        raw = photo.stream.read(MAX_PHOTO_BYTES + 1)
        if not raw or len(raw) > MAX_PHOTO_BYTES:
            raise ValueError("Choose photos no larger than 6 MB each.")
        try:
            with Image.open(BytesIO(raw), formats=("JPEG", "PNG", "WEBP")) as src:
                if src.width * src.height > _PIXELS or getattr(src, "n_frames", 1) != 1:
                    raise ValueError("Use a still photo under 25 megapixels.")
                src.draft("RGB", (1600, 1600))
                image = ImageOps.exif_transpose(src)
                image.thumbnail((1600, 1600), Image.Resampling.LANCZOS)
                # Composite into a new image: no EXIF, GPS, ICC or source filename.
                sanitized = Image.new("RGB", image.size, "white")
                rgba = image.convert("RGBA")
                sanitized.paste(rgba, mask=rgba.getchannel("A"))
                copy = BytesIO()
                sanitized.save(copy, format="JPEG", quality=82, optimize=True)
                data = copy.getvalue()
                if len(data) > _OUTPUT_BYTES:
                    raise ValueError("This photo is too detailed to fit. Try a smaller copy.")
                photos.append((data, *sanitized.size))
        except (UnidentifiedImageError, OSError, Image.DecompressionBombError) as exc:
            raise ValueError("Use JPG, PNG or WebP photos. For an unsupported iPhone photo, try a screenshot or JPEG copy.") from exc
    return caption, photos


def save_preview(cipher, actor, work_id, caption, photos):
    identifier = secrets.token_hex(16)
    now = int(time.time())
    blob = cipher.encrypt(json.dumps([caption, [(b64encode(data).decode("ascii"), w, h)
                                                 for data, w, h in photos]]).encode())
    with closing(connect()) as db, db:
        db.execute("""CREATE TABLE IF NOT EXISTS hq_job_pdf_evidence_previews(
                     id TEXT PRIMARY KEY, actor TEXT NOT NULL, work_id TEXT NOT NULL,
                     expires INTEGER NOT NULL, sealed BLOB NOT NULL)""")
        db.execute("BEGIN IMMEDIATE")
        db.execute("DELETE FROM hq_job_pdf_evidence_previews WHERE expires <= ?", (now,))
        total, own = db.execute("""SELECT COUNT(*), COUNT(CASE WHEN actor=? THEN 1 END)
                                  FROM hq_job_pdf_evidence_previews""", (actor,)).fetchone()
        if total >= 40 or own >= 8:
            raise ValueError("Too many photo previews are open. Wait a few minutes and try again.")
        db.execute("INSERT INTO hq_job_pdf_evidence_previews VALUES(?,?,?,?,?)",
                   (identifier, actor, work_id, now + TTL, blob))
    return identifier


def read_preview(cipher, identifier, actor, work_id):
    with closing(connect()) as db, db:
        row = db.execute("""SELECT sealed FROM hq_job_pdf_evidence_previews
                           WHERE id=? AND actor=? AND work_id=? AND expires>?""",
                         (identifier, actor, work_id, int(time.time()))).fetchone()
    if row is None:
        raise LookupError("This photo preview has expired. Reopen the job and add the photos again.")
    try:
        caption, photos = json.loads(cipher.decrypt(row["sealed"], ttl=TTL))
        return caption, [(b64decode(data), w, h) for data, w, h in photos]
    except InvalidToken as exc:
        raise LookupError("This photo preview is no longer available. Add the photos again.") from exc



def remove_preview(identifier, actor, work_id):
    with closing(connect()) as db, db:
        db.execute("""DELETE FROM hq_job_pdf_evidence_previews
                      WHERE id=? AND actor=? AND work_id=?""", (identifier, actor, work_id))
