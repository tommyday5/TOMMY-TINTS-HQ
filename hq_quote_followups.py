"""Private canonical quote follow-up plans. No publication, contact or booking."""
import hashlib
import json
import secrets
import sqlite3
import uuid
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

from flask import abort, redirect, render_template, request, session
from customer_request_store import connect, storage_ready
from hq_auth import required
from hq_receivables import HEX, _day
from hq_core_records import _schema
from hq_work_progress import _actor_fingerprint


class StaleFollowup(ValueError):
    pass


def tables(db):
    _schema(db)
    db.execute("""CREATE TABLE IF NOT EXISTS hq_quote_followup_events (
        work_id TEXT NOT NULL REFERENCES hq_work_records(id),
        revision INTEGER NOT NULL CHECK(revision > 0),
        work_revision INTEGER NOT NULL,
        operation_id TEXT NOT NULL UNIQUE,
        fingerprint TEXT NOT NULL,
        next_on TEXT NOT NULL,
        action TEXT NOT NULL,
        note TEXT NOT NULL,
        occurred_at TEXT NOT NULL,
        PRIMARY KEY(work_id,revision)
    )""")


def save(work_id, data, actor):
    if not storage_ready():
        raise ValueError("Persistent HQ storage required")
    op = data.get("operation_id", "")
    if not HEX.fullmatch(work_id) or not isinstance(op, str) or not HEX.fullmatch(op):
        raise ValueError("Invalid work or operation")
    try:
        revision = int(data.get("revision", ""))
        work_revision = int(data.get("work_revision", ""))
    except (TypeError, ValueError):
        raise ValueError("Invalid revision") from None
    if not 0 <= revision < 2**63-1 or not 0 <= work_revision < 2**63-1:
        raise ValueError("Invalid revision")
    next_on = data.get("next_on", "")
    action = data.get("action", "").strip()
    note = data.get("note", "").strip()
    if next_on:
        _day(next_on)
        if not action:
            raise ValueError("Enter a planned action")
    elif action:
        raise ValueError("A planned action requires a review date; clear both to close the plan")
    if len(action) > 250 or not note or len(note) > 500:
        raise ValueError("Enter a private reason or outcome (up to 500 characters); action maximum 250")
    fingerprint = hashlib.sha256(json.dumps([work_id,revision,work_revision,next_on,action,note,_actor_fingerprint(actor)],
        separators=(",", ":")).encode()).hexdigest()
    with connect() as db:
        db.execute("PRAGMA foreign_keys=ON")
        tables(db)
        db.commit()
        db.execute("BEGIN IMMEDIATE")
        previous = db.execute("SELECT fingerprint,revision FROM hq_quote_followup_events WHERE operation_id=?", (op,)).fetchone()
        if previous:
            if previous["fingerprint"] != fingerprint:
                raise ValueError("Submission token reused")
            return previous["revision"]
        work = db.execute("""SELECT w.revision,w.kind,w.status,COALESCE(a.is_archived,0) AS archived FROM hq_work_records w LEFT JOIN hq_work_archive_state a ON a.work_id=w.id WHERE w.id=?""", (work_id,)).fetchone()
        if not work:
            raise ValueError("Quote no longer exists")
        current = db.execute("SELECT COALESCE(MAX(revision),0) FROM hq_quote_followup_events WHERE work_id=?", (work_id,)).fetchone()[0]
        if current != revision or work["revision"] != work_revision:
            raise StaleFollowup("Quote or follow-up changed; reload before saving")
        if next_on and (work["kind"] != "quote" or work["status"] not in ("draft","ready_for_review") or work["archived"]):
            raise ValueError("Only active draft or review quotes can have a planned follow-up")
        if not next_on and current == 0:
            raise ValueError("No existing plan to clear")
        db.execute("""INSERT INTO hq_quote_followup_events
            (work_id,revision,work_revision,operation_id,fingerprint,next_on,action,note,occurred_at)
            VALUES(?,?,?,?,?,?,?,?,?)""", (work_id,revision+1,work_revision,op,fingerprint,
            next_on,action,note,datetime.now(timezone.utc).isoformat()))
        return revision+1


def queue():
    if not storage_ready():
        raise ValueError("Persistent HQ storage required")
    with connect() as db:
        tables(db)
        rows = [dict(row) for row in db.execute("""SELECT w.id,w.kind,w.status,w.service,
            COALESCE(a.is_archived,0) AS archived,c.name AS customer_name,f.next_on,f.action
            FROM hq_work_records w JOIN hq_customers c ON c.id=w.customer_id
            LEFT JOIN hq_work_archive_state a ON a.work_id=w.id
            LEFT JOIN hq_quote_followup_events f ON f.work_id=w.id AND f.revision=
              (SELECT MAX(revision) FROM hq_quote_followup_events WHERE work_id=w.id)
            WHERE (w.kind='quote' AND w.status IN ('draft','ready_for_review') AND COALESCE(a.is_archived,0)=0)
              OR f.revision IS NOT NULL
            ORDER BY CASE WHEN w.kind='quote' AND w.status IN ('draft','ready_for_review')
               AND COALESCE(a.is_archived,0)=0 AND f.next_on<>'' THEN 0 ELSE 1 END,
              f.next_on,w.id""")]
    return rows


def detail(work_id):
    if not storage_ready():
        raise ValueError("Persistent HQ storage required")
    with connect() as db:
        tables(db)
        row = db.execute("""SELECT w.id,w.kind,w.status,w.service,w.revision,
            COALESCE(a.is_archived,0) AS archived,c.name AS customer_name
            FROM hq_work_records w JOIN hq_customers c ON c.id=w.customer_id
            LEFT JOIN hq_work_archive_state a ON a.work_id=w.id WHERE w.id=?""",(work_id,)).fetchone()
        if not row:
            return None, []
        history = [dict(e) for e in db.execute("""SELECT revision,next_on,action,note,occurred_at
            FROM hq_quote_followup_events WHERE work_id=? ORDER BY revision DESC""",(work_id,))]
        if row["kind"]!="quote" and not history:
            return None, []
        return dict(row), history


def register(bp):
    headers = {"Cache-Control":"no-store"}

    @bp.get("/hq/quotes/followups")
    @required
    def quote_followups():
        return render_template("hq_quote_followups.html", rows=queue(),
            today=datetime.now(ZoneInfo("Europe/London")).date().isoformat()),200,headers

    @bp.route("/hq/quotes/followups/<work_id>", methods=["GET","POST"])
    @required
    def quote_followup(work_id):
        if not HEX.fullmatch(work_id):
            abort(404)
        if request.method == "POST":
            if not request.content_length or request.content_length > 8192:
                return "Invalid form",400,headers
            if not session.get("csrf") or not secrets.compare_digest(request.form.get("csrf",""), session["csrf"]):
                return "Invalid security token",403,headers
            if request.form.get("confirm") != "yes":
                return "Explicit confirmation required",400,headers
            try:
                save(work_id,request.form,session.get("google_sub",""))
            except StaleFollowup as exc:
                return str(exc),409,headers
            except ValueError as exc:
                return str(exc),400,headers
            except sqlite3.Error:
                return "Storage unavailable; nothing confirmed saved",503,headers
            response = redirect("/hq/quotes/followups/"+work_id,code=303)
            response.headers.update(headers)
            return response
        work,history = detail(work_id)
        if not invoice:
            abort(404)
        return render_template("hq_quote_followups.html", work=work,
            history=history, current=history[0] if history else {},
            operation_id=uuid.uuid4().hex, csrf=session.get("csrf","")),200,headers
