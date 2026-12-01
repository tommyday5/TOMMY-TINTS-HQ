"""Owner-reviewed whole supplier outflow evidence; never posts cash or verifies bank identity."""
from contextlib import closing
from datetime import datetime, timezone
import json
import secrets
import sqlite3

from flask import abort, render_template, request, session, redirect
from customer_request_store import connect, storage_ready
from hq_auth import required
from hq_statement_native import HEX, native, active, evidence
from hq_statement_evidence import _statement_review, digest
from hq_transaction_accounts import accounts
from hq_finance_splits import active as split_active
from hq_work_progress import _actor_fingerprint

EXPENSES = frozenset(("materials", "fuel", "insurance", "rent_utilities",
                      "equipment", "subscriptions", "vehicle"))

def tables(db):
    db.execute("""CREATE TABLE IF NOT EXISTS hq_supplier_statement_links (
        id INTEGER PRIMARY KEY, allocation TEXT NOT NULL, transaction_id TEXT NOT NULL,
        source TEXT NOT NULL, state TEXT NOT NULL CHECK(state IN ('linked','withdrawn')),
        payload TEXT NOT NULL, operation TEXT NOT NULL UNIQUE,
        actor TEXT NOT NULL, created TEXT NOT NULL)""")
    db.execute("CREATE INDEX IF NOT EXISTS supplier_statement_allocation ON hq_supplier_statement_links(allocation,id)")

def active_links(db):
    return db.execute("""SELECT l.* FROM hq_supplier_statement_links l
        WHERE l.state='linked' AND NOT EXISTS(SELECT 1 FROM hq_supplier_statement_links n
            WHERE n.allocation=l.allocation AND n.id>l.id)""").fetchall()

def reserved(db, ref=None, source=None):
    # Other workflows can run against old databases before this table is created.
    if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='hq_supplier_statement_links'").fetchone():
        return False
    return any((ref and row["transaction_id"] == ref) or
               (source and row["source"] == source) for row in active_links(db))

def schema(db):
    from hq_receipt_statement_links import schema as receipt_schema
    from hq_transfer_pairs import schema as transfer_schema
    receipt_schema(db)
    transfer_schema(db)
    tables(db)

def context(db, bill_id, allocation, ref, reason):
    if not all(HEX.fullmatch(x) for x in (bill_id, allocation, ref)) or not 1 <= len(reason.strip()) <= 500:
        raise ValueError("Exact IDs and review reason required.")
    row = db.execute("""SELECT a.*,b.name AS bill_name,b.status AS bill_status,
        b.amount AS bill_amount,b.due AS bill_due,b.archived AS bill_archived,
        b.revision AS bill_revision FROM hq_bill_allocations a
        JOIN finance_bills b ON b.id=a.bill_id WHERE a.id=? AND a.bill_id=?""",
        (allocation,bill_id)).fetchone()
    if not row or row["reversed_at"] or row["bill_status"] != "planned":
        raise ValueError("Active reported supplier allocation required.")
    record = native(db,ref)
    if (not record or not record["reviewed"] or record["category"] not in EXPENSES
            or split_active(db,ref) or record["amount"] != -row["amount"]
            or record["day"] != row["paid_on"]):
        raise ValueError("Choose a whole reviewed expense debit of the exact date and amount.")
    attribution = record.get("account_assignment") or {}
    if (not attribution.get("account_ref") or attribution.get("transaction_revision") != record["revision"]
            or attribution["account_ref"] not in accounts(db)):
        raise ValueError("Current explicit account attribution required.")
    links = [l for l in active(db) if l["native_id"] == ref]
    if len(links) != 1:
        raise ValueError("Current statement comparison required.")
    link = links[0]
    review = _statement_review(db,link["batch"])
    if not review or review["statement"]["withdrawal_reason"] is not None:
        raise ValueError("Statement withdrawn.")
    event = next((e for e in review["events"] if e["evidence_id"] == link["source"]),None)
    if (event is None or review["statement"]["account_ref"] != attribution["account_ref"]
            or evidence(review,event,record) != json.loads(link["evidence"])["data"]):
        raise ValueError("Statement comparison changed.")
    # Reserve stale links too, not just currently classifiable records.
    from hq_receipt_statement_links import active_links as receipt_links, active_groups
    from hq_refund_receipt_links import active_links as refund_links
    from hq_transfer_pairs import active_pairs
    source = link["source"]
    def saved_data(l):
        return json.loads(l["payload"])["data"]
    if (any(l["transaction_id"] == ref or saved_data(l)["source"] == source
            for l in list(receipt_links(db)) + list(active_groups(db)))
            or any(ref in (l["receipt_id"],l["refund_id"]) or source in
                   (saved_data(l)["source"],saved_data(l)["receipt"]["source"]) for l in refund_links(db))
            or any(ref in (l["outgoing"],l["incoming"]) or source in
                   (saved_data(l)["outgoing"]["source"],saved_data(l)["incoming"]["source"]) for l in active_pairs(db))):
        raise ValueError("Movement is reserved by another native evidence review.")
    return dict(allocation=dict(row),record=record,event=event,batch=link["batch"],
                source=link["source"],comparison_id=link["id"],reason=reason.strip())

def preview(db,bill_id,allocation,ref,reason):
    data=context(db,bill_id,allocation,ref,reason)
    if any(l["allocation"] == allocation or l["transaction_id"] == ref or l["source"] == data["source"]
           for l in active_links(db)):
        raise ValueError("Allocation or movement already linked; withdraw first.")
    mark=db.execute("SELECT MAX(id) FROM hq_supplier_statement_links").fetchone()[0]
    return dict(data=data,approval=digest([data,mark]))

def append(db,allocation,ref,source,state,payload,op,actor):
    db.execute("""INSERT INTO hq_supplier_statement_links
        (allocation,transaction_id,source,state,payload,operation,actor,created)
        VALUES(?,?,?,?,?,?,?,?)""",
        (allocation,ref,source,state,json.dumps(payload,sort_keys=True),op,actor,
         datetime.now(timezone.utc).isoformat()))

def save(db,bill_id,allocation,ref,reason,approval,op,actor):
    if not HEX.fullmatch(op):
        raise ValueError("Operation required.")
    prior=db.execute("SELECT * FROM hq_supplier_statement_links WHERE operation=?",(op,)).fetchone()
    if prior:
        old=json.loads(prior["payload"])
        if (prior["state"]=="linked" and prior["actor"]==actor and prior["allocation"]==allocation
                and prior["transaction_id"]==ref and old["approval"]==approval
                and any(l["id"]==prior["id"] for l in active_links(db))
                and old["data"]==context(db,bill_id,allocation,ref,reason)):
            return
        raise ValueError("Operation used or evidence changed.")
    p=preview(db,bill_id,allocation,ref,reason)
    if not secrets.compare_digest(p["approval"],approval):
        raise ValueError("Evidence changed; review again.")
    append(db,allocation,ref,p["data"]["source"],"linked",p,op,actor)

def withdraw(db,bill_id,target,reason,op,actor):
    reason=reason.strip()
    if not HEX.fullmatch(op) or not 1<=len(reason)<=500:
        raise ValueError("Withdrawal reason and operation required.")
    payload=dict(target=target,reason=reason,bill_id=bill_id)
    prior=db.execute("SELECT * FROM hq_supplier_statement_links WHERE operation=?",(op,)).fetchone()
    if prior:
        if prior["state"]=="withdrawn" and prior["actor"]==actor and json.loads(prior["payload"])==payload:
            return
        raise ValueError("Operation used.")
    row=next((l for l in active_links(db) if l["id"]==target),None)
    if not row or json.loads(row["payload"])["data"]["allocation"]["bill_id"]!=bill_id:
        raise ValueError("Link changed or belongs to another bill.")
    append(db,row["allocation"],row["transaction_id"],row["source"],"withdrawn",payload,op,actor)

def report(db,bill_id):
    result=[]
    for row in active_links(db):
        data=json.loads(row["payload"])["data"]
        if data["allocation"]["bill_id"]!=bill_id:
            continue
        current=False
        try:
            current=context(db,bill_id,row["allocation"],row["transaction_id"],data["reason"])==data
        except (ValueError,TypeError,KeyError):
            pass
        result.append(dict(row=dict(row),data=data,current=current))
    return result

def review_candidates(db, bill_id, allocations):
    """Find eligible retained evidence; never choose or approve a candidate."""
    result = {}
    for allocation in allocations:
        ident = allocation["id"]
        matches = []
        # The same authoritative preview validates each candidate, including
        # current account, comparison, expense direction and cross-ledger reservations.
        for row in db.execute("""SELECT id FROM finance_transactions
            WHERE day=? AND amount=? ORDER BY id""",
            (allocation["paid_on"], -allocation["amount"])).fetchall():
            try:
                data = preview(db, bill_id, ident, row["id"], "Candidate only")["data"]
            except (ValueError, TypeError, KeyError):
                continue
            record = data["record"]
            matches.append(dict(id=record["id"], description=record["description"],
                                category=record["category"], account=record["account_assignment"]["account_ref"],
                                source=data["source"]))
        result[ident] = matches
    return result


def register(bp):
    @bp.route("/hq/finance/bills/<bill_id>/statement-links",methods=["GET","POST"])
    @required
    def supplier_statement_links(bill_id):
        if not HEX.fullmatch(bill_id):
            abort(404)
        if not storage_ready():
            abort(503)
        p=error=None
        status=200
        try:
            with closing(connect()) as db,db:
                schema(db)
                db.commit()
                db.execute("BEGIN IMMEDIATE" if request.method=="POST" else "BEGIN")
                bill=db.execute("SELECT * FROM finance_bills WHERE id=?",(bill_id,)).fetchone()
                if not bill:
                    abort(404)
                if request.method=="POST":
                    if not request.content_length or request.content_length>4096:
                        abort(400)
                    csrf,actor=session.get("csrf"),session.get("google_sub")
                    if not csrf or not actor or not secrets.compare_digest(request.form.get("csrf",""),csrf):
                        abort(403)
                    actor=_actor_fingerprint(actor)
                    f=request.form
                    try:
                        if f.get("action")=="preview":
                            p=preview(db,bill_id,f.get("allocation",""),f.get("transaction_id",""),f.get("reason",""))
                        elif f.get("action")=="save" and f.get("confirm")=="yes":
                            save(db,bill_id,f.get("allocation",""),f.get("transaction_id",""),
                                 f.get("reason",""),f.get("approval",""),f.get("operation",""),actor)
                            return redirect(request.path,code=303)
                        elif f.get("action")=="withdraw" and f.get("confirm")=="yes":
                            withdraw(db,bill_id,int(f.get("target","")),f.get("reason",""),f.get("operation",""),actor)
                            return redirect(request.path,code=303)
                        else:
                            raise ValueError("Explicit review required.")
                    except (ValueError,TypeError,KeyError,OverflowError):
                        error="Link not saved. Review exact allocation, expense movement, account and retained evidence."
                        status=409
                allocations=db.execute("SELECT * FROM hq_bill_allocations WHERE bill_id=? AND reversed_at IS NULL ORDER BY paid_on,id",(bill_id,)).fetchall()
                candidates=review_candidates(db,bill_id,allocations)
                links=report(db,bill_id)
                history=[dict(l) for l in db.execute("""SELECT l.* FROM hq_supplier_statement_links l
                    JOIN hq_bill_allocations a ON a.id=l.allocation WHERE a.bill_id=? ORDER BY l.id DESC""",(bill_id,))]
        except (sqlite3.Error,OSError):
            abort(503)
        return render_template("hq_supplier_statement_links.html",bill=bill,allocations=allocations,
                               links=links,history=history,proposal=p,error=error,candidates=candidates,
                               csrf=session.get("csrf",""),new_id=lambda: secrets.token_hex(16)),status,{"Cache-Control":"no-store"}
