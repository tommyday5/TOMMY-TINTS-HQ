"""Owner-selected workshop stock organisation; not cost or usage attribution."""
import re

GROUPS = (
    ("bodywork", "Bodywork & paint"),
    ("tinting", "Window tinting"),
    ("wrapping", "Wrapping"),
    ("detailing", "Valeting & detailing"),
    ("wheels", "Wheel refurbishment"),
    ("shared", "Shared workshop"),
    ("unallocated", "Unallocated"),
)
LABELS = dict(GROUPS)


def schema(db):
    db.execute("""CREATE TABLE IF NOT EXISTS hq_workshop_stock_groups (
        item_id TEXT PRIMARY KEY REFERENCES hq_workshop_stock(id),
        service_group TEXT NOT NULL CHECK(service_group IN
            ('bodywork','tinting','wrapping','detailing','wheels','shared','unallocated')),
        revision INTEGER NOT NULL CHECK(revision>0))""")


def assign(db, item_id, group, revision):
    """Metadata only. Caller must hold the existing owner-authenticated write transaction."""
    if not isinstance(group, str) or group not in LABELS:
        raise ValueError("Choose a workshop service group")
    if not isinstance(revision, str) or not re.fullmatch(r"[0-9]{1,18}", revision):
        raise ValueError("Reload the current service group")
    item = db.execute("SELECT archived FROM hq_workshop_stock WHERE id=?", (item_id,)).fetchone()
    if not item or item["archived"]:
        raise ValueError("Choose an active stock item")
    current = db.execute("""SELECT service_group, revision FROM hq_workshop_stock_groups
        WHERE item_id=?""", (item_id,)).fetchone()
    current_group, current_revision = tuple(current) if current else ("unallocated", 0)
    if int(revision) != current_revision:
        raise ValueError("Service group has changed; review before saving")
    if group != current_group:
        db.execute("""INSERT INTO hq_workshop_stock_groups (item_id,service_group,revision)
            VALUES (?,?,?) ON CONFLICT(item_id) DO UPDATE SET
            service_group=excluded.service_group,revision=excluded.revision""",
            (item_id, group, current_revision + 1))
