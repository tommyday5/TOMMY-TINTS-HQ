"""Explicit publication of an immutable property estimate to its canonical customer."""
import json
import re
import secrets
import sqlite3
import uuid
from datetime import datetime, timezone

from flask import abort, redirect, render_template, request, session
from customer_request_store import connect, storage_ready
from hq_auth import required
from hq_customer_portal import active_customer, _digest, _now, _tables as portal_tables
from hq_work_progress import _actor_fingerprint

ID = re.compile(r"[a-f0-9]{32}\Z")

def setup(db):
    from hq_residential import tables, source_tables
    tables(db)
    source_tables(db)
    db.execute("""CREATE TABLE IF NOT EXISTS hq_residential_publications(
        id TEXT PRIMARY KEY, quote_id TEXT NOT NULL REFERENCES hq_residential_quotes(id),
        customer_id TEXT NOT NULL REFERENCES hq_customers(id),
        source_id TEXT NOT NULL REFERENCES customer_requests(id),
        source_revision INTEGER NOT NULL, source_digest TEXT NOT NULL,
        address TEXT NOT NULL, film_description TEXT NOT NULL, total TEXT NOT NULL,
        published_by TEXT NOT NULL, published_at TEXT NOT NULL,
        withdrawn_at TEXT, withdrawn_by TEXT, decision TEXT CHECK(decision IN ('accepted','declined')),
        decided_at TEXT, decision_operation TEXT UNIQUE)""")
    db.execute("""CREATE UNIQUE INDEX IF NOT EXISTS hq_residential_active_quote
        ON hq_residential_publications(quote_id) WHERE withdrawn_at IS NULL""")
    db.execute("""CREATE UNIQUE INDEX IF NOT EXISTS hq_residential_active_enquiry
        ON hq_residential_publications(source_id) WHERE withdrawn_at IS NULL""")
    portal_tables(db)

def source_state(db, quote_id):
    from hq_residential import source_quote, source_digest
    q = source_quote(db, quote_id)
    if not q:
        return None
    link = db.execute("""SELECT * FROM hq_residential_source_events
        WHERE quote_id=? ORDER BY revision DESC LIMIT 1""",(quote_id,)).fetchone()
    if not link or link["action"] != "link":
        return None
    source = db.execute("SELECT * FROM customer_requests WHERE id=?",(link["source_id"],)).fetchone()
    try:
        digest = source_digest(q,source)
    except ValueError:
        return None
    return link if secrets.compare_digest(digest,link["digest"]) else None

def current(db, p):
    link = source_state(db,p["quote_id"])
    q = db.execute("SELECT customer_id FROM hq_residential_quotes WHERE id=?",(p["quote_id"],)).fetchone()
    return bool(q and q["customer_id"]==p["customer_id"] and link
        and link["source_id"]==p["source_id"] and link["revision"]==p["source_revision"]
        and secrets.compare_digest(link["digest"],p["source_digest"]))

def event_time():
    return datetime.now(timezone.utc).isoformat()

def valid_id(value):
    return bool(ID.fullmatch(value or ""))

def check_post(csrf_key):
    if not request.content_length or request.content_length>3000:
        abort(413)
    csrf=session.get(csrf_key)
    if not csrf or not secrets.compare_digest(csrf,request.form.get("csrf","")):
        abort(403)
    if request.form.get("confirm")!="yes":
        abort(400)

def register(bp):
    @bp.route("/hq/residential-tinting/<quote_id>/publication",methods=["GET","POST"])
    @required
    def residential_publication(quote_id):
        if not valid_id(quote_id):
            abort(404)
        if not storage_ready():
            abort(503)
        target="/hq/residential-tinting/"+quote_id+"/publication"
        try:
            with connect() as db:
                db.execute("PRAGMA foreign_keys=ON")
                setup(db)
                db.commit()
                db.execute("BEGIN IMMEDIATE" if request.method=="POST" else "BEGIN")
                quote=db.execute("""SELECT q.*,c.name AS customer_name FROM hq_residential_quotes q
                    JOIN hq_customers c ON c.id=q.customer_id WHERE q.id=?""",(quote_id,)).fetchone()
                if not quote:
                    abort(404)
                details=json.loads(quote["details"])
                result=json.loads(quote["result"])
                # The only fields shared are the reviewed property, film description and selling total.
                public=dict(address=details["address"],film_description=details["film_description"],total=result["total"])
                link=source_state(db,quote_id)
                if request.method=="POST":
                    check_post("csrf")
                    actor=session.get("google_sub")
                    if not actor:
                        abort(403)
                    actor=_actor_fingerprint(actor)
                    pid=request.form.get("publication","")
                    action=request.form.get("action","")
                    if not valid_id(pid):
                        abort(400)
                    prior=db.execute("SELECT * FROM hq_residential_publications WHERE id=?",(pid,)).fetchone()
                    if action=="publish":
                        revision=request.form.get("revision","")
                        if not re.fullmatch(r"[1-9][0-9]{0,8}",revision):
                            abort(400)
                        if prior:
                            if (prior["quote_id"],prior["source_revision"],prior["published_by"])!=(quote_id,int(revision),actor):
                                abort(409)
                        else:
                            if not link or link["revision"]!=int(revision):
                                abort(409)
                            if db.execute("""SELECT 1 FROM hq_residential_publications
                                WHERE withdrawn_at IS NULL AND (quote_id=? OR source_id=?)""",
                                (quote_id,link["source_id"])).fetchone():
                                abort(409)
                            db.execute("""INSERT INTO hq_residential_publications
                                (id,quote_id,customer_id,source_id,source_revision,source_digest,
                                 address,film_description,total,published_by,published_at)
                                VALUES(?,?,?,?,?,?,?,?,?,?,?)""",(pid,quote_id,quote["customer_id"],
                                link["source_id"],link["revision"],link["digest"],public["address"],
                                public["film_description"],public["total"],actor,event_time()))
                    elif action=="withdraw":
                        if not prior or prior["quote_id"]!=quote_id:
                            abort(404)
                        db.execute("""UPDATE hq_residential_publications SET withdrawn_at=?,withdrawn_by=?
                            WHERE id=? AND withdrawn_at IS NULL""",(event_time(),actor,pid))
                    else:
                        abort(400)
                    return redirect(target,303)
                history=[dict(p, fresh=current(db,p)) for p in db.execute(
                    "SELECT * FROM hq_residential_publications WHERE quote_id=? ORDER BY published_at DESC,id",(quote_id,))]
                can_publish=bool(link and not db.execute("""SELECT 1 FROM hq_residential_publications
                    WHERE withdrawn_at IS NULL AND (quote_id=? OR source_id=?)""",
                    (quote_id,link["source_id"])).fetchone())
        except (sqlite3.Error,OSError):
            abort(503)
        return render_template("residential_publication.html",owner=True,quote_id=quote_id,
            public=public,customer_name=quote["customer_name"],history=history,can_publish=can_publish,revision=link["revision"] if link else 0,
            publication=uuid.uuid4().hex,csrf=session["csrf"])

    @bp.route("/customer/residential-estimates",methods=["GET","POST"])
    def customer_residential_estimates():
        customer_id=active_customer()
        if not customer_id:
            return redirect("/customer/login",302)
        if not storage_ready():
            abort(503)
        try:
            with connect() as db:
                db.execute("PRAGMA foreign_keys=ON")
                setup(db)
                db.commit()
                db.execute("BEGIN IMMEDIATE" if request.method=="POST" else "BEGIN")
                live=db.execute("""SELECT 1 FROM hq_customer_portal_sessions
                    WHERE sid_hash=? AND customer_id=? AND revoked_at IS NULL AND expires_at>?""",
                    (_digest(session["customer_portal_sid"]),customer_id,_now())).fetchone()
                if not live:
                    return redirect("/customer/login",302)
                rows=[dict(p) for p in db.execute("""SELECT * FROM hq_residential_publications
                    WHERE customer_id=? AND withdrawn_at IS NULL ORDER BY published_at DESC,id""",(customer_id,))
                    if current(db,p)]
                if request.method=="POST":
                    check_post("customer_portal_csrf")
                    pid=request.form.get("publication","")
                    operation=request.form.get("operation","")
                    decision=request.form.get("decision","")
                    if not valid_id(pid) or not valid_id(operation) or decision not in ("accepted","declined"):
                        abort(400)
                    row=next((p for p in rows if p["id"]==pid),None)
                    if not row:
                        abort(404)
                    prior=db.execute("""SELECT id,customer_id,decision FROM hq_residential_publications
                        WHERE decision_operation=?""",(operation,)).fetchone()
                    if prior:
                        if tuple(prior)!=(pid,customer_id,decision):
                            abort(409)
                    elif row["decision"]:
                        abort(409)
                    else:
                        db.execute("""UPDATE hq_residential_publications SET decision=?,decided_at=?,decision_operation=?
                            WHERE id=? AND customer_id=? AND decision IS NULL""",
                            (decision,event_time(),operation,pid,customer_id))
                    return redirect("/customer/residential-estimates",303)
                # Explicit allowlist: no private provenance, actor, costs or source details.
                items=[dict({k:p[k] for k in ("id","quote_id","address","film_description","total",
                    "published_at","decision","decided_at")},operation=uuid.uuid4().hex) for p in rows]
        except (sqlite3.Error,OSError):
            abort(503)
        return render_template("residential_publication.html",owner=False,items=items,
            csrf=session["customer_portal_csrf"])
