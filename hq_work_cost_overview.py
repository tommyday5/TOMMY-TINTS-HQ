"""Single-transaction owner-only costing overview of canonical HQ workshop ledgers.

This is a *recorded labour + consumed materials* subtotal, not final job cost,
profit, invoice, bank settlement, inventory movement or a replacement for the
legacy job-cost log. Both ledgers and the job revision are read in one SQLite
snapshot to avoid displaying mismatched revisions. Never assume missing = 0.
"""
import json
import re
from decimal import Decimal, ROUND_HALF_UP

from customer_request_store import connect
from hq_core_records import _schema, approval_estimate_evidence
from hq_work_time import _tables as _time_tables, can_edit_time
from hq_work_materials import _tables as _material_tables
from hq_work_expenses import _tables as _expense_tables
from quote_engine import RATES

_ID = re.compile(r"[0-9a-f]{32}\Z")
_APPROVED = frozenset(("approved", "in_progress", "completed"))


def cost_overview_snapshot(work_id):
    """Read a point-in-time, non-mutating cost summary from canonical HQ storage."""
    if not isinstance(work_id, str) or _ID.fullmatch(work_id) is None:
        raise ValueError("Invalid HQ work reference")
    with connect() as db:
        _schema(db)
        _time_tables(db)
        _material_tables(db)
        _expense_tables(db)
        db.execute("BEGIN")
        work = cost_overview_in_snapshot(db, work_id)
        work["actual_time_costs"] = _actual_time_costs(db, work)
        work["original_labour_review"] = _original_labour_review(db, work)
        return work


def _original_labour_review(db, work):
    """Owner review only; never promote planning or saved time to a benchmark."""
    if (work["service"] != "Bodywork & Paint" or work["kind"] != "job"
            or work["status"] not in _APPROVED or work["is_archived"]
            or work["source_request_id"] != "HQ-" + work["id"]):
        return None
    # The extra-charge journal is financial review evidence, not approval of
    # additional labour or scope. Even a closed marker cannot clear this gate.
    # Read only the latest marker for this exact work ID; do not initialize
    # the optional store, expose its private basis, or infer absence of work.
    extra_state = None
    if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='hq_job_extra_reviews'").fetchone():
        extra = db.execute("""SELECT state FROM hq_job_extra_reviews
            WHERE work_id=? ORDER BY revision DESC LIMIT 1""", (work["id"],)).fetchone()
        if extra is not None:
            extra_state = extra["state"] if extra["state"] in ("proposed", "disputed", "closed") else "unknown"
    result = {"estimate": None, "direct_timer_verified": False,
              "extra_review_state": extra_state}
    # Only an exact, unique approval transition can establish original evidence.
    # Do not derive it from an editable cost library item or historical import.
    rows = db.execute("""SELECT id,revision,before_value,after_value,created_at
        FROM hq_work_audit WHERE work_id=? AND action='status'
        ORDER BY revision,id LIMIT 101""", (work["id"],)).fetchall()
    approvals = []
    if len(rows) > 100:
        return result
    try:
        for row in rows:
            before, after = json.loads(row["before_value"]), json.loads(row["after_value"])
            if not isinstance(before, dict) or not isinstance(after, dict):
                return result
            if after.get("status") == "approved" or "approved_labour_estimate_v1" in after:
                approvals.append((row, before, after))
    except (TypeError, ValueError):
        return result
    if len(approvals) != 1:
        return result
    row, before, after = approvals[0]
    evidence = after.get("approved_labour_estimate_v1")
    if (before.get("status") != "ready_for_review" or before.get("kind") not in ("job", "quote")
            or after.get("status") != "approved" or after.get("kind") != "job"
            or type(row["revision"]) is not int or not 0 < row["revision"] <= work["revision"]
            or not isinstance(evidence, dict)
            or any(type(evidence.get(k)) is not int for k in
                   ("source_item_revision", "estimate_revision", "hours_hundredths"))
            or evidence != approval_estimate_evidence(db, work["id"])):
        return result
    # The locked estimate row is not enough to establish its original scope
    # note. Require its exact versioned journal state, including the note;
    # never reconstruct from current Cost Library text or customer notes.
    result["estimate"] = dict(evidence, approval_revision=row["revision"])
    result["estimate_journal_verified"] = False
    result["original_estimate_note"] = None
    tables = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    if "hq_work_cost_estimate_events" in tables:
        saved = db.execute("SELECT * FROM hq_work_cost_estimates WHERE work_id=?",
                           (work["id"],)).fetchone()
        events = db.execute("""SELECT after_state,action,occurred_at
            FROM hq_work_cost_estimate_events WHERE work_id=? AND revision=? LIMIT 2""",
            (work["id"], evidence["estimate_revision"])).fetchall()
        if saved is not None and len(events) == 1:
            event = events[0]
            try:
                state = json.loads(event["after_state"])
                from datetime import datetime
                event_time = datetime.fromisoformat(event["occurred_at"])
                approval_time = datetime.fromisoformat(row["created_at"])
                journal_matches = (
                    isinstance(state, dict) and state == dict(saved)
                    and event["action"] in ("save", "restore")
                    and event["occurred_at"] == saved["updated_at"]
                    and event_time.tzinfo is not None and approval_time.tzinfo is not None
                    and event_time <= approval_time
                    and isinstance(saved["note"], str) and len(saved["note"]) <= 300
                )
            except (TypeError, ValueError, OverflowError):
                journal_matches = False
            if journal_matches:
                result["estimate_journal_verified"] = True
                result["original_estimate_note"] = saved["note"].strip() or None
    # Use the same conservative event replay as the linked historical review.
    # A completed job with intact saved sessions still does not prove that all
    # labour was captured or that separately agreed additions match the scope.
    if work["status"] == "completed":
        from hq_sheet_job_bridge import _direct_saved_timer_evidence
        tables = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        result["direct_timer_verified"] = _direct_saved_timer_evidence(db, tables, work["id"])
    return result


def _actual_time_costs(db, work):
    """Explain the effect of saved labour against the best job-specific allowance."""
    optional_tables = {row[0] for row in db.execute("""SELECT name FROM sqlite_master
        WHERE type='table' AND name IN ('hq_timer_sessions','hq_work_cost_estimates')""")}
    timer = None
    if "hq_timer_sessions" in optional_tables:
        # An open timer controls the current whole-job allowance. Without one,
        # use the latest saved session, matching the timer cockpit. A discarded
        # session or explicitly cleared allowance cannot revive an older value.
        timer = db.execute("""SELECT state,allowance_minutes FROM hq_timer_sessions
            WHERE work_id=? AND state IN ('running','paused','review','saved')
            ORDER BY CASE WHEN state='saved' THEN 1 ELSE 0 END,changed_at DESC,id DESC LIMIT 1""",
            (work["id"],)).fetchone()
    plan = work["workshop_plan_comparison"] or {}
    timer_allowance = timer["allowance_minutes"] if timer else None
    # The owner can revise a timer target during a long job. Evaluate the
    # overrun against the documented job plan first, keeping that target visible.
    expected = plan.get("planned_minutes")
    source = "Workshop plan" if expected is not None else None
    if expected is None and "hq_work_cost_estimates" in optional_tables:
        estimate = db.execute("""SELECT hours_hundredths FROM hq_work_cost_estimates
            WHERE work_id=? AND is_archived=0""", (work["id"],)).fetchone()
        if estimate:
            expected = (estimate["hours_hundredths"] * 60 + 50) // 100
            source = "Cost estimate"
    if expected is None and timer_allowance is not None:
        expected, source = timer_allowance, "Timer allowance"

    saved = work["labour_minutes"] if work["labour_entry_count"] else None
    variance = saved - expected if saved is not None and expected is not None else None
    over = max(variance, 0) if variance is not None else None
    rate = work["labour_single_rate_pence"]
    value = work["customer_cost_explanation"]
    sale_rate = value["sale_rate_pence"]
    price = work["approved_sale_price"]
    recorded = work["recorded_three_ledger_total_pence"]
    difference = margin = None
    known_cost = work["partial_known_three_ledger_pence"]
    # The partial total is useful when it already exceeds the approved price.
    # Never imply a surplus from incomplete data, or conflate historical evidence.
    known_cost_shortfall = (
        known_cost - price
        if (recorded is None and known_cost is not None and price is not None
            and known_cost > price and work["historical_cost_baseline"] is None)
        else None
    )
    if price is not None and recorded is not None and work["historical_cost_baseline"] is None:
        difference = price - recorded
        if price:
            margin = str((Decimal(difference) * 100 / price).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))
    return {
        "can_edit_time": can_edit_time(work),
        "saved_minutes": saved, "expected_minutes": expected, "expected_source": source,
        "timer_allowance_minutes": timer_allowance,
        "variance_against_timer_minutes": saved - timer_allowance
            if saved is not None and timer_allowance is not None else None,
        "variance_minutes": variance, "internal_rate_pence": rate,
        "labour_cost_pence": work["labour_recorded_total_pence"],
        "known_labour_cost_pence": work["labour_known_pence"],
        "missing_rate_count": work["labour_unknown_count"],
        "overrun_labour_cost_pence": (over * rate + 30) // 60 if over is not None and rate is not None else None,
        "overrun_sale_value_pence": (over * sale_rate + 30) // 60 if over is not None and sale_rate is not None else None,
        "labour_sale_value_pence": value["labour_value_pence"], "sale_rate_pence": sale_rate,
        "sale_rate_source": value["sale_rate_source"],
        "recorded_cost_pence": recorded, "known_cost_pence": known_cost,
        "known_cost_shortfall_pence": known_cost_shortfall,
        "approved_price_pence": price, "recorded_contribution_pence": difference,
        "recorded_margin_percent": margin,
        "open_timer_state": timer["state"] if timer and timer["state"] != "saved" else None,
    }


def _customer_sale_rate(db, work, plan):
    """Use an explicit job rate first, otherwise a trade-only valuation default."""
    saved = plan["planned_sale_rate_pence"] if plan is not None else None
    if saved is not None:  # An intentionally free hourly charge is an override.
        return saved, "saved_job"
    if work["kind"] == "job" and db.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='hq_native_work_details'").fetchone():
        tier = db.execute("SELECT customer_tier FROM hq_native_work_details WHERE work_id=?",
                          (work["id"],)).fetchone()
        # Use the booked work record, not a customer's name, current account
        # type, a default Retail view, or unaudited legacy booking notes.
        if tier is not None and tier["customer_tier"] == "trade":
            rate = (RATES["trade"] * 100).quantize(Decimal("1"), rounding=ROUND_HALF_UP)
            return int(rate), "trade_default"
    return None, None


def cost_overview_in_snapshot(db, work_id):
    """Read the same costing calculation inside the caller's read snapshot."""
    work = db.execute("""SELECT w.id,w.kind,w.status,w.revision,w.service,
        w.price_pence,w.deposit_pence,w.source_request_id,
        c.name AS customer_name,v.make,v.model,v.registration,COALESCE(a.is_archived,0) AS is_archived
        FROM hq_work_records w
        JOIN hq_customers c ON c.id=w.customer_id
        JOIN hq_vehicles v ON v.id=w.vehicle_id
        LEFT JOIN hq_work_archive_state a ON a.work_id=w.id
        WHERE w.id=?""", (work_id,)).fetchone()
    if work is None:
        raise LookupError("HQ work not found")
    time = db.execute("""SELECT COUNT(*) AS entries,
        COALESCE(SUM(minutes),0) AS minutes,
        MIN(hourly_cost_pence) AS min_rate, MAX(hourly_cost_pence) AS max_rate,
        COALESCE(SUM(CASE WHEN hourly_cost_pence IS NULL THEN 1 ELSE 0 END),0) AS unknown,
        SUM(CASE WHEN hourly_cost_pence IS NOT NULL
            THEN (minutes * hourly_cost_pence + 30)/60 END) AS known_pence
        FROM hq_work_time_entries WHERE work_id=? AND voided_at IS NULL""",
        (work_id,)).fetchone()
    materials = db.execute("""SELECT COUNT(*) AS entries,
        COALESCE(SUM(CASE WHEN actual_cost_pence IS NULL THEN 1 ELSE 0 END),0) AS unknown,
        SUM(actual_cost_pence) AS known_pence
        FROM hq_work_material_entries WHERE work_id=? AND voided_at IS NULL""",
        (work_id,)).fetchone()
    expenses = db.execute("""SELECT COUNT(*) AS entries,
        COALESCE(SUM(CASE WHEN allocated_cost_pence IS NULL THEN 1 ELSE 0 END),0) AS unknown,
        SUM(allocated_cost_pence) AS known_pence
        FROM hq_work_expense_entries WHERE work_id=? AND voided_at IS NULL""",
        (work_id,)).fetchone()

    plan = None
    if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='hq_native_workshop_plans'").fetchone():
        plan = db.execute("""SELECT planned_minutes,planned_material_pence,planned_sale_rate_pence
            FROM hq_native_workshop_plans WHERE work_id=?""", (work_id,)).fetchone()

    from hq_historical_actual_costs import baseline_snapshot
    baseline = baseline_snapshot(db, work_id)

    labour_count, material_count = time["entries"], materials["entries"]
    expense_count = expenses["entries"]
    unknown_labour, unknown_materials = time["unknown"], materials["unknown"]
    unknown_expenses = expenses["unknown"]
    labour_known = time["known_pence"]
    materials_known = materials["known_pence"]
    expenses_known = expenses["known_pence"]
    # Display independently verified *entered* amounts, but never a fictitious
    # combined complete ledger when any active cost is unknown or absent.
    known_subtotal = (
        (labour_known or 0) + (materials_known or 0)
        if labour_known is not None or materials_known is not None else None
    )
    captured_complete = (labour_count > 0 and material_count > 0
                         and unknown_labour == 0 and unknown_materials == 0)
    # This is still only the complete *recorded* triple-ledger allocation,
    # never proof that every real cost or historic log was entered.
    all_recorded = (captured_complete and expense_count > 0 and unknown_expenses == 0)
    known_three = (
        (known_subtotal or 0) + (expenses_known or 0)
        if known_subtotal is not None or expenses_known is not None else None
    )
    work_data = dict(work)
    work_data.update({
        "labour_entry_count": labour_count,
        "labour_minutes": time["minutes"],
        "labour_unknown_count": unknown_labour,
        "labour_known_pence": labour_known,
        "labour_single_rate_pence": time["min_rate"]
            if unknown_labour == 0 and time["min_rate"] == time["max_rate"] else None,
        "labour_recorded_total_pence": (labour_known or 0)
            if labour_count and unknown_labour == 0 else None,
        "material_entry_count": material_count,
        "material_unknown_count": unknown_materials,
        "material_known_pence": materials_known,
        "material_recorded_total_pence": (materials_known or 0)
            if material_count and unknown_materials == 0 else None,
        "partial_known_subtotal_pence": known_subtotal,
        "recorded_labour_material_complete": captured_complete,
        "recorded_labour_material_total_pence": known_subtotal if captured_complete else None,
        "expense_entry_count": expense_count,
        "expense_unknown_count": unknown_expenses,
        "expense_known_pence": expenses_known,
        "expense_recorded_total_pence": (expenses_known or 0)
            if expense_count and unknown_expenses == 0 else None,
        "partial_known_three_ledger_pence": known_three,
        "recorded_three_ledger_complete": all_recorded,
        "recorded_three_ledger_total_pence": known_three if all_recorded else None,
        "approved_sale_price": (work["price_pence"] if work["status"] in _APPROVED
                                and work["price_pence"] is not None else None),
        # Even a complete log is only a subset of actual total job expenses.
        "total_job_cost_pence": None,
        "final_profit_pence": None,
        "margin_percent": None,
        "payment_verified": False,
        "historical_costs_reconciled": False,
        "historical_cost_baseline": baseline,
        "missing_sources": [
            "Expenses and overhead not yet captured or verified against supplier evidence",
            "Supplier invoices, stock movements and subcontractor matching",
            "Historical Google Sheets and existing manual profitability logs",
        ],
    })
    comparison = None
    if plan is not None:
        comparison = dict(plan)
        minutes = plan["planned_minutes"]
        material = plan["planned_material_pence"]
        rate = plan["planned_sale_rate_pence"]
        sale_labour = (minutes * rate + 30) // 60 if minutes is not None and rate is not None else None
        basis = sale_labour + material if sale_labour is not None and material is not None else None
        recorded_material = work_data["material_recorded_total_pence"]
        comparison.update({
            "planned_sale_labour_pence": sale_labour,
            "pricing_basis_pence": basis,
            "price_minus_basis_pence": work["price_pence"] - basis
                if work["price_pence"] is not None and basis is not None else None,
            "saved_minutes_minus_plan": time["minutes"] - minutes
                if labour_count and minutes is not None else None,
            "recorded_material_minus_plan_pence": recorded_material - material
                if recorded_material is not None and material is not None else None,
        })
    work_data["workshop_plan_comparison"] = comparison
    # Customer Cost Explanation B13, B16 and B18:B20: the charge-out
    # value is not an internal cost. Use native active ledgers only and
    # never silently combine a historical baseline or expense allocation.
    rate, rate_source = _customer_sale_rate(db, work, plan)
    minutes = time["minutes"] if labour_count else None
    direct = work_data["material_recorded_total_pence"]
    price = work["price_pence"]
    labour_value = (minutes * rate + 30) // 60 if minutes is not None and rate is not None else None
    # Preserve the exact fractional penny until the final display rounding.
    # Negative contribution is valid; half-up rounding is symmetric.
    def rounded_ratio(numerator, denominator):
        return (1 if numerator >= 0 else -1) * ((2 * abs(numerator) + denominator) // (2 * denominator))

    value = labour_value + direct if labour_value is not None and direct is not None else None
    difference = rounded_ratio(minutes * rate + (direct - price) * 60, 60) if value is not None and price is not None else None
    contribution = price - direct if price is not None and direct is not None else None
    hourly = rounded_ratio(contribution * 60, minutes) if contribution is not None and minutes else None
    work_data["customer_cost_explanation"] = dict(
        minutes=minutes, sale_rate_pence=rate, sale_rate_source=rate_source, labour_value_pence=labour_value,
        recorded_direct_pence=direct, calculated_value_pence=value,
        difference_pence=difference, recorded_price_pence=price,
        contribution_pence=contribution, hourly_contribution_pence=hourly,
    )
    return work_data
