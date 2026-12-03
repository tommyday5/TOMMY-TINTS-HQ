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
from hq_finance_splits import active as split_active, tables as split_tables, latest as split_latest, validate_lines
from hq_core_records import _schema as work_schema
from hq_work_expenses import _tables as expense_tables
from hq_work_progress import _actor_fingerprint

URL = "/hq/finance/job-expense-evidence"
HEX = re.compile(r"[0-9a-f]{32}")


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


def context(db, expense_id, ref, reason, split_line=None):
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
    if not tx or transaction_archived(db, ref) or tx["amount"] >= 0:
        raise ValueError("Select an active native debit.")
    data = dict(expense=dict(expense), transaction=dict(tx), reason=reason)
    if split_active(db, ref):
        event = split_latest(db, ref)
        if event["revision"] != tx["revision"]:
            raise ValueError("Split revision changed; review the transaction.")
        lines = validate_lines(json.loads(event["payload"])["lines"], tx["amount"])
        if type(split_line) is not int or not 1 <= split_line <= len(lines):
            raise ValueError("Choose the exact numbered split expense line.")
        line = lines[split_line - 1]
        if (line["category"] not in EXPENSE_CATEGORIES or
                line["pence"] != -expense["allocated_cost_pence"]):
            raise ValueError("Choose a classified expense line of the exact opposite amount.")
        data.update(split_line=split_line, split_revision=event["revision"], split_value=line)
    elif (split_line is not None or not tx["reviewed"] or
            tx["category"] not in EXPENSE_CATEGORIES or
            tx["amount"] != -expense["allocated_cost_pence"]):
        raise ValueError("Select an active reviewed unsplit expense debit of the exact opposite amount.")
    return data


def digest(value):
    return hashlib.sha256(json.dumps(value,sort_keys=True,separators=(",",":")).encode()).hexdigest()


def preview(db, expense_id, ref, reason, split_line=None):
    data = context(db, expense_id, ref, reason, split_line)
    from hq_workshop_stock import purchase_conflict
    if purchase_conflict(db, ref, split_line):
        raise ValueError("Debit already linked to a stock purchase; withdraw that evidence first.")
    for link in active_links(db):
        if link["expense_id"] == expense_id:
            raise ValueError("Expense already linked. Withdraw that evidence first.")
        if link["transaction_id"] == ref:
            previous = json.loads(link["payload"])["data"]
            # Whole-debit and stale links block all reuse; current disjoint
            # split lines may each be linked to a different expense.
            if (split_line is None or previous.get("split_line") is None or
                    previous.get("split_line") == split_line or not current(db, link)):
                raise ValueError("Debit or split line already linked or stale. Withdraw that evidence first.")
    watermark = db.execute("""SELECT MAX(id) FROM finance_job_expense_links
        WHERE expense_id=? OR transaction_id=?""",(expense_id,ref)).fetchone()[0]
    return dict(data=data, approval=digest([data,watermark]))


def current(db, link):
    try:
        data = json.loads(link["payload"])["data"]
        return context(db,link["expense_id"],link["transaction_id"],data["reason"],data.get("split_line")) == data
    except (ValueError, KeyError, TypeError):
        return False


def append(db, expense_id, ref, state, payload, op, actor):
    db.execute("""INSERT INTO finance_job_expense_links
        (expense_id,transaction_id,state,payload,operation,actor,created_at)
        VALUES(?,?,?,?,?,?,?)""",(expense_id,ref,state,json.dumps(payload,sort_keys=True),
            op,actor,datetime.now(timezone.utc).isoformat()))


def save(db, expense_id, ref, reason, approval, op, actor, split_line=None):
    if not HEX.fullmatch(op):
        raise ValueError("Operation required.")
    prior = db.execute("SELECT * FROM finance_job_expense_links WHERE operation=?", (op,)).fetchone()
    if prior:
        payload = json.loads(prior["payload"])
        if (prior["state"] == "linked" and prior["actor"] == actor and
                prior["expense_id"] == expense_id and prior["transaction_id"] == ref and
                payload["approval"] == approval and payload["data"]["reason"] == reason.strip() and
                payload["data"].get("split_line") == split_line and
                any(l["id"] == prior["id"] for l in active_links(db)) and current(db,prior)):
            return
        raise ValueError("Operation already used or evidence changed.")
    proposal = preview(db,expense_id,ref,reason,split_line)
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
        linked += json.loads(row["payload"])["data"]["expense"]["allocated_cost_pence"]
        count += 1
    return dict(matched=count, stale=stale, linked=linked if count else None)


def period_overlap(db, ledger, start, through):
    """Compare current exact expense evidence on cash and completion recording bases.

    Unlinked cash is not necessarily overhead; a current link is not bank proof.
    Current allocations are not historical as-of accounting balances.
    """
    from hq_job_contribution import recorded_completion_day
    cash = {}
    for entry in ledger["entries"]:
        if not (entry["reviewed"] or entry["split"]):
            continue
        for number, line in enumerate(entry["lines"], 1):
            if line["category"] in EXPENSE_CATEGORIES and line["pence"] < 0:
                cash[(entry["id"], number if entry["split"] else None)] = (
                    line["category"], -line["pence"])
    jobs = {}
    for job in db.execute("""SELECT id,revision FROM hq_work_records
            WHERE kind='job' AND status='completed'""").fetchall():
        day = recorded_completion_day(db, job["id"], job["revision"])
        jobs[job["id"]] = ("undated" if day is None else
                           "cohort" if start <= day <= through else "outside")
    categories = {}
    for category, amount in cash.values():
        bucket = categories.setdefault(category, dict(total=0, linked=0, unmatched=0))
        bucket["total"] += amount
        bucket["unmatched"] += amount
    cash_basis = dict(cohort=0, outside=0, undated=0, not_completed=0)
    linked_cash = set()
    linked_expenses = {}
    stale_cohort = 0
    for link in active_links(db):
        data = json.loads(link["payload"])["data"]
        work_id = data["expense"]["work_id"]
        group = jobs.get(work_id, "not_completed")
        key = (link["transaction_id"], data.get("split_line"))
        if key not in cash and group != "cohort":
            continue
        if not current(db, link):
            if group == "cohort":
                stale_cohort += 1
            continue
        amount = data["expense"]["allocated_cost_pence"]
        if key in cash:
            category, cash_amount = cash[key]
            if key in linked_cash or cash_amount != amount:
                raise ValueError("Expense overlap does not conserve classified cash.")
            linked_cash.add(key)
            categories[category]["linked"] += amount
            categories[category]["unmatched"] -= amount
            cash_basis[group] += amount
        if group == "cohort":
            if link["expense_id"] in linked_expenses:
                raise ValueError("Duplicate expense overlap.")
            day = data["transaction"]["day"]
            if start <= day <= through and key not in cash:
                raise ValueError("Current period expense link lacks classified cash.")
            linked_expenses[link["expense_id"]] = (amount, "in_period" if key in cash else "outside")
    cohort = dict(jobs=sum(group == "cohort" for group in jobs.values()),
                  jobs_without_entries=0, entries=0, unknown=0, known=None,
                  linked_in_period=0, linked_outside=0, unmatched=0,
                  stale=stale_cohort)
    seen_jobs = set()
    for expense in db.execute("""SELECT e.entry_id,e.work_id,e.allocated_cost_pence
            FROM hq_work_expense_entries e JOIN hq_work_records w ON w.id=e.work_id
            WHERE e.voided_at IS NULL AND w.kind='job' AND w.status='completed'"""):
        if jobs.get(expense["work_id"]) != "cohort":
            continue
        seen_jobs.add(expense["work_id"])
        cohort["entries"] += 1
        amount = expense["allocated_cost_pence"]
        if amount is None:
            cohort["unknown"] += 1
            continue
        if type(amount) is not int or amount < 0:
            raise ValueError("Invalid allocated expense amount.")
        cohort["known"] = (cohort["known"] or 0) + amount
        match = linked_expenses.pop(expense["entry_id"], None)
        if match is None:
            cohort["unmatched"] += amount
        else:
            if match[0] != amount:
                raise ValueError("Expense allocation changed.")
            cohort["linked_" + match[1]] += amount
    cohort["jobs_without_entries"] = cohort["jobs"] - len(seen_jobs)
    if linked_expenses or (cohort["known"] is not None and cohort["known"] !=
            cohort["linked_in_period"] + cohort["linked_outside"] + cohort["unmatched"]):
        raise ValueError("Expense cohort does not conserve allocations.")
    if cohort["known"] is None:
        for key in ("linked_in_period", "linked_outside", "unmatched"):
            cohort[key] = None
    cash_total = sum(amount for _, amount in cash.values()) if cash else None
    return dict(categories=sorted(categories.items()), cash_total=cash_total,
                cash_linked=sum(cash_basis.values()) if cash else None,
                cash_unmatched=cash_total-sum(cash_basis.values()) if cash else None,
                cash_basis=cash_basis, cohort=cohort, final_profit=None)


def register(bp):
    @bp.route(URL, methods=["GET","POST"])
    @required
    def job_expense_evidence():
        from hq_native_finance import transaction_archived
        if not storage_ready():
            abort(503)
        selected_id = request.args.get("expense_id", "")
        if selected_id and not HEX.fullmatch(selected_id):
            abort(404)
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
                    raw_line = request.form.get("split_line", "")
                    if raw_line not in ("", "1", "2", "3", "4", "5"):
                        raise ValueError("Select an exact split line number.")
                    split_line = int(raw_line) if raw_line else None
                    if action == "preview":
                        proposal = preview(db,expense,ref,reason,split_line)
                    elif action == "save" and request.form.get("confirm") == "yes":
                        save(db,expense,ref,reason,request.form.get("approval",""),op,actor,split_line)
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
            links = [dict(row, current=current(db,row), operation=secrets.token_hex(16),
                split_line=json.loads(row["payload"])["data"].get("split_line")) for row in active_links(db)]
            history = [dict(row) for row in db.execute("""SELECT id,expense_id,transaction_id,
                state,payload,created_at FROM finance_job_expense_links ORDER BY id DESC LIMIT 100""")]
            selected = None
            if selected_id:
                row = db.execute("""SELECT e.entry_id,e.work_id,e.description,e.allocated_cost_pence
                    FROM hq_work_expense_entries e JOIN hq_work_records w ON w.id=e.work_id
                    WHERE e.entry_id=? AND e.voided_at IS NULL AND e.allocated_cost_pence>0 AND w.kind='job'""",
                    (selected_id,)).fetchone()
                if row is None:
                    abort(404)
                selected = dict(row)
            expenses = [dict(row) for row in db.execute("""SELECT e.entry_id,e.work_id,e.description,
                e.allocated_cost_pence FROM hq_work_expense_entries e JOIN hq_work_records w ON w.id=e.work_id
                WHERE e.voided_at IS NULL AND e.allocated_cost_pence>0 AND w.kind='job'
                ORDER BY e.created_at DESC,e.entry_id LIMIT 100""")]
            txs = []
            for row in db.execute("""SELECT id,day,description,amount,reviewed,revision,category
                FROM finance_transactions WHERE amount<0 ORDER BY day DESC,id LIMIT 100"""):
                if transaction_archived(db,row["id"]):
                    continue
                if split_active(db,row["id"]):
                    event = split_latest(db,row["id"])
                    if event["revision"] != row["revision"]:
                        continue
                    try:
                        lines = validate_lines(json.loads(event["payload"])["lines"],row["amount"])
                    except (ValueError,TypeError,KeyError):
                        continue
                    eligible = [dict(line, number=i) for i,line in enumerate(lines,1)
                                if line["category"] in EXPENSE_CATEGORIES]
                    if eligible:
                        txs.append(dict(row, expense_lines=eligible))
                elif row["reviewed"] and row["category"] in EXPENSE_CATEGORIES:
                    txs.append(dict(row, expense_lines=[]))
        return render_template("finance_job_expense_evidence.html",proposal=proposal,error=error,
            links=links,history=history,expenses=expenses,transactions=txs,selected_expense=selected,
            operation=secrets.token_hex(16)),status,{"Cache-Control":"no-store"}
