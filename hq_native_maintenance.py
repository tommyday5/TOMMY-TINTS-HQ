"""Canonical HQ maintenance-visit ledger; never books or records cash receipts.

Only owner-authenticated POSTs mutate the shared durable HQ SQLite database.
Google Sheets and external calendars remain read-only and untouched.
"""
import hashlib
import json
import os
import re
import secrets
import sqlite3
import uuid
from datetime import date, datetime, time, timezone
from decimal import Decimal, InvalidOperation

from flask import Blueprint, abort, current_app, redirect, render_template, request, session
from customer_request_store import connect, storage_ready
from hq_auth import required
from hq_core_records import _schema
from hq_customer_portal import active_customer

native_maintenance = Blueprint("native_maintenance", __name__)
HEX = re.compile(r"[0-9a-f]{32}\Z")
STATES = ("planned", "in_progress", "completed", "cancelled")


def _now():
    return datetime.now(timezone.utc).isoformat()


def _tables(db):
    db.execute("""CREATE TABLE IF NOT EXISTS hq_maintenance_visits (
        id TEXT PRIMARY KEY,
        operation_id TEXT NOT NULL UNIQUE,
        customer_id TEXT NOT NULL REFERENCES hq_customers(id),
        vehicle_id TEXT NOT NULL REFERENCES hq_vehicles(id),
        service TEXT NOT NULL,
        visit_day TEXT NOT NULL,
        visit_time TEXT NOT NULL,
        status TEXT NOT NULL CHECK(status IN ('planned','in_progress','completed','cancelled')),
        planned_price_pence INTEGER CHECK(planned_price_pence IS NULL OR planned_price_pence>=0),
        actual_minutes INTEGER CHECK(actual_minutes IS NULL OR actual_minutes>=0),
        internal_notes TEXT NOT NULL,
        portal_visible INTEGER NOT NULL DEFAULT 0 CHECK(portal_visible IN (0,1)),
        archived INTEGER NOT NULL DEFAULT 0 CHECK(archived IN (0,1)),
        revision INTEGER NOT NULL DEFAULT 0,
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL
    )""")
    db.execute("""CREATE UNIQUE INDEX IF NOT EXISTS hq_maintenance_active_slot
        ON hq_maintenance_visits(customer_id,vehicle_id,visit_day,visit_time)
        WHERE archived=0 AND status!='cancelled'""")
    db.execute("""CREATE TABLE IF NOT EXISTS hq_maintenance_visit_audit (
        id TEXT PRIMARY KEY,
        visit_id TEXT NOT NULL REFERENCES hq_maintenance_visits(id),
        revision INTEGER NOT NULL,
        action TEXT NOT NULL CHECK(action IN ('create','edit','archive','restore')),
        before_json TEXT NOT NULL,
        after_json TEXT NOT NULL,
        actor_fingerprint TEXT NOT NULL,
        created_at TEXT NOT NULL,
        UNIQUE(visit_id,revision)
    )""")


def _reference(value):
    if not isinstance(value, str) or not HEX.fullmatch(value):
        raise ValueError("Invalid canonical HQ reference")
    return value


def _details(form):
    if not isinstance(form, dict):
        raise ValueError("Invalid visit")
    customer_id = _reference(form.get("customer_id"))
    vehicle_id = _reference(form.get("vehicle_id"))
    service = str(form.get("service", "")).strip()
    notes = str(form.get("internal_notes", "")).strip()
    if not 1 <= len(service) <= 120 or len(notes) > 1200:
        raise ValueError("Enter a service (up to 120 characters) and notes up to 1200 characters")
    day = str(form.get("visit_day", ""))
    clock = str(form.get("visit_time", ""))
    try:
        parsed_day = date.fromisoformat(day)
        parsed_clock = time.fromisoformat(clock)
    except (TypeError, ValueError):
        raise ValueError("Enter a valid visit date and time")
    if (parsed_day.year < 2015 or parsed_day.year > 2100 or
            not re.fullmatch(r"[0-2][0-9]:[0-5][0-9]", clock) or
            parsed_clock.hour > 23):
        raise ValueError("Invalid visit date or time")
    status = form.get("status")
    if status not in STATES:
        raise ValueError("Choose a valid maintenance stage")
    raw_price = str(form.get("planned_price", "")).strip()
    if raw_price:
        try:
            money = Decimal(raw_price)
            if not money.is_finite() or money != money.quantize(Decimal("0.01")):
                raise ValueError()
            pence = int(money * 100)
        except (InvalidOperation, ValueError, OverflowError):
            raise ValueError("Planned price must be pounds and pence")
        if not 0 <= pence <= 10000000:
            raise ValueError("Planned price is outside permitted range")
    else:
        pence = None
    raw_minutes = str(form.get("actual_minutes", "")).strip()
    if raw_minutes and not re.fullmatch(r"(?:0|[1-9][0-9]{0,3})", raw_minutes):
        raise ValueError("Actual minutes must be a non-negative whole number")
    minutes = int(raw_minutes) if raw_minutes else None
    if minutes is not None and minutes > 1440:
        raise ValueError("Actual minutes cannot exceed 24 hours")
    visible = 1 if form.get("portal_visible") in (True, "1", "on") else 0
    return dict(customer_id=customer_id, vehicle_id=vehicle_id, service=service,
                visit_day=day, visit_time=clock, status=status,
                planned_price_pence=pence, actual_minutes=minutes,
                internal_notes=notes, portal_visible=visible)


def _record(row):
    return {key: row[key] for key in (
        "customer_id", "vehicle_id", "service", "visit_day", "visit_time",
        "status", "planned_price_pence", "actual_minutes", "internal_notes",
        "portal_visible", "archived")}


def _audit(db, visit_id, revision, action, before, after, actor):
    # Audit is private; never displayed in the customer-facing portal.
    db.execute("INSERT INTO hq_maintenance_visit_audit VALUES (?,?,?,?,?,?,?,?)", (
        uuid.uuid4().hex, visit_id, revision, action,
        json.dumps(before, sort_keys=True), json.dumps(after, sort_keys=True),
        hashlib.sha256(actor.encode()).hexdigest(), _now()))


def _plan_for_visit(db, plan_id):
    """Load current eligible plan; no entitlement is consumed by a provisional visit."""
    from hq_maintenance_packages import _tables as plan_tables
    from hq_maintenance_entitlements import _tables as link_tables, _count
    plan_tables(db)
    link_tables(db)
    plan = db.execute("SELECT * FROM hq_maintenance_plans WHERE id=?", (plan_id,)).fetchone()
    if not plan or plan["archived"] or plan["status"] != "active":
        raise ValueError("Choose an active, unarchived maintenance plan")
    if plan["visits_included"] is not None and _count(db, plan_id) >= plan["visits_included"]:
        raise ValueError("This maintenance plan has no remaining included visits")
    return plan


def save_visit(form, *, visit_id=None, expected_revision=None, actor="owner"):
    """Create or edit a visit with one transaction and optimistic concurrency.

    No payments, actual receipts, calendars, or existing work/jobs are affected.
    """
    if not storage_ready():
        raise ValueError("Persistent HQ storage is unavailable")
    values = _details(form)
    if not isinstance(actor, str) or not actor:
        raise ValueError("Owner identity required")
    is_new = visit_id is None
    source = None
    if form.get("source_plan_id") or form.get("source_plan_revision"):
        if not is_new:
            raise ValueError("A source plan can only be attached at creation")
        plan_id = _reference(form.get("source_plan_id"))
        raw_revision = form.get("source_plan_revision", "")
        if not isinstance(raw_revision, str) or not re.fullmatch(r"(?:0|[1-9][0-9]{0,9})", raw_revision):
            raise ValueError("Invalid maintenance plan revision")
        source = {"plan_id": plan_id, "revision": int(raw_revision)}
    if is_new:
        op = _reference(form.get("operation_id"))
    else:
        _reference(visit_id)
        if type(expected_revision) is not int or not 0 <= expected_revision < 2147483647:
            raise ValueError("Invalid visit revision")
    with connect() as db:
        db.execute("PRAGMA foreign_keys=ON")
        _schema(db)
        _tables(db)
        db.execute("BEGIN IMMEDIATE")
        if is_new:
            existing = db.execute("SELECT * FROM hq_maintenance_visits WHERE operation_id=?", (op,)).fetchone()
            if existing:
                if _record(existing) != {**values, "archived": 0}:
                    raise ValueError("Submission reference already used for different details")
                original = db.execute("""SELECT after_json FROM hq_maintenance_visit_audit
                    WHERE visit_id=? AND revision=0""", (existing["id"],)).fetchone()
                if (json.loads(original["after_json"]).get("source_plan") if original else None) != source:
                    raise ValueError("Submission reference already used for a different source plan")
                return existing["id"]
        if source:
            plan = _plan_for_visit(db, source["plan_id"])
            if plan["revision"] != source["revision"]:
                raise ValueError("Maintenance plan changed; reopen the plan before saving")
            if (any(values[key] != plan[key] for key in ("customer_id", "vehicle_id", "service"))
                    or values["planned_price_pence"] != plan["visit_price_pence"]
                    or values["status"] != "planned" or values["actual_minutes"] is not None):
                raise ValueError("Plan-derived visits must retain current plan details and start as provisional")
        customer = db.execute("SELECT id FROM hq_customers WHERE id=?", (values["customer_id"],)).fetchone()
        vehicle = db.execute("SELECT id FROM hq_vehicles WHERE id=? AND customer_id=?",
                             (values["vehicle_id"], values["customer_id"])).fetchone()
        if not customer or not vehicle:
            raise ValueError("Customer and vehicle must belong to the same native HQ record")
        now = _now()
        try:
            if is_new:
                visit_id = uuid.uuid4().hex
                after = {**values, "archived": 0}
                db.execute("""INSERT INTO hq_maintenance_visits
                    (id,operation_id,customer_id,vehicle_id,service,visit_day,
                    visit_time,status,planned_price_pence,actual_minutes,
                    internal_notes,portal_visible,archived,revision,created_at,updated_at)
                    VALUES (?,?,?,?,?,?,?,?,?,?,?,?,0,0,?,?)""",
                    (visit_id, op, values["customer_id"], values["vehicle_id"],
                     values["service"], values["visit_day"], values["visit_time"],
                     values["status"], values["planned_price_pence"],
                     values["actual_minutes"], values["internal_notes"],
                     values["portal_visible"], now, now))
                if source:
                    after["source_plan"] = source
                _audit(db, visit_id, 0, "create", {}, after, actor)
            else:
                previous = db.execute("SELECT * FROM hq_maintenance_visits WHERE id=?", (visit_id,)).fetchone()
                if not previous:
                    raise LookupError("Maintenance visit not found")
                if previous["revision"] != expected_revision:
                    raise ValueError("Visit changed; reload before saving")
                if previous["archived"]:
                    raise ValueError("Restore the archived visit before editing")
                before = _record(previous)
                after = {**values, "archived": 0}
                if before == after:
                    return visit_id
                # A linked visit must remain the same completed service for the
                # same customer/vehicle, or its allowance accounting would drift.
                from hq_maintenance_entitlements import active_link
                if active_link(db, visit_id) and (
                    any(before[key] != after[key] for key in
                        ("customer_id", "vehicle_id", "service")) or
                    after["status"] != "completed"):
                    raise ValueError("Unlink the maintenance plan before changing a completed linked visit")
                db.execute("""UPDATE hq_maintenance_visits SET customer_id=?,vehicle_id=?,
                    service=?,visit_day=?,visit_time=?,status=?,planned_price_pence=?,
                    actual_minutes=?,internal_notes=?,portal_visible=?,revision=revision+1,
                    updated_at=? WHERE id=? AND revision=? AND archived=0""",
                    (values["customer_id"], values["vehicle_id"], values["service"],
                     values["visit_day"], values["visit_time"], values["status"],
                     values["planned_price_pence"], values["actual_minutes"],
                     values["internal_notes"], values["portal_visible"], now,
                     visit_id, expected_revision))
                _audit(db, visit_id, expected_revision + 1, "edit", before, after, actor)
        except sqlite3.IntegrityError as exc:
            raise ValueError("Another active maintenance visit already uses this vehicle and time") from exc
    return visit_id


def archive_visit(visit_id, expected_revision, *, archive, actor="owner"):
    _reference(visit_id)
    if type(expected_revision) is not int or expected_revision < 0 or type(archive) is not bool:
        raise ValueError("Invalid archive revision or action")
    with connect() as db:
        db.execute("PRAGMA foreign_keys=ON")
        _schema(db)
        _tables(db)
        db.execute("BEGIN IMMEDIATE")
        row = db.execute("SELECT * FROM hq_maintenance_visits WHERE id=?", (visit_id,)).fetchone()
        if row is None:
            raise LookupError("Maintenance visit not found")
        if row["revision"] != expected_revision:
            raise ValueError("Visit changed; reload")
        if bool(row["archived"]) == archive:
            return
        before = _record(row)
        after = {**before, "archived": int(archive)}
        try:
            db.execute("UPDATE hq_maintenance_visits SET archived=?,revision=revision+1,updated_at=? WHERE id=? AND revision=?",
                       (int(archive), _now(), visit_id, expected_revision))
            _audit(db, visit_id, expected_revision + 1,
                   "archive" if archive else "restore", before, after, actor)
        except sqlite3.IntegrityError as exc:
            raise ValueError("Restore conflicts with another active visit") from exc


def visit_snapshot(visit_id):
    _reference(visit_id)
    with connect() as db:
        _schema(db)
        _tables(db)
        row = db.execute("SELECT * FROM hq_maintenance_visits WHERE id=?", (visit_id,)).fetchone()
        if row is None:
            raise LookupError("Visit not found")
        return dict(row)


def visit_index(*, customer_id="", show_archived=False):
    with connect() as db:
        _schema(db)
        _tables(db)
        sql = """SELECT m.*,c.name AS customer_name,v.make,v.model,v.registration
            FROM hq_maintenance_visits m
            JOIN hq_customers c ON c.id=m.customer_id
            JOIN hq_vehicles v ON v.id=m.vehicle_id AND v.customer_id=m.customer_id
            WHERE m.archived=?"""
        args = [int(show_archived)]
        if customer_id:
            sql += " AND m.customer_id=?"
            args.append(_reference(customer_id))
        sql += " ORDER BY m.visit_day DESC,m.visit_time DESC,m.id DESC LIMIT 150"
        return [dict(row) for row in db.execute(sql, args)]


def visit_history(visit_id):
    """Private action history (details remain in owner-only database)."""
    _reference(visit_id)
    with connect() as db:
        _schema(db)
        _tables(db)
        events = []
        for row in db.execute("""SELECT revision,action,created_at,after_json
            FROM hq_maintenance_visit_audit WHERE visit_id=?
            ORDER BY revision DESC LIMIT 100""", (visit_id,)):
            event = {key: row[key] for key in ("revision", "action", "created_at")}
            if row["revision"] == 0:
                source = json.loads(row["after_json"]).get("source_plan")
                if source:
                    event["source_plan"] = source
            events.append(event)
        return events


def _options(query="", selected=""):
    if len(query) > 80:
        raise ValueError("Search is too long")
    with connect() as db:
        _schema(db)
        if selected:
            _reference(selected)
        search = "%" + query.strip() + "%"
        customers = [dict(r) for r in db.execute("""SELECT id,name FROM hq_customers
            WHERE name LIKE ? OR id=? ORDER BY CASE WHEN id=? THEN 0 ELSE 1 END, name COLLATE NOCASE LIMIT 100""",
            (search, selected, selected))]
        vehicles = [dict(r) for r in db.execute("""SELECT id,customer_id,make,model,registration
            FROM hq_vehicles WHERE customer_id IN
            (SELECT id FROM hq_customers WHERE name LIKE ? OR id=?)
            ORDER BY CASE WHEN customer_id=? THEN 0 ELSE 1 END,make,model LIMIT 300""", (search, selected, selected))]
    return customers, vehicles


@native_maintenance.after_request
def no_cache(response):
    response.headers["Cache-Control"] = "private, no-store"
    response.headers["X-Robots-Tag"] = "noindex, nofollow"
    return response


def _owner_csrf():
    if request.content_length is None or request.content_length > 5000:
        abort(413)
    if not secrets.compare_digest(request.form.get("csrf", ""), session.get("csrf", "not-set")):
        abort(403)


@native_maintenance.get("/hq/maintenance/visits")
@required
def owner_index():
    if not storage_ready():
        abort(503)
    try:
        archived = request.args.get("archived") == "1"
        visits = visit_index(show_archived=archived)
        square_rows = None
        if not archived:
            # The existing snapshot is read-only. Keep the source records separate
            # from native visits: no matching by date, price, customer or text.
            import hq_square_bookings as square
            try:
                if square.configured():
                    square_rows = square.review_booking_occurrences(
                        square.upcoming_booking_evidence(),
                        location=os.environ.get("HQ_SQUARE_LOCATION_ID"))["bookings"]
            except (OSError, sqlite3.Error, ValueError):
                # A source snapshot failure must not hide the native ledger.
                square_rows = None
        return render_template("hq_native_maintenance.html", listing=True,
                               visits=visits, archived=archived, square_rows=square_rows)
    except (OSError, sqlite3.Error):
        current_app.logger.exception("Maintenance visits unavailable")
        abort(503)


@native_maintenance.route("/hq/maintenance/visits/new", methods=["GET", "POST"])
@required
def owner_new():
    if not storage_ready():
        abort(503)
    if request.method == "POST":
        _owner_csrf()
    values = request.form.to_dict() if request.method == "POST" else {}
    selected = values.get("customer_id", request.args.get("customer_id", ""))
    query = request.args.get("q", "")[:81]
    try:
        if request.method == "POST":
            ref = save_visit(values, actor=session.get("google_sub", "owner"))
            return redirect("/hq/maintenance/visits/" + ref + "?saved=1", code=303)
        if request.args.get("plan_id"):
            plan_id = _reference(request.args["plan_id"])
            with connect() as db:
                _schema(db)
                _tables(db)
                plan = _plan_for_visit(db, plan_id)
                values = dict(customer_id=plan["customer_id"], vehicle_id=plan["vehicle_id"],
                              service=plan["service"], visit_day=plan["next_due"],
                              planned_price="" if plan["visit_price_pence"] is None else
                              format(Decimal(plan["visit_price_pence"]) / 100, ".2f"),
                              status="planned", source_plan_id=plan_id,
                              source_plan_revision=str(plan["revision"]))
                selected = values["customer_id"]
        customers, vehicles = _options(query, selected)
        return render_template("hq_native_maintenance.html", listing=False, new=True,
                               record=None, values=values, customers=customers, vehicles=vehicles,
                               csrf=session["csrf"], operation_id=uuid.uuid4().hex,
                               query=query, error=None, states=STATES)
    except (ValueError, LookupError) as exc:
        customers, vehicles = _options("", selected if HEX.fullmatch(selected) else "")
        return render_template("hq_native_maintenance.html", listing=False, new=True,
                               record=None, values=values, customers=customers, vehicles=vehicles,
                               csrf=session["csrf"], operation_id=values.get("operation_id", uuid.uuid4().hex),
                               query=query, error=str(exc), states=STATES), 400
    except (OSError, sqlite3.Error):
        current_app.logger.exception("Maintenance visit unavailable")
        abort(503)


@native_maintenance.route("/hq/maintenance/visits/<visit_id>", methods=["GET", "POST"])
@required
def owner_edit(visit_id):
    if not storage_ready():
        abort(503)
    try:
        record = visit_snapshot(visit_id)
        if request.method == "POST":
            _owner_csrf()
            raw = request.form.get("revision", "")
            if not re.fullmatch(r"(?:0|[1-9][0-9]{0,9})", raw):
                abort(400)
            revision = int(raw)
            action = request.form.get("action", "save")
            if action in ("archive", "restore"):
                archive_visit(visit_id, revision, archive=action == "archive",
                              actor=session.get("google_sub", "owner"))
            elif action == "save":
                save_visit(request.form.to_dict(), visit_id=visit_id,
                           expected_revision=revision, actor=session.get("google_sub", "owner"))
            else:
                abort(400)
            return redirect("/hq/maintenance/visits/" + visit_id + "?saved=1", code=303)
        customers, vehicles = _options("", record["customer_id"])
        return render_template("hq_native_maintenance.html", listing=False, new=False,
                               record=record, values=record, customers=customers, vehicles=vehicles,
                               csrf=session["csrf"], states=STATES, error=None,
                               events=visit_history(visit_id))
    except (ValueError, LookupError) as exc:
        if request.method == "GET":
            abort(404)
        record = visit_snapshot(visit_id)
        customers, vehicles = _options("", record["customer_id"])
        return render_template("hq_native_maintenance.html", listing=False, new=False,
                               record=record, values=request.form.to_dict(),
                               customers=customers, vehicles=vehicles, csrf=session["csrf"],
                               states=STATES, error=str(exc), events=visit_history(visit_id)), 409
    except (OSError, sqlite3.Error):
        current_app.logger.exception("Maintenance visit unavailable")
        abort(503)


@native_maintenance.get("/customer/maintenance")
def customer_index():
    customer_id = active_customer()
    if not customer_id:
        return redirect("/customer/login")
    try:
        with connect() as db:
            _schema(db)
            _tables(db)
            rows = [dict(row) for row in db.execute("""SELECT m.id,m.service,m.visit_day,
                m.visit_time,m.status,v.make,v.model,v.registration
                FROM hq_maintenance_visits m JOIN hq_vehicles v
                ON v.id=m.vehicle_id AND v.customer_id=m.customer_id
                WHERE m.customer_id=? AND m.portal_visible=1 AND m.archived=0
                ORDER BY m.visit_day DESC,m.id DESC LIMIT 100""", (customer_id,))]
        return render_template("customer_maintenance.html", visits=rows)
    except (OSError, sqlite3.Error):
        current_app.logger.exception("Customer maintenance unavailable")
        abort(503)


# Customer change requests for provisional native maintenance visits. This does
# not alter a confirmed booking, a provider calendar, a package or a payment.
def _reschedule_tables(db):
    _tables(db)
    db.execute("""CREATE TABLE IF NOT EXISTS hq_maintenance_reschedule_requests (
        id TEXT PRIMARY KEY,
        operation_id TEXT NOT NULL UNIQUE,
        visit_id TEXT NOT NULL REFERENCES hq_maintenance_visits(id),
        customer_id TEXT NOT NULL REFERENCES hq_customers(id),
        visit_revision INTEGER NOT NULL,
        original_day TEXT NOT NULL,
        original_time TEXT NOT NULL,
        requested_day TEXT NOT NULL,
        requested_time TEXT NOT NULL,
        status TEXT NOT NULL CHECK(status IN ('pending','approved','declined','withdrawn')),
        created_at TEXT NOT NULL,
        decided_at TEXT,
        decision_actor_fingerprint TEXT
    )""")
    db.execute("""CREATE UNIQUE INDEX IF NOT EXISTS hq_maintenance_reschedule_pending
        ON hq_maintenance_reschedule_requests(visit_id) WHERE status='pending'""")


def _uk_today():
    from zoneinfo import ZoneInfo
    return datetime.now(ZoneInfo("Europe/London")).date()


def _reschedule_slot(day, clock):
    if not isinstance(day, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", day):
        raise ValueError("Choose a valid date")
    try:
        parsed = date.fromisoformat(day)
        time.fromisoformat(clock)
    except (TypeError, ValueError):
        raise ValueError("Choose a valid date and time")
    if not re.fullmatch(r"(?:[01][0-9]|2[0-3]):[0-5][0-9]", clock):
        raise ValueError("Choose a valid time")
    if not _uk_today() <= parsed <= date(2100, 12, 31):
        raise ValueError("Choose a date from today onwards")
    return day, clock


def _reschedule_revision(raw):
    if not isinstance(raw, str) or not re.fullmatch(r"(?:0|[1-9][0-9]{0,9})", raw):
        raise ValueError("Reload the visit before requesting a change")
    revision = int(raw)
    if revision >= 2147483647:
        raise ValueError("Invalid visit revision")
    return revision


def submit_reschedule(customer_id, visit_id, revision, day, clock, operation_id):
    if not storage_ready():
        raise OSError("Persistent HQ storage unavailable")
    for ref in (customer_id, visit_id, operation_id):
        _reference(ref)
    day, clock = _reschedule_slot(day, clock)
    with connect() as db:
        db.execute("PRAGMA foreign_keys=ON")
        _schema(db)
        _reschedule_tables(db)
        db.execute("BEGIN IMMEDIATE")
        retry = db.execute("SELECT * FROM hq_maintenance_reschedule_requests WHERE operation_id=?",
                           (operation_id,)).fetchone()
        if retry:
            if (retry["customer_id"], retry["visit_id"], retry["visit_revision"],
                retry["requested_day"], retry["requested_time"]) != (
                    customer_id, visit_id, revision, day, clock):
                raise ValueError("Submission reference already used")
            return retry["id"]
        visit = db.execute("""SELECT * FROM hq_maintenance_visits
            WHERE id=? AND customer_id=? AND portal_visible=1 AND archived=0""",
                           (visit_id, customer_id)).fetchone()
        if not visit:
            raise LookupError("Visit not found")
        if (visit["status"] != "planned" or visit["revision"] != revision or
                visit["visit_day"] < _uk_today().isoformat()):
            raise ValueError("This planned visit changed or is no longer eligible; reload")
        if (visit["visit_day"], visit["visit_time"]) == (day, clock):
            raise ValueError("Choose a different date or time")
        if db.execute("""SELECT 1 FROM hq_maintenance_reschedule_requests
                WHERE visit_id=? AND status='pending'""", (visit_id,)).fetchone():
            raise ValueError("A change request is already awaiting review")
        ref = uuid.uuid4().hex
        db.execute("""INSERT INTO hq_maintenance_reschedule_requests
            (id,operation_id,visit_id,customer_id,visit_revision,original_day,
             original_time,requested_day,requested_time,status,created_at)
            VALUES (?,?,?,?,?,?,?,?,?,'pending',?)""",
            (ref, operation_id, visit_id, customer_id, revision, visit["visit_day"],
             visit["visit_time"], day, clock, _now()))
        return ref


def decide_reschedule(ref, decision, *, actor, customer_id=None):
    if not storage_ready():
        raise OSError("Persistent HQ storage unavailable")
    _reference(ref)
    if customer_id is not None:
        _reference(customer_id)
        if decision != "withdrawn":
            raise ValueError("Invalid customer action")
    elif decision not in ("approved", "declined"):
        raise ValueError("Invalid owner action")
    if not isinstance(actor, str) or not actor:
        raise ValueError("Actor required")
    with connect() as db:
        db.execute("PRAGMA foreign_keys=ON")
        _schema(db)
        _reschedule_tables(db)
        db.execute("BEGIN IMMEDIATE")
        row = db.execute("SELECT * FROM hq_maintenance_reschedule_requests WHERE id=?",
                         (ref,)).fetchone()
        if not row or (customer_id is not None and row["customer_id"] != customer_id):
            raise LookupError("Request not found")
        if row["status"] == decision:
            return  # exact replay never changes the visit again
        if row["status"] != "pending":
            raise ValueError("Request has already been decided")
        if decision == "approved":
            day, clock = _reschedule_slot(row["requested_day"], row["requested_time"])
            visit = db.execute("SELECT * FROM hq_maintenance_visits WHERE id=?",
                               (row["visit_id"],)).fetchone()
            if (not visit or visit["customer_id"] != row["customer_id"] or
                    visit["archived"] or not visit["portal_visible"] or
                    visit["status"] != "planned" or visit["revision"] != row["visit_revision"] or
                    visit["visit_day"] < _uk_today().isoformat() or
                    (visit["visit_day"], visit["visit_time"]) !=
                    (row["original_day"], row["original_time"])):
                raise ValueError("Visit changed; decline this request and ask for a fresh one")
            if db.execute("""SELECT 1 FROM hq_maintenance_visits
                WHERE id!=? AND archived=0 AND status!='cancelled'
                AND visit_day=? AND visit_time=?""", (visit["id"], day, clock)).fetchone():
                raise ValueError("Another native visit already uses this start time")
            before = _record(visit)
            after = {**before, "visit_day": day, "visit_time": clock}
            changed = db.execute("""UPDATE hq_maintenance_visits
                SET visit_day=?,visit_time=?,revision=revision+1,updated_at=?
                WHERE id=? AND revision=?""",
                (day, clock, _now(), visit["id"], visit["revision"]))
            if changed.rowcount != 1:
                raise ValueError("Visit changed; reload")
            _audit(db, visit["id"], visit["revision"] + 1, "edit", before, after, actor)
        db.execute("""UPDATE hq_maintenance_reschedule_requests
            SET status=?,decided_at=?,decision_actor_fingerprint=? WHERE id=? AND status='pending'""",
            (decision, _now(), hashlib.sha256(actor.encode("utf-8")).hexdigest(), ref))


def _reschedule_page(customer_id=None, error=None, status=200):
    if not storage_ready():
        abort(503)
    try:
        with connect() as db:
            _schema(db)
            _reschedule_tables(db)
            db.execute("BEGIN")
            if customer_id is None:
                visits = []
                rows = db.execute("""SELECT r.*, c.name AS customer_name,
                    v.revision AS current_revision, v.status AS current_status,
                    v.archived AS current_archived, v.portal_visible AS current_visible,
                    v.customer_id AS current_customer
                    FROM hq_maintenance_reschedule_requests r
                    JOIN hq_customers c ON c.id=r.customer_id
                    JOIN hq_maintenance_visits v ON v.id=r.visit_id
                    ORDER BY CASE WHEN r.status='pending' THEN 0 ELSE 1 END,
                    r.created_at DESC,r.id DESC LIMIT 201""").fetchall()
            else:
                visits = [dict(r) for r in db.execute("""SELECT v.id,v.revision,v.visit_day,
                    v.visit_time,v.service FROM hq_maintenance_visits v
                    WHERE v.customer_id=? AND v.portal_visible=1 AND v.archived=0
                    AND v.status='planned' AND v.visit_day>=?
                    AND NOT EXISTS (SELECT 1 FROM hq_maintenance_reschedule_requests r
                        WHERE r.visit_id=v.id AND r.status='pending')
                    ORDER BY v.visit_day,v.visit_time,v.id LIMIT 150""",
                    (customer_id, _uk_today().isoformat()))]
                rows = db.execute("""SELECT id,original_day,original_time,requested_day,
                    requested_time,status,created_at,decided_at
                    FROM hq_maintenance_reschedule_requests WHERE customer_id=?
                    ORDER BY CASE WHEN status='pending' THEN 0 ELSE 1 END,
                    created_at DESC,id DESC LIMIT 201""", (customer_id,)).fetchall()
            items = [dict(r) for r in rows[:200]]
        return render_template("hq_maintenance_reschedule.html",
            owner=customer_id is None, visits=visits, items=items,
            truncated=len(rows)>200, operations={v["id"]:uuid.uuid4().hex for v in visits},
            csrf=session["csrf" if customer_id is None else "customer_portal_csrf"],
            today=_uk_today().isoformat(), error=error,
            saved=request.args.get("saved")=="1"), status
    except (sqlite3.Error, OSError):
        current_app.logger.exception("Maintenance change requests unavailable")
        abort(503)


@native_maintenance.route("/customer/maintenance/reschedule", methods=["GET", "POST"])
def customer_reschedule():
    customer_id = active_customer()
    if not customer_id:
        return redirect("/customer/login")
    if request.method == "POST":
        if request.content_length is None or request.content_length > 2500:
            abort(413)
        token = session.get("customer_portal_csrf")
        if not token or not secrets.compare_digest(request.form.get("csrf", ""), token):
            abort(403)
        try:
            action = request.form.get("action")
            if action == "request":
                submit_reschedule(customer_id, request.form.get("visit_id"),
                    _reschedule_revision(request.form.get("revision")),
                    request.form.get("date"), request.form.get("time"),
                    request.form.get("operation_id"))
            elif action == "withdraw":
                decide_reschedule(request.form.get("request_id"), "withdrawn",
                                  actor=customer_id, customer_id=customer_id)
            else:
                abort(400)
        except LookupError:
            abort(404)
        except ValueError as exc:
            return _reschedule_page(customer_id, str(exc), 409)
        except (sqlite3.Error, OSError):
            abort(503)
        return redirect("/customer/maintenance/reschedule?saved=1", code=303)
    return _reschedule_page(customer_id)


@native_maintenance.route("/hq/maintenance/reschedule", methods=["GET", "POST"])
@required
def owner_reschedule():
    if request.method == "POST":
        _owner_csrf()
        try:
            if request.form.get("confirm") != "yes":
                raise ValueError("Confirm the requested decision")
            decide_reschedule(request.form.get("request_id"), request.form.get("decision"),
                              actor=session.get("google_sub", "owner"))
        except LookupError:
            abort(404)
        except ValueError as exc:
            return _reschedule_page(error=str(exc), status=409)
        except (sqlite3.Error, OSError):
            abort(503)
        return redirect("/hq/maintenance/reschedule?saved=1", code=303)
    return _reschedule_page()
