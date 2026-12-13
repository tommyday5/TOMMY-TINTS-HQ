"""Read the saved job-specific basis for a private trial price; never save the offer."""
from contextlib import closing
from decimal import Decimal, InvalidOperation, ROUND_CEILING
import json
import os
import sqlite3
import time
from pathlib import Path

import requests
from flask import current_app, jsonify, request

from customer_request_store import connect
from job_profitability import profitability


def _private_floor(work_id, owner):
    path = Path(os.environ.get("HQ_DATA_DIR", "")) / "hq_jobs.sqlite3"
    if not owner or not path.is_file():
        return None
    try:
        with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
            row = db.execute("SELECT payload FROM job_material_logs WHERE owner=? AND job_key=?", (owner, work_id)).fetchone()
        if not row:
            return None
        inputs = json.loads(row[0])
        if not isinstance(inputs, dict) or not isinstance(inputs.get("lines"), list):
            return None
        margin = Decimal(str(inputs.get("minimum_margin_percent")))
        if not margin.is_finite() or not 0 <= margin < 100:
            return None
        result = profitability(inputs)
        if not result["complete_costs"] or any(inputs.get(key) is None or not str(inputs[key]).strip()
                for key in ("labour", "actual_labour_rate", "overhead", "other_costs")):
            return None
        cost = Decimal(result["total_recorded_cost"]) * 100
        floor = int((cost / (1 - margin / 100)).to_integral_value(rounding=ROUND_CEILING))
        return {"minimum_pence": floor, "cost_pence": int(cost), "margin_percent": str(margin)}
    except (InvalidOperation, TypeError, ValueError, RuntimeError, sqlite3.Error):
        return None


def _saved_guidance(record, owner, calculated_floor):
    work_id = record["id"]
    bands = {"minimum_pence": None, "recommended_pence": None, "premium_pence": None,
             "source": "native_job", "basis": "Load a Cost Library service or save hours, materials and an hourly rate for this job."}
    selected_service = None
    saved_minutes = record.get("labour_minutes") if record.get("labour_entry_count") else None
    with connect() as db:
        db.execute("BEGIN")
        tables = {row[0] for row in db.execute("""SELECT name FROM sqlite_master WHERE type='table'
            AND name IN ('hq_price_resolution_scenarios','hq_work_cost_estimates','hq_native_workshop_plans','hq_native_work_details')""")}
        estimate = db.execute("""SELECT service_snapshot,hours_hundredths,material_pence,consumables_pence
            FROM hq_work_cost_estimates WHERE work_id=? AND is_archived=0""", (work_id,)).fetchone() if "hq_work_cost_estimates" in tables else None
        plan = db.execute("""SELECT planned_minutes,planned_material_pence,planned_sale_rate_pence
            FROM hq_native_workshop_plans WHERE work_id=?""",(work_id,)).fetchone() if "hq_native_workshop_plans" in tables else None
        scenario = db.execute("""SELECT revision,work_revision,payload FROM hq_price_resolution_scenarios
            WHERE work_id=? ORDER BY revision DESC LIMIT 1""",(work_id,)).fetchone() if "hq_price_resolution_scenarios" in tables else None
        tier = db.execute("SELECT customer_tier FROM hq_native_work_details WHERE work_id=?", (work_id,)).fetchone() if "hq_native_work_details" in tables else None
    if estimate:
        selected_service = estimate["service_snapshot"]
    if plan and plan["planned_sale_rate_pence"] is not None:
        minutes, material, rate = plan["planned_minutes"], plan["planned_material_pence"], plan["planned_sale_rate_pence"]
        if minutes is not None and material is not None and rate > 0:
            used_minutes = max(minutes, saved_minutes or 0)
            scope = "Saved workshop time" if used_minutes > minutes else "Workshop plan"
            bands.update(minimum_pence=(used_minutes * rate + 30) // 60 + material,
                         basis=f"{scope} · {used_minutes // 60}h {used_minutes % 60}m at £{rate/100:.2f}/hr plus planned materials. Additional costs and travel are outside this guide.")
        elif estimate and rate > 0:
            minimum = (estimate["hours_hundredths"] * rate + 99) // 100 + estimate["material_pence"] + estimate["consumables_pence"]
            bands.update(minimum_pence=minimum, basis=f"Saved estimate for {selected_service}: labour at £{rate/100:.2f}/hr, materials and consumables. Travel is outside this guide.")
    if scenario and scenario["work_revision"] == record["revision"]:
        payload = json.loads(scenario["payload"])
        # The Price Resolution worksheet compares its commercial reference
        # (offer plus applicable travel recovery) to the saved floor/target.
        # Translate that reference to the input basis of the trial price.
        result = payload["result"]
        offset = result["anchor"] - payload["price"]
        bands.update(minimum_pence=max(0, result["floor"] - offset),
                     recommended_pence=max(0, result["preferred"] - offset),
                     basis=f"Saved Price Resolution scenario {scenario['revision']}, using its floor and preferred hourly rates."
                           + (f" Includes £{offset / 100:.2f} of separate recovery in the comparison." if offset else ""))
    if calculated_floor is not None:
        bands.update(minimum_pence=int(calculated_floor * 100), recommended_pence=None,
                     basis="Negotiation floor just calculated from your entered hours, job costs and monthly commitments.")
    # Form blanks keep missing costs distinct from known zero amounts.
    hours = minutes_basis = materials = consumables = None
    if estimate:
        hours = Decimal(estimate["hours_hundredths"]) / 100
        materials = Decimal(estimate["material_pence"]) / 100
        consumables = Decimal(estimate["consumables_pence"]) / 100
    if plan:
        if plan["planned_minutes"] is not None:
            minutes_basis = plan["planned_minutes"]
            hours = Decimal(minutes_basis) / 60
        if plan["planned_material_pence"] is not None:
            materials = Decimal(plan["planned_material_pence"]) / 100
    if saved_minutes and (hours is None or saved_minutes > hours * 60):
        minutes_basis = saved_minutes
        hours = Decimal(minutes_basis) / 60
    linked = False
    if record.get("kind") == "job" and not record.get("is_archived"):
        from hq_sheet_job_bridge import sheet_comparison_candidate
        try:
            linked = sheet_comparison_candidate(work_id)
        except (ValueError, LookupError, sqlite3.Error, OSError):
            linked = False
    return {"bands": bands, "private_floor": _private_floor(work_id, owner), "linked": linked,
            "minutes": minutes_basis if minutes_basis is not None else "",
            "hours": "" if hours is None else format(hours.quantize(Decimal(".000001")).normalize(), "f"),
            "materials": "" if materials is None else str(materials),
            "consumables": "" if consumables is None else str(consumables),
            "tier": tier["customer_tier"] if tier else None, "service": selected_service or record.get("service", "")}


def native_price_guidance(record, owner=None, calculated_floor=None):
    try:
        return _saved_guidance(record, owner, calculated_floor)
    except (ValueError, TypeError, LookupError, InvalidOperation, sqlite3.Error, OSError):
        # Optional costing history may predate the current schema. The original
        # edit and negotiation flows still work while the owner reviews it.
        bands = {"minimum_pence": None, "recommended_pence": None, "premium_pence": None,
                 "source": "native_job", "basis": "Saved pricing evidence is unavailable. Load a Cost Library service to compare."}
        if calculated_floor is not None:
            bands.update(minimum_pence=int(calculated_floor * 100), basis="Negotiation floor from the scenario just calculated.")
        return {"bands": bands, "linked": False, "private_floor": None, "minutes": "", "hours": "", "materials": "", "consumables": "",
                "tier": record.get("customer_tier"), "service": record.get("service", "")}


def register_price_guide(bp):
    from hq_auth import required
    from hq_price_guidance import combined_job_service_guidance, job_service_guidance
    from hq_sheets_live import read_workbook_with_access_token

    @bp.post("/api/hq/work/<work_id>/service-price-guide")
    @required
    def service_price_guide(work_id):
        if not request.is_json or request.content_length is None or request.content_length > 4096:
            return jsonify(error="Send the selected service and pricing inputs."), 400
        data = request.get_json(silent=True)
        if not isinstance(data, dict):
            return jsonify(error="Invalid price guide request."), 400
        from hq_core_records import read_work_record
        try:
            work = read_work_record(work_id)
        except (LookupError, ValueError):
            return jsonify(error="Job or quote unavailable."), 404
        provider = current_app.extensions["hq_sheets_connection"]()
        if not provider or provider[1] <= time.time():
            return jsonify(error="Connect Google Sheets to load the Cost Library.", connect_url="/auth/sheets/connect"), 401
        service = data.get("service")
        if service is not None and not isinstance(service, str):
            return jsonify(error="Choose a current Cost Library service."), 400
        multiple = "services" in data
        customer = work["name"] if (service or multiple) and data.get("tier") == "trade" and data.get("loyalty_percent") in (None, "") else None
        try:
            workbook = read_workbook_with_access_token(provider[0], include_price_guidance=True, trader_customer=customer)
        except (requests.RequestException, KeyError, ValueError, RuntimeError):
            return jsonify(error="Could not refresh the Cost Library. Try again."), 502
        if not service and not multiple:
            return jsonify(services=sorted(workbook["services"])), 200, {"Cache-Control": "private, no-store"}
        try:
            bands = combined_job_service_guidance(data, workbook) if multiple else job_service_guidance(data, workbook)
        except (TypeError, ValueError) as exc:
            return jsonify(error=str(exc)), 400
        return jsonify(bands=bands), 200, {"Cache-Control": "private, no-store"}
