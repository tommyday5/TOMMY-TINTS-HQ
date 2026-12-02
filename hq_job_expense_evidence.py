"""Private evidence cross-reference between existing job expense and cash debit.

Never creates either record or establishes bank authentication or accrual profit.
"""
from contextlib import closing
from datetime import datetime, timezone
import hashlib
import json
import re
import secrets
import sqlite3

from flask import abort, render_template, request, session
from customer_request_store import connect, storage_ready
from hq_auth import required
from hq_expense_payables import EXPENSE_CATEGORIES
from hq_finance_splits import active as split_active, tables as split_tables
from hq_core_records import _schema as work_schema
from hq_work_expenses import _tables as expense_tables
from hq_work_progress import _actor_fingerprint

URL = "/hq/finance/job-expense-evidence"
HEX = re.compile(r"[0-9a-f]{32}\\Z")


def schema(db):
    db.execute("""CREATE TABLE IF NOT EXISTS finance_job_expense_links (
        id INTEGER PRIMARY KEY, expense_id TEXT NOT NULL, transaction_id TEXT NOT NULL,
        state TEXT NOT NULL CHECK(state IN ('linked','withdrawn')),
        payload TEXT NOT NULL, operation TEXT NOT NULL UNIQUE,
        actor TEXT NOT NULL, created_at TEXT NOT NULL)""")
    db.execute("""CREATE INDEX IF NOT EXISTS job_expense_link_expense
        ON finance_job_expense_links(expense_id,id)""")
    db.execute("""CREATE INDEX IF NOT EXISTS job_expense_link_transaction
        ON finance_job_expense_links(transaction_id,id)""")


def prepare_schema(db):
    from hq_native_finance import schema as finance_schema
    finance_schema(db)
    split_tables(db)
    work_schema(db)
    expense_tables(db)
    schema(db)


def active_links(db):
    return db.execute("""SELECT l.* FROM finance_job_expense_links l
        WHERE l.state='linked' AND NOT EXISTS (
            SELECT 1 FROM finance_job_expense_links n
            WHERE n.expense_id=l.expense_id AND n.id>l.id)
        ORDER BY l.id DESC""").fetchall()


def context(db, expense_id, ref, reason):
    from hq_native_finance import transaction_archived
    reason = reason.strip()
    if not HEX.fullmatch(expense_id) or not HEX.fullmatch(ref) or not 1 <= len(reason) <= 500:
        raise ValueError("Exact expense and transaction IDs and supporting reason required.")
    expense = db.execute("""SELECT e.entry_id,e.work_id,e.description,e.expense_type,
        e.allocated_cost_pence,e.source_note,e.created_at,w.kind
        FROM hq_work_expense_entries e JOIN hq_work_records w ON w.id=e.work_id
        WHERE e.entry_id=? AND e.voided_at IS NULL""", (expense_id,)).fetchone()
    tx = db.execute("SELECT * FROM finance_transactions WHERE id=?", (ref,)).fetchone()
    if (not expense or expense["kind"] != "job" or
            type(expense["allocated_cost_pence"]) is not int or expense["allocated_cost_pence"] <= 0):
        raise ValueError("Select an active, positively priced existing job expense allocation.")
    if (not tx or transaction_archived(db, ref) or not tx["reviewed"] or
            tx["category"] not in EXPENSE_CATEGORIES or split_active(db,ref) or
            tx["amount"] != -expense["allocated_cost_pence"]):
        raise ValueError("Select an active reviewed unsplit expense debit of the exact opposite amount.")
    return dict(expense=dict(expense), transaction=dict(tx), reason=reason)


def digest(value):
    return hashlib.sha256(json.dumps(value,sort_keys=True,separators=(",",":")).encode()).hexdigest()


def preview(db, expense_id, ref, reason):
    data = context(db, expense_id, ref, reason)
    if any(l["expense_id"] == expense_id or l["transaction_id"] == ref for l in active_links(db)):
        raise ValueError("Expense or debit already linked. Withdraw that evidence first.")
    watermark = db.execute("""SELECT MAX(id) FROM finance_job_expense_links
        WHERE expense_id=? OR transaction_id=?""",(expense_id,ref)).fetchone()[0]
    return dict(data=data, approval=digest([data,watermark]))


def current(db, link):
    try:
        data = json.loads(link["payload"])["data"]
        return context(db,link["expense_id"],link["transaction_id"],data["reason"]) == data
    except (ValueError, KeyError, TypeError):
        return False


def append(db, expense_id, ref, state, payload, op, actor):
    db.execute("""INSERT INTO finance_job_expense_links
        (expense_id,transaction_id,state,payload,operation,actor,created_at)
        VALUES(?,?,?,?,?,?,?)""",(expense_id,ref,state,json.dumps(payload,sort_keys=True),
            op,actor,datetime.now(timezone.utc).isoformat()))


def save(db, expense_id, ref, reason, approval, op, actor):
    if not HEX.fullmatch(op):
        raise ValueError("Operation required.")
    prior = db.execute("SELECT * FROM finance_job_expense_links WHERE operation=?", (op,)).fetchone()
    if prior:
        payload = json.loads(prior["payload"])
        if (prior["state"] == "linked" and prior["actor"] == actor and
                prior["expense_id"] == expense_id and prior["transaction_id"] == ref and
                payload["approval"] == approval and payload["data"]["reason"] == reason.strip() and
                any(l["id"] == prior["id"] for l in active_links(db)) and current(db,prior)):
            return
        raise ValueError("Operation already used or evidence changed.")
    proposal = preview(db,expense_id,ref,reason)
    if not secrets.compare_digest(proposal["approval"],approval):
        raise ValueError("Evidence changed; preview again.")
    append(db,expense_id,ref,"linked",proposal,op,actor)


def withdraw(db, target, reason, op, actor):
    reason = reason.strip()
    if not HEX.fullmatch(op) or not 1 <= len(reason) <= 500:
        raise ValueError("Withdrawal reason and operation required.")
    payload = dict(target=target,reason=reason)
    prior = db.execute("SELECT * FROM finance_job_expense_links WHERE operation=?", (op,)).fetchone()
    if prior:
        if prior["state"] == "withdrawn" and prior["actor"] == actor and json.loads(prior["payload"]) == payload:
            return
        raise ValueError("Operation already used.")
    link = next((l for l in active_links(db) if l["id"] == target),None)
    if not link:
        raise ValueError("Link no longer active.")
    append(db,link["expense_id"],link["transaction_id"],"withdrawn",payload,op,actor)


def coverage(db, ledger):
    """Current exact links within the recorded cash period; never add to costs."""
    entries = {e["id"]:e for e in ledger["entries"]}
    count = stale = linked = 0
    for row in active_links(db):
        if row["transaction_id"] not in entries:
            continue
        if not current(db,row):
            stale += 1
            continue
        linked += -entries[row["transaction_id"]]["amount"]
        count += 1
    return dict(matched=count, stale=stale, linked=linked if count else None)


def register(bp):
    @bp.route(URL, methods=["GET","POST"])
    @required
    def job_expense_evidence():
        from hq_native_finance import transaction_archived
        if not storage_ready():
            abort(503)
        error, proposal, status = None, None, 200
        try:
            with closing(connect()) as db, db:
                prepare_schema(db)
                db.commit()
                if request.method == "POST":
                    request.max_content_length = 8192
                    csrf = session.get("csrf")
                    if not csrf or not secrets.compare_digest(csrf,request.form.get("csrf","")):
                        abort(403)
                    db.execute("BEGIN IMMEDIATE")
                    action = request.form.get("action","")
                    expense = request.form.get("expense","")
                    ref = request.form.get("transaction","")
                    reason = request.form.get("reason","")
                    op = request.form.get("operation","")
                    actor = _actor_fingerprint(session.get("google_sub",""))
                    if action == "preview":
                        proposal = preview(db,expense,ref,reason)
                    elif action == "save" and request.form.get("confirm") == "yes":
                        save(db,expense,ref,reason,request.form.get("approval",""),op,actor)
                    elif action == "withdraw" and request.form.get("confirm") == "yes":
                        raw = request.form.get("target","")
                        if not re.fullmatch(r"[0-9]{1,18}",raw):
                            raise ValueError("Select exact active link.")
                        withdraw(db,int(raw),reason,op,actor)
                    else:
                        raise ValueError("Explicit action and confirmation required.")
                else:
                    db.execute("BEGIN")
        except ValueError as exc:
            error, status = str(exc), 409
        except (sqlite3.Error,OSError,TypeError,KeyError):
            abort(503)
        with closing(connect()) as db, db:
            prepare_schema(db)
            db.commit()
            db.execute("BEGIN")
            links = [dict(row, current=current(db,row), operation=secrets.token_hex(16)) for row in active_links(db)]
            history = [dict(row) for row in db.execute("""SELECT id,expense_id,transaction_id,
                state,payload,created_at FROM finance_job_expense_links ORDER BY id DESC LIMIT 100""")]
            expenses = [dict(row) for row in db.execute("""SELECT e.entry_id,e.work_id,e.description,
                e.allocated_cost_pence FROM hq_work_expense_entries e JOIN hq_work_records w ON w.id=e.work_id
                WHERE e.voided_at IS NULL AND e.allocated_cost_pence>0 AND w.kind='job'
                ORDER BY e.created_at DESC,e.entry_id LIMIT 100""")]
            txs = [dict(row) for row in db.execute("""SELECT id,day,description,amount FROM finance_transactions
                WHERE amount<0 AND reviewed=1 ORDER BY day DESC,id LIMIT 100""")
                if not transaction_archived(db,row["id"]) and not split_active(db,row["id"])]
        return render_template("finance_job_expense_evidence.html",proposal=proposal,error=error,
            links=links,history=history,expenses=expenses,transactions=txs,
            operation=secrets.token_hex(16)),status,{"Cache-Control":"no-store"}
