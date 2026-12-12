"""Authenticated saved-work photo context reservation, not photo consent.

No image bytes, provider requests, quote mutation or evidence approval here.
The future UI must explicitly select on every context change and the provider
adapter must recompute the exact normalized image digest, verify current
context before transmission and again before presenting a response.
"""
import hashlib
import json
import re
import secrets
import time

from flask import abort, jsonify, request, session

from hq_auth import required, owner_email
from hq_auth_store import auth_db

# One explicit panel per reservation, not an inferred repair scope.
PANELS = frozenset((
    "front_left_door", "front_right_door", "rear_left_door", "rear_right_door",
    "bonnet", "front_bumper", "rear_bumper", "front_left_wing",
    "front_right_wing", "rear_left_quarter", "rear_right_quarter", "roof",
    "boot_lid", "tailgate", "left_sill", "right_sill",
))
TTL = 300


def _binding(record, panel, digest, token):
    data = [record["id"], record["kind"], record["revision"], panel, digest, token]
    return hashlib.sha256(json.dumps(data, separators=(",", ":")).encode()).hexdigest()


def register(blueprint, read_work):
    @blueprint.post("/hq/work/<work_id>/photo-review-context")
    @required
    def photo_review_context(work_id):
        if request.content_length is None or request.content_length > 4096:
            abort(413)
        if request.mimetype != "application/x-www-form-urlencoded":
            abort(415)
        form = request.form
        csrf = session.get("csrf")
        if (not isinstance(csrf, str) or not csrf
                or not secrets.compare_digest(form.get("csrf", "").encode(), csrf.encode())):
            abort(403)
        action = form.get("action")
        expected = {"csrf", "action", "panel", "revision", "image_digest"}
        if action == "check":
            expected.add("selection")
        if (action not in ("select", "check") or set(form) != expected
                or any(len(form.getlist(key)) != 1 for key in expected)):
            abort(400)
        panel, digest, revision = form["panel"], form["image_digest"], form["revision"]
        if (not re.fullmatch(r"[0-9a-f]{64}", digest)
                or not re.fullmatch(r"[0-9]{1,18}", revision)):
            abort(400)
        unsupported_panel = panel not in PANELS
        if unsupported_panel and action != "select":
            abort(400)
        token = secrets.token_hex(32) if action == "select" else form["selection"]
        if not re.fullmatch(r"[0-9a-f]{64}", token):
            abort(400)
        binding = None
        # Unsupported selections (including mirror replacement) are never
        # mapped to a body panel or looked up as a repair estimate. Retire the
        # prior reservation even when the selected image digest is unchanged.
        if not unsupported_panel:
            try:
                record = read_work(work_id)
            except (LookupError, ValueError):
                abort(404)
            if (record["is_archived"] or record.get("historical_job_ref")
                    or record["service"] != "Bodywork & Paint"
                    or record["status"] not in ("draft", "ready_for_review")
                    or record["kind"] not in ("job", "quote")
                    or record["revision"] != int(revision)):
                abort(409)
            binding = _binding(record, panel, digest, token)
        sid = session["hq_sid"]
        matches = True
        # Only ephemeral reservation hashes in the existing security store.
        # A new selection replaces the prior one even for identical bytes.
        with auth_db() as db:
            db.execute("""CREATE TABLE IF NOT EXISTS photo_review_reservations (
                session_id TEXT PRIMARY KEY, binding TEXT NOT NULL, expires INTEGER NOT NULL)""")
            # This draft table is ephemeral. Session deletion (including logout
            # and rotation) removes its reservation in the same transaction.
            db.execute("""CREATE TRIGGER IF NOT EXISTS photo_review_session_deleted
                AFTER DELETE ON sessions BEGIN
                    DELETE FROM photo_review_reservations WHERE session_id=OLD.id;
                END""")
            db.execute("BEGIN IMMEDIATE")
            # Sample the clock only after acquiring the reservation write lock.
            now = int(time.time())
            active = db.execute("SELECT expires FROM sessions WHERE id=? AND email=? AND expires>?",
                                (sid, owner_email(), now)).fetchone()
            if active is None:
                abort(403)
            db.execute("""DELETE FROM photo_review_reservations WHERE expires<=?
                OR session_id NOT IN (SELECT id FROM sessions WHERE expires>?)""", (now, now))
            if unsupported_panel:
                db.execute("DELETE FROM photo_review_reservations WHERE session_id=?", (sid,))
            elif action == "select":
                db.execute("""INSERT INTO photo_review_reservations VALUES (?,?,?)
                    ON CONFLICT(session_id) DO UPDATE SET binding=excluded.binding,expires=excluded.expires""",
                    (sid, binding, min(now + TTL, active["expires"])))
            else:
                saved = db.execute("SELECT binding FROM photo_review_reservations WHERE session_id=?",
                                   (sid,)).fetchone()
                matches = saved is not None and secrets.compare_digest(saved["binding"], binding)
        # Reject after the transaction so invalidation is committed.
        if unsupported_panel:
            response = jsonify(error="unsupported_photo_panel", manual_estimate_only=True,
                               transfer_approved=False, scope_approved=False,
                               image_bytes_verified=False)
            response.headers["Cache-Control"] = "no-store"
            return response, 400
        # Reject after the transaction so expiry cleanup is not rolled back.
        if not matches:
            abort(409)
        # The caller must recheck again at actual transfer/result application;
        # this endpoint is deliberately not an approval or a provider gate.
        response = jsonify(selection=token, context_matches=True, transfer_approved=False,
                           scope_approved=False, image_bytes_verified=False)
        response.headers["Cache-Control"] = "no-store"
        return response
