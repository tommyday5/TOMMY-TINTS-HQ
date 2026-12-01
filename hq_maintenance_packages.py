"""Native, owner-editable maintenance plans. No historic Sheets import or bookings.

Plans describe agreed service cadence and indicative next-due dates. A planned
price is not an invoice or a verified receipt. Calendar/Square stay untouched.
"""
import calendar
import hashlib
import json
import re
import secrets
import sqlite3
import uuid
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from zoneinfo import ZoneInfo

from flask import Blueprint, abort, current_app, redirect, render_template, request, session
from customer_request_store import connect, storage_ready
from hq_auth import required
from hq_core_records import _schema
from hq_customer_portal import active_customer
from hq_native_maintenance import _options
from hq_maintenance_entitlements import (
    _tables as entitlement_tables, _count as linked_count, usage as entitlement_usage,
    candidates as entitlement_candidates, plan_links, history as entitlement_history,
    change_link,
)

maintenance_plans = Blueprint("maintenance_plans", __name__)
HEX = re.compile(r"[0-9a-f]{32}\Z")
FREQUENCIES = ("weekly", "fortnightly", "four_weekly", "monthly", "on_request")
STATUSES = ("active", "paused", "ended")
FIELDS = ("customer_id", "vehicle_id", "plan_name", "service", "frequency",
          "next_due", "status", "visit_price_pence", "visits_included",
          "internal_notes", "portal_visible", "archived")


def _now():
    return datetime.now(timezone.utc).isoformat()


def _ref(value):
    if not isinstance(value, str) or not HEX.fullmatch(value):
        raise ValueError("Invalid canonical HQ reference")
    return value


def _tables(db):
    db.execute("""CREATE TABLE IF NOT EXISTS hq_maintenance_plans (
        id TEXT PRIMARY KEY,
        operation_id TEXT NOT NULL UNIQUE,
        customer_id TEXT NOT NULL REFERENCES hq_customers(id),
        vehicle_id TEXT NOT NULL REFERENCES hq_vehicles(id),
        plan_name TEXT NOT NULL,
        service TEXT NOT NULL,
        frequency TEXT NOT NULL CHECK(frequency IN
            ('weekly','fortnightly','four_weekly','monthly','on_request')),
        next_due TEXT NOT NULL,
        status TEXT NOT NULL CHECK(status IN ('active','paused','ended')),
        visit_price_pence INTEGER CHECK(visit_price_pence IS NULL OR visit_price_pence>=0),
        visits_included INTEGER CHECK(visits_included IS NULL OR visits_included BETWEEN 1 AND 1000),
        internal_notes TEXT NOT NULL,
        portal_visible INTEGER NOT NULL DEFAULT 0 CHECK(portal_visible IN (0,1)),
        archived INTEGER NOT NULL DEFAULT 0 CHECK(archived IN (0,1)),
        revision INTEGER NOT NULL DEFAULT 0,
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL
    )""")
    db.execute("""CREATE UNIQUE INDEX IF NOT EXISTS hq_maintenance_plan_active_identity
        ON hq_maintenance_plans(customer_id,vehicle_id,service COLLATE NOCASE)
        WHERE archived=0 AND status!='ended'""")
    db.execute("""CREATE TABLE IF NOT EXISTS hq_maintenance_plan_audit (
        id TEXT PRIMARY KEY,
        plan_id TEXT NOT NULL REFERENCES hq_maintenance_plans(id),
        revision INTEGER NOT NULL,
        action TEXT NOT NULL CHECK(action IN ('create','edit','archive','restore')),
        before_json TEXT NOT NULL,
        after_json TEXT NOT NULL,
        actor_fingerprint TEXT NOT NULL,
        created_at TEXT NOT NULL,
        UNIQUE(plan_id,revision)
    )""")


def _details(form):
    if not isinstance(form, dict):
        raise ValueError("Invalid plan")
    customer_id = _ref(form.get("customer_id"))
    vehicle_id = _ref(form.get("vehicle_id"))
    name = str(form.get("plan_name", "")).strip()
    service = str(form.get("service", "")).strip()
    notes = str(form.get("internal_notes", "")).strip()
    if not 1 <= len(name) <= 100 or not 1 <= len(service) <= 120:
        raise ValueError("Enter a plan name and maintenance service")
    if len(notes) > 1200:
        raise ValueError("Private notes must be at most 1200 characters")
    frequency = form.get("frequency")
    status = form.get("status")
    if frequency not in FREQUENCIES or status not in STATUSES:
        raise ValueError("Select a valid frequency and status")
    due = str(form.get("next_due", "")).strip()
    if due:
        try:
            parsed = date.fromisoformat(due)
        except (TypeError, ValueError):
            raise ValueError("Next due must be a valid calendar date")
        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", due) or not 2015 <= parsed.year <= 2100:
            raise ValueError("Next due must be a valid ISO date")
    raw_price = str(form.get("visit_price", "")).strip()
    if raw_price:
        try:
            amount = Decimal(raw_price)
            if not amount.is_finite() or amount != amount.quantize(Decimal("0.01")):
                raise ValueError()
            pence = int(amount * 100)
        except (InvalidOperation, ValueError, OverflowError):
            raise ValueError("Enter a valid pounds-and-pence price")
        if not 0 <= pence <= 10000000:
            raise ValueError("Visit price is outside the permitted range")
    else:
        pence = None
    raw_count = str(form.get("visits_included", "")).strip()
    if raw_count and not re.fullmatch(r"[1-9][0-9]{0,3}", raw_count):
        raise ValueError("Included visits must be a positive whole number")
    visits_included = int(raw_count) if raw_count else None
    if visits_included is not None and visits_included > 1000:
        raise ValueError("Included visits cannot exceed 1000")
    return dict(customer_id=customer_id, vehicle_id=vehicle_id, plan_name=name,
                service=service, frequency=frequency, next_due=due, status=status,
                visit_price_pence=pence, visits_included=visits_included,
                internal_notes=notes,
                portal_visible=int(form.get("portal_visible") in (True, "1", "on")))


def _record(row):
    return {key: row[key] for key in FIELDS}


def _audit(db, plan_id, revision, action, before, after, actor):
    db.execute("INSERT INTO hq_maintenance_plan_audit VALUES(?,?,?,?,?,?,?,?)",
               (uuid.uuid4().hex, plan_id, revision, action,
                json.dumps(before, sort_keys=True), json.dumps(after, sort_keys=True),
                hashlib.sha256(actor.encode("utf-8")).hexdigest(), _now()))


def save_plan(form, *, plan_id=None, expected_revision=None, actor="owner"):
    """Atomic plan create/edit with optimistic revision and retry-safe creation."""
    if not storage_ready():
        raise ValueError("Persistent HQ storage is unavailable")
    if not isinstance(actor, str) or not actor:
        raise ValueError("Owner identity is required")
    values = _details(form)
    is_new = plan_id is None
    if is_new:
        operation_id = _ref(form.get("operation_id"))
    else:
        _ref(plan_id)
        if type(expected_revision) is not int or not 0 <= expected_revision < 2147483647:
            raise ValueError("Invalid plan revision")
    with connect() as db:
        db.execute("PRAGMA foreign_keys=ON")
        _schema(db)
        _tables(db)
        db.execute("BEGIN IMMEDIATE")
        if is_new:
            previous = db.execute("SELECT * FROM hq_maintenance_plans WHERE operation_id=?",
                                  (operation_id,)).fetchone()
            if previous:
                if _record(previous) != {**values, "archived": 0}:
                    raise ValueError("This submission reference has different details")
                return previous["id"]
        if not db.execute("SELECT id FROM hq_customers WHERE id=?",
                          (values["customer_id"],)).fetchone():
            raise ValueError("The HQ customer does not exist")
        if not db.execute("SELECT id FROM hq_vehicles WHERE id=? AND customer_id=?",
                          (values["vehicle_id"], values["customer_id"])).fetchone():
            raise ValueError("The vehicle does not belong to this HQ customer")
        now = _now()
        try:
            if is_new:
                plan_id = uuid.uuid4().hex
                db.execute("""INSERT INTO hq_maintenance_plans
                    (id,operation_id,customer_id,vehicle_id,plan_name,service,
                     frequency,next_due,status,visit_price_pence,visits_included,
                     internal_notes,portal_visible,archived,revision,created_at,updated_at)
                    VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,0,0,?,?)""",
                    (plan_id, operation_id, values["customer_id"], values["vehicle_id"],
                     values["plan_name"], values["service"], values["frequency"],
                     values["next_due"], values["status"], values["visit_price_pence"],
                     values["visits_included"], values["internal_notes"],
                     values["portal_visible"], now, now))
                _audit(db, plan_id, 0, "create", {}, {**values, "archived": 0}, actor)
            else:
                prior = db.execute("SELECT * FROM hq_maintenance_plans WHERE id=?",
                                   (plan_id,)).fetchone()
                if prior is None:
                    raise LookupError("Maintenance plan not found")
                if prior["revision"] != expected_revision:
                    raise ValueError("Plan changed; reload before saving")
                if prior["archived"]:
                    raise ValueError("Restore the plan before editing")
                before = _record(prior)
                after = {**values, "archived": 0}
                if before == after:
                    return plan_id
                entitlement_tables(db)
                any_links = db.execute("""SELECT 1 FROM hq_maintenance_plan_visit_links
                    WHERE plan_id=? AND active=1 LIMIT 1""", (plan_id,)).fetchone()
                if any_links and any(before[k] != after[k] for k in
                                     ("customer_id", "vehicle_id", "service")):
                    raise ValueError("Unlink completed visits before changing the plan identity or service")
                if (values["visits_included"] is not None and
                        linked_count(db, plan_id) > values["visits_included"]):
                    raise ValueError("Included visits cannot be lower than completed linked usage")
                db.execute("""UPDATE hq_maintenance_plans SET
                    customer_id=?,vehicle_id=?,plan_name=?,service=?,frequency=?,
                    next_due=?,status=?,visit_price_pence=?,visits_included=?,
                    internal_notes=?,portal_visible=?,revision=revision+1,updated_at=?
                    WHERE id=? AND revision=? AND archived=0""",
                    (values["customer_id"], values["vehicle_id"], values["plan_name"],
                     values["service"], values["frequency"], values["next_due"],
                     values["status"], values["visit_price_pence"],
                     values["visits_included"], values["internal_notes"],
                     values["portal_visible"], now, plan_id, expected_revision))
                _audit(db, plan_id, expected_revision + 1, "edit", before, after, actor)
        except sqlite3.IntegrityError as exc:
            raise ValueError("An active plan already exists for this customer, vehicle and service") from exc
    return plan_id


def archive_plan(plan_id, expected_revision, *, archive, actor="owner"):
    _ref(plan_id)
    if type(expected_revision) is not int or not 0 <= expected_revision < 2147483647 or type(archive) is not bool:
        raise ValueError("Invalid archive action or revision")
    with connect() as db:
        db.execute("PRAGMA foreign_keys=ON")
        _schema(db)
        _tables(db)
        db.execute("BEGIN IMMEDIATE")
        prior = db.execute("SELECT * FROM hq_maintenance_plans WHERE id=?", (plan_id,)).fetchone()
        if prior is None:
            raise LookupError("Maintenance plan not found")
        if prior["revision"] != expected_revision:
            raise ValueError("Plan changed; reload before saving")
        if bool(prior["archived"]) == archive:
            return
        before = _record(prior)
        try:
            db.execute("UPDATE hq_maintenance_plans SET archived=?,revision=revision+1,updated_at=? WHERE id=? AND revision=?",
                       (int(archive), _now(), plan_id, expected_revision))
            _audit(db, plan_id, expected_revision + 1,
                   "archive" if archive else "restore", before,
                   {**before, "archived": int(archive)}, actor)
        except sqlite3.IntegrityError as exc:
            raise ValueError("Restore would duplicate another active plan") from exc


def plan_snapshot(plan_id):
    _ref(plan_id)
    with connect() as db:
        _schema(db)
        _tables(db)
        row = db.execute("SELECT * FROM hq_maintenance_plans WHERE id=?", (plan_id,)).fetchone()
        if not row:
            raise LookupError("Maintenance plan not found")
        return dict(row)


def plan_index(*, show_archived=False):
    with connect() as db:
        _schema(db)
        _tables(db)
        return [dict(row) for row in db.execute("""SELECT p.*,c.name AS customer_name,
               v.make,v.model,v.registration
            FROM hq_maintenance_plans p
            JOIN hq_customers c ON c.id=p.customer_id
            JOIN hq_vehicles v ON v.id=p.vehicle_id AND v.customer_id=p.customer_id
            WHERE p.archived=? ORDER BY p.updated_at DESC,p.id DESC LIMIT 200""",
            (int(show_archived),))]


def plan_history(plan_id):
    _ref(plan_id)
    with connect() as db:
        _schema(db)
        _tables(db)
        return [dict(row) for row in db.execute("""SELECT revision,action,created_at
            FROM hq_maintenance_plan_audit WHERE plan_id=?
            ORDER BY revision DESC LIMIT 100""", (plan_id,))]


def _due_preview(db, plan_id):
    """One indicative due date based only on the latest linked completed visit."""
    plan = db.execute("SELECT * FROM hq_maintenance_plans WHERE id=?", (plan_id,)).fetchone()
    if not plan or plan["archived"] or plan["status"] != "active":
        return None
    if plan["frequency"] == "on_request":
        return None
    if plan["visits_included"] is not None and linked_count(db, plan_id) >= plan["visits_included"]:
        return None
    visit = db.execute("""SELECT v.id,v.visit_day,v.revision,l.revision AS link_revision
        FROM hq_maintenance_plan_visit_links l JOIN hq_maintenance_visits v ON v.id=l.visit_id
        WHERE l.plan_id=? AND l.active=1 AND v.status='completed'
        AND v.customer_id=? AND v.vehicle_id=? AND v.service=? COLLATE NOCASE
        ORDER BY v.visit_day DESC,v.visit_time DESC,v.id DESC LIMIT 1""",
        (plan_id, plan["customer_id"], plan["vehicle_id"], plan["service"])).fetchone()
    if not visit:
        return None
    try:
        day = date.fromisoformat(visit["visit_day"])
        if day > datetime.now(ZoneInfo("Europe/London")).date():
            return None
        if plan["frequency"] == "monthly":
            year, month = day.year + (day.month == 12), day.month % 12 + 1
            due = date(year, month, min(day.day, calendar.monthrange(year, month)[1]))
        else:
            days = {"weekly": 7, "fortnightly": 14, "four_weekly": 28}[plan["frequency"]]
            due = day + timedelta(days=days)
    except (ValueError, OverflowError, KeyError):
        return None
    # Never replace a later manually entered date or advance past the supported range.
    if due.year > 2100 or due.isoformat() <= plan["next_due"]:
        return None
    basis = {"plan_id": plan_id, "revision": plan["revision"],
             "prior_due": plan["next_due"], "frequency": plan["frequency"],
             "visit_id": visit["id"], "visit_day": visit["visit_day"],
             "visit_revision": visit["revision"], "link_revision": visit["link_revision"],
             "next_due": due.isoformat()}
    basis["digest"] = hashlib.sha256(json.dumps(basis, sort_keys=True).encode()).hexdigest()
    return basis


def advance_due(plan_id, revision, digest, *, actor="owner"):
    _ref(plan_id)
    if (type(revision) is not int or not 0 <= revision < 2147483647
            or not re.fullmatch(r"[0-9a-f]{64}", digest)
            or not isinstance(actor, str) or not actor):
        raise ValueError("Invalid next-due approval")
    if not storage_ready():
        raise ValueError("Persistent HQ storage unavailable")
    with connect() as db:
        db.execute("PRAGMA foreign_keys=ON")
        _schema(db)
        _tables(db)
        entitlement_tables(db)
        db.execute("BEGIN IMMEDIATE")
        plan = db.execute("SELECT * FROM hq_maintenance_plans WHERE id=?", (plan_id,)).fetchone()
        if not plan:
            raise LookupError("Maintenance plan not found")
        if plan["revision"] != revision:
            # Only an exact previously committed approval may replay without writing.
            previous = db.execute("""SELECT after_json FROM hq_maintenance_plan_audit
                WHERE plan_id=? AND revision=?""", (plan_id, revision + 1)).fetchone()
            if previous:
                basis = json.loads(previous["after_json"]).get("due_date_basis") or {}
                if secrets.compare_digest(basis.get("digest", ""), digest):
                    return
            raise ValueError("Plan changed; reload the next-due preview")
        basis = _due_preview(db, plan_id)
        if not basis or not secrets.compare_digest(basis["digest"], digest):
            raise ValueError("Completed visit or next-due preview changed; reload before saving")
        before = _record(plan)
        after = {**before, "next_due": basis["next_due"], "due_date_basis": basis}
        db.execute("""UPDATE hq_maintenance_plans SET next_due=?,revision=revision+1,updated_at=?
            WHERE id=? AND revision=?""", (basis["next_due"], _now(), plan_id, revision))
        _audit(db, plan_id, revision + 1, "edit", before, after, actor)


def _entitlement_view(plan_id):
    with connect() as db:
        _schema(db)
        _tables(db)
        entitlement_tables(db)
        linked = plan_links(db, plan_id)
        return dict(due_preview=_due_preview(db, plan_id),
                    entitlement=entitlement_usage(db, plan_id),
                    linked_visits=linked, candidate_visits=entitlement_candidates(db, plan_id),
                    link_events=entitlement_history(db, plan_id),
                    link_operation_id=uuid.uuid4().hex,
                    unlink_operations={item["visit_id"]: uuid.uuid4().hex for item in linked})


def _csrf():
    if request.content_length is None or request.content_length > 5000:
        abort(413)
    if not secrets.compare_digest(request.form.get("csrf", ""), session.get("csrf", "not-set")):
        abort(403)


@maintenance_plans.after_request
def _private(response):
    response.headers["Cache-Control"] = "private, no-store"
    response.headers["X-Robots-Tag"] = "noindex, nofollow"
    return response


@maintenance_plans.get("/hq/maintenance/plans")
@required
def owner_index():
    if not storage_ready():
        abort(503)
    try:
        return render_template("hq_maintenance_plans.html", listing=True,
                               plans=plan_index(show_archived=request.args.get("archived") == "1"))
    except (OSError, sqlite3.Error):
        current_app.logger.exception("Maintenance plans unavailable")
        abort(503)


@maintenance_plans.route("/hq/maintenance/plans/new", methods=["GET", "POST"])
@required
def owner_new():
    if not storage_ready():
        abort(503)
    if request.method == "POST":
        _csrf()
    values = request.form.to_dict() if request.method == "POST" else {}
    selected = values.get("customer_id", request.args.get("customer_id", ""))
    query = request.args.get("q", "")[:81]
    try:
        if request.method == "POST":
            plan_id = save_plan(values, actor=session.get("google_sub", "owner"))
            return redirect("/hq/maintenance/plans/" + plan_id + "?saved=1", code=303)
        customers, vehicles = _options(query, selected)
        return render_template("hq_maintenance_plans.html", listing=False, new=True,
                               record=None, values=values, customers=customers, vehicles=vehicles,
                               csrf=session["csrf"], operation_id=uuid.uuid4().hex,
                               error=None, query=query, frequencies=FREQUENCIES, statuses=STATUSES)
    except (ValueError, LookupError) as exc:
        customers, vehicles = _options("", selected if isinstance(selected,str) and HEX.fullmatch(selected) else "")
        return render_template("hq_maintenance_plans.html", listing=False, new=True,
                               record=None, values=values, customers=customers, vehicles=vehicles,
                               csrf=session["csrf"], operation_id=values.get("operation_id", uuid.uuid4().hex),
                               error=str(exc), query=query, frequencies=FREQUENCIES, statuses=STATUSES), 400
    except (OSError, sqlite3.Error):
        current_app.logger.exception("Maintenance plan unavailable")
        abort(503)


@maintenance_plans.route("/hq/maintenance/plans/<plan_id>", methods=["GET", "POST"])
@required
def owner_edit(plan_id):
    if not storage_ready():
        abort(503)
    try:
        record = plan_snapshot(plan_id)
        if request.method == "POST":
            _csrf()
            raw = request.form.get("revision", "")
            if not re.fullmatch(r"(?:0|[1-9][0-9]{0,9})", raw):
                abort(400)
            revision = int(raw)
            action = request.form.get("action", "save")
            if action in ("archive", "restore"):
                archive_plan(plan_id, revision, archive=action == "archive",
                             actor=session.get("google_sub", "owner"))
            elif action == "save":
                save_plan(request.form.to_dict(), plan_id=plan_id,
                          expected_revision=revision, actor=session.get("google_sub", "owner"))
            elif action == "advance_due":
                if request.form.get("confirm_due") != "1":
                    raise ValueError("Confirm the indicative next-due date before saving")
                advance_due(plan_id, revision, request.form.get("due_digest", ""),
                            actor=session.get("google_sub", "owner"))
            elif action in ("link_visit", "unlink_visit"):
                raw_link_revision = request.form.get("link_revision", "")
                if action == "unlink_visit" and not re.fullmatch(r"(?:0|[1-9][0-9]{0,9})", raw_link_revision):
                    abort(400)
                change_link(plan_id, request.form.get("visit_id", ""),
                            action="link" if action == "link_visit" else "unlink",
                            operation_id=request.form.get("operation_id", ""),
                            plan_revision=revision,
                            link_revision=int(raw_link_revision) if action == "unlink_visit" else None,
                            actor=session.get("google_sub", "owner"))
            else:
                abort(400)
            return redirect("/hq/maintenance/plans/" + plan_id + "?saved=1", code=303)
        customers, vehicles = _options("", record["customer_id"])
        return render_template("hq_maintenance_plans.html", listing=False, new=False,
                               record=record, values=record, customers=customers, vehicles=vehicles,
                               csrf=session["csrf"], frequencies=FREQUENCIES, statuses=STATUSES,
                               error=None, events=plan_history(plan_id),
                               **_entitlement_view(plan_id), **_owner_response_view(plan_id))
    except (ValueError, LookupError) as exc:
        if request.method == "GET":
            abort(404)
        record = plan_snapshot(plan_id)
        customers, vehicles = _options("", record["customer_id"])
        return render_template("hq_maintenance_plans.html", listing=False, new=False,
                               record=record,
                               values=record if request.form.get("action") in ("link_visit", "unlink_visit", "advance_due")
                               else request.form.to_dict(),
                               customers=customers, vehicles=vehicles, csrf=session["csrf"],
                               frequencies=FREQUENCIES, statuses=STATUSES, error=str(exc),
                               events=plan_history(plan_id), **_entitlement_view(plan_id), **_owner_response_view(plan_id)), 409
    except (OSError, sqlite3.Error):
        current_app.logger.exception("Maintenance plan unavailable")
        abort(503)


# Customer responses acknowledge only the displayed service/schedule, never price,
# contract acceptance, completed work, payment or booking.
def _response_tables(db):
    db.execute("""CREATE TABLE IF NOT EXISTS hq_maintenance_plan_responses (
        plan_id TEXT NOT NULL REFERENCES hq_maintenance_plans(id),
        customer_id TEXT NOT NULL REFERENCES hq_customers(id),
        revision INTEGER NOT NULL, digest TEXT NOT NULL,
        details_json TEXT NOT NULL,
        decision TEXT NOT NULL CHECK(decision IN ('correct','review')),
        created_at TEXT NOT NULL,
        PRIMARY KEY(plan_id,customer_id,revision,digest))""")


def _shared_details(row):
    fields = ("id", "plan_name", "service", "frequency", "next_due", "status",
              "visits_included", "make", "model", "registration", "revision")
    details = {key: row[key] for key in fields}
    stamp = hashlib.sha256(json.dumps(details, sort_keys=True).encode()).hexdigest()
    return details, stamp


def _shared_plan(db, plan_id, customer_id):
    return db.execute("""SELECT p.*,v.make,v.model,v.registration
        FROM hq_maintenance_plans p JOIN hq_vehicles v
        ON v.id=p.vehicle_id AND v.customer_id=p.customer_id
        WHERE p.id=? AND p.customer_id=? AND p.portal_visible=1 AND p.archived=0""",
        (plan_id,customer_id)).fetchone()


def _current_response(db, row):
    _, stamp = _shared_details(row)
    response = db.execute("""SELECT decision,created_at FROM hq_maintenance_plan_responses
        WHERE plan_id=? AND customer_id=? AND revision=? AND digest=?""",
        (row["id"], row["customer_id"], row["revision"], stamp)).fetchone()
    return dict(response) if response else None, stamp


def record_customer_plan_response(plan_id, customer_id, revision, stamp, decision):
    _ref(plan_id)
    _ref(customer_id)
    if type(revision) is not int or revision < 0 or decision not in ("correct","review"):
        raise ValueError("Invalid response")
    if not storage_ready():
        raise OSError("Persistent storage unavailable")
    with connect() as db:
        _schema(db)
        _tables(db)
        _response_tables(db)
        db.execute("BEGIN IMMEDIATE")
        row = _shared_plan(db,plan_id,customer_id)
        if row is None:
            raise LookupError("Plan not shared")
        details, actual = _shared_details(row)
        if row["status"] == "ended" or row["revision"] != revision or not secrets.compare_digest(actual,stamp):
            raise ValueError("Plan changed; reload the current details")
        existing, _ = _current_response(db,row)
        if existing:
            if existing["decision"] != decision:
                raise ValueError("Response already recorded for these details")
            return
        db.execute("""INSERT INTO hq_maintenance_plan_responses
            VALUES(?,?,?,?,?,?,?)""",
            (plan_id,customer_id,revision,actual,json.dumps(details,sort_keys=True),decision,_now()))


def _owner_response_view(plan_id):
    with connect() as db:
        _schema(db)
        _tables(db)
        _response_tables(db)
        row = db.execute("SELECT customer_id FROM hq_maintenance_plans WHERE id=?", (plan_id,)).fetchone()
        shared = _shared_plan(db,plan_id,row["customer_id"]) if row else None
        current = _current_response(db,shared)[0] if shared is not None else None
        history = [dict(r) for r in db.execute("""SELECT customer_id,revision,decision,created_at
            FROM hq_maintenance_plan_responses WHERE plan_id=? ORDER BY created_at DESC LIMIT 50""",
            (plan_id,))]
        return dict(customer_plan_response=current, customer_plan_response_history=history)


@maintenance_plans.post("/customer/maintenance/plans/<plan_id>/respond")
def customer_respond(plan_id):
    customer_id = active_customer()
    if not customer_id:
        return redirect("/customer/login")
    if not request.content_length or request.content_length > 1600:
        abort(400)
    csrf = session.get("customer_portal_csrf")
    if not csrf or not secrets.compare_digest(request.form.get("csrf",""),csrf):
        abort(403)
    raw = request.form.get("revision","")
    stamp = request.form.get("stamp","")
    if not re.fullmatch(r"[0-9]{1,10}",raw) or not re.fullmatch(r"[0-9a-f]{64}",stamp):
        abort(400)
    try:
        record_customer_plan_response(plan_id,customer_id,int(raw),stamp,request.form.get("decision",""))
    except LookupError:
        abort(404)
    except ValueError:
        return "Plan or response changed. Return to My maintenance plans and reload.",409
    except (OSError,sqlite3.Error):
        abort(503)
    return redirect("/customer/maintenance/plans",code=303)


@maintenance_plans.get("/customer/maintenance/plans")
def customer_index():
    customer_id = active_customer()
    if not customer_id:
        return redirect("/customer/login")
    try:
        with connect() as db:
            _schema(db)
            _tables(db)
            rows = [dict(row) for row in db.execute("""SELECT p.id,p.customer_id,p.revision,p.plan_name,p.service,p.visits_included,
                p.frequency,p.next_due,p.status,v.make,v.model,v.registration
                FROM hq_maintenance_plans p JOIN hq_vehicles v
                ON v.id=p.vehicle_id AND v.customer_id=p.customer_id
                WHERE p.customer_id=? AND p.portal_visible=1 AND p.archived=0
                ORDER BY p.updated_at DESC,p.id DESC LIMIT 100""", (customer_id,))]
            _response_tables(db)
            for row in rows:
                row["entitlement"] = entitlement_usage(db, row["id"])
                row["response"], row["stamp"] = _current_response(db,row)
        return render_template("customer_maintenance_plans.html", plans=rows, csrf=session.get("customer_portal_csrf",""))
    except (OSError, sqlite3.Error):
        current_app.logger.exception("Customer maintenance plans unavailable")
        abort(503)
