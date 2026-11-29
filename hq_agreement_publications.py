"""Explicit publication and account acknowledgement of exact job agreement revisions.

Private evidence is never published automatically. This is an authenticated
account response, not an electronic signature or a booking/payment action.
"""
import re
import secrets
import sqlite3
import uuid
from datetime import datetime, timezone

from flask import abort, redirect, render_template, request, session
from customer_request_store import connect
from hq_core_records import _schema
from hq_auth import required
from hq_job_agreements import tables as agreement_tables, work

ID = re.compile(r"[0-9a-f]{32}\Z")
ELIGIBLE = ("approved", "in_progress")


def tables(db):
    agreement_tables(db)
    db.execute("""CREATE TABLE IF NOT EXISTS hq_agreement_publications(
        id TEXT PRIMARY KEY, agreement_id TEXT NOT NULL REFERENCES hq_job_agreements(id),
        work_id TEXT NOT NULL REFERENCES hq_work_records(id),
        customer_id TEXT NOT NULL REFERENCES hq_customers(id),
        agreement_revision INTEGER NOT NULL, title TEXT NOT NULL, terms TEXT NOT NULL,
        published_at TEXT NOT NULL, withdrawn_at TEXT, decision TEXT,
        decided_at TEXT, decision_operation TEXT UNIQUE)""")
    db.execute("""CREATE UNIQUE INDEX IF NOT EXISTS hq_agreement_one_publication
        ON hq_agreement_publications(agreement_id) WHERE withdrawn_at IS NULL""")


def now():
    return datetime.now(timezone.utc).isoformat()


def setup(db):
    _schema(db)
    tables(db)


def customer_rows(db, customer_id):
    # Explicit allowlist; never expose owner evidence, private notes or costs.
    return [dict(r) for r in db.execute("""SELECT p.id,p.title,p.terms,p.agreement_revision,
        p.published_at,p.decision,p.decided_at,w.service,v.registration
        FROM hq_agreement_publications p
        JOIN hq_job_agreements a ON a.id=p.agreement_id AND a.work_id=p.work_id
        JOIN hq_work_records w ON w.id=p.work_id AND w.customer_id=p.customer_id
        JOIN hq_vehicles v ON v.id=w.vehicle_id AND v.customer_id=w.customer_id
        WHERE p.customer_id=? AND p.withdrawn_at IS NULL
        AND a.archived=0 AND a.revision=p.agreement_revision AND a.status='draft'
        AND w.kind='job' AND w.status IN ('approved','in_progress')
        AND NOT EXISTS (SELECT 1 FROM hq_work_archive_state x
            WHERE x.work_id=w.id AND x.is_archived=1)
        ORDER BY p.published_at DESC,p.id""", (customer_id,))]


def valid_id(value):
    return bool(ID.fullmatch(value or ""))


def register(bp):
    from hq_customer_portal import active_customer, _digest, _now, _tables as portal_tables

    @bp.route("/hq/work/<work_id>/agreement-publications", methods=["GET","POST"])
    @required
    def agreement_publications(work_id):
        if not valid_id(work_id):
            abort(404)
        error = None
        try:
            with connect() as db:
                db.execute("PRAGMA foreign_keys=ON")
                setup(db)
                db.execute("BEGIN IMMEDIATE" if request.method=="POST" else "BEGIN")
                job = work(db,work_id)
                if request.method=="POST":
                    if request.content_length is None or request.content_length>3000:
                        abort(413)
                    if not secrets.compare_digest(request.form.get("csrf",""),session.get("csrf","not-set")):
                        abort(403)
                    if request.form.get("confirm")!="yes":
                        abort(400)
                    action=request.form.get("action")
                    pid=request.form.get("publication","")
                    if not valid_id(pid):
                        abort(400)
                    if action=="publish":
                        aid=request.form.get("agreement","")
                        rev=request.form.get("revision","")
                        if not valid_id(aid) or not re.fullmatch(r"[1-9][0-9]{0,8}",rev):
                            abort(400)
                        a=db.execute("SELECT * FROM hq_job_agreements WHERE id=? AND work_id=?",(aid,work_id)).fetchone()
                        prior=db.execute("SELECT * FROM hq_agreement_publications WHERE id=?",(pid,)).fetchone()
                        if prior:
                            if (prior["work_id"],prior["agreement_id"],prior["agreement_revision"])!=(work_id,aid,int(rev)):
                                abort(409)
                        elif not a or a["archived"] or a["status"]!="draft" or a["revision"]!=int(rev) or job["archived"] or job["status"] not in ELIGIBLE:
                            error="Agreement or job changed; review the current draft."
                        elif db.execute("SELECT 1 FROM hq_agreement_publications WHERE agreement_id=? AND withdrawn_at IS NULL",(aid,)).fetchone():
                            error="Withdraw the existing publication before publishing a new revision."
                        else:
                            customer_id=db.execute("SELECT customer_id FROM hq_work_records WHERE id=?",(work_id,)).fetchone()[0]
                            db.execute("""INSERT INTO hq_agreement_publications
                                (id,agreement_id,work_id,customer_id,agreement_revision,title,terms,published_at)
                                VALUES (?,?,?,?,?,?,?,?)""",(pid,aid,work_id,customer_id,int(rev),a["title"],a["terms"],now()))
                    elif action=="withdraw":
                        p=db.execute("SELECT * FROM hq_agreement_publications WHERE id=? AND work_id=?",(pid,work_id)).fetchone()
                        if not p:
                            abort(404)
                        if p["withdrawn_at"] is None:
                            db.execute("UPDATE hq_agreement_publications SET withdrawn_at=? WHERE id=?",(now(),pid))
                    else:
                        abort(400)
                    if error is None:
                        return redirect("/hq/work/"+work_id+"/agreement-publications",code=303)
                drafts=[dict(r, publication=uuid.uuid4().hex) for r in db.execute("""SELECT id,revision,title,terms
                    FROM hq_job_agreements WHERE work_id=? AND archived=0 AND status='draft' ORDER BY title,id""",(work_id,))]
                history=[dict(r) for r in db.execute("""SELECT p.*,a.revision AS current_revision,a.archived AS agreement_archived,
                    a.status AS agreement_status FROM hq_agreement_publications p
                    JOIN hq_job_agreements a ON a.id=p.agreement_id WHERE p.work_id=? ORDER BY p.published_at DESC,p.id""",(work_id,))]
        except LookupError:
            abort(404)
        except (sqlite3.Error,OSError):
            abort(503)
        return render_template("hq_agreement_publications.html",job=job,drafts=drafts,history=history,
            csrf=session["csrf"],error=error,eligible=not job["archived"] and job["status"] in ELIGIBLE),(409 if error else 200)

    @bp.route("/customer/agreements", methods=["GET","POST"])
    def customer_agreements():
        customer_id=active_customer()
        if not customer_id:
            return redirect("/customer/login",code=302)
        error=None
        try:
            with connect() as db:
                setup(db)
                portal_tables(db)
                db.execute("BEGIN IMMEDIATE" if request.method=="POST" else "BEGIN")
                # Recheck revocation inside the transaction before reading or writing.
                live=db.execute("""SELECT 1 FROM hq_customer_portal_sessions
                    WHERE sid_hash=? AND customer_id=? AND revoked_at IS NULL AND expires_at>?""",
                    (_digest(session["customer_portal_sid"]),customer_id,_now())).fetchone()
                if not live:
                    return redirect("/customer/login",code=302)
                rows=customer_rows(db,customer_id)
                if request.method=="POST":
                    if request.content_length is None or request.content_length>3000:
                        abort(413)
                    if not secrets.compare_digest(request.form.get("csrf",""),session.get("customer_portal_csrf","unset")):
                        abort(403)
                    pid=request.form.get("publication","")
                    operation=request.form.get("operation","")
                    decision=request.form.get("decision","")
                    if not valid_id(pid) or not valid_id(operation) or decision not in ("accepted","declined") or request.form.get("confirm")!="yes":
                        abort(400)
                    p=next((r for r in rows if r["id"]==pid),None)
                    if p is None:
                        abort(404)
                    prior=db.execute("SELECT id,customer_id,decision FROM hq_agreement_publications WHERE decision_operation=?",(operation,)).fetchone()
                    if prior:
                        if tuple(prior)!=(pid,customer_id,decision):
                            abort(409)
                    elif p["decision"] is not None:
                        error="A response is already recorded. Contact Tommy Tints for a correction."
                    else:
                        db.execute("""UPDATE hq_agreement_publications SET decision=?,decided_at=?,decision_operation=?
                            WHERE id=? AND customer_id=? AND decision IS NULL""",(decision,now(),operation,pid,customer_id))
                    if error is None:
                        return redirect("/customer/agreements",code=303)
                for row in rows:
                    row["operation"]=uuid.uuid4().hex
        except (sqlite3.Error,OSError):
            abort(503)
        return render_template("customer_agreements.html",items=rows,csrf=session["customer_portal_csrf"],error=error),(409 if error else 200)
