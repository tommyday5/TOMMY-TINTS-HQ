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
import hq_refund_receipt_links as refunds

URL = "/hq/finance/receipt-statement-links"


def schema(db):
    comparison_schema(db)
    split_tables(db)
    allocation_tables(db)
    refunds.schema(db)
    db.execute("""CREATE TABLE IF NOT EXISTS finance_receipt_statement_links(
        id INTEGER PRIMARY KEY, allocation TEXT NOT NULL, transaction_id TEXT NOT NULL,
        state TEXT NOT NULL CHECK(state IN ('linked','withdrawn')),
        payload TEXT NOT NULL, operation TEXT NOT NULL UNIQUE,
        actor TEXT NOT NULL, created_at TEXT NOT NULL)""")
    db.execute("CREATE INDEX IF NOT EXISTS receipt_statement_allocation ON finance_receipt_statement_links(allocation,id)")
    db.execute("CREATE INDEX IF NOT EXISTS receipt_statement_transaction ON finance_receipt_statement_links(transaction_id,id)")
    db.execute("""CREATE TABLE IF NOT EXISTS finance_receipt_statement_groups(
        id INTEGER PRIMARY KEY, transaction_id TEXT NOT NULL,
        state TEXT NOT NULL CHECK(state IN ('linked','withdrawn')),
        payload TEXT NOT NULL, operation TEXT NOT NULL UNIQUE,
        actor TEXT NOT NULL, created_at TEXT NOT NULL)""")
    db.execute("CREATE INDEX IF NOT EXISTS receipt_statement_group_tx ON finance_receipt_statement_groups(transaction_id,id)")


def active_links(db):
    return db.execute("""SELECT l.* FROM finance_receipt_statement_links l
        WHERE l.state='linked' AND NOT EXISTS (SELECT 1 FROM finance_receipt_statement_links n
        WHERE n.allocation=l.allocation AND n.id>l.id) ORDER BY l.id DESC""").fetchall()


def context(db, allocation, ref, reason, *, group_total=None):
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
    from hq_supplier_statement_links import reserved
    if reserved(db,ref=ref):
        raise ValueError("Withdraw the supplier evidence link before reusing this movement.")
    record = native(db,ref)
    if (not record or record["category"] != "customer_income" or not record["reviewed"]
            or record["amount"] <= 0 or split_active(db,ref)
            or record["amount"] != (row["amount_pence"] if group_total is None else group_total)
            or record["day"] != row["received_on"]):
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
    if group_conflict(db, [allocation], ref):
        raise ValueError("Allocation or transaction already belongs to a receipt group; withdraw first.")
    prior = db.execute("SELECT MAX(id) FROM finance_receipt_statement_links WHERE allocation=? OR transaction_id=?",
                       (allocation,ref)).fetchone()[0]
    group_watermark = db.execute("SELECT MAX(id) FROM finance_receipt_statement_groups").fetchone()[0]
    return dict(data=data,approval=digest([data,prior,group_watermark]))


def save(db, allocation, ref, reason, approval, op, actor):
    if db.execute("SELECT 1 FROM finance_receipt_statement_groups WHERE operation=?",(op,)).fetchone():
        raise ValueError("Operation already used in group review.")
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
    if db.execute("SELECT 1 FROM finance_receipt_statement_groups WHERE operation=?",(op,)).fetchone():
        raise ValueError("Operation already used in group review.")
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


def active_groups(db):
    return db.execute("""SELECT g.* FROM finance_receipt_statement_groups g
        WHERE g.state='linked' AND NOT EXISTS(SELECT 1 FROM finance_receipt_statement_groups n
        WHERE n.transaction_id=g.transaction_id AND n.id>g.id) ORDER BY g.id DESC""").fetchall()


def group_ids(row):
    return [a["id"] for a in json.loads(row["payload"])["data"]["allocations"]]


def group_conflict(db, allocations, ref):
    selected = set(allocations)
    return any(g["transaction_id"] == ref or selected.intersection(group_ids(g))
               for g in active_groups(db))


def parse_group(raw):
    ids = raw.split()
    if not 2 <= len(ids) <= 10 or len(set(ids)) != len(ids) or not all(HEX.fullmatch(i) for i in ids):
        raise ValueError("Choose two to ten distinct allocation IDs.")
    return sorted(ids)


def group_context(db, allocations, ref, reason):
    ids = parse_group(" ".join(allocations))
    if not HEX.fullmatch(ref):
        raise ValueError("Exact transaction ID required.")
    record = native(db, ref)
    if not record or record["amount"] <= 0:
        raise ValueError("Active positive transaction required.")
    contexts = [context(db, aid, ref, reason, group_total=record["amount"]) for aid in ids]
    rows = [item["allocation"] for item in contexts]
    if (len({a["customer_id"] for a in rows}) != 1
            or len({a["invoice_id"] for a in rows}) != len(rows)
            or sum(a["amount_pence"] for a in rows) != record["amount"]):
        raise ValueError("Use distinct invoices for the same customer and allocate the exact full amount.")
    first = contexts[0]
    return dict(allocations=rows,record=first["record"],batch=first["batch"],
                source=first["source"],comparison_id=first["comparison_id"],reason=first["reason"])


def group_preview(db, allocations, ref, reason):
    data = group_context(db, allocations, ref, reason)
    ids = [a["id"] for a in data["allocations"]]
    if group_conflict(db, ids, ref) or any(
            l["allocation"] in ids or l["transaction_id"] == ref for l in active_links(db)):
        raise ValueError("A selected allocation or movement is already linked; withdraw first.")
    # Include the latest relevant single and grouped events, even after withdrawal,
    # so an old approval cannot be reused after an intervening evidence review.
    marks = [g["id"] for g in db.execute(
        "SELECT * FROM finance_receipt_statement_groups ORDER BY id")
        if g["transaction_id"] == ref or
        (g["state"] == "linked" and set(ids).intersection(group_ids(g)))]
    single = [l["id"] for l in db.execute(
        "SELECT * FROM finance_receipt_statement_links ORDER BY id")
        if l["transaction_id"] == ref or l["allocation"] in ids]
    # Withdrawal can occur on a different transaction sharing a selected allocation.
    # A global group event watermark is conservative and prevents all stale previews.
    watermark = db.execute("SELECT MAX(id) FROM finance_receipt_statement_groups").fetchone()[0]
    return dict(data=data,approval=digest([data,marks,single,watermark]))


def group_append(db, ref, state, payload, op, actor):
    db.execute("""INSERT INTO finance_receipt_statement_groups
        (transaction_id,state,payload,operation,actor,created_at)
        VALUES(?,?,?,?,?,?)""",(ref,state,json.dumps(payload,sort_keys=True),op,actor,
                                datetime.now(timezone.utc).isoformat()))


def group_save(db, allocations, ref, reason, approval, op, actor):
    if db.execute("SELECT 1 FROM finance_receipt_statement_links WHERE operation=?",(op,)).fetchone():
        raise ValueError("Operation already used in single review.")
    if not HEX.fullmatch(op):
        raise ValueError("Operation required.")
    prior = db.execute("SELECT * FROM finance_receipt_statement_groups WHERE operation=?",(op,)).fetchone()
    if prior:
        old = json.loads(prior["payload"])
        if (prior["state"] == "linked" and prior["actor"] == actor and prior["transaction_id"] == ref
                and old["approval"] == approval and any(g["id"] == prior["id"] for g in active_groups(db))
                and old["data"] == group_context(db,allocations,ref,reason)):
            return
        raise ValueError("Operation used or evidence changed.")
    proposal = group_preview(db,allocations,ref,reason)
    if not secrets.compare_digest(proposal["approval"],approval):
        raise ValueError("Evidence changed; preview again.")
    group_append(db,ref,"linked",proposal,op,actor)


def group_withdraw(db, target, reason, op, actor):
    if db.execute("SELECT 1 FROM finance_receipt_statement_links WHERE operation=?",(op,)).fetchone():
        raise ValueError("Operation already used in single review.")
    reason = reason.strip()
    if not HEX.fullmatch(op) or not 1 <= len(reason) <= 500:
        raise ValueError("Withdrawal reason and operation required.")
    payload = dict(target=target,reason=reason)
    prior = db.execute("SELECT * FROM finance_receipt_statement_groups WHERE operation=?",(op,)).fetchone()
    if prior:
        if prior["state"] == "withdrawn" and prior["actor"] == actor and json.loads(prior["payload"]) == payload:
            return
        raise ValueError("Operation already used.")
    current = next((g for g in active_groups(db) if g["id"] == target),None)
    if current is None:
        raise ValueError("Group changed; reload.")
    group_append(db,current["transaction_id"],"withdrawn",payload,op,actor)


def group_report(db):
    result = []
    for g in active_groups(db):
        saved = json.loads(g["payload"])["data"]
        current = False
        try:
            current = group_context(db,group_ids(g),g["transaction_id"],saved["reason"]) == saved
        except (ValueError,TypeError,KeyError):
            pass
        result.append(dict(row=dict(g),data=saved,current=current))
    return result


def register(bp):
    @bp.route(URL,methods=["GET","POST"])
    @required
    def receipt_statement_links():
        if not storage_ready():
            abort(503)
        proposal = group_proposal = refund_proposal = error = None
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
                        elif f.get("action") == "refund_preview":
                            refund_proposal = refunds.preview(db,f.get("receipt_id",""),f.get("refund_id",""),f.get("reason",""))
                        elif f.get("action") in ("refund_save","refund_withdraw") and f.get("confirm") == "yes":
                            if f["action"] == "refund_save":
                                refunds.save(db,f.get("receipt_id",""),f.get("refund_id",""),f.get("reason",""),
                                             f.get("approval",""),f.get("operation",""),actor)
                            else:
                                refunds.withdraw(db,int(f.get("target","")),f.get("reason",""),f.get("operation",""),actor)
                            return "",303,{"Location":URL,"Cache-Control":"no-store"}
                        elif f.get("action") == "group_preview":
                            group_proposal = group_preview(db,parse_group(f.get("allocations","")),
                                                           f.get("transaction_id",""),f.get("reason",""))
                        elif f.get("action") in ("group_save","group_withdraw") and f.get("confirm") == "yes":
                            if f["action"] == "group_save":
                                group_save(db,parse_group(f.get("allocations","")),f.get("transaction_id",""),
                                           f.get("reason",""),f.get("approval",""),f.get("operation",""),actor)
                            else:
                                group_withdraw(db,int(f.get("target","")),f.get("reason",""),f.get("operation",""),actor)
                            return "",303,{"Location":URL,"Cache-Control":"no-store"}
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
                groups = group_report(db)
                refund_links = refunds.report(db)
                refund_history = [dict(l) for l in db.execute("SELECT * FROM finance_refund_receipt_links ORDER BY id DESC LIMIT 100")]
                group_history = [dict(g) for g in db.execute("SELECT * FROM finance_receipt_statement_groups ORDER BY id DESC LIMIT 100")]
                history = [dict(l) for l in db.execute("SELECT * FROM finance_receipt_statement_links ORDER BY id DESC LIMIT 100")]
                from hq_native_finance import ACTIVE_TRANSACTION_SQL
                transactions = [dict(t) for t in db.execute("SELECT t.* FROM finance_transactions t WHERE "+
                    ACTIVE_TRANSACTION_SQL+" AND t.category='customer_income' AND t.reviewed=1 AND t.amount>0 ORDER BY day DESC,id LIMIT 200")]
                refund_transactions = [dict(t) for t in db.execute("SELECT t.* FROM finance_transactions t WHERE "+
                    ACTIVE_TRANSACTION_SQL+" AND t.category='customer_refund' AND t.reviewed=1 AND t.amount<0 ORDER BY day DESC,id LIMIT 200")]
                allocations = [dict(a) for a in db.execute("""SELECT a.id,a.received_on,a.amount_pence,r.invoice_ref
                    FROM hq_receivable_allocations a JOIN hq_receivables r ON r.id=a.invoice_id
                    WHERE a.status='reported' AND a.method='bank_reported' AND r.status='issued' AND r.archived=0
                    ORDER BY a.received_on DESC,a.id LIMIT 200""")]
        except (sqlite3.Error,OSError):
            return "Persistent finance storage unavailable.",503,{"Cache-Control":"no-store"}
        return render_template("finance_receipt_statement_links.html",links=links,history=history,
            transactions=transactions,allocations=allocations,proposal=proposal,error=error,
            groups=groups,group_history=group_history,group_proposal=group_proposal,
            refund_links=refund_links,refund_history=refund_history,refund_transactions=refund_transactions,refund_proposal=refund_proposal,
            csrf=session.get("csrf",""),operation=secrets.token_hex(16)),status,{"Cache-Control":"no-store"}
