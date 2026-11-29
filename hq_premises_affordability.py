"""Private premises replacement scenario; workbook Premises Affordability B13:B26.
Owner-entered baseline, not verified bank data or authority to sign a lease.
"""
from contextlib import closing
from datetime import datetime, timezone
from decimal import Decimal, ROUND_FLOOR
import json
import re
import secrets
import sqlite3
import uuid

from flask import abort, render_template, request, session
from customer_request_store import connect, storage_ready
from hq_auth import required
from hq_creditor_capacity import _scenario_table, calculate as capacity
from hq_creditor_cases import _amount
from hq_work_progress import _actor_fingerprint

FIELDS = {
    "rent": "Proposed monthly rent (£)", "rates": "Business rates (£)",
    "energy": "Electricity / gas / heating (£)", "water": "Water (£)",
    "internet": "Internet / phone (£)", "waste": "Trade waste (£)",
    "insurance": "Premises insurance / security (£)", "other": "Maintenance / other occupancy (£)",
    "current": "Current occupancy INCLUDED in baseline operating costs (£)",
    "profit_rate": "Target profit reserve (%)", "stress_rate": "Trading receipts stress reduction (%)",
}
ID = re.compile(r"[0-9a-f]{32}\Z")


def fields(form):
    d = {}
    for key in FIELDS:
        value = _amount(form.get(key, ""))
        if value is None or not 0 <= value <= 1000000000:
            raise ValueError("Enter every amount explicitly; use zero only when known.")
        d[key] = value
    if any(d[k] > 10000 for k in ("profit_rate", "stress_rate")):
        raise ValueError("Percentages must be between zero and 100.")
    return d


def calculate(d, baseline):
    # Replacement, not additional occupancy. Never subtract more than the
    # owner explicitly confirms is already in baseline essential opex.
    if d["current"] > baseline["opex"]:
        raise ValueError("Current occupancy cannot exceed baseline operating expenditure.")
    cap = capacity(baseline)
    trading = Decimal(baseline["trading"])
    non_premises = baseline["opex"] - d["current"]
    growth = baseline["growth"] if baseline["mode"] == "conservative" else 0
    rebuild = max(Decimal(0), Decimal(baseline["reserve_target"] - baseline["cash"]) / 6)
    fixed = non_premises + cap["debt_used"] + rebuild + growth
    survival = max(Decimal(0), trading - fixed)
    sustainable = max(Decimal(0), survival - baseline["director_allowance"])
    profit = trading * d["profit_rate"] / 10000
    healthy = max(Decimal(0), sustainable - profit)
    stress_trading = trading * (10000 - d["stress_rate"]) / 10000
    stressed = max(Decimal(0), stress_trading - fixed - baseline["director_allowance"])
    utilities = sum(d[k] for k in ("rates","energy","water","internet","waste","insurance","other"))
    all_in = d["rent"] + utilities
    floor = lambda x: int(Decimal(x).to_integral_value(rounding=ROUND_FLOOR))
    # A zero ceiling with a pre-existing shortfall is not a healthy result.
    remaining = trading - fixed - all_in
    status = ("unaffordable" if remaining < 0 else "survival_only" if remaining < baseline["director_allowance"]
              else "sustainable" if remaining < baseline["director_allowance"] + profit else "healthy")
    return dict(all_in=all_in, utilities=utilities, non_premises=non_premises,
                survival=floor(survival), sustainable=floor(sustainable), healthy=floor(healthy),
                max_rent=floor(max(0, sustainable-utilities)), healthy_rent=floor(max(0, healthy-utilities)),
                stress_trading=floor(stress_trading), stressed=floor(stressed),
                stress_pass=stress_trading-fixed-baseline["director_allowance"]-all_in >= 0,
                status=status, critical=cap["critical"])


def tables(db):
    _scenario_table(db)
    db.execute("""CREATE TABLE IF NOT EXISTS hq_premises_cost_scenarios(
        revision INTEGER PRIMARY KEY, operation TEXT UNIQUE NOT NULL, actor TEXT NOT NULL,
        baseline_revision INTEGER NOT NULL, baseline TEXT NOT NULL, state TEXT NOT NULL,
        result TEXT NOT NULL, created_at TEXT NOT NULL)""")


def read(db):
    latest = db.execute("SELECT revision,state FROM hq_creditor_capacity_scenarios ORDER BY revision DESC LIMIT 1").fetchone()
    history = [dict(row) for row in db.execute("SELECT * FROM hq_premises_cost_scenarios ORDER BY revision DESC LIMIT 20")]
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
        old = db.execute("SELECT * FROM hq_premises_cost_scenarios WHERE operation=?", (op,)).fetchone()
        if old:
            if (old["revision"],old["baseline_revision"],old["state"],old["actor"]) != (rev+1,base,state,actor):
                raise ValueError("Operation already used with different details.")
            return
        latest = db.execute("SELECT revision,state FROM hq_creditor_capacity_scenarios ORDER BY revision DESC LIMIT 1").fetchone()
        current = db.execute("SELECT COALESCE(MAX(revision),0) FROM hq_premises_cost_scenarios").fetchone()[0]
        if not latest or latest["revision"] != base or current != rev:
            raise ValueError("Planning baseline or premises scenario changed. Reload before saving.")
        baseline = json.loads(latest["state"])
        result = calculate(d, baseline)
        db.execute("INSERT INTO hq_premises_cost_scenarios VALUES(?,?,?,?,?,?,?,?)",
                   (rev+1,op,actor,base,latest["state"],state,json.dumps(result,sort_keys=True),
                    datetime.now(timezone.utc).isoformat()))


def register(bp):
    @bp.route("/hq/finance/premises-affordability", methods=["GET","POST"])
    @required
    def premises_affordability():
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
                return "",303,{"Location":"/hq/finance/premises-affordability","Cache-Control":"no-store"}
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
        return render_template("hq_premises_affordability.html", fields=FIELDS,
            baseline_revision=latest["revision"] if latest else None,
            baseline_date=json.loads(latest["state"])["as_of"] if latest else None,
            current=current,history=history,data=current["state"] if current else {},
            csrf=session.get("csrf",""),operation=uuid.uuid4().hex,error=error),code,{"Cache-Control":"no-store"}
