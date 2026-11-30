"""Owner-reviewed pairing of existing, statement-compared internal transfers.

No new cash, balance, payment allocation or independent bank authentication.
Both legs must already be classified, attributed and currently compared.
"""
from contextlib import closing
from datetime import date, datetime, timezone
import json
import secrets
import sqlite3

from flask import abort, render_template, request, session
from customer_request_store import connect, storage_ready
from hq_auth import required
from hq_statement_evidence import _statement_review, digest
from hq_statement_native import HEX, schema as comparison_schema, native, evidence, active
from hq_transaction_accounts import accounts
from hq_finance_splits import active as split_active, tables as split_tables
from hq_work_progress import _actor_fingerprint

URL = "/hq/finance/transfer-pairs"


def schema(db):
    comparison_schema(db)
    split_tables(db)
    db.execute("""CREATE TABLE IF NOT EXISTS finance_transfer_pairs (
        id INTEGER PRIMARY KEY, outgoing TEXT NOT NULL, incoming TEXT NOT NULL,
        state TEXT NOT NULL CHECK(state IN ('paired','withdrawn')),
        payload TEXT NOT NULL, operation TEXT NOT NULL UNIQUE,
        actor TEXT NOT NULL, created_at TEXT NOT NULL)""")
    db.execute("CREATE INDEX IF NOT EXISTS finance_transfer_pair_legs ON finance_transfer_pairs(outgoing,incoming,id)")


def active_pairs(db):
    return db.execute("""SELECT p.* FROM finance_transfer_pairs p
        WHERE p.state='paired' AND NOT EXISTS (SELECT 1 FROM finance_transfer_pairs n
        WHERE n.outgoing=p.outgoing AND n.incoming=p.incoming AND n.id>p.id)
        ORDER BY p.id DESC""").fetchall()


def leg(db, ref):
    if not HEX.fullmatch(ref):
        raise ValueError("Exact transaction IDs required.")
    from hq_supplier_statement_links import reserved
    if reserved(db,ref=ref):
        raise ValueError("Withdraw the supplier evidence link before reusing this movement.")
    record = native(db, ref)
    if (not record or record["category"] != "internal_transfer" or
            not record["reviewed"] or split_active(db, ref)):
        raise ValueError("Both legs must be active reviewed, unsplit internal transfers.")
    attribution = record.get("account_assignment") or {}
    if (not attribution.get("account_ref") or
            attribution.get("transaction_revision") != record["revision"] or
            attribution["account_ref"] not in accounts(db)):
        raise ValueError("Current explicit account attribution required.")
    links = [row for row in active(db) if row["native_id"] == ref]
    if len(links) != 1:
        raise ValueError("Each leg needs a current retained statement comparison.")
    link = links[0]
    review = _statement_review(db, link["batch"])
    if not review or review["statement"]["withdrawal_reason"] is not None:
        raise ValueError("Active retained statement required.")
    event = next((e for e in review["events"] if e["evidence_id"] == link["source"]), None)
    if event is None or evidence(review,event,record) != json.loads(link["evidence"])["data"]:
        raise ValueError("Statement comparison changed; withdraw and review again.")
    return dict(record=record, comparison_id=link["id"], batch=link["batch"], source=link["source"])


def pair_data(db, outgoing, incoming, reason):
    reason = reason.strip()
    if not 1 <= len(reason) <= 500 or outgoing == incoming:
        raise ValueError("Two distinct legs and a reason required.")
    left, right = leg(db,outgoing), leg(db,incoming)
    a,b = left["record"],right["record"]
    if a["amount"] >= 0 or b["amount"] != -a["amount"]:
        raise ValueError("Exact opposite signed amounts required; fees remain separate.")
    if a["account_assignment"]["account_ref"] == b["account_assignment"]["account_ref"]:
        raise ValueError("Two distinct accounts required.")
    if abs((date.fromisoformat(a["day"])-date.fromisoformat(b["day"])).days)>3:
        raise ValueError("Transfer dates must be within three days; other cases need separate review.")
    return dict(outgoing=left,incoming=right,reason=reason)


def preview(db, outgoing, incoming, reason):
    data=pair_data(db,outgoing,incoming,reason)
    if any({outgoing,incoming}&{r["outgoing"],r["incoming"]} for r in active_pairs(db)):
        raise ValueError("A leg is already paired; withdraw the old pair first.")
    previous=db.execute("SELECT MAX(id) FROM finance_transfer_pairs WHERE outgoing IN (?,?) OR incoming IN (?,?)",
                        (outgoing,incoming,outgoing,incoming)).fetchone()[0]
    return dict(data=data,approval=digest([data,previous]))


def save(db,outgoing,incoming,reason,approval,op,actor):
    if not HEX.fullmatch(op):
        raise ValueError("Operation required.")
    prior=db.execute("SELECT * FROM finance_transfer_pairs WHERE operation=?",(op,)).fetchone()
    if prior:
        stored=json.loads(prior["payload"])
        if (prior["state"]=="paired" and prior["actor"]==actor and
            prior["outgoing"]==outgoing and prior["incoming"]==incoming and
            stored["approval"]==approval and
            any(row["id"]==prior["id"] for row in active_pairs(db)) and
            stored["data"]==pair_data(db,outgoing,incoming,reason)):
            return
        raise ValueError("Operation already used or evidence changed.")
    proposal=preview(db,outgoing,incoming,reason)
    if not secrets.compare_digest(proposal["approval"],approval):
        raise ValueError("Evidence changed; review again.")
    db.execute("""INSERT INTO finance_transfer_pairs(outgoing,incoming,state,payload,operation,actor,created_at)
        VALUES(?,?,'paired',?,?,?,?)""",
        (outgoing,incoming,json.dumps(proposal,sort_keys=True),op,actor,datetime.now(timezone.utc).isoformat()))


def withdraw(db,target,reason,op,actor):
    reason=reason.strip()
    if not HEX.fullmatch(op) or not 1<=len(reason)<=500:
        raise ValueError("Operation and withdrawal reason required.")
    payload=dict(target=target,reason=reason)
    prior=db.execute("SELECT * FROM finance_transfer_pairs WHERE operation=?",(op,)).fetchone()
    if prior:
        if prior["state"]=="withdrawn" and prior["actor"]==actor and json.loads(prior["payload"])==payload:
            return
        raise ValueError("Operation already used.")
    pair=next((row for row in active_pairs(db) if row["id"]==target),None)
    if pair is None:
        raise ValueError("Pair changed; reload.")
    db.execute("""INSERT INTO finance_transfer_pairs(outgoing,incoming,state,payload,operation,actor,created_at)
        VALUES(?,?,'withdrawn',?,?,?,?)""",
        (pair["outgoing"],pair["incoming"],json.dumps(payload,sort_keys=True),op,actor,datetime.now(timezone.utc).isoformat()))


def report(db):
    result=[]
    for row in active_pairs(db):
        saved=json.loads(row["payload"])["data"]
        current=False
        try:
            current=pair_data(db,row["outgoing"],row["incoming"],saved["reason"])==saved
        except (ValueError,TypeError,KeyError):
            pass
        result.append(dict(row=dict(row),data=saved,current=current))
    return result


def register(bp):
    @bp.route(URL,methods=["GET","POST"])
    @required
    def transfer_pairs():
        if not storage_ready():
            abort(503)
        proposal=error=None
        status=200
        try:
            with closing(connect()) as db,db:
                schema(db)
                db.commit()
                db.execute("BEGIN IMMEDIATE" if request.method=="POST" else "BEGIN")
                if request.method=="POST":
                    request.max_content_length=4096
                    csrf,actor=session.get("csrf"),session.get("google_sub")
                    if not csrf or not actor or not secrets.compare_digest(request.form.get("csrf",""),csrf):
                        abort(403)
                    actor=_actor_fingerprint(actor)
                    f=request.form
                    try:
                        if f.get("action")=="preview":
                            proposal=preview(db,f.get("outgoing",""),f.get("incoming",""),f.get("reason",""))
                        elif f.get("action") in ("save","withdraw") and f.get("confirm")=="yes":
                            if f["action"]=="save":
                                save(db,f.get("outgoing",""),f.get("incoming",""),f.get("reason",""),
                                     f.get("approval",""),f.get("operation",""),actor)
                            else:
                                withdraw(db,int(f.get("target","")),f.get("reason",""),f.get("operation",""),actor)
                            return "",303,{"Location":URL,"Cache-Control":"no-store"}
                        else:
                            raise ValueError("Explicit confirmation required.")
                    except (ValueError,TypeError,KeyError,OverflowError):
                        error="Pair not saved. Check distinct accounts, reviewed statement comparisons, opposite amounts, dates and current revisions."
                        status=409
                pairs=report(db)
                history=[dict(row) for row in db.execute("SELECT * FROM finance_transfer_pairs ORDER BY id DESC LIMIT 100")]
                from hq_native_finance import ACTIVE_TRANSACTION_SQL
                candidates=[dict(row) for row in db.execute("SELECT t.* FROM finance_transactions t WHERE "+
                    ACTIVE_TRANSACTION_SQL+" AND t.category='internal_transfer' AND t.reviewed=1 ORDER BY day DESC,id LIMIT 200")]
        except (sqlite3.Error,OSError):
            return "Persistent finance storage unavailable.",503,{"Cache-Control":"no-store"}
        return render_template("finance_transfer_pairs.html",pairs=pairs,history=history,candidates=candidates,
            proposal=proposal,error=error,csrf=session.get("csrf",""),operation=secrets.token_hex(16)),status,{"Cache-Control":"no-store"}
