"""Private staff-cost scenario, based on the workbook's 2026/27 assumptions.

Not a payroll calculator, bank verification, employment decision or commitment.
The existing affordability scenario is a shared, unverified planning baseline.
"""
from contextlib import closing
from datetime import datetime, timezone
from decimal import Decimal, ROUND_CEILING, ROUND_FLOOR
import json
import re
import secrets
import sqlite3
import uuid

from flask import abort, render_template, request, session, redirect
from customer_request_store import connect, storage_ready
from hq_auth import required
from hq_creditor_capacity import _scenario_table, calculate as capacity
from hq_creditor_cases import _amount
from hq_work_progress import _actor_fingerprint

FIELDS = {
    "pay": "Gross hourly pay (£)", "hours": "Paid hours per week",
    "weeks": "Paid weeks per year", "allowance": "Confirmed annual NI allowance available (£)",
    "pension": "Employer pension provision (%)", "other": "Other monthly costs (£)",
    "contingency": "Operational contingency (%)", "extra_hours": "Extra billable hours per week",
    "revenue": "Realised revenue per extra hour (£)", "margin": "Added sales contribution margin (%)",
    "surplus": "Protected post-hire surplus per month (£)",
}
BANDS = {"adult": ("21+", 1271), "young": ("18–20", 1085),
         "minor": ("Under 18", 800), "apprentice": ("Eligible apprentice rate and under-25 NI relief", 800)}
ID = re.compile(r"[0-9a-f]{32}\Z")


def fields(form):
    d = {}
    for k in FIELDS:
        v = _amount(form.get(k, ""))
        if v is None or v > 1000000000:
            raise ValueError("Enter all amounts explicitly; use zero only when known.")
        d[k] = v
    if not (0 < d["hours"] <= 16800 and 0 < d["weeks"] <= 5200 and 0 < d["pay"] and d["extra_hours"] <= 16800
            and all(d[k] <= 10000 for k in ("margin", "pension", "contingency"))):
        raise ValueError("Check pay, hours, weeks and percentage limits.")
    d["band"] = form.get("band", "")
    if d["band"] not in BANDS:
        raise ValueError("Choose the applicable workbook pay band.")
    return d


def calculate(d, baseline):
    # Amounts in pennies, decimal hours/weeks stored as hundredths.
    # Workbook Staff Affordability H7:H17 and B22:B29. Planning only.
    D = Decimal
    up = lambda x: int(D(x).to_integral_value(rounding=ROUND_CEILING))
    down = lambda x: int(D(x).to_integral_value(rounding=ROUND_FLOOR))
    gross = D(d["pay"]) * d["hours"] * d["weeks"] / 10000
    ni = max(D(0), gross - (500000 if d["band"] == "adult" else 5027000)) * D("0.15")
    ni_net = max(D(0), ni - d["allowance"])
    pension = max(D(0), min(gross, D(5027000)) - 624000) * d["pension"] / 10000
    core = gross + ni_net + pension + d["other"] * 12
    loaded = core * (1 + D(d["contingency"]) / 10000)
    monthly = up(loaded / 12)
    cap = capacity(baseline)
    budget = 0 if cap["critical"] else cap["free"]
    sales = D(d["extra_hours"]) / 100 * D("4.345") * d["revenue"]
    contribution = down(sales * d["margin"] / 10000)
    needed = max(0, monthly + d["surplus"] - budget)
    required_sales = 0 if not needed else (up(D(needed) * 10000 / d["margin"]) if d["margin"] else None)
    required_hours = (0 if required_sales == 0 else up(D(required_sales) * 100 / d["revenue"] / D("4.345"))
                      if required_sales is not None and d["revenue"] else None)
    return dict(gross=up(gross), ni=up(ni), ni_net=up(ni_net), pension=up(pension),
                loaded_year=up(loaded), monthly=monthly, budget=budget,
                gap=max(0, monthly-budget), sales=down(sales), contribution=contribution,
                projected=budget+contribution-monthly, required_sales=required_sales,
                required_hours=required_hours, below_band=d["pay"] < BANDS[d["band"]][1],
                critical=cap["critical"])


def tables(db):
    _scenario_table(db)
    db.execute("""CREATE TABLE IF NOT EXISTS hq_staff_cost_scenarios(
        revision INTEGER PRIMARY KEY, operation TEXT UNIQUE NOT NULL, actor TEXT NOT NULL,
        baseline_revision INTEGER NOT NULL, baseline TEXT NOT NULL, state TEXT NOT NULL,
        result TEXT NOT NULL, created_at TEXT NOT NULL)""")


def read(db):
    latest = db.execute("SELECT revision,state FROM hq_creditor_capacity_scenarios ORDER BY revision DESC LIMIT 1").fetchone()
    history = [dict(row) for row in db.execute("SELECT * FROM hq_staff_cost_scenarios ORDER BY revision DESC LIMIT 20")]
    for row in history:
        for key in ("baseline", "state", "result"):
            row[key] = json.loads(row[key])
    return latest, history


def save(form, actor):
    d = fields(form)
    op, rev, base = (form.get(k, "") for k in ("operation", "revision", "baseline_revision"))
    if not ID.fullmatch(op) or not all(re.fullmatch(r"[0-9]{1,18}", s) for s in (rev, base)):
        raise ValueError("Invalid revision or operation.")
    rev, base = int(rev), int(base)
    state = json.dumps(d, sort_keys=True)
    actor = _actor_fingerprint(actor)
    if not storage_ready():
        raise RuntimeError("Persistent storage required.")
    with closing(connect()) as db, db:
        tables(db)
        db.commit()
        db.execute("BEGIN IMMEDIATE")
        old = db.execute("SELECT * FROM hq_staff_cost_scenarios WHERE operation=?", (op,)).fetchone()
        if old:
            if (old["revision"],old["baseline_revision"],old["state"],old["actor"]) != (rev+1,base,state,actor):
                raise ValueError("Operation already used with different details.")
            return
        latest = db.execute("SELECT revision,state FROM hq_creditor_capacity_scenarios ORDER BY revision DESC LIMIT 1").fetchone()
        current = db.execute("SELECT COALESCE(MAX(revision),0) FROM hq_staff_cost_scenarios").fetchone()[0]
        if not latest or latest["revision"] != base or current != rev:
            raise ValueError("Planning baseline or staff scenario changed. Reload before saving.")
        baseline = json.loads(latest["state"])
        result = calculate(d, baseline)
        db.execute("INSERT INTO hq_staff_cost_scenarios VALUES(?,?,?,?,?,?,?,?)",
                   (rev+1,op,actor,base,latest["state"],state,json.dumps(result,sort_keys=True),
                    datetime.now(timezone.utc).isoformat()))


def register(bp):
    @bp.route("/hq/finance/staff-affordability", methods=["GET","POST"])
    @required
    def staff_affordability():
        error, code = None, 200
        if request.method == "POST":
            if request.content_length is None or request.content_length > 8192:
                abort(413)
            csrf = session.get("csrf")
            if not csrf or not secrets.compare_digest(request.form.get("csrf",""),csrf):
                abort(403)
            if request.form.get("confirm") != "yes":
                abort(400)
            try:
                save(request.form, session.get("google_sub"))
                return "",303,{"Location":"/hq/finance/staff-affordability","Cache-Control":"no-store"}
            except ValueError as exc:
                error,code=str(exc),409
            except (RuntimeError,sqlite3.Error,OSError):
                return "Persistent storage unavailable.",503,{"Cache-Control":"no-store"}
        try:
            if not storage_ready():
                raise RuntimeError()
            with closing(connect()) as db, db:
                tables(db)
                db.commit()
                db.execute("BEGIN")
                latest,history=read(db)
        except (RuntimeError,sqlite3.Error,OSError):
            return "Persistent storage unavailable.",503,{"Cache-Control":"no-store"}
        current=history[0] if history else None
        return render_template("hq_staff_affordability.html", fields=FIELDS,bands=BANDS,
            baseline_revision=latest["revision"] if latest else None,
            baseline_date=json.loads(latest["state"])["as_of"] if latest else None,
            current=current,history=history,data=current["state"] if current else {},
            csrf=session.get("csrf",""),operation=uuid.uuid4().hex,error=error),code,{"Cache-Control":"no-store"}
