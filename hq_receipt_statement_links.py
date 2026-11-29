"""Owner-reviewed evidence links for existing reported bank receipt allocations.

Neither the statement nor a native transaction is independently authenticated.
Never creates a receipt, invoice allocation, transaction or bank balance.
"""
from contextlib import closing
from datetime import datetime, timezone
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
from hq_receivable_payments import tables as allocation_tables
from hq_work_progress import _actor_fingerprint

URL = "/hq/finance/receipt-statement-links"


def schema(db):
    comparison_schema(db)
    split_tables(db)
    allocation_tables(db)
    db.execute("""CREATE TABLE IF NOT EXISTS finance_receipt_statement_links(
        id INTEGER PRIMARY KEY, allocation TEXT NOT NULL, transaction_id TEXT NOT NULL,
        state TEXT NOT NULL CHECK(state IN ('linked','withdrawn')),
        payload TEXT NOT NULL, operation TEXT NOT NULL UNIQUE,
        actor TEXT NOT NULL, created_at TEXT NOT NULL)""")
    db.execute("CREATE INDEX IF NOT EXISTS receipt_statement_allocation ON finance_receipt_statement_links(allocation,id)")
    db.execute("CREATE INDEX IF NOT EXISTS receipt_statement_transaction ON finance_receipt_statement_links(transaction_id,id)")


def active_links(db):
    return db.execute("""SELECT l.* FROM finance_receipt_statement_links l
        WHERE l.state='linked' AND NOT EXISTS (SELECT 1 FROM finance_receipt_statement_links n
        WHERE n.allocation=l.allocation AND n.id>l.id) ORDER BY l.id DESC""").fetchall()


def context(db, allocation, ref, reason):
    reason = reason.strip()
    if not HEX.fullmatch(allocation) or not HEX.fullmatch(ref) or not 1 <= len(reason) <= 500:
        raise ValueError("Exact allocation and transaction IDs and a reason required.")
    row = db.execute("""SELECT a.*,r.invoice_ref,r.revision AS invoice_revision,
        r.status AS invoice_status,r.archived AS invoice_archived,r.amount_pence AS invoice_amount,
        r.customer_id,r.work_id FROM hq_receivable_allocations a JOIN hq_receivables r
        ON r.id=a.invoice_id WHERE a.id=?""",(allocation,)).fetchone()
    if (not row or row["status"] != "reported" or row["method"] != "bank_reported"
            or row["invoice_status"] != "issued" or row["invoice_archived"]):
        raise ValueError("An active reported bank allocation against an issued invoice is required.")
    # Source-specific workflows have their own immutable evidence. Do not silently
    # give a source-linked allocation another identity.
    for table in ("hq_monzo_reported_links","hq_square_invoice_observations"):
        if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?",(table,)).fetchone():
            if db.execute("SELECT 1 FROM "+table+" WHERE allocation_id=?",(allocation,)).fetchone():
                raise ValueError("Use the existing source-specific allocation workflow.")
    record = native(db,ref)
    if (not record or record["category"] != "customer_income" or not record["reviewed"]
            or record["amount"] <= 0 or split_active(db,ref)
            or record["amount"] != row["amount_pence"] or record["day"] != row["received_on"]):
        raise ValueError("Choose an exact positive, reviewed, unsplit customer receipt with matching date and amount.")
    assignment = record.get("account_assignment") or {}
    if (not assignment.get("account_ref") or assignment.get("transaction_revision") != record["revision"]
            or assignment["account_ref"] not in accounts(db)):
        raise ValueError("Current explicit bank account attribution required.")
    links = [l for l in active(db) if l["native_id"] == ref]
    if len(links) != 1:
        raise ValueError("A current statement comparison is required.")
    link = links[0]
    review = _statement_review(db,link["batch"])
    if not review or review["statement"]["withdrawal_reason"] is not None:
        raise ValueError("Statement evidence withdrawn.")
    event = next((e for e in review["events"] if e["evidence_id"] == link["source"]),None)
    if event is None or evidence(review,event,record) != json.loads(link["evidence"])["data"]:
        raise ValueError("Statement comparison changed.")
    return dict(allocation=dict(row),record=record,batch=link["batch"],source=link["source"],
                comparison_id=link["id"],reason=reason)


def preview(db, allocation, ref, reason):
    data = context(db,allocation,ref,reason)
    if any(l["allocation"] == allocation or l["transaction_id"] == ref for l in active_links(db)):
        raise ValueError("Allocation or transaction already linked; withdraw first.")
    prior = db.execute("SELECT MAX(id) FROM finance_receipt_statement_links WHERE allocation=? OR transaction_id=?",
                       (allocation,ref)).fetchone()[0]
    return dict(data=data,approval=digest([data,prior]))


def save(db, allocation, ref, reason, approval, op, actor):
    if not HEX.fullmatch(op):
        raise ValueError("Operation required.")
    prior = db.execute("SELECT * FROM finance_receipt_statement_links WHERE operation=?",(op,)).fetchone()
    if prior:
        old = json.loads(prior["payload"])
        if (prior["state"] == "linked" and prior["actor"] == actor and prior["allocation"] == allocation
                and prior["transaction_id"] == ref and old["approval"] == approval
                and any(l["id"] == prior["id"] for l in active_links(db))
                and old["data"] == context(db,allocation,ref,reason)):
            return
        raise ValueError("Operation used or evidence changed.")
    proposal = preview(db,allocation,ref,reason)
    if not secrets.compare_digest(proposal["approval"],approval):
        raise ValueError("Evidence changed; preview again.")
    append(db,allocation,ref,"linked",proposal,op,actor)


def append(db, allocation, ref, state, payload, op, actor):
    db.execute("""INSERT INTO finance_receipt_statement_links
        (allocation,transaction_id,state,payload,operation,actor,created_at)
        VALUES(?,?,?,?,?,?,?)""",(allocation,ref,state,json.dumps(payload,sort_keys=True),
                                  op,actor,datetime.now(timezone.utc).isoformat()))


def withdraw(db, target, reason, op, actor):
    reason = reason.strip()
    if not HEX.fullmatch(op) or not 1 <= len(reason) <= 500:
        raise ValueError("Withdrawal reason and operation required.")
    payload = dict(target=target,reason=reason)
    prior = db.execute("SELECT * FROM finance_receipt_statement_links WHERE operation=?",(op,)).fetchone()
    if prior:
        if prior["state"] == "withdrawn" and prior["actor"] == actor and json.loads(prior["payload"]) == payload:
            return
        raise ValueError("Operation already used.")
    current = next((l for l in active_links(db) if l["id"] == target),None)
    if current is None:
        raise ValueError("Link changed; reload.")
    append(db,current["allocation"],current["transaction_id"],"withdrawn",payload,op,actor)


def report(db):
    result = []
    for row in active_links(db):
        saved = json.loads(row["payload"])["data"]
        current = False
        try:
            current = context(db,row["allocation"],row["transaction_id"],saved["reason"]) == saved
        except (ValueError,TypeError,KeyError):
            pass
        result.append(dict(row=dict(row),data=saved,current=current))
    return result


def register(bp):
    @bp.route(URL,methods=["GET","POST"])
    @required
    def receipt_statement_links():
        if not storage_ready():
            abort(503)
        proposal = error = None
        status = 200
        try:
            with closing(connect()) as db, db:
                schema(db)
                db.commit()
                db.execute("BEGIN IMMEDIATE" if request.method == "POST" else "BEGIN")
                if request.method == "POST":
                    request.max_content_length = 4096
                    csrf,actor = session.get("csrf"),session.get("google_sub")
                    if not csrf or not actor or not secrets.compare_digest(request.form.get("csrf",""),csrf):
                        abort(403)
                    actor = _actor_fingerprint(actor)
                    f = request.form
                    try:
                        if f.get("action") == "preview":
                            proposal = preview(db,f.get("allocation",""),f.get("transaction_id",""),f.get("reason",""))
                        elif f.get("action") in ("save","withdraw") and f.get("confirm") == "yes":
                            if f["action"] == "save":
                                save(db,f.get("allocation",""),f.get("transaction_id",""),f.get("reason",""),
                                     f.get("approval",""),f.get("operation",""),actor)
                            else:
                                withdraw(db,int(f.get("target","")),f.get("reason",""),f.get("operation",""),actor)
                            return "",303,{"Location":URL,"Cache-Control":"no-store"}
                        else:
                            raise ValueError("Explicit confirmation required.")
                    except (ValueError,TypeError,KeyError,OverflowError):
                        error = "Link not saved. Review the exact allocation, transaction, statement comparison and revisions."
                        status = 409
                links = report(db)
                history = [dict(l) for l in db.execute("SELECT * FROM finance_receipt_statement_links ORDER BY id DESC LIMIT 100")]
                from hq_native_finance import ACTIVE_TRANSACTION_SQL
                transactions = [dict(t) for t in db.execute("SELECT t.* FROM finance_transactions t WHERE "+
                    ACTIVE_TRANSACTION_SQL+" AND t.category='customer_income' AND t.reviewed=1 AND t.amount>0 ORDER BY day DESC,id LIMIT 200")]
                allocations = [dict(a) for a in db.execute("""SELECT a.id,a.received_on,a.amount_pence,r.invoice_ref
                    FROM hq_receivable_allocations a JOIN hq_receivables r ON r.id=a.invoice_id
                    WHERE a.status='reported' AND a.method='bank_reported' AND r.status='issued' AND r.archived=0
                    ORDER BY a.received_on DESC,a.id LIMIT 200""")]
        except (sqlite3.Error,OSError):
            return "Persistent finance storage unavailable.",503,{"Cache-Control":"no-store"}
        return render_template("finance_receipt_statement_links.html",links=links,history=history,
            transactions=transactions,allocations=allocations,proposal=proposal,error=error,
            csrf=session.get("csrf",""),operation=secrets.token_hex(16)),status,{"Cache-Control":"no-store"}
