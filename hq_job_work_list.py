"""Private workshop scope, separate from a customer's agreed job and pricing."""
import json
import re
from datetime import datetime, timezone

from customer_request_store import connect
from hq_core_records import _schema, _validate_revision, StaleWorkRecordError

ACTIVE = ("draft", "ready_for_review", "approved", "in_progress")


def _tables(db):
    _schema(db)
    db.execute("""CREATE TABLE IF NOT EXISTS hq_job_work_list_versions (
        work_id TEXT NOT NULL REFERENCES hq_work_records(id),
        version INTEGER NOT NULL, items TEXT NOT NULL, created_at TEXT NOT NULL,
        PRIMARY KEY(work_id,version))""")


def _job(db, work_id):
    if not re.fullmatch(r"[0-9a-f]{32}", work_id):
        raise LookupError("Invalid job reference")
    row = db.execute("""SELECT w.id,w.status,w.service,w.notes,w.source_request_id,
        COALESCE(a.is_archived,0) AS archived,c.name,v.make,v.model,v.registration
        FROM hq_work_records w JOIN hq_customers c ON c.id=w.customer_id
        JOIN hq_vehicles v ON v.id=w.vehicle_id
        LEFT JOIN hq_work_archive_state a ON a.work_id=w.id
        WHERE w.id=? AND w.kind='job'""", (work_id,)).fetchone()
    if row is None:
        raise LookupError("Job not found")
    return dict(row)


def _current(db, work_id):
    latest = db.execute("""SELECT version,items FROM hq_job_work_list_versions
        WHERE work_id=? ORDER BY version DESC LIMIT 1""", (work_id,)).fetchone()
    return (latest["version"], json.loads(latest["items"])) if latest else (0, [])


def snapshot(work_id):
    with connect() as db:
        _tables(db)
        db.execute("BEGIN")
        job = _job(db, work_id)
        version, items = _current(db, work_id)
    return dict(job, version=version, items=items, can_edit=not job["archived"] and job["status"] in ACTIVE)


def save(work_id, text, expected):
    _validate_revision(expected)
    if expected is None or not isinstance(text, str) or len(text) > 4000:
        raise ValueError("Enter up to 20 work items, one per line.")
    items = [line.strip() for line in text.splitlines() if line.strip()]
    if len(items) > 20 or any(len(line) > 180 for line in items):
        raise ValueError("Use up to 20 work items, with no more than 180 characters per item.")
    with connect() as db:
        _tables(db)
        db.execute("BEGIN IMMEDIATE")
        job = _job(db, work_id)
        if job["archived"] or job["status"] not in ACTIVE:
            raise ValueError("This job is closed or archived and its work list cannot be edited.")
        version, saved = _current(db, work_id)
        if items == saved:
            return version
        if version != expected:
            raise StaleWorkRecordError("The work list changed in another tab. Review the saved list before trying again.")
        db.execute("INSERT INTO hq_job_work_list_versions VALUES (?,?,?,?)",
                   (work_id, version + 1, json.dumps(items), datetime.now(timezone.utc).isoformat()))
        return version + 1
