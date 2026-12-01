"""Private owner-reported contract review; no agreement or notice is executed."""
from contextlib import closing
from datetime import date, datetime, timezone
import json
import re
import secrets
import sqlite3
import uuid

from flask import abort, redirect, render_template, request, session
from customer_request_store import connect, storage_ready
from hq_auth import required
from hq_work_progress import _actor_fingerprint

ID = re.compile(r"[0-9a-f]{32}\Z")
REF = re.compile(r"[A-Za-z0-9][A-Za-z0-9._/-]{0,79}\Z")
TEXT = {
    "counterparty": ("Counterparty",160),
    "contract_type": ("Contract type",100),
    "liability_owner": ("Reported liability owner",160),
    "document": ("Original document reference",250),
    "version": ("Agreement version",80),
    "clauses": ("Key clauses / obligations",500),
    "termination": ("Termination / cancellation terms",500),
    "fees": ("Fees / interest",250),
    "security": ("Security / asset rights",250),
    "privacy": ("Data / privacy",250),
    "jurisdiction": ("Reported jurisdiction",120),
    "findings": ("Review findings (owner recorded)",500),
    "source": ("Source clause / page",250),
    "missing": ("Missing documents",250),
    "action": ("Proposed next review action",250),
}
OPTIONS = {
    "guarantee": ("unknown","reported_yes","reported_no"),
    "status": ("unreviewed","under_review","reviewed","disputed","expired_reported"),
    "risk": ("unknown","low_reported","medium_reported","high_reported"),
}
DATES = {"agreement_date":"Agreement date","renewal":"Renewal / expiry date",
         "notice":"Reported notice deadline","reviewed":"Reviewed on","next_review":"Internal next review"}
MAX_REVISION = 2**63-1


def tables(db):
    db.execute("""CREATE TABLE IF NOT EXISTS hq_contract_reviews (
        id TEXT PRIMARY KEY, reference TEXT NOT NULL UNIQUE COLLATE NOCASE,
        revision INTEGER NOT NULL, state TEXT NOT NULL,
        archived INTEGER NOT NULL CHECK(archived IN (0,1)), updated_at TEXT NOT NULL)""")
    db.execute("""CREATE TABLE IF NOT EXISTS hq_contract_review_events (
        operation_id TEXT PRIMARY KEY, contract_id TEXT NOT NULL REFERENCES hq_contract_reviews(id),
        revision INTEGER NOT NULL, actor TEXT NOT NULL, state TEXT NOT NULL,
        occurred_at TEXT NOT NULL, UNIQUE(contract_id,revision))""")


def fields(form):
    ref = form.get("reference","").strip()
    if not REF.fullmatch(ref):
        raise ValueError("Enter a unique contract reference.")
    out = {"reference":ref}
    for key, (_,limit) in TEXT.items():
        value = form.get(key,"").strip()
        if len(value)>limit or any(ord(c)<32 and c not in "\n\r\t" or ord(c)==127 for c in value):
            raise ValueError("Invalid text or length.")
        out[key] = value
    if not out["counterparty"] or not out["contract_type"]:
        raise ValueError("Counterparty and contract type required.")
    for key, options in OPTIONS.items():
        value = form.get(key,options[0])
        if value not in options:
            raise ValueError("Invalid selection.")
        out[key] = value
    for key in DATES:
        value = form.get(key,"")
        if value:
            if not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}",value):
                raise ValueError("Invalid date.")
            date.fromisoformat(value)
        out[key] = value
    if out["notice"] and not (out["document"] and out["source"]):
        raise ValueError("Reported notice deadline requires original document and clause/page reference.")
    if out["status"]=="reviewed" and not (out["reviewed"] and out["document"] and out["source"]):
        raise ValueError("Reviewed status requires date, document and source clause/page.")
    value = form.get("exposure","")
    if value and not re.fullmatch(r"[0-9]{1,8}(?:\.[0-9]{1,2})?",value):
        raise ValueError("Enter pounds and up to two decimals, or leave unknown.")
    whole, _, fraction = value.partition(".")
    out["exposure"] = int(whole)*100+int((fraction+"00")[:2]) if value else None
    archived = form.get("archived","")
    if archived not in ("","yes"):
        raise ValueError("Invalid archive selection.")
    out["archived"] = archived=="yes"
    return out


def save(identifier, operation, revision, form, owner):
    if not storage_ready():
        raise RuntimeError("Persistent storage required.")
    if not ID.fullmatch(identifier) or not ID.fullmatch(operation) or not 0<=revision<MAX_REVISION:
        raise ValueError("Invalid record or revision.")
    state = fields(form)
    payload = json.dumps(state,sort_keys=True)
    actor = _actor_fingerprint(owner)
    with closing(connect()) as db, db:
        db.execute("PRAGMA foreign_keys=ON")
        tables(db)
        db.commit()
        db.execute("BEGIN IMMEDIATE")
        event = db.execute("SELECT * FROM hq_contract_review_events WHERE operation_id=?",(operation,)).fetchone()
        if event:
            if (event["contract_id"],event["revision"],event["actor"],event["state"]) != (identifier,revision+1,actor,payload):
                raise ValueError("Operation already used with different details.")
            return
        old = db.execute("SELECT revision FROM hq_contract_reviews WHERE id=?",(identifier,)).fetchone()
        if (old["revision"] if old else 0)!=revision:
            raise ValueError("Contract changed elsewhere. Reload before saving.")
        if not old and state["archived"]:
            raise ValueError("Save before archiving.")
        if db.execute("SELECT 1 FROM hq_contract_reviews WHERE reference=? COLLATE NOCASE AND id<>?",(state["reference"],identifier)).fetchone():
            raise ValueError("Contract reference already exists, including archives.")
        now = datetime.now(timezone.utc).isoformat()
        if old:
            db.execute("UPDATE hq_contract_reviews SET reference=?,revision=?,state=?,archived=?,updated_at=? WHERE id=?",
                       (state["reference"],revision+1,payload,int(state["archived"]),now,identifier))
        else:
            db.execute("INSERT INTO hq_contract_reviews VALUES(?,?,?,?,?,?)",(identifier,state["reference"],1,payload,0,now))
        db.execute("INSERT INTO hq_contract_review_events VALUES(?,?,?,?,?,?)",(operation,identifier,revision+1,actor,payload,now))


def record(row):
    return dict(json.loads(row["state"]),id=row["id"],revision=row["revision"])


def snapshot(identifier=""):
    if not storage_ready():
        raise RuntimeError("Persistent storage required.")
    if identifier and not ID.fullmatch(identifier):
        raise ValueError("Invalid contract ID.")
    with closing(connect()) as db, db:
        tables(db)
        db.execute("BEGIN")
        records = [record(row) for row in db.execute("SELECT * FROM hq_contract_reviews ORDER BY archived,reference")]
        selected = None
        history = []
        if identifier:
            row = db.execute("SELECT * FROM hq_contract_reviews WHERE id=?",(identifier,)).fetchone()
            if not row:
                raise LookupError("Contract not found.")
            selected = record(row)
            history = [dict(state=json.loads(e["state"]),revision=e["revision"],occurred_at=e["occurred_at"])
                       for e in db.execute("SELECT * FROM hq_contract_review_events WHERE contract_id=? ORDER BY revision DESC",(identifier,))]
        deadlines = sorted(
            (dict(id=item["id"],reference=item["reference"],counterparty=item["counterparty"],
                  archived=item["archived"],day=item[key],kind=label)
             for item in records for key,label in (("notice","Reported notice deadline"),
                       ("renewal","Renewal / expiry"),("next_review","Internal review")) if item[key]),
            key=lambda item:(item["day"],item["reference"],item["kind"]))
        return records,selected,history,deadlines


def register(bp):
    @bp.route("/hq/finance/contracts",methods=["GET","POST"])
    @required
    def contract_reviews():
        headers={"Cache-Control":"no-store"}
        identifier=request.args.get("contract","")
        if request.method=="POST":
            if request.content_length is None or request.content_length>32768:
                abort(413)
            csrf=session.get("csrf")
            if not csrf or not secrets.compare_digest(request.form.get("csrf",""),csrf):
                abort(403)
            if request.form.get("confirm")!="yes":
                return "Explicit owner confirmation required.",400,headers
            try:
                revision=request.form.get("revision","")
                if not re.fullmatch(r"[0-9]{1,19}",revision):
                    raise ValueError("Invalid revision.")
                identifier=request.form.get("id","")
                save(identifier,request.form.get("operation",""),int(revision),request.form,session.get("google_sub"))
                response=redirect("/hq/finance/contracts?contract="+identifier,303)
                response.headers.update(headers)
                return response
            except ValueError as exc:
                return str(exc),409,headers
            except (RuntimeError,sqlite3.Error,OSError):
                return "Persistent storage unavailable; save not confirmed.",503,headers
        try:
            records,selected,history,deadlines=snapshot(identifier)
        except LookupError:
            abort(404)
        except ValueError:
            abort(400)
        except (RuntimeError,sqlite3.Error,OSError):
            return "Persistent contract storage unavailable.",503,headers
        if selected is None:
            selected=dict(id=uuid.uuid4().hex,revision=0,reference="",archived=False,exposure=None,
                          **{k:"" for k in TEXT},**{k:v[0] for k,v in OPTIONS.items()},**{k:"" for k in DATES})
        return render_template("hq_contract_reviews.html",records=records,selected=selected,history=history,
                               deadlines=deadlines,text_fields=TEXT,options=OPTIONS,dates=DATES,
                               csrf=session.get("csrf",""),operation=uuid.uuid4().hex),200,headers
