"""Private Today consent only. No network, scheduling or notification delivery."""
from customer_request_store import connect
import hq_timer_push as push
from hq_work_timer import now


def _tables(db):
    push._tables(db)
    db.execute("""CREATE TABLE IF NOT EXISTS hq_today_push_consent(
        device_id TEXT PRIMARY KEY, device_revision INTEGER NOT NULL,
        revision INTEGER NOT NULL, enabled INTEGER NOT NULL CHECK(enabled IN (0,1)),
        changed_at INTEGER NOT NULL)""")
    db.execute("""CREATE TABLE IF NOT EXISTS hq_today_push_consent_events(
        device_id TEXT NOT NULL, revision INTEGER NOT NULL,
        device_revision INTEGER NOT NULL, enabled INTEGER NOT NULL,
        actor TEXT NOT NULL, changed_at INTEGER NOT NULL,
        PRIMARY KEY(device_id,revision))""")


def summary(actor):
    actor = push._actor(actor)
    with connect() as db:
        _tables(db)
        return {r["id"]: dict(r) for r in db.execute("""SELECT d.id,
            COALESCE(c.revision,0) AS consent_revision,
            CASE WHEN c.device_revision=d.revision AND c.enabled=1
                 AND d.application_key=? THEN 1 ELSE 0 END AS enabled
            FROM hq_timer_push_devices d
            LEFT JOIN hq_today_push_consent c ON c.device_id=d.id
            WHERE d.owner_sub=? AND d.revoked_at IS NULL""", (push.public_key(), actor))}


def set_consent(actor, device_id, device_revision, revision, enabled):
    actor = push._actor(actor)
    if type(enabled) is not bool:
        raise ValueError("Explicit choice required")
    with connect() as db:
        _tables(db)
        db.execute("BEGIN IMMEDIATE")
        device = db.execute("""SELECT * FROM hq_timer_push_devices
            WHERE id=? AND owner_sub=? AND revoked_at IS NULL""", (device_id, actor)).fetchone()
        if not device or device["revision"] != device_revision:
            raise ValueError("Device changed; refresh")
        if enabled and (not push.public_key() or device["application_key"] != push.public_key()):
            raise ValueError("Current application key required")
        old = db.execute("SELECT * FROM hq_today_push_consent WHERE device_id=?", (device_id,)).fetchone()
        current = old["revision"] if old else 0
        if revision != current:
            raise ValueError("Consent changed; refresh")
        if old and old["device_revision"] == device_revision and old["enabled"] == int(enabled):
            return
        checked = now()
        db.execute("""INSERT INTO hq_today_push_consent VALUES (?,?,?,?,?)
            ON CONFLICT(device_id) DO UPDATE SET device_revision=excluded.device_revision,
            revision=excluded.revision,enabled=excluded.enabled,changed_at=excluded.changed_at""",
            (device_id, device_revision, current+1, int(enabled), checked))
        db.execute("INSERT INTO hq_today_push_consent_events VALUES (?,?,?,?,?,?)",
                   (device_id, current+1, device_revision, int(enabled), actor, checked))
