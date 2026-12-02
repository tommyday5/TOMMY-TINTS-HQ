"""Explicit owner-reported material usage dates, separate from posting and cash dates."""
from datetime import date, datetime, timezone
from zoneinfo import ZoneInfo
from hq_work_materials import _validate_id, _validate_revision
from hq_core_records import StaleWorkRecordError
from hq_work_progress import _actor_fingerprint

def tables(db):
    db.execute("""CREATE TABLE IF NOT EXISTS hq_material_usage_dates (
        operation TEXT PRIMARY KEY, root_id TEXT NOT NULL REFERENCES hq_work_material_entries(entry_id),
        entry_id TEXT NOT NULL REFERENCES hq_work_material_entries(entry_id),
        work_id TEXT NOT NULL REFERENCES hq_work_records(id),
        revision INTEGER NOT NULL, used_on TEXT, reason TEXT NOT NULL,
        actor TEXT NOT NULL, recorded_at TEXT NOT NULL,
        UNIQUE(root_id, revision))""")

def root(db, entry):
    """Cost-only replacements retain the exact usage identity."""
    row = entry
    seen = set()
    while True:
        if row["entry_id"] in seen:
            raise ValueError("Cyclic material correction history.")
        seen.add(row["entry_id"])
        parent = db.execute("""SELECT e.* FROM hq_work_material_cost_corrections c
            JOIN hq_work_material_entries e ON e.entry_id=c.original_entry_id
            WHERE c.replacement_entry_id=?""", (row["entry_id"],)).fetchone()
        if parent is None:
            return row["entry_id"]
        if (parent["voided_at"] is None or any(parent[k]!=entry[k] for k in
                ("work_id","material_name","unit","quantity_milli"))):
            raise ValueError("Inconsistent material correction history.")
        row = parent

def latest(db, root_id):
    return db.execute("""SELECT * FROM hq_material_usage_dates
        WHERE root_id=? ORDER BY revision DESC LIMIT 1""", (root_id,)).fetchone()

def save(db, entry_id, operation, revision, used_on, reason, actor, today):
    """Caller owns the immediate write transaction. No quantity or cost changes."""
    _validate_id(entry_id)
    _validate_id(operation)
    _validate_revision(revision)
    if not actor or not isinstance(reason,str) or not 1 <= len(reason.strip()) <= 180:
        raise ValueError("Supply a reason or evidence reference.")
    reason = reason.strip()
    if used_on:
        if date.fromisoformat(used_on).isoformat()!=used_on or date.fromisoformat(used_on)>today:
            raise ValueError("Enter an actual usage date, not a future date.")
    else:
        used_on = None
    entry = db.execute("""SELECT e.*,w.revision,w.kind,w.status,
        COALESCE(a.is_archived,0) archived FROM hq_work_material_entries e
        JOIN hq_work_records w ON w.id=e.work_id
        LEFT JOIN hq_work_archive_state a ON a.work_id=w.id
        WHERE e.entry_id=?""",(entry_id,)).fetchone()
    if not entry or entry["voided_at"] is not None or entry["kind"]!="job":
        raise ValueError("Select a current job material entry.")
    root_id = root(db,entry)
    current = latest(db,root_id)
    fingerprint = _actor_fingerprint(actor)
    prior = db.execute("SELECT * FROM hq_material_usage_dates WHERE operation=?",(operation,)).fetchone()
    if prior:
        if (not current or current["operation"]!=operation or
            (prior["entry_id"],prior["revision"],prior["used_on"],prior["reason"],prior["actor"]) !=
            (entry_id,revision+1,used_on,reason,fingerprint)):
            raise StaleWorkRecordError("Date operation changed or was superseded.")
        return
    if entry["revision"]!=revision or entry["archived"] or entry["status"] not in ("approved","in_progress","completed"):
        raise StaleWorkRecordError("Job changed or is not eligible; reload.")
    if (current["used_on"] if current else None)==used_on:
        raise ValueError("Enter a changed date or clear an existing date.")
    changed=db.execute("UPDATE hq_work_records SET revision=revision+1 WHERE id=? AND revision=?",
                       (entry["work_id"],revision))
    if changed.rowcount!=1:
        raise StaleWorkRecordError("Job changed; reload.")
    db.execute("INSERT INTO hq_material_usage_dates VALUES(?,?,?,?,?,?,?,?,?)",
        (operation,root_id,entry_id,entry["work_id"],revision+1,used_on,reason,
         fingerprint,datetime.now(timezone.utc).isoformat()))

def review(db,start,through):
    rows, undated, outside = [], [], 0
    for e in db.execute("""SELECT e.*,w.revision,w.status,
        COALESCE(a.is_archived,0) archived FROM hq_work_material_entries e
        JOIN hq_work_records w ON w.id=e.work_id AND w.kind='job'
        LEFT JOIN hq_work_archive_state a ON a.work_id=w.id
        WHERE e.voided_at IS NULL ORDER BY e.work_id,e.entry_id"""):
        source=latest(db,root(db,e))
        day=source["used_on"] if source else None
        if day and date.fromisoformat(day).isoformat()!=day:
            raise ValueError("Invalid retained usage date.")
        row=dict(entry=e["entry_id"],work=e["work_id"],name=e["material_name"],
            cost=e["actual_cost_pence"],day=day,revision=e["revision"],
            editable=not e["archived"] and e["status"] in ("approved","in_progress","completed"),
            reason=source["reason"] if source else "")
        if not day:
            undated.append(row)
        elif start<=day<=through:
            rows.append(row)
        else:
            outside+=1
    known=[r["cost"] for r in rows if r["cost"] is not None]
    return dict(rows=rows,undated=undated,outside=outside,known=sum(known) if known else None,
        missing=sum(r["cost"] is None for r in rows),count=len(rows))
