"""Private job-linked agreement evidence register; no electronic signature or legal finding."""
import json
import re
import secrets
import sqlite3
import uuid
from decimal import Decimal
from datetime import date, datetime, timezone
from flask import abort, redirect, render_template, request, session
from customer_request_store import connect
from hq_auth import required
from hq_core_records import _schema
from hq_work_progress import _actor_fingerprint

ID = re.compile(r"[0-9a-f]{32}\Z")


def tables(db):
    db.execute("""CREATE TABLE IF NOT EXISTS hq_job_agreements(
        id TEXT PRIMARY KEY, work_id TEXT NOT NULL REFERENCES hq_work_records(id),
        revision INTEGER NOT NULL, archived INTEGER NOT NULL CHECK(archived IN (0,1)),
        title TEXT NOT NULL, terms TEXT NOT NULL, status TEXT NOT NULL,
        evidence_ref TEXT NOT NULL, reported_date TEXT NOT NULL,
        UNIQUE(work_id,id))""")
    db.execute("""CREATE TABLE IF NOT EXISTS hq_job_agreement_events(
        operation TEXT PRIMARY KEY, agreement_id TEXT NOT NULL REFERENCES hq_job_agreements(id),
        revision INTEGER NOT NULL, request_json TEXT NOT NULL, snapshot_json TEXT NOT NULL,
        actor TEXT NOT NULL, created_at TEXT NOT NULL, UNIQUE(agreement_id,revision))""")


    db.execute("""CREATE TABLE IF NOT EXISTS hq_job_agreement_pricing(
        agreement_id TEXT PRIMARY KEY REFERENCES hq_job_agreements(id),
        original_pence INTEGER NOT NULL CHECK(original_pence>=0),
        extra_pence INTEGER NOT NULL CHECK(extra_pence>=0),
        extra_scope TEXT NOT NULL)""")


    db.execute("""CREATE TABLE IF NOT EXISTS hq_job_pdf_payment_reviews(
        work_id TEXT NOT NULL REFERENCES hq_work_records(id),
        revision INTEGER NOT NULL, operation TEXT NOT NULL UNIQUE,
        received_pence INTEGER, effective_date TEXT NOT NULL,
        evidence_ref TEXT NOT NULL, actor TEXT NOT NULL, created_at TEXT NOT NULL,
        PRIMARY KEY(work_id,revision))""")


def payment_review(db, work_id):
    return db.execute("""SELECT * FROM hq_job_pdf_payment_reviews WHERE work_id=?
        ORDER BY revision DESC LIMIT 1""", (work_id,)).fetchone()


def save_payment_review(work_id, form, identity):
    amount = form.get("received", "").strip()
    effective = form.get("effective_date", "").strip()
    evidence = form.get("payment_evidence", "").strip()
    operation = form.get("operation", "")
    revision = form.get("payment_revision", "")
    if not ID.fullmatch(operation) or not re.fullmatch(r"0|[1-9][0-9]{0,8}", revision):
        raise ValueError("Invalid payment review reference")
    if amount:
        if not re.fullmatch(r"[0-9]{1,7}(?:\.[0-9]{1,2})?", amount):
            raise ValueError("Enter exact pounds received, with up to two decimal places")
        if not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", effective) or (
                date.fromisoformat(effective) > datetime.now(timezone.utc).date()):
            raise ValueError("Enter a valid payment review date no later than today")
        if not evidence or len(evidence)>240 or any(ord(c)<32 for c in evidence):
            raise ValueError("Record a private reference to the evidence checked for this job")
        received = int(Decimal(amount) * 100)
    else:
        received = None
        effective = evidence = ""
    values = (work_id, int(revision)+1, operation, received, effective, evidence, _actor_fingerprint(identity))
    with connect() as db:
        _schema(db)
        tables(db)
        db.execute("BEGIN IMMEDIATE")
        job = work(db, work_id)
        if job["archived"] or job["status"] not in ("approved", "in_progress", "completed"):
            raise ValueError("Payment review requires approved, non-archived work")
        prior = db.execute("SELECT * FROM hq_job_pdf_payment_reviews WHERE operation=?", (operation,)).fetchone()
        if prior:
            if tuple(prior)[:7] != values:
                raise ValueError("Operation already used for a different payment review")
            return
        latest = payment_review(db, work_id)
        if (latest["revision"] if latest else 0) != int(revision):
            raise ValueError("Payment review changed. Check the latest evidence and try again")
        db.execute("INSERT INTO hq_job_pdf_payment_reviews VALUES (?,?,?,?,?,?,?,?)",
                   values + (datetime.now(timezone.utc).isoformat(),))


def pricing_fields(form):
    original = form.get("original_price", "").strip()
    extra = form.get("extra_price", "").strip()
    scope = form.get("extra_scope", "").strip()
    if not (original or extra or scope):
        return {}

    def pence(value):
        if not re.fullmatch(r"[0-9]{1,7}(?:\.[0-9]{1,2})?", value):
            raise ValueError("Use pounds and up to two decimal places for the agreed amounts")
        return int(Decimal(value) * 100)

    original_pence = pence(original)
    extra_pence = pence(extra) if extra else 0
    if bool(extra_pence) != bool(scope) or len(scope) > 180 or any(ord(c)<32 for c in scope):
        raise ValueError("Give a short customer-facing description with any approved extra amount")
    return dict(original_pence=original_pence, extra_pence=extra_pence, extra_scope=scope)


def work(db, work_id):
    row = db.execute("""SELECT w.id,w.kind,w.status,w.service,c.name AS customer_name,
        v.registration,COALESCE(a.is_archived,0) AS archived
        FROM hq_work_records w JOIN hq_customers c ON c.id=w.customer_id
        JOIN hq_vehicles v ON v.id=w.vehicle_id
        LEFT JOIN hq_work_archive_state a ON a.work_id=w.id WHERE w.id=?""",
        (work_id,)).fetchone()
    if row is None or row["kind"] != "job":
        raise LookupError()
    return dict(row)


def snapshot(work_id):
    with connect() as db:
        _schema(db)
        tables(db)
        db.execute("BEGIN")
        job = work(db, work_id)
        items = [dict(row) for row in db.execute(
            "SELECT * FROM hq_job_agreements WHERE work_id=? ORDER BY archived,title,id", (work_id,))]
        for item in items:
            priced = db.execute("SELECT * FROM hq_job_agreement_pricing WHERE agreement_id=?", (item["id"],)).fetchone()
            if priced:
                item.update(dict(priced))
            item["history"] = [
                dict(json.loads(row["snapshot_json"]), created_at=row["created_at"])
                for row in db.execute("""SELECT snapshot_json,created_at FROM hq_job_agreement_events
                    WHERE agreement_id=? ORDER BY revision DESC""", (item["id"],))]
        return job, items


def save(work_id, form, identity):
    operation, agreement = form.get("operation",""), form.get("agreement","")
    action, revision = form.get("action",""), form.get("revision","")
    if not ID.fullmatch(operation) or not ID.fullmatch(agreement) or not re.fullmatch(r"0|[1-9][0-9]{0,8}", revision):
        raise ValueError("Invalid agreement or revision")
    revision = int(revision)
    if action not in ("save","archive","restore"):
        raise ValueError("Invalid action")
    fields = {}
    if action == "save":
        for field, limit in (("title",120),("terms",4000),("evidence_ref",240),("reported_date",10),("status",30)):
            value = form.get(field,"").strip()
            if len(value)>limit or any(ord(c)<32 and c not in "\n\t" for c in value):
                raise ValueError("Invalid " + field)
            fields[field] = value
        fields.update(pricing_fields(form))
        if not fields["title"] or not fields["terms"] or fields["status"] not in ("draft","owner_reported_signoff"):
            raise ValueError("Title, terms and valid evidence status required")
        if fields["status"] == "owner_reported_signoff":
            if not fields["evidence_ref"] or not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}",fields["reported_date"]):
                raise ValueError("A reported sign-off requires an evidence reference and date")
            if date.fromisoformat(fields["reported_date"]) > datetime.now(timezone.utc).date():
                raise ValueError("Reported date cannot be in the future")
        elif fields["evidence_ref"] or fields["reported_date"]:
            raise ValueError("Drafts cannot carry reported sign-off details")
    actor = _actor_fingerprint(identity)
    payload = json.dumps([work_id, agreement, action, revision, fields, actor], sort_keys=True)
    with connect() as db:
        db.execute("PRAGMA foreign_keys=ON")
        _schema(db)
        tables(db)
        db.execute("BEGIN IMMEDIATE")
        job = work(db,work_id)
        prior = db.execute("SELECT request_json FROM hq_job_agreement_events WHERE operation=?", (operation,)).fetchone()
        if prior:
            if prior[0] != payload:
                raise ValueError("Operation already used for different details")
            return
        if job["archived"] or job["status"] == "cancelled":
            raise ValueError("Archived or cancelled work is read-only")
        old = db.execute("SELECT * FROM hq_job_agreements WHERE id=?", (agreement,)).fetchone()
        if old and (old["work_id"] != work_id or old["revision"] != revision):
            raise ValueError("Agreement changed or belongs to different work")
        if old is None and (action != "save" or revision != 0):
            raise ValueError("Agreement not found")
        if action == "save":
            previous_pricing = db.execute("""SELECT original_pence,extra_pence,extra_scope FROM hq_job_agreement_pricing
                WHERE agreement_id=?""", (agreement,)).fetchone()
            new_pricing = {k: fields[k] for k in ("original_pence","extra_pence","extra_scope") if k in fields}
            if old and old["archived"]:
                raise ValueError("Restore the agreement before editing")
            if fields["status"] == "owner_reported_signoff" and job["status"] not in ("approved","in_progress","completed"):
                raise ValueError("Reported sign-off requires approved work")
            # Changed terms cannot inherit the old claimed sign-off.
            if old and old["status"] == "owner_reported_signoff" and fields["status"] == "owner_reported_signoff" and (
                fields["terms"] != old["terms"] or fields["title"] != old["title"] or
                new_pricing != (dict(previous_pricing) if previous_pricing else {})):
                raise ValueError("Save changed terms as draft before recording new evidence")
            state = dict(fields, archived=0)
        else:
            state = {k:old[k] for k in ("title","terms","status","evidence_ref","reported_date","archived")}
            desired = int(action=="archive")
            if state["archived"] == desired:
                raise ValueError("Agreement already has this archive status")
            state["archived"] = desired
        new_revision = revision + 1
        db.execute("""INSERT INTO hq_job_agreements
            (id,work_id,revision,archived,title,terms,status,evidence_ref,reported_date)
            VALUES (?,?,?,?,?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET
            revision=excluded.revision,archived=excluded.archived,title=excluded.title,
            terms=excluded.terms,status=excluded.status,evidence_ref=excluded.evidence_ref,
            reported_date=excluded.reported_date""",
            (agreement,work_id,new_revision,state["archived"],state["title"],state["terms"],
             state["status"],state["evidence_ref"],state["reported_date"]))
        if action == "save":
            db.execute("DELETE FROM hq_job_agreement_pricing WHERE agreement_id=?", (agreement,))
            if new_pricing:
                db.execute("INSERT INTO hq_job_agreement_pricing VALUES (?,?,?,?)",
                    (agreement, new_pricing["original_pence"], new_pricing["extra_pence"], new_pricing["extra_scope"]))
        db.execute("INSERT INTO hq_job_agreement_events VALUES (?,?,?,?,?,?,?)",
            (operation,agreement,new_revision,payload,json.dumps(dict(state,revision=new_revision),sort_keys=True),
             actor,datetime.now(timezone.utc).isoformat()))


def register(bp):
    @bp.route("/hq/work/<work_id>/agreements",methods=["GET","POST"])
    @required
    def job_agreements(work_id):
        if not ID.fullmatch(work_id):
            abort(404)
        error = None
        status = 200
        try:
            if request.method == "POST":
                if request.content_length is None or request.content_length > 30000:
                    abort(413)
                if not secrets.compare_digest(request.form.get("csrf",""),session.get("csrf","not-set")):
                    abort(403)
                if request.form.get("confirm") != "yes":
                    abort(400)
                try:
                    if request.form.get("action") == "payment-review":
                        save_payment_review(work_id,request.form,session.get("google_sub"))
                    else:
                        save(work_id,request.form,session.get("google_sub"))
                    return redirect("/hq/work/"+work_id+"/agreements",code=303)
                except ValueError as exc:
                    error,status = str(exc),409
            job, items = snapshot(work_id)
            with connect() as db:
                review = payment_review(db, work_id)
        except LookupError:
            abort(404)
        except (sqlite3.Error,OSError):
            abort(503)
        for item in items:
            item["operation"] = uuid.uuid4().hex
            item["archive_operation"] = uuid.uuid4().hex
        return render_template("hq_job_agreements.html",job=job,items=items,
            csrf=session["csrf"],payment=review,payment_operation=uuid.uuid4().hex,new_id=uuid.uuid4().hex,operation=uuid.uuid4().hex,error=error),status
