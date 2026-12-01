"""Owner-reported asset evidence register; no determination of legal protection."""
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
TEXT = {"description":160,"location":160,"owner":160,"evidence":250,
        "role":160,"security":250,"enforcement":250,"action":250,"notes":500}
OPTIONS = {"ownership":("unknown","company_reported","personal_reported","third_party_reported","leased_reported","hire_purchase_reported"),
           "critical":("unknown","yes","no"),"director_use":("unknown","yes","no")}
AMOUNTS = ("resale","replacement")


def tables(db):
    db.execute("""CREATE TABLE IF NOT EXISTS hq_asset_register (
        id TEXT PRIMARY KEY, reference TEXT NOT NULL UNIQUE COLLATE NOCASE,
        revision INTEGER NOT NULL, state TEXT NOT NULL, archived INTEGER NOT NULL CHECK(archived IN (0,1)),
        updated_at TEXT NOT NULL)""")
    db.execute("""CREATE TABLE IF NOT EXISTS hq_asset_register_events (
        operation_id TEXT PRIMARY KEY, asset_id TEXT NOT NULL REFERENCES hq_asset_register(id),
        revision INTEGER NOT NULL, actor TEXT NOT NULL, state TEXT NOT NULL,
        occurred_at TEXT NOT NULL, UNIQUE(asset_id,revision))""")


def fields(form):
    ref = form.get("reference","").strip()
    if not REF.fullmatch(ref):
        raise ValueError("Enter a unique asset reference (letters, digits, dot, slash, dash or underscore).")
    out = {"reference":ref}
    for key, limit in TEXT.items():
        value = form.get(key,"").strip()
        if len(value)>limit or any(ord(c)<32 or ord(c)==127 for c in value):
            raise ValueError("Invalid text or length.")
        out[key] = value
    if not out["description"]:
        raise ValueError("Asset description required.")
    for key, options in OPTIONS.items():
        value = form.get(key,"unknown")
        if value not in options:
            raise ValueError("Invalid selection.")
        out[key] = value
    for key in AMOUNTS:
        value = form.get(key,"")
        if value and not re.fullmatch(r"[0-9]{1,8}(?:\.[0-9]{1,2})?",value):
            raise ValueError("Enter pounds and up to two decimals, or leave unknown.")
        whole, _, fraction = value.partition(".")
        out[key] = int(whole)*100+int((fraction+"00")[:2]) if value else None
    checked = form.get("checked","")
    if checked:
        if not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}",checked):
            raise ValueError("Invalid checked date.")
        date.fromisoformat(checked)
    out["checked"] = checked
    archived = form.get("archived","")
    if archived not in ("","yes"):
        raise ValueError("Invalid archive selection.")
    out["archived"] = archived=="yes"
    return out


def save(identifier, operation, revision, form, owner):
    if not storage_ready():
        raise RuntimeError("Persistent storage required.")
    if not ID.fullmatch(identifier) or not ID.fullmatch(operation) or not 0<=revision<2**63-1:
        raise ValueError("Invalid record or revision.")
    state = fields(form)
    payload = json.dumps(state,sort_keys=True)
    actor = _actor_fingerprint(owner)
    with closing(connect()) as db, db:
        db.execute("PRAGMA foreign_keys=ON")
        tables(db)
        db.commit()
        db.execute("BEGIN IMMEDIATE")
        event = db.execute("SELECT * FROM hq_asset_register_events WHERE operation_id=?",(operation,)).fetchone()
        if event:
            if (event["asset_id"],event["revision"],event["actor"],event["state"]) != (identifier,revision+1,actor,payload):
                raise ValueError("Operation already used with different details.")
            return
        old = db.execute("SELECT revision FROM hq_asset_register WHERE id=?",(identifier,)).fetchone()
        if (old["revision"] if old else 0)!=revision:
            raise ValueError("Asset changed elsewhere. Reload before saving.")
        if not old and state["archived"]:
            raise ValueError("Save before archiving.")
        if db.execute("SELECT 1 FROM hq_asset_register WHERE reference=? COLLATE NOCASE AND id<>?",(state["reference"],identifier)).fetchone():
            raise ValueError("Asset reference already exists, including archives.")
        now = datetime.now(timezone.utc).isoformat()
        if old:
            db.execute("UPDATE hq_asset_register SET reference=?,revision=?,state=?,archived=?,updated_at=? WHERE id=?",
                       (state["reference"],revision+1,payload,int(state["archived"]),now,identifier))
        else:
            db.execute("INSERT INTO hq_asset_register VALUES(?,?,?,?,?,?)",(identifier,state["reference"],1,payload,0,now))
        db.execute("INSERT INTO hq_asset_register_events VALUES(?,?,?,?,?,?)",(operation,identifier,revision+1,actor,payload,now))


def record(row):
    return dict(json.loads(row["state"]),id=row["id"],revision=row["revision"])


def snapshot(identifier):
    if not storage_ready():
        raise RuntimeError("Persistent storage required.")
    if identifier and not ID.fullmatch(identifier):
        raise ValueError("Invalid asset ID.")
    with closing(connect()) as db, db:
        tables(db)
        db.execute("BEGIN")
        records = [record(row) for row in db.execute("SELECT * FROM hq_asset_register ORDER BY archived,reference")]
        selected = None
        history = []
        if identifier:
            row = db.execute("SELECT * FROM hq_asset_register WHERE id=?",(identifier,)).fetchone()
            if not row:
                raise LookupError("Asset not found.")
            selected = record(row)
            history = [dict(state=json.loads(e["state"]),revision=e["revision"],occurred_at=e["occurred_at"])
                       for e in db.execute("SELECT * FROM hq_asset_register_events WHERE asset_id=? ORDER BY revision DESC",(identifier,))]
        return records,selected,history


def register(bp):
    @bp.route("/hq/finance/assets",methods=["GET","POST"])
    @required
    def assets():
        headers={"Cache-Control":"no-store"}
        identifier=request.args.get("asset","")
        if request.method=="POST":
            if request.content_length is None or request.content_length>8192:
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
                response=redirect("/hq/finance/assets?asset="+identifier,303)
                response.headers.update(headers)
                return response
            except ValueError as exc:
                return str(exc),409,headers
            except (RuntimeError,sqlite3.Error,OSError):
                return "Persistent storage unavailable; save not confirmed.",503,headers
        try:
            records,selected,history=snapshot(identifier)
        except LookupError:
            abort(404)
        except ValueError:
            abort(400)
        except (RuntimeError,sqlite3.Error,OSError):
            return "Persistent asset storage unavailable.",503,headers
        if selected is None:
            selected=dict(id=uuid.uuid4().hex,revision=0,reference="",archived=False,checked="",
                          **{k:"" for k in TEXT},**{k:"unknown" for k in OPTIONS},**{k:None for k in AMOUNTS})
        return render_template("hq_asset_register.html",records=records,selected=selected,history=history,
                               text_fields=TEXT,options=OPTIONS,amounts=AMOUNTS,csrf=session.get("csrf",""),
                               operation=uuid.uuid4().hex),200,headers
