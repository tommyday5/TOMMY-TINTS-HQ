"""Private director cash protection planning; no payroll or bank writes."""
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
    "bills": "Unpaid bills due next 14 days (£)",
    "materials": "Materials for confirmed work next 14 days (£)",
    "other": "Other unavoidable payments next 14 days, without duplication (£)",
    "annual": "Annual gross-equivalent director cash target (£)",
    "gross90": "Reviewed director cash outflows in the last 90 days (£)",
    "returned90": "Reviewed director funding returned in the same 90 days (£)",
    "buffer": "Short-term protected liquidity buffer (£)",
    "extra": "Extra commitments not included in monthly run-rate (£)",
}
ID = re.compile(r"[0-9a-f]{32}\Z")


def fields(form):
    d = {}
    for key in FIELDS:
        value = _amount(form.get(key, ""))
        if value is None or not 0 <= value <= 1000000000:
            raise ValueError("Enter every amount explicitly; use zero only when known.")
        d[key] = value
    return d


def calculate(d, baseline):
    """Model only: no bank authentication, transfer or remuneration decision.

    B10:B22 and B59:B64 subset of Director Pay Planner. Cash is the
    reported total accessible cash in the shared baseline, counted once.
    Independent bank evidence is not implied by the scenario confirmation.
    """
    cash = Decimal(baseline["cash"])
    floor = lambda x: int(Decimal(x).to_integral_value(rounding=ROUND_FLOOR))
    protected = baseline["reserve_target"] + d["bills"] + d["materials"] + d["other"]
    headroom = max(0, cash - protected) if cash > 0 else 0
    weekly_target = Decimal(d["annual"]) / 52
    retained = d["gross90"] - d["returned90"]
    monthly_retained = Decimal(retained) / 3
    monthly_target = Decimal(d["annual"]) / 12
    # Conservative debt treatment shared with the creditor model.
    debt = capacity(baseline)["debt_used"]
    growth = baseline["growth"]
    rebuild = max(Decimal(0), Decimal(baseline["reserve_target"] - cash) / 6)
    forecast = Decimal(baseline["opex"] + debt + growth) * 14 / 30
    forecast_headroom = max(0, cash - forecast - d["buffer"] - d["extra"])
    sustainable = max(0, (Decimal(baseline["trading"] - baseline["opex"] - debt - growth) - rebuild) * 12 / 52)
    # Both cash protection views constrain the model, not separate budgets.
    potential = min(headroom, forecast_headroom, sustainable, weekly_target)
    return dict(protected=protected, headroom=floor(headroom),
                weekly_target=floor(weekly_target), weekly_ceiling=floor(min(headroom, weekly_target)),
                retained90=retained, monthly_retained=floor(monthly_retained),
                monthly_target=floor(monthly_target), monthly_gap=floor(max(0, monthly_target-monthly_retained)),
                forecast=floor(forecast), forecast_headroom=floor(forecast_headroom),
                sustainable=floor(sustainable), modelled_weekly=floor(Decimal(potential) / 100)*100,
                verified_weekly=0, bank_verified=False)


def tables(db):
    _scenario_table(db)
    db.execute("""CREATE TABLE IF NOT EXISTS hq_director_pay_scenarios(
        revision INTEGER PRIMARY KEY, operation TEXT UNIQUE NOT NULL, actor TEXT NOT NULL,
        baseline_revision INTEGER NOT NULL, baseline TEXT NOT NULL, state TEXT NOT NULL,
        result TEXT NOT NULL, created_at TEXT NOT NULL)""")


def read(db):
    latest = db.execute("SELECT revision,state FROM hq_creditor_capacity_scenarios ORDER BY revision DESC LIMIT 1").fetchone()
    history = [dict(row) for row in db.execute("SELECT * FROM hq_director_pay_scenarios ORDER BY revision DESC LIMIT 20")]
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
        old = db.execute("SELECT * FROM hq_director_pay_scenarios WHERE operation=?", (op,)).fetchone()
        if old:
            if (old["revision"],old["baseline_revision"],old["state"],old["actor"]) != (rev+1,base,state,actor):
                raise ValueError("Operation already used with different details.")
            return
        latest = db.execute("SELECT revision,state FROM hq_creditor_capacity_scenarios ORDER BY revision DESC LIMIT 1").fetchone()
        current = db.execute("SELECT COALESCE(MAX(revision),0) FROM hq_director_pay_scenarios").fetchone()[0]
        if not latest or latest["revision"] != base or current != rev:
            raise ValueError("Planning baseline or director pay scenario changed. Reload before saving.")
        baseline = json.loads(latest["state"])
        result = calculate(d, baseline)
        db.execute("INSERT INTO hq_director_pay_scenarios VALUES(?,?,?,?,?,?,?,?)",
                   (rev+1,op,actor,base,latest["state"],state,json.dumps(result,sort_keys=True),
                    datetime.now(timezone.utc).isoformat()))


def register(bp):
    @bp.route("/hq/finance/director-pay", methods=["GET","POST"])
    @required
    def director_pay_planning():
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
                return "",303,{"Location":"/hq/finance/director-pay","Cache-Control":"no-store"}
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
        return render_template("hq_director_pay_planning.html", fields=FIELDS,
            baseline_revision=latest["revision"] if latest else None,
            baseline_date=json.loads(latest["state"])["as_of"] if latest else None,
            current=current,history=history,data=current["state"] if current else {},
            csrf=session.get("csrf",""),operation=uuid.uuid4().hex,error=error),code,{"Cache-Control":"no-store"}
