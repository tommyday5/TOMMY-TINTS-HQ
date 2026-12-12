"""Manually selected owner-only test push. No schedule or real reminder reads."""
from contextlib import closing
from datetime import datetime
from zoneinfo import ZoneInfo

from customer_request_store import connect
import hq_timer_push as push
from hq_today_push import _tables as consent_tables

LONDON = ZoneInfo("Europe/London")


def dispatch_test_once(actor, device, revision, consent_revision, *, transport, now=None):
    """Bounded handoff, once per device per London date; acceptance is not receipt."""
    actor = push._actor(actor)
    if type(revision) is not int or type(consent_revision) is not int:
        return "skipped"
    if not callable(transport):
        raise ValueError("Test transport required")
    current = now or datetime.now(LONDON)
    if current.utcoffset() is None:
        raise ValueError("Timezone-aware date required")
    day = current.astimezone(LONDON).date().isoformat()
    with closing(connect()) as db, db:
        consent_tables(db)
        db.execute("""CREATE TABLE IF NOT EXISTS hq_push_manual_tests(
            device_id TEXT NOT NULL, london_day TEXT NOT NULL, reserved_at INTEGER NOT NULL,
            PRIMARY KEY(device_id,london_day))""")
        db.execute("BEGIN IMMEDIATE")
        key = push.public_key()
        row = db.execute("""SELECT d.endpoint,d.p256dh,d.auth_key
            FROM hq_timer_push_devices d JOIN hq_today_push_consent c
              ON c.device_id=d.id AND c.device_revision=d.revision
            WHERE d.id=? AND d.owner_sub=? AND d.revoked_at IS NULL
              AND d.application_key=? AND d.revision=? AND c.revision=? AND c.enabled=1""",
            (device, actor, key, revision, consent_revision)).fetchone()
        if not key or row is None:
            return "skipped"
        try:
            endpoint = push._endpoint(row["endpoint"])
            point = push._point(row["p256dh"])
            push._bytes(row["auth_key"], 16)
        except ValueError:
            return "skipped"
        if (now or datetime.now(LONDON)).astimezone(LONDON).date().isoformat() != day:
            return "expired"
        inserted = db.execute("""INSERT INTO hq_push_manual_tests VALUES (?,?,?)
            ON CONFLICT DO NOTHING""", (device, day, int(current.timestamp())))
        if inserted.rowcount != 1:
            return "skipped"
    # The reservation survives an interruption. Recheck opt-in while holding
    # the same database write lock as revocation during the bounded handoff.
    with closing(connect()) as db, db:
        db.execute("BEGIN IMMEDIATE")
        key = push.public_key()
        latest = db.execute("""SELECT d.endpoint,d.p256dh,d.auth_key
            FROM hq_timer_push_devices d JOIN hq_today_push_consent c
              ON c.device_id=d.id AND c.device_revision=d.revision
            WHERE d.id=? AND d.owner_sub=? AND d.revoked_at IS NULL
              AND d.application_key=? AND d.revision=? AND c.revision=? AND c.enabled=1""",
            (device, actor, key, revision, consent_revision)).fetchone()
        if not key or latest is None or (latest["endpoint"],latest["p256dh"],latest["auth_key"]) != (
                endpoint, point, row["auth_key"]):
            return "withheld"
        # A request reserved yesterday cannot use today's send window.
        if (now or datetime.now(LONDON)).astimezone(LONDON).date().isoformat() != day:
            return "expired"
        try:
            return "accepted" if transport(
                {"endpoint": endpoint, "keys":{"p256dh":point,"auth":row["auth_key"]}},
                {"kind":"today_test"}) is True else "uncertain"
        except Exception:
            return "uncertain"
