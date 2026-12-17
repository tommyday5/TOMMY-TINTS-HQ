"""Single-use checked-calculation receipts; not permission or legal approval."""
import hashlib
import secrets
import time

from hq_auth_store import auth_db

TTL_SECONDS = 600


def _prepare(db, now):
    db.execute("""CREATE TABLE IF NOT EXISTS case_itemisation_receipts (
        session_id TEXT PRIMARY KEY, token_hash TEXT NOT NULL,
        context_digest TEXT NOT NULL, expires INTEGER NOT NULL)""")
    db.execute("""DELETE FROM case_itemisation_receipts WHERE expires<=?
        OR NOT EXISTS (SELECT 1 FROM sessions s
                       WHERE s.id=session_id AND s.expires>?)""", (now, now))


def _token_hash(token):
    if not isinstance(token, str) or len(token) != 43 or not token.isascii():
        return None
    return hashlib.sha256(token.encode('ascii')).hexdigest()


def issue_checked_receipt(sid, digest):
    """Only call after an explicit successful calculation in an owner route."""
    with auth_db() as db:
        db.execute('BEGIN IMMEDIATE')
        now = int(time.time())
        _prepare(db, now)
        owner = db.execute('SELECT expires FROM sessions WHERE id=? AND expires>?',
                           (sid, now)).fetchone()
        if owner is None:
            raise ValueError('Owner session expired. Sign in and check the total again.')
        token = secrets.token_urlsafe(32)
        db.execute('INSERT OR REPLACE INTO case_itemisation_receipts VALUES (?,?,?,?)',
                   (sid, _token_hash(token), digest, min(owner['expires'], now + TTL_SECONDS)))
    return token


def take_checked_receipt(sid, token):
    """Consume on each valid route visit, even if the submitted token is stale."""
    with auth_db() as db:
        db.execute('BEGIN IMMEDIATE')
        now = int(time.time())
        _prepare(db, now)
        row = db.execute('SELECT * FROM case_itemisation_receipts WHERE session_id=?', (sid,)).fetchone()
        db.execute('DELETE FROM case_itemisation_receipts WHERE session_id=?', (sid,))
        supplied = _token_hash(token)
        if row is not None and supplied and secrets.compare_digest(row['token_hash'], supplied):
            return row['context_digest']
    return None
