"""Owner-only planned workshop team allocation, not attendance or payroll."""
import hashlib
import json
import re
import secrets
import sqlite3
from contextlib import closing
from datetime import datetime, timezone

from flask import abort, render_template, request, session, redirect
from customer_request_store import connect, storage_ready
from hq_auth import required
from hq_core_records import _schema

OPEN = ("draft", "ready_for_review", "approved", "in_progress")


def tables(db):
    _schema(db)
    db.execute("""CREATE TABLE IF NOT EXISTS hq_staff_members (
        id TEXT PRIMARY KEY, label TEXT NOT NULL, label_key TEXT NOT NULL UNIQUE,
        archived INTEGER NOT NULL CHECK(archived IN (0,1)), revision INTEGER NOT NULL)""")
    db.execute("""CREATE TABLE IF NOT EXISTS hq_staff_events (
        operation TEXT PRIMARY KEY, payload TEXT NOT NULL, actor_hash TEXT NOT NULL,
        created_at TEXT NOT NULL)""")
    db.execute("""CREATE TABLE IF NOT EXISTS hq_staff_job_leads (
        work_id TEXT PRIMARY KEY REFERENCES hq_work_records(id),
        staff_id TEXT REFERENCES hq_staff_members(id), revision INTEGER NOT NULL)""")
    db.execute("""CREATE TABLE IF NOT EXISTS hq_staff_job_support (
        work_id TEXT NOT NULL REFERENCES hq_work_records(id),
        staff_id TEXT NOT NULL REFERENCES hq_staff_members(id),
        PRIMARY KEY(work_id,staff_id))""")


def ref(value):
    if not isinstance(value, str) or not re.fullmatch(r"[0-9a-f]{32}", value):
        raise ValueError("Invalid reference")
    return value


def revision(value):
    if not isinstance(value, str) or not re.fullmatch(r"[0-9]{1,10}", value):
        raise ValueError("Reload the current revision")
    return int(value)


def job(db, work_id):
    return db.execute("""SELECT w.id,w.service,w.kind,w.status,w.revision,
        v.make,v.model,v.registration,COALESCE(a.is_archived,0) AS archived
        FROM hq_work_records w JOIN hq_vehicles v ON v.id=w.vehicle_id
        LEFT JOIN hq_work_archive_state a ON a.work_id=w.id WHERE w.id=?""",
        (work_id,)).fetchone()


def lead(db, work_id):
    row = db.execute("SELECT * FROM hq_staff_job_leads WHERE work_id=?", (work_id,)).fetchone()
    return dict(row) if row else dict(work_id=work_id, staff_id=None, revision=0)


def support_ids(db, work_id):
    return [r[0] for r in db.execute("""SELECT staff_id FROM hq_staff_job_support
        WHERE work_id=? ORDER BY staff_id""", (work_id,))]


def apply(db, form, actor, work_id=None):
    """Caller holds a write transaction. Exact replay is harmless."""
    operation = ref(form.get("operation"))
    if not actor or form.get("confirm") != "yes":
        raise ValueError("Explicit owner confirmation required")
    action = form.get("action")
    expected = revision(form.get("revision"))
    if work_id is not None:
        if action != "allocate":
            raise ValueError("Invalid allocation action")
        staff = form.get("staff_id") or None
        if staff is not None:
            ref(staff)
        fields = dict(action=action, work_id=ref(work_id), staff_id=staff,
                      revision=expected, work_revision=revision(form.get("work_revision")))
        if form.get("team_present") == "yes":
            selected = form.getlist("support_ids")
            if len(selected) > 20 or len(set(selected)) != len(selected):
                raise ValueError("Choose up to 20 distinct supporting staff members")
            fields["support_ids"] = sorted(ref(value) for value in selected)
        elif form.get("team_present") or form.get("support_ids"):
            raise ValueError("Reload the team form")
    else:
        if action not in ("create", "rename", "archive", "restore"):
            raise ValueError("Invalid staff action")
        staff = operation if action == "create" else ref(form.get("staff_id"))
        label = None
        if action in ("create", "rename"):
            label = " ".join((form.get("label") or "").split())
            if not 1 <= len(label) <= 80:
                raise ValueError("Enter a short staff display name")
        fields = dict(action=action, staff_id=staff, label=label, revision=expected)
    payload = json.dumps(fields, sort_keys=True)
    actor_hash = hashlib.sha256(actor.encode()).hexdigest()
    previous = db.execute("SELECT * FROM hq_staff_events WHERE operation=?", (operation,)).fetchone()
    if previous:
        if previous["payload"] != payload or previous["actor_hash"] != actor_hash:
            raise ValueError("Operation already used with different details")
        return
    if work_id is not None:
        work = job(db, work_id)
        if not work:
            raise LookupError("Job not found")
        if work["kind"] != "job" or work["archived"] or work["status"] not in OPEN:
            raise ValueError("Only open, unarchived jobs can be allocated")
        if work["revision"] != fields["work_revision"] or lead(db, work_id)["revision"] != expected:
            raise ValueError("Job or allocation changed; reload before saving")
        if staff and not db.execute("SELECT 1 FROM hq_staff_members WHERE id=? AND archived=0", (staff,)).fetchone():
            raise ValueError("Choose an active staff member")
        selected = fields.get("support_ids", support_ids(db, work_id))
        if staff in selected:
            raise ValueError("A planned lead cannot also be supporting staff")
        for member in selected:
            if not db.execute("SELECT 1 FROM hq_staff_members WHERE id=? AND archived=0", (member,)).fetchone():
                raise ValueError("Choose active supporting staff members")
        db.execute("""INSERT INTO hq_staff_job_leads(work_id,staff_id,revision) VALUES(?,?,?)
            ON CONFLICT(work_id) DO UPDATE SET staff_id=excluded.staff_id,revision=excluded.revision""",
            (work_id, staff, expected+1))
        if "support_ids" in fields:
            db.execute("DELETE FROM hq_staff_job_support WHERE work_id=?", (work_id,))
            db.executemany("INSERT INTO hq_staff_job_support VALUES(?,?)",
                           [(work_id, member) for member in selected])
    else:
        row = db.execute("SELECT * FROM hq_staff_members WHERE id=?", (staff,)).fetchone()
        if action == "create":
            if expected != 0 or row:
                raise ValueError("Reload before creating staff")
        elif not row or row["revision"] != expected:
            raise ValueError("Staff record changed; reload before saving")
        if label is not None and db.execute("""SELECT 1 FROM hq_staff_members
            WHERE label_key=? AND id<>?""", (label.casefold(),staff)).fetchone():
            raise ValueError("That display name already exists; use the existing record")
        if action == "create":
            db.execute("INSERT INTO hq_staff_members VALUES(?,?,?,0,1)", (staff,label,label.casefold()))
        elif action == "rename":
            if row["archived"]:
                raise ValueError("Restore staff before renaming")
            db.execute("UPDATE hq_staff_members SET label=?,label_key=?,revision=revision+1 WHERE id=?",
                       (label,label.casefold(),staff))
        else:
            archived = int(action == "archive")
            if row["archived"] == archived:
                raise ValueError("Staff status already changed; reload")
            if archived and db.execute("""SELECT 1 FROM (
                    SELECT work_id,staff_id FROM hq_staff_job_leads
                    UNION ALL SELECT work_id,staff_id FROM hq_staff_job_support
                ) l JOIN hq_work_records w ON w.id=l.work_id
                LEFT JOIN hq_work_archive_state a ON a.work_id=w.id
                WHERE l.staff_id=? AND w.kind='job' AND COALESCE(a.is_archived,0)=0
                AND w.status IN ('draft','ready_for_review','approved','in_progress') LIMIT 1""",(staff,)).fetchone():
                raise ValueError("Reassign or clear this staff member's open job allocations before archiving")
            db.execute("UPDATE hq_staff_members SET archived=?,revision=revision+1 WHERE id=?", (archived,staff))
    db.execute("INSERT INTO hq_staff_events VALUES(?,?,?,?)",
               (operation,payload,actor_hash,datetime.now(timezone.utc).isoformat()))


def register(bp):
    @bp.route("/hq/staff", methods=["GET","POST"])
    @bp.route("/hq/work/<work_id>/allocation", methods=["GET","POST"])
    @required
    def staff_allocation(work_id=None):
        if not storage_ready():
            abort(503)
        if work_id is not None:
            try:
                ref(work_id)
            except ValueError:
                abort(404)
        csrf = session.get("csrf")
        actor = session.get("google_sub")
        if not csrf or not actor:
            abort(403)
        error = None
        status = 200
        try:
            with closing(connect()) as db, db:
                tables(db)
                db.commit()
                if request.method == "POST":
                    request.max_content_length = 4096
                    if not secrets.compare_digest(request.form.get("csrf",""),csrf):
                        abort(403)
                    db.execute("BEGIN IMMEDIATE")
                    try:
                        apply(db, request.form, actor, work_id)
                    except ValueError as exc:
                        db.rollback()
                        error, status = str(exc), 409
                    else:
                        return redirect(request.path+"?saved=1", code=303)
                db.execute("BEGIN")
                staff = [dict(r) for r in db.execute("SELECT * FROM hq_staff_members ORDER BY archived,label_key,id")]
                work = job(db,work_id) if work_id is not None else None
                if work_id is not None and work is None:
                    abort(404)
                allocation = lead(db,work_id) if work_id is not None else None
                support = support_ids(db,work_id) if work_id is not None else []
                jobs = []
                if work_id is None:
                    jobs = [dict(r) for r in db.execute("""SELECT w.id,w.service,w.status,
                        v.make,v.model,v.registration,s.label,s.archived AS staff_archived
                        FROM hq_work_records w JOIN hq_vehicles v ON v.id=w.vehicle_id
                        LEFT JOIN hq_work_archive_state a ON a.work_id=w.id
                        LEFT JOIN hq_staff_job_leads l ON l.work_id=w.id
                        LEFT JOIN hq_staff_members s ON s.id=l.staff_id
                        WHERE w.kind='job' AND COALESCE(a.is_archived,0)=0
                        AND w.status IN ('draft','ready_for_review','approved','in_progress')
                        ORDER BY w.created_at DESC,w.id LIMIT 201""")]
                    for item in jobs[:200]:
                        item["support_labels"] = [r[0] for r in db.execute("""SELECT s.label
                            FROM hq_staff_job_support t JOIN hq_staff_members s ON s.id=t.staff_id
                            WHERE t.work_id=? ORDER BY s.label_key,s.id""", (item["id"],))]
                # Operation history is private; only allocation events for this job.
                history = []
                if work_id is not None:
                    history = [dict(r) for r in db.execute("""SELECT created_at,payload
                        FROM hq_staff_events WHERE json_extract(payload,'$.work_id')=?
                        ORDER BY created_at DESC,operation DESC LIMIT 100""",(work_id,))]
                    for item in history:
                        item["data"] = json.loads(item.pop("payload"))
                return render_template("hq_staff_allocation.html",staff=staff,work=work,
                    allocation=allocation,support=support,jobs=jobs[:200],truncated=len(jobs)>200,
                    history=history,open_states=OPEN,csrf=csrf,error=error,
                    saved=request.args.get("saved")=="1", operation=lambda: secrets.token_hex(16)), status, {"Cache-Control":"no-store"}
        except LookupError:
            abort(404)
        except (sqlite3.Error,OSError):
            abort(503)
