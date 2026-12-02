"""Native month-to-date planning; manual evidence is never verified bank cash."""
import calendar
from contextlib import closing
from datetime import date, datetime
import re
import secrets
import sqlite3
from zoneinfo import ZoneInfo

from flask import abort, render_template, request, redirect, session
from customer_request_store import connect, storage_ready
from hq_auth import required


def settlement_period(db, ledger, service_matches=None):
    """Report current retained settlement evidence separately from direct receipts.

    A native settlement movement is counted once. Gross and withheld fees are
    explanatory evidence, not additional bank movements or verified revenue.
    """
    from hq_statement_evidence import (
        _statement_review, link_preview, latest_link, settlement_native_context)
    from hq_statement_native import active as active_comparisons, uk_day
    entries = [e for e in ledger["entries"]
               if any(l["category"] == "settlement" for l in e["lines"])]
    comparisons = {}
    for row in active_comparisons(db):
        comparisons.setdefault(row["native_id"], []).append(row)
    reviews = {}
    gross = fees = net = matched = 0
    unresolved = []
    for entry in entries:
        try:
            rows = comparisons.get(entry["id"], [])
            if entry["split"] or not entry["reviewed"] or len(rows) != 1:
                raise ValueError("Current unsplit reviewed settlement comparison required.")
            row = rows[0]
            batch = row["batch"]
            if batch not in reviews:
                reviews[batch] = _statement_review(db, batch)
            review = reviews[batch]
            if not review or review["statement"]["withdrawal_reason"] is not None:
                raise ValueError("Active statement required.")
            event = next((e for e in review["events"] if e["evidence_id"] == row["source"]), None)
            if not event or uk_day(event) != entry["day"]:
                raise ValueError("Statement movement or date changed.")
            source = event["transaction_id"]
            link = latest_link(db, source)
            if not link or link["state"] != "linked" or link["batch_id"] != batch:
                raise ValueError("Current payout evidence required.")
            preview = link_preview(db, batch, source, review)
            amounts = preview["amounts"]
            context = settlement_native_context(db, review, source, amounts)
            if (preview["stamp"] != link["manifest"] or not context["current"]
                    or context["native_id"] != entry["id"] or amounts["net"] != entry["amount"]):
                raise ValueError("Settlement evidence changed.")
        except (ValueError, TypeError, KeyError, OverflowError):
            unresolved.append(entry["id"])
            continue
        if service_matches is not None:
            service_matches.append((preview, amounts))
        gross += amounts["gross"]
        fees += amounts["fee"]
        net += amounts["net"]
        matched += 1
    separately_debited = [l["pence"] for e in ledger["entries"] if e["reviewed"] or e["split"]
                          for l in e["lines"] if l["category"] == "processor_fee" and l["pence"] < 0]
    return dict(count=len(entries), matched=matched, unresolved=unresolved,
                gross=gross if matched else None, withheld=fees if matched else None,
                net=net if matched else None,
                separately_debited=-sum(separately_debited) if separately_debited else None)


def selected_period(today, month=None):
    """Validate a UK calendar month; never include future movements."""
    if month is None:
        first = today.replace(day=1)
    else:
        if not isinstance(month, str) or not re.fullmatch(r"[0-9]{4}-(0[1-9]|1[0-2])", month):
            raise ValueError("Select a valid calendar month.")
        first = date.fromisoformat(month + "-01")
    if first > today:
        raise ValueError("Future months are not available.")
    last = first.replace(day=calendar.monthrange(first.year, first.month)[1])
    return first, min(last, today), last


def current_month_report(today, month=None):
    from hq_native_finance import schema
    from hq_finance_splits import tables, classification_period
    from hq_statement_native import schema as comparison_schema
    from hq_statement_evidence import link_schema
    from hq_receivable_payments import tables as receivable_tables
    from hq_receivable_exposure import exposure
    from hq_creditor_cases import _tables as creditor_tables
    from hq_creditor_exposure import exposure as creditor_exposure
    from hq_core_records import _schema as work_schema
    from hq_work_time import _tables as time_tables
    from hq_work_materials import _tables as material_tables
    from hq_work_expenses import _tables as expense_tables
    from hq_job_contribution import exposure as job_contribution
    from hq_expense_payables import expense_review, commitment_review
    from hq_job_expense_evidence import schema as expense_link_schema, coverage as expense_link_coverage, period_overlap
    from hq_material_cash_review import material_cash_review
    from hq_dated_labour_review import review as dated_labour
    from hq_material_usage_dates import tables as usage_tables, review as usage_review
    from hq_receipt_statement_links import schema as receipt_link_schema
    from hq_receipt_service_attribution import service_period, refund_period, settlement_service_period
    first, through, last = selected_period(today, month)
    start, end = first.isoformat(), last.isoformat()
    historical = first != today.replace(day=1)
    days = 0 if historical else (last - today).days + 1
    with closing(connect()) as db, db:
        schema(db)
        tables(db)
        comparison_schema(db)
        link_schema(db)
        receivable_tables(db)
        creditor_tables(db)
        work_schema(db)
        time_tables(db)
        material_tables(db)
        usage_tables(db)
        expense_tables(db)
        receipt_link_schema(db)
        expense_link_schema(db)
        db.commit()
        db.execute("BEGIN")
        plan = db.execute("SELECT target,revision FROM finance_plan WHERE id=1").fetchone()
        target = plan["target"] if plan and not historical else None
        if target is not None and (type(target) is not int or target < 0):
            raise ValueError("Invalid planning target.")
        ledger = classification_period(db, start, through.isoformat())
        service_matches = []
        settlements = settlement_period(db, ledger, service_matches)
        settlement_services = settlement_service_period(db, service_matches)
        receipt_services = service_period(db, ledger)
        refund_services = refund_period(db, ledger)
        receivables = exposure(db, today)
        creditors = creditor_exposure(db, today)
        jobs = job_contribution(db, start, through.isoformat())
        expenses = expense_review(ledger)
        expense_links = expense_link_coverage(db, ledger)
        overlap = period_overlap(db, ledger, start, through.isoformat())
        materials_cash = material_cash_review(db, ledger)
        labour_period = dated_labour(db, start, through.isoformat())
        material_period = usage_review(db, start, through.isoformat())
        if overlap['cash_total'] != expenses['total'] or (overlap['cash_linked'] or 0) != (expense_links['linked'] or 0):
            raise ValueError('Expense overlap does not reconcile to recorded cash.')
        payables = commitment_review(db, today)
        from hq_bill_allocations import active_by_bill
        allocations = active_by_bill(db)
        bills = db.execute("SELECT id,amount,due,status,archived FROM finance_bills WHERE due<=?",
                           (end,)).fetchall()
        # Current active reported instalments by actual entered payment date,
        # irrespective of the bill's due month. Never additional cash movement.
        paid_in_period = db.execute("""SELECT COUNT(*) count, SUM(amount) amount
            FROM hq_bill_allocations WHERE reversed_at IS NULL AND paid_on BETWEEN ? AND ?""",
            (start, through.isoformat())).fetchone()
    incoming = refunds = pending = ambiguous = included = 0
    for entry in ledger["entries"]:
        # A saved split is an explicit classification overlay; never add the parent.
        if not entry["reviewed"] and not entry["split"]:
            pending += 1
            continue
        lines = entry["lines"]
        if any(line["category"] in ("unclassified", "refund", "settlement")
               or (line["category"] == "customer_income" and line["pence"] <= 0)
               for line in lines):
            ambiguous += 1
            continue
        for line in lines:
            cat, amount = line["category"], line["pence"]
            if cat == "customer_income":
                incoming += amount
                included += 1
            elif cat == "customer_refund":
                if amount >= 0:
                    raise ValueError("Invalid customer refund direction.")
                refunds -= amount
                included += 1
    net = incoming - refunds if included else None
    # This is a scenario against the saved target, not actual outstanding income.
    gap = max(target-net, 0) if target is not None and net is not None and not (pending or ambiguous) else None
    daily = (gap + days - 1)//days if gap is not None else None
    planned_month = overdue = reported_paid = 0
    month_remaining = earlier_remaining = archived_remaining = 0
    archived_count = 0
    month_count = overdue_count = paid_count = 0
    for bill in bills:
        if type(bill["amount"]) is not int or bill["amount"] < 0:
            raise ValueError("Invalid commitment amount.")
        allocated = allocations.get(bill['id'], {}).get('amount', 0)
        if type(allocated) is not int or not 0 <= allocated <= bill['amount']:
            raise ValueError('Invalid supplier allocation total.')
        if allocated and bill['status'] != 'planned':
            raise ValueError('Supplier allocations conflict with legacy bill status.')
        remaining = bill['amount'] - allocated
        if bill["archived"]:
            if bill['status'] == 'planned':
                archived_remaining += remaining
                archived_count += 1
            continue
        if bill["status"] == "planned":
            if bill["due"] < start:
                overdue += bill["amount"]
                earlier_remaining += remaining
                overdue_count += 1
            else:
                planned_month += bill["amount"]
                month_remaining += remaining
                month_count += 1
        elif bill["status"] == "reported_paid" and bill["due"] >= start:
            reported_paid += bill["amount"]
            paid_count += 1
    return dict(start=start, through=through.isoformat(), end=end, days=days,
                month=start[:7], current_month=today.isoformat()[:7], historical=historical,
                target=target, revision=plan["revision"] if plan else None,
                incoming=incoming if included else None, refunds=refunds if included else None,
                net=net, gap=gap, daily=daily, pending=pending, ambiguous=ambiguous,
                entries=len(ledger["entries"]), included=included,
                planned_month=planned_month if month_count else None,
                overdue=overdue if overdue_count else None,
                reported_paid=reported_paid if paid_count else None,
                supplier_commitments=dict(month_remaining=month_remaining if month_count else None,
                    earlier_remaining=earlier_remaining if overdue_count else None,
                    archived_remaining=archived_remaining if archived_count else None,
                    reported_instalments=paid_in_period['amount'] if paid_in_period['count'] else None,
                    instalment_count=paid_in_period['count'], bank_verified=False),
                cash_movement=dict(incoming=ledger["incoming"] if ledger["entries"] else None,
                                   outgoing=ledger["outgoing"] if ledger["entries"] else None,
                                   net=ledger["incoming"]-ledger["outgoing"] if ledger["entries"] else None),
                settlements=settlements, settlement_services=settlement_services, receipt_services=receipt_services, refund_services=refund_services, receivables=receivables, creditors=creditors, jobs=jobs,
                expenses=expenses, expense_links=expense_links, expense_overlap=overlap, materials_cash=materials_cash, labour_period=labour_period, material_period=material_period, payables=payables, bank_verified=False)


def register(bp):
    @bp.get("/hq/finance/monthly-target")
    @required
    def monthly_target():
        if not storage_ready():
            abort(503)
        today = datetime.now(ZoneInfo("Europe/London")).date()
        month = request.args.get("month")
        try:
            selected_period(today, month)
        except (ValueError, OverflowError):
            abort(400)
        try:
            report = current_month_report(today, month)
        except (sqlite3.Error, OSError, ValueError, TypeError, KeyError):
            return render_template("finance_monthly_target.html", report=None), 503, {"Cache-Control":"no-store"}
        return render_template("finance_monthly_target.html", report=report, csrf=session.get("csrf"), operation=lambda:secrets.token_hex(16)), 200, {"Cache-Control":"no-store"}

    @bp.post("/hq/finance/monthly-target/material-date")
    @required
    def material_date():
        from hq_core_records import _schema, StaleWorkRecordError
        from hq_work_materials import _tables
        from hq_material_usage_dates import tables, save
        if not storage_ready():
            abort(503)
        if request.content_length is None or request.content_length>8192:
            abort(413)
        csrf,actor=session.get("csrf"),session.get("google_sub")
        if not csrf or not actor or not secrets.compare_digest(request.form.get("csrf",""),csrf):
            abort(403)
        if request.form.get("confirm")!="yes" or "used_on" not in request.form:
            abort(400)
        today=datetime.now(ZoneInfo("Europe/London")).date()
        month=request.form.get("month")
        try:
            selected_period(today,month)
            if not month:
                raise ValueError("Select a month.")
            with closing(connect()) as db, db:
                _schema(db)
                _tables(db)
                tables(db)
                db.commit()
                db.execute("BEGIN IMMEDIATE")
                save(db,request.form.get("entry"),request.form.get("operation"),
                    int(request.form.get("revision","")),request.form.get("used_on"),
                    request.form.get("reason"),actor,today)
        except (ValueError,TypeError,OverflowError,StaleWorkRecordError):
            abort(409)
        except (sqlite3.Error,OSError):
            abort(503)
        return redirect("/hq/finance/monthly-target?month="+month,303)
