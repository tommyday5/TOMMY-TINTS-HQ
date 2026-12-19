"""Private, durable photo copies. Separate from financial data and expiring PDFs."""
from contextlib import closing, contextmanager
from datetime import datetime, timezone
import hashlib
from io import BytesIO
import os
from pathlib import Path
import re
import secrets
import shutil
import sqlite3

from flask import abort, redirect, render_template, request, send_file, session, url_for

from customer_request_store import connect, storage_ready
from hq_auth import required
from hq_core_records import _schema, customer_job_reference
from hq_job_pdf_evidence import MAX_EVIDENCE_REQUEST, MAX_PHOTOS, prepare_photos

ID = re.compile(r'[0-9a-f]{32}\Z')
JOB_LIMIT = 40
TOTAL_BYTES = 128 * 1024 * 1024


def _job(work_id, *, write=False):
    if not ID.fullmatch(work_id):
        raise LookupError
    with closing(connect()) as db, db:
        _schema(db)
        row = db.execute("""SELECT w.id,w.customer_id,w.status,w.service,
                           COALESCE(a.is_archived,0) archived
                           FROM hq_work_records w LEFT JOIN hq_work_archive_state a
                           ON a.work_id=w.id WHERE w.id=? AND w.kind='job'""",
                         (work_id,)).fetchone()
        if row is None or (write and (row['archived'] or row['status'] == 'cancelled')):
            raise LookupError
        return dict(row, reference=customer_job_reference(db, work_id))


@contextmanager
def _store(*, create=False):
    if not storage_ready():
        raise OSError("Persistent photo storage is not configured")
    root = Path(os.environ['HQ_DATA_DIR']).resolve()
    path = root / 'hq_job_photos.sqlite3'
    if path.is_symlink():
        raise OSError("Private photo store unavailable")
    if not create and not path.exists():
        yield None
        return
    if create and shutil.disk_usage(root).free < 128 * 1024 * 1024:
        raise OSError("Not enough storage to safely save photos")
    if create:
        # Create with owner-only permissions; do not write into /static or /tmp.
        fd = os.open(path, os.O_CREAT | os.O_CLOEXEC | os.O_NOFOLLOW, 0o600)
        os.close(fd)
    with closing(sqlite3.connect(path, timeout=10)) as db, db:
        db.row_factory = sqlite3.Row
        if create:
            db.execute("""CREATE TABLE IF NOT EXISTS job_photos(
                id TEXT PRIMARY KEY, work_id TEXT NOT NULL, caption TEXT NOT NULL,
                saved_at TEXT NOT NULL, digest TEXT NOT NULL, jpeg BLOB NOT NULL,
                width INTEGER NOT NULL, height INTEGER NOT NULL,
                UNIQUE(work_id, digest, caption))""")
        try:
            yield db
        except sqlite3.OperationalError as exc:
            # A reader can arrive between owner-only file creation and schema init.
            if 'no such table' not in str(exc) or create:
                raise
            raise OSError("Photo storage is not ready") from exc


def save_job_photos(work_id, caption, photos):
    """Only called with server-normalised copies; retries are idempotent."""
    _job(work_id, write=True)
    with _store(create=True) as db:
        db.execute('BEGIN IMMEDIATE')
        known = {r[0] for r in db.execute(
            'SELECT digest FROM job_photos WHERE work_id=? AND caption=?', (work_id, caption))}
        new = []
        for data, w, h in photos:
            digest = hashlib.sha256(data).hexdigest()
            if digest not in known:
                known.add(digest)
                new.append((secrets.token_hex(16), work_id, caption,
                            datetime.now(timezone.utc).isoformat(), digest, data, w, h))
        if not new:
            return
        count = db.execute('SELECT COUNT(*) FROM job_photos WHERE work_id=?', (work_id,)).fetchone()[0]
        total = db.execute('SELECT COALESCE(SUM(length(jpeg)),0) FROM job_photos').fetchone()[0]
        if count + len(new) > JOB_LIMIT:
            raise ValueError(f'This job already has too many saved photos. Limit: {JOB_LIMIT} per job.')
        if total + sum(len(r[5]) for r in new) > TOTAL_BYTES:
            raise ValueError('The private photo store is full. No photos were removed or added.')
        db.executemany('INSERT INTO job_photos VALUES(?,?,?,?,?,?,?,?)', new)


def list_job_photos(work_id):
    with _store() as db:
        return [] if db is None else db.execute(
            'SELECT id,caption,saved_at FROM job_photos WHERE work_id=? ORDER BY saved_at DESC,id',
            (work_id,)).fetchall()


def read_job_photos(work_id, ids):
    if not 1 <= len(ids) <= MAX_PHOTOS or len(set(ids)) != len(ids) or any(not ID.fullmatch(i) for i in ids):
        raise ValueError('Choose between one and three different saved photos.')
    with _store() as db:
        rows = [] if db is None else [db.execute(
            'SELECT jpeg,width,height FROM job_photos WHERE work_id=? AND id=?',
            (work_id, identifier)).fetchone() for identifier in ids]
        if not rows or any(row is None for row in rows):
            raise LookupError('A selected photo is no longer available on this job.')
        return [tuple(row) for row in rows]


def register(bp):
    @bp.route('/hq/work/<work_id>/photos', methods=['GET', 'POST'])
    @required
    def job_photos(work_id):
        error = None
        try:
            job = _job(work_id)
            if request.method == 'POST':
                request.max_content_length = MAX_EVIDENCE_REQUEST
                request.max_form_parts = 8
                request.max_form_memory_size = 128 * 1024
                if request.content_length is None or request.content_length > MAX_EVIDENCE_REQUEST:
                    abort(413)
                csrf = session.get('csrf')
                if not csrf or not secrets.compare_digest(request.form.get('csrf', ''), csrf):
                    abort(403)
                action = request.form.get('action')
                if action == 'upload':
                    try:
                        save_job_photos(work_id, *prepare_photos(
                            request.files.getlist('photos'), request.form.get('evidence_note', '')))
                        return redirect(url_for('.job_photos', work_id=work_id, saved=1), 303)
                    except ValueError as exc:
                        error = str(exc)
                elif action == 'remove':
                    photo_id = request.form.get('photo_id', '')
                    if request.form.get('confirm') != 'yes' or not ID.fullmatch(photo_id):
                        abort(400)
                    with _store() as db:
                        if db is not None:
                            db.execute("PRAGMA secure_delete=ON")
                        if db is None or not db.execute(
                                'DELETE FROM job_photos WHERE work_id=? AND id=?',
                                (work_id, photo_id)).rowcount:
                            abort(404)
                    return redirect(url_for('.job_photos', work_id=work_id, removed=1), 303)
                else:
                    abort(400)
            photos = list_job_photos(work_id)
        except LookupError:
            abort(404)
        except (OSError, sqlite3.Error):
            return 'Job photo storage is unavailable. No new photo was confirmed saved.', 503
        response = render_template('hq_job_photos.html', job=job, photos=photos,
                                   csrf=session['csrf'], error=error)
        return response, 400 if error else 200, {'Cache-Control': 'private, no-store',
                                                 'Referrer-Policy': 'no-referrer'}

    @bp.get('/hq/work/<work_id>/photos/<photo_id>')
    @required
    def job_photo(work_id, photo_id):
        try:
            _job(work_id)
            if not ID.fullmatch(photo_id):
                abort(404)
            data, _, _ = read_job_photos(work_id, [photo_id])[0]
        except LookupError:
            abort(404)
        except (OSError, sqlite3.Error):
            abort(503)
        response = send_file(BytesIO(data), mimetype='image/jpeg', download_name='job-photo.jpg',
                             conditional=False, etag=False)
        response.headers.update({'Cache-Control': 'private, no-store',
                                 'Cross-Origin-Resource-Policy': 'same-origin',
                                 'Referrer-Policy': 'no-referrer',
                                 'X-Content-Type-Options': 'nosniff'})
        return response
