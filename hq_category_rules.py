"""Owner-maintained exact-description expense review hints; never a classification write."""
import hashlib
import json
import re
import secrets
import sqlite3
import uuid
from contextlib import closing
from datetime import datetime, timezone

from flask import abort, redirect, render_template, request, session
from customer_request_store import connect, storage_ready
from hq_auth import required
from hq_work_progress import _actor_fingerprint

HEX = re.compile(r"[0-9a-f]{32}\Z")
CHOICES = ("review_only", "materials", "fuel", "insurance", "rent_utilities",
           "equipment", "subscriptions", "vehicle", "processor_fee", "other")

class Conflict(ValueError):
    pass

def normalise(value):
    return " ".join(value.split()).casefold()

def tables(db):
    db.execute("""CREATE TABLE IF NOT EXISTS finance_category_rule_events (
        rule_id TEXT NOT NULL, revision INTEGER NOT NULL,
        operation TEXT NOT NULL UNIQUE, fingerprint TEXT NOT NULL,
        description TEXT NOT NULL, match_key TEXT NOT NULL,
        category TEXT NOT NULL, guidance TEXT NOT NULL,
        archived INTEGER NOT NULL CHECK(archived IN (0,1)),
        actor TEXT NOT NULL, created TEXT NOT NULL,
        PRIMARY KEY(rule_id,revision))""")

def current(db):
    return [dict(r) for r in db.execute("""SELECT e.* FROM finance_category_rule_events e
        WHERE NOT EXISTS(SELECT 1 FROM finance_category_rule_events n
          WHERE n.rule_id=e.rule_id AND n.revision>e.revision)
        ORDER BY e.match_key,e.rule_id""")]

def save(rule_id, revision, operation, description, category, guidance, archived, actor):
    if not storage_ready():
        raise ValueError("Persistent HQ storage required.")
    if not HEX.fullmatch(rule_id) or not HEX.fullmatch(operation) or type(revision) is not int or not 0 <= revision < 2**63-1:
        raise ValueError("Invalid rule or revision.")
    description, guidance = description.strip(), guidance.strip()
    key = normalise(description)
    if not 2 <= len(key) <= 160 or len(description)>160 or not 1 <= len(guidance)<=500 or category not in CHOICES or type(archived) is not bool:
        raise ValueError("Enter an exact description, review category and guidance.")
    actor = _actor_fingerprint(actor)
    digest = hashlib.sha256(json.dumps([rule_id,revision,description,category,guidance,archived,actor],separators=(",",":")).encode()).hexdigest()
    with closing(connect()) as db, db:
        tables(db)
        db.commit()
        db.execute("BEGIN IMMEDIATE")
        replay = db.execute("SELECT fingerprint,revision FROM finance_category_rule_events WHERE operation=?", (operation,)).fetchone()
        if replay:
            if replay["fingerprint"] != digest:
                raise Conflict("Submission token reused.")
            return replay["revision"]
        rows = current(db)
        previous = next((row for row in rows if row["rule_id"]==rule_id), None)
        if (previous["revision"] if previous else 0) != revision:
            raise Conflict("Rule changed. Reload before saving.")
        if not previous and archived:
            raise ValueError("Save a rule before archiving.")
        if not archived and any(row["rule_id"]!=rule_id and not row["archived"] and row["match_key"]==key for row in rows):
            raise Conflict("An active rule already matches that exact description.")
        db.execute("INSERT INTO finance_category_rule_events VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                   (rule_id,revision+1,operation,digest,description,key,category,guidance,int(archived),actor,datetime.now(timezone.utc).isoformat()))
        return revision+1

def hints(db):
    tables(db)
    return {r["match_key"]:r for r in current(db) if not r["archived"]}

def hint(rules, description, amount):
    if type(amount) is not int or amount >= 0 or not isinstance(description,str):
        return None
    return rules.get(normalise(description))

def read_hints():
    if not storage_ready():
        return {}
    with closing(connect()) as db, db:
        return hints(db)

def register(bp):
    @bp.route("/hq/finance/category-rules", methods=["GET","POST"])
    @required
    def category_rules():
        if not storage_ready():
            abort(503)
        headers={"Cache-Control":"private, no-store","Referrer-Policy":"no-referrer"}
        error,status=None,200
        selected=request.args.get("id","")
        if selected and not HEX.fullmatch(selected):
            abort(404)
        if request.method=="POST":
            request.max_content_length=4096
            if not session.get("csrf") or not secrets.compare_digest(request.form.get("csrf",""),session["csrf"]):
                abort(403)
            selected=request.form.get("id","")
            if not HEX.fullmatch(selected):
                abort(400)
            try:
                if request.form.get("confirm")!="yes" or request.form.get("archived","") not in ("","yes"):
                    raise ValueError("Explicit rule confirmation required.")
                save(selected,int(request.form.get("revision","")),request.form.get("operation",""),
                     request.form.get("description",""),request.form.get("category",""),
                     request.form.get("guidance",""),request.form.get("archived")=="yes",session.get("google_sub",""))
                return redirect("/hq/finance/category-rules?id="+selected,code=303)
            except Conflict as exc:
                error,status=str(exc),409
            except ValueError as exc:
                error,status=str(exc),400
            except sqlite3.Error:
                abort(503)
        try:
            with closing(connect()) as db, db:
                tables(db)
                rows=current(db)
                rule=next((r for r in rows if r["rule_id"]==selected),None)
                history=[dict(r) for r in db.execute("SELECT * FROM finance_category_rule_events WHERE rule_id=? ORDER BY revision DESC",(selected,))]
        except sqlite3.Error:
            abort(503)
        if not rule and selected and request.method=="GET":
            abort(404)
        return render_template("finance_category_rules.html",rows=rows,rule=rule or {},
            rule_id=selected or uuid.uuid4().hex,operation=uuid.uuid4().hex,
            history=history,choices=CHOICES,error=error,csrf=session.get("csrf","")),status,headers
