"""Private invoice follow-up plans, not collections or verified balances."""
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
from hq_receivables import HEX, _day, tables as invoice_tables


class StaleFollowup(ValueError):
    pass


def tables(db):
    invoice_tables(db)
    db.execute("""CREATE TABLE IF NOT EXISTS hq_receivable_followup_events (
        invoice_id TEXT NOT NULL REFERENCES hq_receivables(id),
        revision INTEGER NOT NULL CHECK(revision > 0),
        invoice_revision INTEGER NOT NULL,
        operation_id TEXT NOT NULL UNIQUE,
        fingerprint TEXT NOT NULL,
        next_on TEXT NOT NULL,
        action TEXT NOT NULL,
        note TEXT NOT NULL,
        occurred_at TEXT NOT NULL,
        PRIMARY KEY(invoice_id,revision)
    )""")


def save(invoice_id, data):
    if not storage_ready():
        raise ValueError("Persistent HQ storage required")
    op = data.get("operation_id", "")
    if not HEX.fullmatch(invoice_id) or not isinstance(op, str) or not HEX.fullmatch(op):
        raise ValueError("Invalid invoice or operation")
    try:
        revision = int(data.get("revision", ""))
        invoice_revision = int(data.get("invoice_revision", ""))
    except (TypeError, ValueError):
        raise ValueError("Invalid revision") from None
    if not 0 <= revision < 2**63-1 or not 1 <= invoice_revision < 2**63-1:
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
    fingerprint = hashlib.sha256(json.dumps([invoice_id,revision,invoice_revision,next_on,action,note],
        separators=(",", ":")).encode()).hexdigest()
    with connect() as db:
        db.execute("PRAGMA foreign_keys=ON")
        tables(db)
        db.commit()
        db.execute("BEGIN IMMEDIATE")
        previous = db.execute("SELECT fingerprint,revision FROM hq_receivable_followup_events WHERE operation_id=?", (op,)).fetchone()
        if previous:
            if previous["fingerprint"] != fingerprint:
                raise ValueError("Submission token reused")
            return previous["revision"]
        invoice = db.execute("SELECT revision,status FROM hq_receivables WHERE id=?", (invoice_id,)).fetchone()
        if not invoice:
            raise ValueError("Invoice no longer exists")
        current = db.execute("SELECT COALESCE(MAX(revision),0) FROM hq_receivable_followup_events WHERE invoice_id=?", (invoice_id,)).fetchone()[0]
        if current != revision or invoice["revision"] != invoice_revision:
            raise StaleFollowup("Invoice or follow-up changed; reload before saving")
        if next_on and invoice["status"] not in ("issued","disputed"):
            raise ValueError("Only issued or disputed invoices can have a planned follow-up")
        if not next_on and current == 0:
            raise ValueError("No existing plan to clear")
        db.execute("""INSERT INTO hq_receivable_followup_events
            (invoice_id,revision,invoice_revision,operation_id,fingerprint,next_on,action,note,occurred_at)
            VALUES(?,?,?,?,?,?,?,?,?)""", (invoice_id,revision+1,invoice_revision,op,fingerprint,
            next_on,action,note,datetime.now(timezone.utc).isoformat()))
        return revision+1


def queue():
    with connect() as db:
        tables(db)
        rows = [dict(row) for row in db.execute("""SELECT r.id,r.invoice_ref,r.status,r.archived,
            r.due_date,c.name AS customer_name,f.next_on,f.action
            FROM hq_receivables r JOIN hq_customers c ON c.id=r.customer_id
            LEFT JOIN hq_receivable_followup_events f ON f.invoice_id=r.id AND f.revision=
              (SELECT MAX(revision) FROM hq_receivable_followup_events WHERE invoice_id=r.id)
            WHERE r.status IN ('issued','disputed') OR f.revision IS NOT NULL
            ORDER BY CASE WHEN f.next_on IS NULL OR f.next_on='' THEN 1 ELSE 0 END,
              f.next_on,r.due_date,r.id""")]
    return rows


def detail(invoice_id):
    with connect() as db:
        tables(db)
        row = db.execute("""SELECT r.id,r.invoice_ref,r.revision,r.status,r.archived,c.name AS customer_name
            FROM hq_receivables r JOIN hq_customers c ON c.id=r.customer_id WHERE r.id=?""",(invoice_id,)).fetchone()
        if not row:
            return None, []
        history = [dict(e) for e in db.execute("""SELECT revision,next_on,action,note,occurred_at
            FROM hq_receivable_followup_events WHERE invoice_id=? ORDER BY revision DESC""",(invoice_id,))]
        return dict(row), history


def register(bp):
    headers = {"Cache-Control":"no-store"}

    @bp.get("/hq/finance/receivable-followups")
    @required
    def receivable_followups():
        return render_template("hq_receivable_followups.html", rows=queue(),
            today=datetime.now(ZoneInfo("Europe/London")).date().isoformat()),200,headers

    @bp.route("/hq/finance/receivable-followups/<invoice_id>", methods=["GET","POST"])
    @required
    def receivable_followup(invoice_id):
        if not HEX.fullmatch(invoice_id):
            abort(404)
        if request.method == "POST":
            if not request.content_length or request.content_length > 8192:
                return "Invalid form",400,headers
            if not secrets.compare_digest(request.form.get("csrf",""), session.get("csrf","missing")):
                return "Invalid security token",403,headers
            if request.form.get("confirm") != "yes":
                return "Explicit confirmation required",400,headers
            try:
                save(invoice_id,request.form)
            except StaleFollowup as exc:
                return str(exc),409,headers
            except ValueError as exc:
                return str(exc),400,headers
            except sqlite3.Error:
                return "Storage unavailable; nothing confirmed saved",503,headers
            response = redirect("/hq/finance/receivable-followups/"+invoice_id,code=303)
            response.headers.update(headers)
            return response
        invoice,history = detail(invoice_id)
        if not invoice:
            abort(404)
        return render_template("hq_receivable_followups.html", invoice=invoice,
            history=history, current=history[0] if history else {},
            operation_id=uuid.uuid4().hex, csrf=session.get("csrf","")),200,headers
