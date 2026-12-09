"""Dormant Today reminder attempt gate; no network, sender, route or scheduler.

A reservation is NOT delivery evidence. A future transport must recheck consent
at handoff; do not retry an uncertain attempt on the same London date.
"""
from contextlib import closing
from datetime import datetime, time
from zoneinfo import ZoneInfo

from customer_request_store import connect
import hq_timer_push as push
from hq_today_push import _tables as consent_tables
from hq_today import checklist_counts

LONDON = ZoneInfo("Europe/London")
# Proposed evening review window; not an active delivery schedule.
WINDOW_START = time(17)
WINDOW_END = time(20)


def _local(at):
    if at is None:
        return datetime.now(LONDON)
    if not isinstance(at, datetime) or at.utcoffset() is None:
        raise ValueError("Timezone-aware datetime required")
    return at.astimezone(LONDON)


def _attempt_tables(db):
    consent_tables(db)
    db.execute("""CREATE TABLE IF NOT EXISTS hq_today_push_attempts(
        device_id TEXT NOT NULL, london_day TEXT NOT NULL,
        device_revision INTEGER NOT NULL, consent_revision INTEGER NOT NULL,
        reserved_at INTEGER NOT NULL,
        PRIMARY KEY(device_id,london_day))""")


def reserve_attempt(actor, device_id, device_revision, consent_revision, *, at=None):
    """Reserve at most one potential attempt per device/day, not a sent receipt.

    Internal only: not invoked by a GET, preview, enrolment or background job.
    A future dispatcher needs its own authorised owner identity and transport.
    Return only a typed generic payload, never task details or subscription keys.
    """
    actor = push._actor(actor)
    local = _local(at)
    if not WINDOW_START <= local.time() < WINDOW_END:
        return None
    if type(device_revision) is not int or type(consent_revision) is not int:
        return None
    day = local.date().isoformat()
    with closing(connect()) as db, db:
        _attempt_tables(db)
        db.execute("BEGIN IMMEDIATE")
        key = push.public_key()
        if not key:
            return None
        row = db.execute("""SELECT d.revision AS device_revision,
            c.revision AS consent_revision, d.endpoint, d.p256dh, d.auth_key
            FROM hq_timer_push_devices d JOIN hq_today_push_consent c
              ON d.id=c.device_id AND c.device_revision=d.revision
            WHERE d.id=? AND d.owner_sub=? AND d.revoked_at IS NULL
              AND d.application_key=? AND c.enabled=1""",
            (device_id, actor, key)).fetchone()
        if not row or (row["device_revision"], row["consent_revision"]) != (device_revision, consent_revision):
            return None
        try:
            push._endpoint(row["endpoint"])
            push._point(row["p256dh"])
            push._bytes(row["auth_key"], 16)
        except ValueError:
            return None
        # Read only the canonical Today checklist, not creditors or bookings.
        # Unscheduled items remain open; no "all done" conclusion is made.
        counts = checklist_counts(day)
        if not (counts["due_today"] or counts["overdue"]):
            return None
        # The device/day key deliberately survives revoke/re-enrolment.
        changed = db.execute("""INSERT INTO hq_today_push_attempts
            (device_id,london_day,device_revision,consent_revision,reserved_at)
            VALUES (?,?,?,?,?) ON CONFLICT(device_id,london_day) DO NOTHING""",
            (device_id, day, device_revision, consent_revision, int(local.timestamp())))
        return {"kind": "today"} if changed.rowcount == 1 else None
