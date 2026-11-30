"""Owner-reviewed refund evidence against existing receipt links; no cash posting."""
import json
import secrets
from datetime import datetime, timezone

from hq_statement_evidence import _statement_review, digest
from hq_statement_native import HEX, native, active, evidence
from hq_transaction_accounts import accounts
from hq_finance_splits import active as split_active


def schema(db):
    db.execute("""CREATE TABLE IF NOT EXISTS finance_refund_receipt_links(
        id INTEGER PRIMARY KEY, receipt_id TEXT NOT NULL, refund_id TEXT NOT NULL,
        state TEXT NOT NULL CHECK(state IN ('linked','withdrawn')),
        payload TEXT NOT NULL, operation TEXT NOT NULL UNIQUE,
        actor TEXT NOT NULL, created_at TEXT NOT NULL)""")
    db.execute("CREATE INDEX IF NOT EXISTS refund_receipt_ref ON finance_refund_receipt_links(refund_id,id)")


def active_links(db):
    return db.execute("""SELECT l.* FROM finance_refund_receipt_links l
        WHERE l.state='linked' AND NOT EXISTS (SELECT 1 FROM finance_refund_receipt_links n
        WHERE n.refund_id=l.refund_id AND n.id>l.id) ORDER BY l.id DESC""").fetchall()


def context(db, receipt_id, refund_id, reason):
    from hq_receipt_statement_links import report, group_report
    reason = reason.strip()
    if not HEX.fullmatch(receipt_id) or not HEX.fullmatch(refund_id) or not 1 <= len(reason) <= 500:
        raise ValueError("Exact movement IDs and a reason required.")
    receipts = [(mode, item) for mode, items in (("single",report(db)),("group",group_report(db)))
                for item in items if item["current"] and item["data"]["record"]["id"] == receipt_id]
    if len(receipts) != 1:
        raise ValueError("A current reviewed receipt link is required.")
    mode, receipt = receipts[0]
    original = receipt["data"]["record"]
    from hq_supplier_statement_links import reserved
    if reserved(db,ref=refund_id):
        raise ValueError("Withdraw the supplier evidence link before reusing this movement.")
    refund = native(db, refund_id)
    if (not refund or refund["category"] != "customer_refund" or not refund["reviewed"]
            or refund["amount"] >= 0 or split_active(db, refund_id)
            or refund["day"] < original["day"]):
        raise ValueError("Choose an active reviewed unsplit customer refund on or after receipt date.")
    assignment = refund.get("account_assignment") or {}
    if (assignment.get("account_ref") != original["account_assignment"]["account_ref"]
            or assignment.get("transaction_revision") != refund["revision"]
            or assignment.get("account_ref") not in accounts(db)):
        raise ValueError("Current attribution to the original receipt account required.")
    matches = [l for l in active(db) if l["native_id"] == refund_id]
    if len(matches) != 1:
        raise ValueError("A current refund statement comparison is required.")
    link = matches[0]
    review = _statement_review(db, link["batch"])
    if not review or review["statement"]["withdrawal_reason"] is not None:
        raise ValueError("Refund statement withdrawn.")
    event = next((e for e in review["events"] if e["evidence_id"] == link["source"]), None)
    if event is None or evidence(review,event,refund) != json.loads(link["evidence"])["data"]:
        raise ValueError("Refund comparison changed.")
    return dict(receipt_mode=mode, receipt_link=receipt["row"]["id"], receipt=receipt["data"],
                refund=refund, batch=link["batch"], source=link["source"],
                comparison_id=link["id"], reason=reason)


def check_capacity(db, data, exclude=None):
    total = -data["refund"]["amount"]
    receipt_id = data["receipt"]["record"]["id"]
    refund_id = data["refund"]["id"]
    allocation_ids = {a["id"] for a in data["receipt"].get("allocations",[data["receipt"].get("allocation")])}
    for row in active_links(db):
        if row["id"] == exclude:
            continue
        if row["refund_id"] == refund_id:
            raise ValueError("Refund movement already linked.")
        old = json.loads(row["payload"])["data"]
        old_ids = {a["id"] for a in old["receipt"].get("allocations",[old["receipt"].get("allocation")])}
        if row["receipt_id"] == receipt_id:
            # Retain capacity reservations even if their evidence becomes stale.
            total -= old["refund"]["amount"]
        elif allocation_ids.intersection(old_ids):
            raise ValueError("An original allocation has refund evidence against a different receipt; withdraw and review.")
    if total > data["receipt"]["record"]["amount"]:
        raise ValueError("Cumulative linked refunds exceed the original receipt.")


def preview(db, receipt_id, refund_id, reason):
    data = context(db,receipt_id,refund_id,reason)
    check_capacity(db,data)
    mark = db.execute("SELECT MAX(id) FROM finance_refund_receipt_links").fetchone()[0]
    return dict(data=data, approval=digest([data,mark]))


def append(db, receipt_id, refund_id, state, payload, op, actor):
    db.execute("""INSERT INTO finance_refund_receipt_links
        (receipt_id,refund_id,state,payload,operation,actor,created_at)
        VALUES(?,?,?,?,?,?,?)""",(receipt_id,refund_id,state,json.dumps(payload,sort_keys=True),
                                op,actor,datetime.now(timezone.utc).isoformat()))


def save(db, receipt_id, refund_id, reason, approval, op, actor):
    if not HEX.fullmatch(op):
        raise ValueError("Operation required.")
    prior = db.execute("SELECT * FROM finance_refund_receipt_links WHERE operation=?",(op,)).fetchone()
    if prior:
        old = json.loads(prior["payload"])
        if (prior["state"] == "linked" and prior["actor"] == actor and prior["receipt_id"] == receipt_id
                and prior["refund_id"] == refund_id and old["approval"] == approval
                and any(l["id"] == prior["id"] for l in active_links(db))
                and old["data"] == context(db,receipt_id,refund_id,reason)):
            check_capacity(db,old["data"],exclude=prior["id"])
            return
        raise ValueError("Operation used or evidence changed.")
    p = preview(db,receipt_id,refund_id,reason)
    if not secrets.compare_digest(p["approval"],approval):
        raise ValueError("Evidence changed; preview again.")
    append(db,receipt_id,refund_id,"linked",p,op,actor)


def withdraw(db, target, reason, op, actor):
    reason = reason.strip()
    if not HEX.fullmatch(op) or not 1 <= len(reason) <= 500:
        raise ValueError("Withdrawal reason and operation required.")
    payload = dict(target=target,reason=reason)
    prior = db.execute("SELECT * FROM finance_refund_receipt_links WHERE operation=?",(op,)).fetchone()
    if prior:
        if prior["state"] == "withdrawn" and prior["actor"] == actor and json.loads(prior["payload"]) == payload:
            return
        raise ValueError("Operation already used.")
    row = next((l for l in active_links(db) if l["id"] == target),None)
    if row is None:
        raise ValueError("Link changed; reload.")
    append(db,row["receipt_id"],row["refund_id"],"withdrawn",payload,op,actor)


def report(db):
    result = []
    for row in active_links(db):
        saved = json.loads(row["payload"])["data"]
        current = False
        try:
            current = context(db,row["receipt_id"],row["refund_id"],saved["reason"]) == saved
            if current:
                check_capacity(db,saved,exclude=row["id"])
        except (ValueError,TypeError,KeyError):
            current = False
        result.append(dict(row=dict(row),data=saved,current=current))
    return result
