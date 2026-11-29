"""Private Smart Pots planning. No provider reads, transfers or payment instructions."""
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
from hq_creditor_cases import _amount
from hq_director_pay_planning import tables as director_tables, calculate as director_calculate
from hq_work_progress import _actor_fingerprint

MONEY = {
    "rent_target": "Monthly rent target (£)",
    "fuel_target": "Monthly fuel target (£)",
    "tax_target": "Accountant-confirmed monthly tax provision (£; leave blank if unknown)",
    "emergency_goal": "Emergency savings goal (£)",
    "emergency_monthly": "Monthly emergency contribution target (£)",
    "rent_balance": "Existing rent pot balance (£)",
    "fuel_balance": "Existing fuel pot balance (£)",
    "tax_balance": "Existing tax pot balance (£)",
    "emergency_balance": "Existing emergency pot balance (£)",
    "other_pots": "Other included or ring-fenced cash (£)",
}
DAYS = {"rent_days": "Days until rent due", "fuel_days": "Days until fuel review",
        "tax_days": "Days until tax deadline"}
ID = re.compile(r"[0-9a-f]{32}\Z")


def fields(form):
    d = {}
    for key in MONEY:
        raw = form.get(key, "").strip()
        if key == "tax_target" and not raw:
            d[key] = None
            continue
        value = _amount(raw)
        if value is None or not 0 <= value <= 1000000000:
            raise ValueError("Enter known nonnegative money amounts; only tax may be unknown.")
        d[key] = value
    for key in DAYS:
        raw = form.get(key, "")
        if not re.fullmatch(r"[0-9]{1,3}", raw) or int(raw) > 366:
            raise ValueError("Enter days between 0 and 366.")
        d[key] = int(raw)
    return d


def calculate(d, baseline, director):
    """B20:B31 workbook subset, with stricter independent cash protection.

    Baseline cash includes all accessible pots exactly once. The director
    scenario supplies the reviewed obligations and reserve; subtract existing
    earmarked balances before computing headroom. This intentionally does not
    offset obligations with earmarked cash or assume tax is known.
    """
    floor = lambda n: int(Decimal(n).to_integral_value(rounding=ROUND_FLOOR))
    pots = sum(d[k] for k in ("rent_balance", "fuel_balance", "tax_balance",
                              "emergency_balance", "other_pots"))
    if pots > max(0, baseline["cash"]):
        raise ValueError("Pot balances exceed reported total accessible cash. Review the baseline.")
    main = baseline["cash"] - pots
    director_result = director_calculate(director, baseline)
    # The two protection views overlap; take the stricter rather than sum.
    headroom = max(0, min(main - director_result["protected"],
                          director_result["forecast_headroom"] - pots))
    rent = max(0, d["rent_target"] - d["rent_balance"])
    fuel = max(0, floor(Decimal(d["fuel_target"])*d["fuel_days"]/30) - d["fuel_balance"])
    tax = None if d["tax_target"] is None else max(0, d["tax_target"] - d["tax_balance"])
    emergency = max(0, d["emergency_goal"] - d["emergency_balance"])
    trading = baseline["trading"]
    # Per hypothetical £1,000 receipts, capped by current protected
    # headroom as well as the hypothetical receipt, never actual new cash.
    available = min(100000, headroom)
    allocations = dict(rent=0, fuel=0, tax=0, emergency=0)
    if not headroom:
        reason = "Hold: protect cash"
    elif tax is None:
        reason = "Hold: tax provision unknown"
    elif trading <= 0:
        reason = "Hold: no positive trading baseline"
    else:
        reason = "Illustrative allocation only"
        for key, need in (("rent", rent), ("fuel", fuel), ("tax", tax),
                          ("emergency", d["emergency_monthly"])):
            amount = min(available, need, floor(Decimal(need)*100000/trading))
            if key == "emergency":
                amount = min(amount, emergency)
            allocations[key] = amount
            available -= amount
    return dict(pots=pots, main=main, headroom=headroom, rent_gap=rent,
                fuel_gap=fuel, tax_gap=tax, emergency_gap=emergency,
                allocations=allocations, unallocated=100000-sum(allocations.values()),
                reason=reason, bank_verified=False, verified_transfer=0,
                verified_director=0)


def tables(db):
    director_tables(db)
    db.execute("""CREATE TABLE IF NOT EXISTS hq_smart_pots_scenarios(
        revision INTEGER PRIMARY KEY, operation TEXT UNIQUE NOT NULL, actor TEXT NOT NULL,
        baseline_revision INTEGER NOT NULL, director_revision INTEGER NOT NULL,
        baseline TEXT NOT NULL, director TEXT NOT NULL, state TEXT NOT NULL,
        result TEXT NOT NULL, created_at TEXT NOT NULL)""")


def sources(db):
    base = db.execute("SELECT revision,state FROM hq_creditor_capacity_scenarios ORDER BY revision DESC LIMIT 1").fetchone()
    director = db.execute("SELECT revision,baseline_revision,state FROM hq_director_pay_scenarios ORDER BY revision DESC LIMIT 1").fetchone()
    return base, director


def read(db):
    base, director = sources(db)
    history = [dict(row) for row in db.execute("SELECT * FROM hq_smart_pots_scenarios ORDER BY revision DESC LIMIT 20")]
    for row in history:
        for key in ("baseline", "director", "state", "result"):
            row[key] = json.loads(row[key])
    return base, director, history


def save(form, actor):
    d = fields(form)
    op = form.get("operation", "")
    revisions = [form.get(k, "") for k in ("revision", "baseline_revision", "director_revision")]
    if not ID.fullmatch(op) or not all(re.fullmatch(r"[0-9]{1,18}", s) for s in revisions):
        raise ValueError("Invalid revision or operation.")
    rev, base, director_rev = map(int, revisions)
    state = json.dumps(d, sort_keys=True)
    actor = _actor_fingerprint(actor)
    if not storage_ready():
        raise RuntimeError("Persistent storage required.")
    with closing(connect()) as db, db:
        tables(db)
        db.commit()
        db.execute("BEGIN IMMEDIATE")
        old = db.execute("SELECT * FROM hq_smart_pots_scenarios WHERE operation=?", (op,)).fetchone()
        if old:
            if (old["revision"],old["baseline_revision"],old["director_revision"],old["state"],old["actor"]) != (rev+1,base,director_rev,state,actor):
                raise ValueError("Operation already used with different details.")
            return
        latest, director = sources(db)
        current = db.execute("SELECT COALESCE(MAX(revision),0) FROM hq_smart_pots_scenarios").fetchone()[0]
        if (not latest or not director or latest["revision"] != base or
            director["revision"] != director_rev or director["baseline_revision"] != base or current != rev):
            raise ValueError("Planning baseline or scenario changed. Reload and review both sources.")
        result = calculate(d, json.loads(latest["state"]), json.loads(director["state"]))
        db.execute("INSERT INTO hq_smart_pots_scenarios VALUES(?,?,?,?,?,?,?,?,?,?)",
                   (rev+1,op,actor,base,director_rev,latest["state"],director["state"],state,
                    json.dumps(result,sort_keys=True),datetime.now(timezone.utc).isoformat()))


def register(bp):
    @bp.route("/hq/finance/smart-pots", methods=["GET","POST"])
    @required
    def smart_pots_planning():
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
                return "",303,{"Location":"/hq/finance/smart-pots","Cache-Control":"no-store"}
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
                base,director,history=read(db)
        except (RuntimeError,sqlite3.Error,OSError):
            return "Persistent storage unavailable.",503,{"Cache-Control":"no-store"}
        current=history[0] if history else None
        ready=bool(base and director and director["baseline_revision"] == base["revision"])
        return render_template("hq_smart_pots.html", money=MONEY, days=DAYS,
            base=base["revision"] if base else None,
            director=director["revision"] if director else None, ready=ready,
            current=current,history=history,data=current["state"] if current else {},
            csrf=session.get("csrf",""),operation=uuid.uuid4().hex,error=error),code,{"Cache-Control":"no-store"}
