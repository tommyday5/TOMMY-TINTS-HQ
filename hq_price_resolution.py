"""Private, versioned Price Resolution scenarios; never changes the selling price.

Workbook formula subset: Price Resolution B14/E14, B15/E15 and H8.
Explicit reviewed inputs only; no default missing values or final profit claims.
"""
from contextlib import closing
from datetime import datetime, timezone
from decimal import Decimal
import json
import re
import secrets
import sqlite3

from flask import abort, redirect, render_template, request, session
from customer_request_store import connect, storage_ready
from hq_auth import required
from hq_core_records import _schema
from hq_work_progress import _actor_fingerprint

HEX = re.compile(r"[0-9a-f]{32}\Z")
NUMBER = re.compile(r"(?:0|[1-9][0-9]{0,6})(?:\.[0-9]{1,2})?\Z")
REV = re.compile(r"[0-9]{1,18}\Z")
DISPUTE_STATES = {"proposed": "Extra charge proposed", "disputed": "Extra charge disputed",
                  "closed": "Closed for review"}
FINAL_JOB_STATES = ("approved", "in_progress", "completed")
FIELDS = ("hours", "materials", "consumables", "extra", "vehicle_cost",
          "travel_time", "preferred_rate", "floor_rate", "rounding")


def tables(db):
    _schema(db)
    db.execute("""CREATE TABLE IF NOT EXISTS hq_price_resolution_scenarios (
        work_id TEXT NOT NULL REFERENCES hq_work_records(id),
        revision INTEGER NOT NULL, work_revision INTEGER NOT NULL,
        operation TEXT NOT NULL UNIQUE, actor TEXT NOT NULL,
        payload TEXT NOT NULL, occurred_at TEXT NOT NULL,
        PRIMARY KEY(work_id,revision))""")
    db.execute("""CREATE TABLE IF NOT EXISTS hq_job_extra_reviews (
        work_id TEXT NOT NULL REFERENCES hq_work_records(id),
        revision INTEGER NOT NULL, work_revision INTEGER NOT NULL,
        operation TEXT NOT NULL UNIQUE, actor TEXT NOT NULL,
        state TEXT NOT NULL CHECK(state IN ('proposed','disputed','closed')),
        agreed_pence INTEGER NOT NULL, extra_pence INTEGER NOT NULL CHECK(extra_pence>0),
        paid_reported_pence INTEGER, basis TEXT NOT NULL, occurred_at TEXT NOT NULL,
        PRIMARY KEY(work_id,revision))""")


def parse(form):
    values = {}
    for name in FIELDS:
        raw = form.get(name, "")
        if not NUMBER.fullmatch(raw):
            raise ValueError("Enter every input explicitly (including zero if applicable).")
        amount = int(Decimal(raw) * 100)
        if amount > (20000 if name == "hours" else 100000000):
            raise ValueError("Input outside supported range.")
        values[name] = amount
    if not 0 < values["floor_rate"] <= values["preferred_rate"] or not values["rounding"]:
        raise ValueError("Positive rates and rounding required; floor cannot exceed preferred rate.")
    separate = form.get("travel_separately_approved")
    if separate not in ("yes", "no"):
        raise ValueError("Confirm travel recovery treatment.")
    note = form.get("basis", "").strip()
    if not 5 <= len(note) <= 300:
        raise ValueError("Record the reviewed input basis.")
    values["travel_separately_approved"] = separate == "yes"
    values["basis"] = note
    return values


def calculate(values, price):
    """Integer pence, hundredths of hours; CEILING once at the final step."""
    if type(price) is not int or not 0 <= price <= 100000000:
        raise ValueError("A recorded selling price is required.")
    nonlabour = sum(values[k] for k in ("materials", "consumables", "extra",
                                         "vehicle_cost", "travel_time"))
    anchor = price + (0 if values["travel_separately_approved"] else values["travel_time"])
    step = values["rounding"]
    def rounded(rate):
        numerator = values["hours"] * rate + nonlabour * 100
        return ((numerator + step * 100 - 1) // (step * 100)) * step
    preferred = rounded(values["preferred_rate"])
    floor = rounded(values["floor_rate"])
    return dict(nonlabour=nonlabour, anchor=anchor, preferred=preferred, floor=floor,
                preferred_adjustment=max(0, anchor-preferred),
                floor_adjustment=max(0, anchor-floor))


def work(db, ident):
    if not HEX.fullmatch(ident):
        raise LookupError("Invalid work reference.")
    row = db.execute("""SELECT w.id,w.kind,w.revision,w.status,w.price_pence,w.service,
        COALESCE(a.is_archived,0) AS archived FROM hq_work_records w
        LEFT JOIN hq_work_archive_state a ON a.work_id=w.id WHERE w.id=?""",
        (ident,)).fetchone()
    if row is None:
        raise LookupError("Work not found.")
    return dict(row)


def history(db, ident):
    return [dict(row) | {"data": json.loads(row["payload"])}
            for row in db.execute("""SELECT * FROM hq_price_resolution_scenarios
            WHERE work_id=? ORDER BY revision DESC""", (ident,))]


def save(db, ident, form, actor):
    operation = form.get("operation", "")
    expected = form.get("revision", "")
    work_revision = form.get("work_revision", "")
    if not HEX.fullmatch(operation) or not REV.fullmatch(expected) or not REV.fullmatch(work_revision):
        raise ValueError("Exact revisions and operation required.")
    if form.get("confirm") != "yes":
        raise ValueError("Explicit scenario save required.")
    values = parse(form)
    current = work(db, ident)
    if current["archived"] or current["status"] == "cancelled" or current["revision"] != int(work_revision):
        raise ValueError("Work changed or is not active; reload.")
    result = calculate(values, current["price_pence"])
    payload = json.dumps(dict(inputs=values, result=result, price=current["price_pence"],
                              status=current["status"], formula="Price Resolution B14:E15/H8"),
                         sort_keys=True)
    latest = db.execute("SELECT MAX(revision) FROM hq_price_resolution_scenarios WHERE work_id=?",
                        (ident,)).fetchone()[0] or 0
    prior = db.execute("SELECT * FROM hq_price_resolution_scenarios WHERE operation=?",
                       (operation,)).fetchone()
    if prior:
        if (prior["work_id"] == ident and prior["actor"] == actor
                and prior["revision"] == int(expected)+1 == latest
                and prior["work_revision"] == current["revision"] and prior["payload"] == payload):
            return
        raise ValueError("Operation already used or changed.")
    if latest != int(expected):
        raise ValueError("Scenario changed; reload.")
    db.execute("INSERT INTO hq_price_resolution_scenarios VALUES (?,?,?,?,?,?,?)",
               (ident, latest+1, current["revision"], operation, actor, payload,
                datetime.now(timezone.utc).isoformat()))


def extra_history(db, ident, limit=30):
    if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='hq_job_extra_reviews'").fetchone():
        return []
    return [dict(row) for row in db.execute("""SELECT work_id,revision,work_revision,state,
        agreed_pence,extra_pence,paid_reported_pence,basis,occurred_at
        FROM hq_job_extra_reviews WHERE work_id=? ORDER BY revision DESC LIMIT ?""", (ident, limit))]


def _extra_allowed(current):
    return (current["kind"] == "job" and not current["archived"]
            and current["status"] in FINAL_JOB_STATES and current["price_pence"] is not None)


def save_extra(db, ident, form, actor):
    operation = form.get("operation", "")
    revision = form.get("extra_revision", "")
    work_revision = form.get("work_revision", "")
    if not HEX.fullmatch(operation) or not REV.fullmatch(revision) or not REV.fullmatch(work_revision):
        raise ValueError("Exact job and review revisions required. Reload and try again.")
    if form.get("confirm_extra") != "yes":
        raise ValueError("Confirm the private extra charge note before saving.")
    current = work(db, ident)
    if not _extra_allowed(current) or current["revision"] != int(work_revision):
        raise ValueError("Job has changed or is no longer eligible. Reload before recording an extra.")
    state = form.get("extra_state", "")
    if state not in DISPUTE_STATES:
        raise ValueError("Choose the status of the extra charge.")
    raw_extra, raw_paid = form.get("extra_amount", ""), form.get("paid_amount", "")
    if not NUMBER.fullmatch(raw_extra) or (raw_paid and not NUMBER.fullmatch(raw_paid)):
        raise ValueError("Enter valid pound amounts. Leave unknown payment blank.")
    extra = int(Decimal(raw_extra) * 100)
    paid = int(Decimal(raw_paid) * 100) if raw_paid else None
    if not 0 < extra <= 100000000 or (paid is not None and paid > 100000000):
        raise ValueError("Enter a positive extra amount within the supported range.")
    basis = form.get("extra_basis", "").strip()
    if not 5 <= len(basis) <= 500:
        raise ValueError("Record what was requested and the evidence or discussion behind it.")
    latest = extra_history(db, ident, limit=1)
    previous = latest[0]["revision"] if latest else 0
    if state == "closed" and not latest:
        raise ValueError("Record a proposed or disputed extra before closing the review.")
    values = (ident, int(revision)+1, current["revision"], operation, actor, state,
              current["price_pence"], extra, paid, basis)
    existing = db.execute("""SELECT work_id,revision,work_revision,operation,actor,state,
        agreed_pence,extra_pence,paid_reported_pence,basis FROM hq_job_extra_reviews WHERE operation=?""",
        (operation,)).fetchone()
    if existing:
        if tuple(existing) == values and previous == int(revision)+1:
            return
        raise ValueError("This operation has already been used. Reload the review.")
    if previous != int(revision):
        raise ValueError("Extra charge note changed; reload before saving.")
    db.execute("INSERT INTO hq_job_extra_reviews VALUES (?,?,?,?,?,?,?,?,?,?,?)",
               (*values, datetime.now(timezone.utc).isoformat()))


def register(bp):
    @bp.route("/hq/work/<ident>/price-resolution", methods=["GET", "POST"])
    @required
    def price_resolution(ident):
        if not storage_ready():
            abort(503)
        error = None
        status = 200
        try:
            with closing(connect()) as db, db:
                tables(db)
                db.commit()
                db.execute("BEGIN IMMEDIATE" if request.method == "POST" else "BEGIN")
                current = work(db, ident)
                if request.method == "POST":
                    if not request.content_length or request.content_length > 8192:
                        abort(400)
                    csrf, actor = session.get("csrf"), session.get("google_sub")
                    if not csrf or not actor or not secrets.compare_digest(request.form.get("csrf",""), csrf):
                        abort(403)
                    try:
                        if request.form.get("intent") == "extra":
                            save_extra(db, ident, request.form, _actor_fingerprint(actor))
                        else:
                            save(db, ident, request.form, _actor_fingerprint(actor))
                    except ValueError as exc:
                        error, status = str(exc), 409
                    else:
                        return redirect(request.path + ("#extra-charge" if request.form.get("intent") == "extra" else ""), code=303)
                rows = history(db, ident)
                extras = extra_history(db, ident)
        except LookupError:
            abort(404)
        except (sqlite3.Error, OSError):
            abort(503)
        latest = rows[0] if rows else None
        saved = latest["data"]["inputs"] if latest else {}
        fields = {k: format(Decimal(saved[k])/100, ".2f") if k in saved else "" for k in FIELDS}
        return render_template("hq_price_resolution.html", work=current, rows=rows,
            latest=latest, fields=fields, saved=saved, error=error,
            extras=extras, extra_states=DISPUTE_STATES, extra_allowed=_extra_allowed(current),
            csrf=session.get("csrf",""), operation=secrets.token_hex(16)), status, {"Cache-Control":"no-store"}
