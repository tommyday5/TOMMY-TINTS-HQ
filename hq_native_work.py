"""Owner-only native HQ customer/job creation and draft editing.

Local SQLite on HQ_DATA_DIR is the only write destination. This intentionally
does not import, reserve a J-series Sheets ID or make an external booking.
"""
import hashlib
import hmac
import json
import re
import secrets
import sqlite3
import uuid
from contextlib import closing
from datetime import date, datetime, timezone

from flask import Blueprint, abort, current_app, jsonify, redirect, render_template, request, session, url_for
from customer_request_store import SERVICES, connect
from hq_auth import required
from hq_core_records import (_audit_work, _schema, StaleWorkRecordError,
                             set_draft_financials, change_work_status, approval_estimate_evidence)
from hq_work_progress import WORK_STAGES, work_progress_snapshot, record_work_progress
from hq_work_time import time_ledger_snapshot, append_work_time, void_work_time, restore_voided_work_time, correct_work_time_rate, correct_work_time_minutes, TimeEntryAlreadyUsedError
from hq_work_timer import snapshot as timer_snapshot, transition as timer_transition, history as timer_history, open_timer_jobs, live_status as timer_live_status
from hq_work_materials import (material_ledger_snapshot, append_work_material, void_work_material,
                               correct_work_material_cost, MaterialEntryAlreadyUsedError, UNITS)
from hq_work_expenses import (expense_ledger_snapshot, append_work_expense, void_work_expense,
                              correct_work_expense_cost, EXPENSE_TYPES)
from hq_work_archive import archived_work_snapshot, set_work_archived, list_archived_work
from hq_work_cost_overview import cost_overview_snapshot

from hq_native_price_guidance import native_price_guidance, register_price_guide

native_work = Blueprint("native_work", __name__)
register_price_guide(native_work)
from hq_quote_followups import register as register_quote_followups
register_quote_followups(native_work)
from hq_job_photos import register as register_job_photos
register_job_photos(native_work)
TIERS = {"retail": "Retail", "trade": "Trade", "maintenance": "Maintenance"}
HEX_ID = re.compile(r"[0-9a-f]{32}\Z")
EMAIL = re.compile(r"[^\s@]+@[^\s@]+\.[^\s@]+\Z")
PHONE = re.compile(r"[+0-9 ()-]{7,35}\Z")

# Non-overlapping estimates, not actual work-stage progress or timer entries.
PLAN_STAGES = {"prep": "Preparation and strip-down", "repair": "Bodywork repair",
    "colour": "Colour matching and spray-out", "priming": "Priming",
    "paint": "Paint and clearcoat application", "finishing": "Finishing and polishing",
    "reassembly": "Reassembly and checks", "blending": "Adjacent-panel blending"}


def _now():
    return datetime.now(timezone.utc).isoformat()


def _tables(db):
    db.execute("""CREATE TABLE IF NOT EXISTS hq_native_work_details(
        work_id TEXT PRIMARY KEY REFERENCES hq_work_records(id),
        customer_tier TEXT NOT NULL CHECK(customer_tier IN ('retail','trade','maintenance')),
        created_at TEXT NOT NULL)""")
    db.execute("""CREATE TABLE IF NOT EXISTS hq_native_workshop_plans (
        work_id TEXT PRIMARY KEY REFERENCES hq_work_records(id),
        planned_minutes INTEGER CHECK(planned_minutes BETWEEN 1 AND 30000),
        planned_material_pence INTEGER CHECK(planned_material_pence BETWEEN 0 AND 100000000),
        planned_sale_rate_pence INTEGER CHECK(planned_sale_rate_pence BETWEEN 0 AND 1000000)
    )""")
    db.execute("""CREATE TABLE IF NOT EXISTS hq_native_workshop_stage_plans (
        work_id TEXT PRIMARY KEY REFERENCES hq_work_records(id),
        stage_json TEXT NOT NULL)""")
    db.execute("""CREATE TABLE IF NOT EXISTS hq_native_work_operations(
        operation_id TEXT PRIMARY KEY, work_id TEXT NOT NULL UNIQUE,
        payload_fingerprint TEXT NOT NULL, created_at TEXT NOT NULL)""")
    db.execute("""CREATE TABLE IF NOT EXISTS hq_native_work_events(
        id TEXT PRIMARY KEY, work_id TEXT NOT NULL, action TEXT NOT NULL,
        revision INTEGER NOT NULL, created_at TEXT NOT NULL)""")


def _field(payload, name, limit, required=False):
    value = payload.get(name, "")
    if not isinstance(value, str):
        raise ValueError("Invalid " + name)
    value = value.strip()
    if len(value) > limit or (required and not value):
        raise ValueError("Missing or oversized " + name)
    return value


def _edit_fields(payload):
    service = _field(payload, "service", 80, True)
    if service == "Residential Window Tinting":
        raise ValueError("Use Residential property quote at /hq/residential-tinting; no vehicle is required")
    if service not in SERVICES:
        raise ValueError("Choose a supported service")
    tier = _field(payload, "customer_tier", 15, True)
    if tier not in TIERS:
        raise ValueError("Choose Retail, Trade or Maintenance")
    preferred_date = _field(payload, "preferred_date", 10)
    preferred_time = _field(payload, "preferred_time", 5)
    if preferred_date:
        try:
            if date.fromisoformat(preferred_date).isoformat() != preferred_date:
                raise ValueError()
        except ValueError:
            raise ValueError("Enter a valid date in YYYY-MM-DD format")
    if preferred_time:
        if not re.fullmatch(r"(?:[01]\d|2[0-3]):[0-5]\d", preferred_time):
            raise ValueError("Enter a valid time in HH:MM format")
    return {
        "service": service, "customer_tier": tier,
        "notes": _field(payload, "notes", 1500),
        "preferred_date": preferred_date, "preferred_time": preferred_time,
    }


def _create_fields(payload):
    values = _edit_fields(payload)
    kind = _field(payload, "kind", 5, True)
    if kind not in {"job", "quote"}:
        raise ValueError("Choose a quote or job")
    operation_id = _field(payload, "operation_id", 32, True)
    if not HEX_ID.fullmatch(operation_id):
        raise ValueError("Invalid operation identifier")
    customer_id = _field(payload, "customer_id", 32)
    vehicle_id = _field(payload, "vehicle_id", 32)
    if (customer_id and not HEX_ID.fullmatch(customer_id)) or (
        vehicle_id and not HEX_ID.fullmatch(vehicle_id)
    ):
        raise ValueError("Invalid customer or vehicle reference")
    if vehicle_id and not customer_id:
        raise ValueError("An existing vehicle requires its customer")
    values.update({
        "kind": kind, "operation_id": operation_id,
        "customer_id": customer_id, "vehicle_id": vehicle_id,
        "customer_name": _field(payload, "customer_name", 160),
        "email": _field(payload, "email", 254).casefold(),
        "phone": _field(payload, "phone", 40),
        "make": _field(payload, "make", 60), "model": _field(payload, "model", 60),
        "model_year": _field(payload, "model_year", 4),
        "registration": _field(payload, "registration", 20).upper(),
    })
    if not customer_id:
        if not values["customer_name"] or not (values["email"] or values["phone"]):
            raise ValueError("New customers need a name and an email or telephone number")
        if values["email"] and not EMAIL.fullmatch(values["email"]):
            raise ValueError("Enter a valid customer email")
        if values["phone"] and not PHONE.fullmatch(values["phone"]):
            raise ValueError("Enter a valid customer telephone number")
    elif any(values[k] for k in ("customer_name", "email", "phone")):
        raise ValueError("Choose an existing customer or enter a new one, not both")
    if vehicle_id:
        if any(values[k] for k in ("make", "model", "model_year", "registration")):
            raise ValueError("Choose an existing vehicle or enter a new one, not both")
    else:
        if not values["make"] or (not values["model"] and payload.get("model_unknown") != "yes"):
            raise ValueError("Enter the new vehicle's make and model, or explicitly confirm the model is not recorded")
        year = values["model_year"]
        if year and (not year.isascii() or not year.isdecimal()
                     or len(year) != 4 or not 1950 <= int(year) <= date.today().year + 1):
            raise ValueError("Enter a valid vehicle year or leave it blank")
    return values


def _fingerprint(values):
    # Use the configured stable server secret: do not duplicate customer PII in
    # the idempotency journal, and do not expose the fingerprint to the browser.
    secret = current_app.secret_key
    if not isinstance(secret, str) or not secret:
        raise RuntimeError("HQ session secret not configured")
    raw = json.dumps(values, sort_keys=True, separators=(",", ":")).encode()
    return hmac.new(secret.encode(), raw, hashlib.sha256).hexdigest()


def _assistant_vehicle_identity(db, vehicle_id):
    row = db.execute("""SELECT v.id AS vehicle_id,v.customer_id,v.make,v.model,
        v.model_year,v.registration,c.name AS customer_name
        FROM hq_vehicles v JOIN hq_customers c ON c.id=v.customer_id
        WHERE v.id=?""", (vehicle_id,)).fetchone()
    if row is None:
        raise ValueError("The existing vehicle could not be found.")
    return dict(row)


def _assistant_duplicate_draft(db, fields):
    return db.execute("""SELECT 1 FROM hq_work_records w
        JOIN hq_native_work_details d ON d.work_id=w.id
        LEFT JOIN hq_work_archive_state a ON a.work_id=w.id
        WHERE w.customer_id=? AND w.vehicle_id=? AND w.kind=? AND w.service=?
        AND d.customer_tier=? AND lower(trim(w.notes))=lower(trim(?))
        AND w.status IN ('draft','ready_for_review')
        AND COALESCE(a.is_archived,0)=0 LIMIT 1""",
        tuple(fields[k] for k in ("customer_id","vehicle_id","kind","service","customer_tier","notes"))).fetchone()


def review_assistant_draft(target, payload):
    """Resolve a unique existing vehicle and prepare a bounded native draft."""
    with connect() as db:
        _schema(db)
        _tables(db)
        reg = None
        if HEX_ID.fullmatch(target.lower()):
            vehicle_id = target.lower()
        else:
            reg = target.upper().replace(" ", "")
            if not re.fullmatch(r"[A-Z0-9]{2,20}", reg):
                raise ValueError("Use the exact vehicle ID or registration.")
            matches = db.execute("""SELECT id FROM hq_vehicles
                WHERE upper(replace(registration,' ',''))=? LIMIT 2""", (reg,)).fetchall()
            if len(matches) != 1:
                raise ValueError("No unique existing vehicle matches. Use its exact vehicle ID.")
            vehicle_id = matches[0]["id"]
        identity = _assistant_vehicle_identity(db, vehicle_id)
        fields = _create_fields(dict(payload, customer_id=identity["customer_id"], vehicle_id=vehicle_id))
        if _assistant_duplicate_draft(db, fields):
            raise ValueError("A matching active draft already exists. Open Jobs to review it.")
        return fields, identity, dict(fingerprint=_fingerprint(identity), registration=reg)


def create_native_work(payload, *, assistant_vehicle_review=None):
    """Atomic owner-requested CREATE: new/existing customer, vehicle, quote/job.

    Same operation and payload returns one ID, conflicting replay fails closed.
    Never mutates an existing customer, external workbook or provider.
    """
    fields = _create_fields(payload)
    fingerprint = _fingerprint(fields)
    with connect() as db:
        db.execute("PRAGMA foreign_keys=ON")
        _schema(db)
        _tables(db)
        db.execute("BEGIN IMMEDIATE")
        prior = db.execute("""SELECT work_id,payload_fingerprint
            FROM hq_native_work_operations WHERE operation_id=?""",
            (fields["operation_id"],)).fetchone()
        if prior:
            if not hmac.compare_digest(prior["payload_fingerprint"], fingerprint):
                raise StaleWorkRecordError("This form was already submitted with different details. Start a new draft.")
            return prior["work_id"]
        customer_id = fields["customer_id"]
        vehicle_id = fields["vehicle_id"]
        if assistant_vehicle_review is not None:
            # Recheck the reviewed identity and duplicate guard under the same
            # write lock as creation; never create a customer or vehicle here.
            if not customer_id or not vehicle_id:
                raise ValueError("Assistant draft requires an existing customer and vehicle.")
            identity = _assistant_vehicle_identity(db, vehicle_id)
            if (identity["customer_id"] != customer_id or
                    not hmac.compare_digest(_fingerprint(identity), assistant_vehicle_review["fingerprint"])):
                raise StaleWorkRecordError("Vehicle or customer changed since review.")
            reg = assistant_vehicle_review["registration"]
            if reg is not None:
                matches = db.execute("""SELECT id FROM hq_vehicles
                    WHERE upper(replace(registration,' ',''))=? LIMIT 2""", (reg,)).fetchall()
                if len(matches) != 1 or matches[0]["id"] != vehicle_id:
                    raise StaleWorkRecordError("Registration no longer identifies one vehicle.")
            if _assistant_duplicate_draft(db, fields):
                raise StaleWorkRecordError("A matching active draft now exists.")
        now = _now()
        if customer_id:
            if db.execute("SELECT 1 FROM hq_customers WHERE id=?", (customer_id,)).fetchone() is None:
                raise ValueError("Customer not found. Refresh the selection.")
        else:
            # Surface likely collisions for human review; never silently merge contacts.
            if fields["email"] and db.execute(
                "SELECT 1 FROM hq_customers WHERE lower(trim(email))=? LIMIT 1",
                (fields["email"],)).fetchone():
                raise ValueError("That email is already in HQ. Select the existing customer.")
            if fields["phone"] and db.execute(
                "SELECT 1 FROM hq_customers WHERE phone=? LIMIT 1",
                (fields["phone"],)).fetchone():
                raise ValueError("That phone is already in HQ. Select the existing customer.")
            customer_id = uuid.uuid4().hex
            db.execute("""INSERT INTO hq_customers(id,source_request_id,name,email,phone,created_at)
                VALUES (?,NULL,?,?,?,?)""",
                (customer_id, fields["customer_name"], fields["email"], fields["phone"], now))
        if vehicle_id:
            owner = db.execute("SELECT customer_id FROM hq_vehicles WHERE id=?", (vehicle_id,)).fetchone()
            if owner is None or owner["customer_id"] != customer_id:
                raise ValueError("This vehicle does not belong to the selected customer")
        else:
            # A second job on the same customer's registered vehicle should
            # reuse the existing vehicle record, never silently clone it.
            registration = fields["registration"].replace(" ", "")
            if registration and db.execute("""SELECT 1 FROM hq_vehicles
                WHERE customer_id=? AND upper(replace(registration,' ',''))=?
                LIMIT 1""", (customer_id, registration)).fetchone():
                raise ValueError("This registration already belongs to a vehicle for this customer. Select the existing vehicle.")
            vehicle_id = uuid.uuid4().hex
            db.execute("""INSERT INTO hq_vehicles
                (id,customer_id,make,model,model_year,registration,created_at)
                VALUES (?,?,?,?,?,?,?)""",
                (vehicle_id, customer_id, fields["make"], fields["model"],
                 fields["model_year"], fields["registration"], now))
        work_id = uuid.uuid4().hex
        # HQ identifiers do not claim any historical J number.
        db.execute("""INSERT INTO hq_work_records
            (id,source_request_id,customer_id,vehicle_id,kind,service,notes,
             preferred_date,preferred_time,status,created_at)
            VALUES (?,?,?,?,?,?,?,?,?,'draft',?)""",
            (work_id, "HQ-" + work_id, customer_id, vehicle_id, fields["kind"],
             fields["service"], fields["notes"], fields["preferred_date"],
             fields["preferred_time"], now))
        db.execute("INSERT INTO hq_native_work_details VALUES (?,?,?)",
                   (work_id, fields["customer_tier"], now))
        db.execute("INSERT INTO hq_native_work_operations VALUES (?,?,?,?)",
                   (fields["operation_id"], work_id, fingerprint, now))
        db.execute("INSERT INTO hq_native_work_events VALUES (?,?,?,?,?)",
                   (uuid.uuid4().hex, work_id, "created", 0, now))
        # No Sheets outbox enqueue: workbook remains read-only until explicit
        # historical ID mapping, source ownership and separate write consent.
    return work_id


def native_work_record(work_id):
    if not isinstance(work_id, str) or not HEX_ID.fullmatch(work_id):
        raise ValueError("Invalid native work ID")
    with connect() as db:
        _schema(db)
        _tables(db)
        row = db.execute("""SELECT w.*,d.customer_tier,COALESCE(a.is_archived,0) AS is_archived,
            p.planned_minutes,p.planned_material_pence,p.planned_sale_rate_pence,
            s.stage_json AS planned_stage_json,
            c.name AS customer_name,
            c.email,c.phone,v.make,v.model,v.model_year,v.registration
            FROM hq_work_records w
            JOIN hq_native_work_details d ON d.work_id=w.id
            LEFT JOIN hq_native_workshop_plans p ON p.work_id=w.id
            LEFT JOIN hq_native_workshop_stage_plans s ON s.work_id=w.id
            LEFT JOIN hq_work_archive_state a ON a.work_id=w.id
            JOIN hq_customers c ON c.id=w.customer_id
            JOIN hq_vehicles v ON v.id=w.vehicle_id
            WHERE w.id=? AND w.source_request_id=?""",
            (work_id, "HQ-" + work_id)).fetchone()
        historical = None
        if row is not None and db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='hq_historical_created_work'").fetchone():
            historical = db.execute("SELECT job_ref,reversed_at,manifest FROM hq_historical_created_work WHERE work_id=?",(work_id,)).fetchone()
    if row is None:
        raise LookupError("Native work record not found")
    record = dict(row)
    record["planned_stages"] = json.loads(record["planned_stage_json"]) if record["planned_stage_json"] else {}
    if historical:
        record["historical_job_ref"] = historical["job_ref"]
        record["historical_creation_reversed"] = bool(historical["reversed_at"])
        evidence = json.loads(historical["manifest"])
        record["historical_source_status"] = evidence.get("source_status")
        record["historical_source_price_pence"] = evidence.get("price_pence")
    return record


def update_native_work(work_id, payload, expected_revision):
    """Optimistic editable draft metadata; approval locks the scope of work."""
    fields = _edit_fields(payload)
    if type(expected_revision) is not int or not 0 <= expected_revision < 2**63 - 1:
        raise ValueError("Invalid draft revision")
    if not isinstance(work_id, str) or not HEX_ID.fullmatch(work_id):
        raise ValueError("Invalid native work ID")
    with connect() as db:
        _schema(db)
        _tables(db)
        db.execute("BEGIN IMMEDIATE")
        row = db.execute("""SELECT w.status,w.revision,w.service,w.notes,
            w.preferred_date,w.preferred_time,d.customer_tier,
            COALESCE(a.is_archived,0) AS is_archived
            FROM hq_work_records w JOIN hq_native_work_details d ON d.work_id=w.id
            LEFT JOIN hq_work_archive_state a ON a.work_id=w.id
            WHERE w.id=? AND w.source_request_id=?""",
            (work_id, "HQ-" + work_id)).fetchone()
        if row is None:
            raise LookupError("Native work record not found")
        if row["is_archived"]:
            raise ValueError("Restore this archived record before editing it")
        if row["status"] not in ("draft", "ready_for_review"):
            raise ValueError("Approved or closed work cannot be edited here")
        changed = [key for key, value in fields.items() if value != row[key]]
        if "service" in changed and db.execute("SELECT 1 FROM hq_native_workshop_stage_plans WHERE work_id=?", (work_id,)).fetchone():
            raise ValueError("Review and explicitly replace the detailed bodywork plan before changing service")
        if not changed:
            return row["revision"]
        if row["revision"] != expected_revision:
            raise StaleWorkRecordError("This work record changed. Refresh before editing.")
        updated = db.execute("""UPDATE hq_work_records SET service=?,notes=?,
            preferred_date=?,preferred_time=?,revision=revision+1
            WHERE id=? AND revision=?""",
            (fields["service"], fields["notes"], fields["preferred_date"],
             fields["preferred_time"], work_id, expected_revision))
        if updated.rowcount != 1:
            raise StaleWorkRecordError("This work record changed. Refresh before editing.")
        db.execute("UPDATE hq_native_work_details SET customer_tier=? WHERE work_id=?",
                   (fields["customer_tier"], work_id))
        revision = expected_revision + 1
        # Deliberately log field names, not PII or notes.
        _audit_work(db, work_id, revision, "native_details",
                    {"changed_fields": changed, "revision": expected_revision},
                    {"changed_fields": changed, "revision": revision})
        db.execute("INSERT INTO hq_native_work_events VALUES (?,?,?,?,?)",
                   (uuid.uuid4().hex, work_id, "details_edited", revision, _now()))
    return revision


def _choices(search="", highlighted_id=""):
    if not isinstance(search, str) or len(search) > 80:
        raise ValueError("Customer search is too long")
    with connect() as db:
        _schema(db)
        db.execute("BEGIN")
        term = search.strip()
        predicate = """WHERE instr(lower(name),lower(?))>0
            OR instr(lower(email),lower(?))>0
            OR instr(lower(phone),lower(?))>0""" if term else ""
        params = [term] * 3 if term else []
        customers = [dict(r) for r in db.execute(
            "SELECT id,name,email,phone FROM hq_customers " + predicate
            + " ORDER BY name,id LIMIT 100", params)]
        # A profile deep-link must still find its customer beyond the first 100.
        # It never changes existing contact data or silently links another customer.
        if highlighted_id and not any(c["id"] == highlighted_id for c in customers):
            selected = db.execute("SELECT id,name,email,phone FROM hq_customers WHERE id=?",
                                  (highlighted_id,)).fetchone()
            if selected is None:
                raise LookupError("HQ customer not found")
            customers.insert(0, dict(selected))
        ids = [row["id"] for row in customers]
        vehicles = []
        if ids:
            placeholders = ",".join("?" for _ in ids)
            vehicles = [dict(r) for r in db.execute(
                "SELECT id,customer_id,make,model,registration FROM hq_vehicles "
                + "WHERE customer_id IN (" + placeholders + ") ORDER BY make,model,id", ids)]
    return customers, vehicles


@native_work.after_request
def private_no_cache(response):
    response.headers["Cache-Control"] = (
        "private, no-store" if request.endpoint == "native_work.work_cost_review_pdf" else "no-store"
    )
    return response


@native_work.route("/hq/work/new", methods=["GET", "POST"])
@required
def new_work():
    jobs_return = job_directory_return_url()
    if request.method == "GET":
        search = request.args.get("q", "")
        preferred_customer = request.args.get("customer_id", "")
        preferred_vehicle = request.args.get("vehicle_id", "")
        preferred_kind = request.args.get("kind", "")
        if preferred_kind not in ("", "job", "quote"):
            abort(400)
        if preferred_customer and not HEX_ID.fullmatch(preferred_customer):
            abort(404)
        if preferred_vehicle and (not preferred_customer or not HEX_ID.fullmatch(preferred_vehicle)):
            abort(404)
        try:
            customers, vehicles = _choices(search, preferred_customer)
        except ValueError:
            abort(400)
        except LookupError:
            abort(404)
        if preferred_vehicle and not any(
            row["id"] == preferred_vehicle and row["customer_id"] == preferred_customer for row in vehicles
        ):
            abort(404)
        return render_template("native_work.html", new=True, jobs_return=jobs_return,
                               values={"customer_id": preferred_customer, "vehicle_id": preferred_vehicle,
                                       "kind": preferred_kind or "quote"},
                               csrf=session["csrf"],
                               operation_id=uuid.uuid4().hex, customers=customers,
                               vehicles=vehicles, search=search, services=sorted(SERVICES),
                               tiers=TIERS, error=None)
    if request.content_length is None or request.content_length > 12000:
        abort(413)
    if not secrets.compare_digest(request.form.get("csrf", ""), session.get("csrf", "not-set")):
        abort(403)
    values = request.form.to_dict(flat=True)
    if values.get("bodywork_draft") == "1" and values.get("intent") not in ("bodywork_search", "bodywork_save"):
        abort(400)  # No implicit save of a bodywork handoff.
    if values.get("intent") == "bodywork_search":
        # A search is not a save. Keep the current in-page draft, including
        # unfinished contact details and the same idempotency identifier.
        try:
            limits = {"customer_id": 32, "vehicle_id": 32, "kind": 5,
                      "service": 80, "customer_tier": 15, "notes": 1500,
                      "customer_name": 160, "email": 254, "phone": 40,
                      "make": 60, "model": 60, "model_unknown": 3,
                      "model_year": 4, "registration": 20,
                      "preferred_date": 10, "preferred_time": 5}
            draft = {key: _field(values, key, limit) for key, limit in limits.items()}
            operation_id = _field(values, "operation_id", 32, True)
            customer, vehicle = draft["customer_id"], draft["vehicle_id"]
            if (not HEX_ID.fullmatch(operation_id)
                    or draft["kind"] not in ("quote", "job")
                    or draft["service"] not in SERVICES
                    or draft["customer_tier"] not in TIERS
                    or (customer and not HEX_ID.fullmatch(customer))
                    or (vehicle and (not customer or not HEX_ID.fullmatch(vehicle)))):
                raise ValueError("Invalid draft selection")
            search = _field(values, "q", 80)
            customers, vehicles = _choices(search, customer)
            if vehicle and not any(row["id"] == vehicle and row["customer_id"] == customer
                                   for row in vehicles):
                abort(404)
        except ValueError:
            abort(400)
        except LookupError:
            abort(404)
        return render_template("native_work.html", new=True, jobs_return=jobs_return,
                               bodywork_prefill=True, values=draft, csrf=session["csrf"],
                               operation_id=operation_id, customers=customers, vehicles=vehicles,
                               search=search, services=sorted(SERVICES), tiers=TIERS, error=None)
    if values.get("intent") == "bodywork_prefill":
        try:
            notes = _field(values, "notes", 1500, True)
            tier = _field(values, "customer_tier", 15, True)
            if tier not in ("retail", "trade"):
                raise ValueError("Invalid customer tier")
            search = _field(values, "q", 80)
            customers, vehicles = _choices(search)
        except ValueError:
            abort(400)
        return render_template("native_work.html", new=True, jobs_return=jobs_return,
                               bodywork_prefill=True,
                               values={"kind": "quote", "service": "Bodywork & Paint",
                                       "customer_tier": tier, "notes": notes},
                               csrf=session["csrf"], operation_id=uuid.uuid4().hex,
                               customers=customers, vehicles=vehicles, search=search,
                               services=sorted(SERVICES), tiers=TIERS, error=None)
    if values.get("service") == "Residential Window Tinting":
        from hq_residential import residential_entry
        initial = {key: values.get(key, "") for key in ("customer_name","email","phone","notes","preferred_date","preferred_time")}
        initial.update(customer_id=values.get("customer_id") or "new", tier=values.get("customer_tier", "retail"))
        return residential_entry(initial, values.get("operation_id"))
    try:
        work_id = create_native_work(values)
    except (ValueError, StaleWorkRecordError) as exc:
        # Preserve a selected customer beyond the default first 100 after
        # a validation failure, without trusting a nonexistent/invalid ID.
        selected = values.get("customer_id", "")
        try:
            customers, vehicles = _choices("", selected if HEX_ID.fullmatch(selected) else "")
        except LookupError:
            customers, vehicles = _choices()
        status = 409 if isinstance(exc, StaleWorkRecordError) else 400
        return render_template("native_work.html", new=True, values=values, jobs_return=jobs_return,
            bodywork_prefill=values.get("intent") == "bodywork_save",
            csrf=session["csrf"], operation_id=values.get("operation_id", ""),
            customers=customers, vehicles=vehicles, search=values.get("q", "")[:80] if values.get("intent") == "bodywork_save" else "", services=sorted(SERVICES),
            tiers=TIERS, error=str(exc)), status
    except (OSError, sqlite3.Error):
        current_app.logger.exception("Native work creation unavailable")
        abort(503)
    return redirect(url_for(".edit_work", work_id=work_id, created="1", return_to=jobs_return), 303)


@native_work.route("/hq/work/<work_id>/edit", methods=["GET", "POST"])
@required
def edit_work(work_id):
    jobs_return = job_directory_return_url()
    try:
        current = native_work_record(work_id)
    except (ValueError, LookupError):
        abort(404)
    if request.method == "POST":
        if request.content_length is None or request.content_length > 12000:
            abort(413)
        if not secrets.compare_digest(request.form.get("csrf", ""), session.get("csrf", "not-set")):
            abort(403)
        raw_revision = request.form.get("revision", "")
        if not re.fullmatch(r"[0-9]{1,18}", raw_revision):
            abort(400)
        try:
            update_native_work(work_id, request.form.to_dict(flat=True), int(raw_revision))
        except StaleWorkRecordError as exc:
            current = native_work_record(work_id)
            return render_template("native_work.html", new=False, record=current, jobs_return=jobs_return,
                values={}, csrf=session["csrf"], services=sorted(SERVICES), tiers=TIERS,
                error=str(exc)), 409
        except ValueError as exc:
            return render_template("native_work.html", new=False, record=current, jobs_return=jobs_return,
                values=request.form, csrf=session["csrf"], services=sorted(SERVICES), tiers=TIERS,
                error=str(exc)), 400
        except (OSError, sqlite3.Error):
            current_app.logger.exception("Native work edit unavailable")
            abort(503)
        return redirect(url_for(".edit_work", work_id=work_id, saved="1", return_to=jobs_return), 303)
    return render_template("native_work.html", new=False, record=current, jobs_return=jobs_return, values={},
        csrf=session["csrf"], services=sorted(SERVICES), tiers=TIERS, error=None)


def _draft_pence(raw):
    """Parse explicit GBP values exactly, without floats or implicit zeros."""
    if not isinstance(raw, str) or not re.fullmatch(r"[0-9]{1,7}(?:\.[0-9]{1,2})?", raw):
        raise ValueError("Enter pounds with up to two decimal places")
    whole, _, fraction = raw.partition(".")
    return int(whole) * 100 + int(fraction.ljust(2, "0"))


def workshop_plan_fields(form):
    """Validate estimate inputs without changing a record."""
    raw = form.get("planned_minutes", "")
    if raw and (not re.fullmatch(r"[0-9]{1,5}", raw) or not 1 <= int(raw) <= 30000):
        raise ValueError("Estimated labour must be 1–30000 whole minutes or blank")
    def money(key, maximum):
        raw = form.get(key, "")
        value = _draft_pence(raw) if raw else None
        if value is not None and value > maximum:
            raise ValueError("Estimated amount exceeds allowed range")
        return value
    return {"planned_minutes": int(raw) if raw else None,
            "planned_material_pence": money("planned_material", 100000000),
            "planned_sale_rate_pence": money("planned_sale_rate", 1000000)}


def workshop_plan_for_record(form, record):
    """Resolve detailed/aggregate plan without silently discarding stage evidence."""
    fields = workshop_plan_fields(form)
    mode = form.get("stage_mode", "")
    current = record["planned_stage_json"]
    if mode == "detailed":
        if record["service"] != "Bodywork & Paint":
            raise ValueError("Detailed repair stages require a Bodywork & Paint draft")
        if fields["planned_minutes"] is not None:
            raise ValueError("Do not combine total minutes with detailed stages")
        stages = {}
        for key in PLAN_STAGES:
            raw = form.get("stage_" + key, "")
            if not isinstance(raw, str) or not re.fullmatch(r"[0-9]{1,5}", raw) or int(raw) > 30000:
                raise ValueError("Enter whole minutes for every repair stage; zero only if not needed")
            stages[key] = int(raw)
        total = sum(stages.values())
        if not 1 <= total <= 30000:
            raise ValueError("Total detailed labour must be 1–30000 whole minutes")
        if form.get("nonoverlap") != "yes":
            raise ValueError("Confirm the detailed stage estimates do not overlap")
        fields["planned_minutes"] = total
        fields["planned_stage_json"] = json.dumps(stages, sort_keys=True, separators=(",", ":"))
    elif mode in ("", "aggregate"):
        if form.get("clear_stages") == "yes":
            fields["planned_stage_json"] = None
        else:
            if current and fields["planned_minutes"] != record["planned_minutes"]:
                raise ValueError("Edit the detailed stages or explicitly replace them with a total-only plan")
            fields["planned_stage_json"] = current
    else:
        raise ValueError("Unknown workshop plan mode")
    return fields


def save_workshop_plan(work_id, form, expected_revision, *, assistant_review=False):
    """Save draft-only estimates, never actual costs, labour or agreed prices."""
    if not HEX_ID.fullmatch(work_id):
        raise ValueError("Invalid native work ID")
    if type(expected_revision) is not int or not 0 <= expected_revision < 2**63 - 1:
        raise ValueError("Invalid draft revision")
    with connect() as db:
        _schema(db)
        _tables(db)
        db.execute("BEGIN IMMEDIATE")
        row = db.execute("""SELECT w.status,w.revision,w.service,COALESCE(a.is_archived,0) AS is_archived,
            p.planned_minutes,p.planned_material_pence,p.planned_sale_rate_pence,
            s.stage_json AS planned_stage_json
            FROM hq_work_records w JOIN hq_native_work_details d ON d.work_id=w.id
            LEFT JOIN hq_native_workshop_plans p ON p.work_id=w.id
            LEFT JOIN hq_native_workshop_stage_plans s ON s.work_id=w.id
            LEFT JOIN hq_work_archive_state a ON a.work_id=w.id
            WHERE w.id=? AND w.source_request_id=?""", (work_id, "HQ-" + work_id)).fetchone()
        if row is None:
            raise LookupError("Native work record not found")
        if row["is_archived"] or row["status"] not in ("draft", "ready_for_review"):
            raise ValueError("Only unarchived drafts can have their workshop plan edited here")
        if (db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='hq_historical_created_work'").fetchone()
                and db.execute("SELECT 1 FROM hq_historical_created_work WHERE work_id=?", (work_id,)).fetchone()):
            raise ValueError("Historical work requires separate reconciliation before planning")
        fields = workshop_plan_for_record(form, row)
        before = {key: row[key] for key in fields}
        if before == fields:
            if assistant_review and row["revision"] not in (expected_revision, expected_revision + 1):
                raise StaleWorkRecordError("This draft changed since review. Request a fresh review.")
            return row["revision"]
        if row["revision"] != expected_revision:
            raise StaleWorkRecordError("This work record changed. Refresh before editing.")
        db.execute("""INSERT INTO hq_native_workshop_plans
            (work_id,planned_minutes,planned_material_pence,planned_sale_rate_pence)
            VALUES (?,?,?,?) ON CONFLICT(work_id) DO UPDATE SET
            planned_minutes=excluded.planned_minutes,
            planned_material_pence=excluded.planned_material_pence,
            planned_sale_rate_pence=excluded.planned_sale_rate_pence""",
            (work_id, fields["planned_minutes"], fields["planned_material_pence"],
             fields["planned_sale_rate_pence"]))
        if fields["planned_stage_json"] is None:
            db.execute("DELETE FROM hq_native_workshop_stage_plans WHERE work_id=?", (work_id,))
        else:
            db.execute("""INSERT INTO hq_native_workshop_stage_plans(work_id,stage_json)
                VALUES (?,?) ON CONFLICT(work_id) DO UPDATE SET stage_json=excluded.stage_json""",
                (work_id, fields["planned_stage_json"]))
        db.execute("UPDATE hq_work_records SET revision=revision+1 WHERE id=? AND revision=?",
                   (work_id, expected_revision))
        revision = expected_revision + 1
        _audit_work(db, work_id, revision, "native_workshop_plan", before, fields)
        return revision


@native_work.route("/hq/work/<work_id>/review", methods=["GET", "POST"])
@required
def review_native_draft(work_id):
    try:
        record = native_work_record(work_id)
    except (ValueError, LookupError):
        abort(404)
    error = None
    status = 200
    if request.method == "POST":
        if request.content_length is None or request.content_length > 12000:
            abort(413)
        if not secrets.compare_digest(request.form.get("csrf", ""), session.get("csrf", "not-set")):
            abort(403)
        raw = request.form.get("revision", "")
        if not re.fullmatch(r"[0-9]{1,18}", raw):
            abort(400)
        try:
            action = request.form.get("action", "")
            if record["is_archived"] or record["status"] not in ("draft", "ready_for_review"):
                raise ValueError("Only unarchived drafts can be reviewed here")
            if action == "plan":
                save_workshop_plan(work_id, request.form, int(raw))
            elif action == "amounts":
                set_draft_financials(work_id, _draft_pence(request.form.get("price", "")),
                                     _draft_pence(request.form.get("deposit", "")), int(raw))
            elif action == "review":
                if record["status"] != "draft" or record["price_pence"] is None:
                    raise ValueError("Save a proposed price before marking this draft ready")
                change_work_status(work_id, "ready_for_review", int(raw))
            elif action == "approve":
                if record["status"] != "ready_for_review" or request.form.get("confirm") != "yes":
                    raise ValueError("Review the saved amounts and explicitly confirm internal approval")
                estimate_revision = None
                if request.form.get("confirm_labour_estimate") == "yes":
                    raw_estimate = request.form.get("estimate_revision", "")
                    if not re.fullmatch(r"[0-9]{1,18}", raw_estimate):
                        raise ValueError("Reload the exact labour estimate before approval")
                    estimate_revision = int(raw_estimate)
                change_work_status(work_id, "approved", int(raw),
                                   approved_estimate_revision=estimate_revision)
            else:
                abort(400)
            return redirect(url_for(".review_native_draft", work_id=work_id), 303)
        except StaleWorkRecordError as exc:
            error, status = str(exc), 409
        except (ValueError, LookupError) as exc:
            error, status = str(exc), 400
        except (OSError, sqlite3.Error):
            current_app.logger.exception("Native draft review unavailable")
            abort(503)
        record = native_work_record(work_id)
    guide = native_price_guidance(record, session.get("google_sub")) if (
        not record["is_archived"] and record["status"] in ("draft", "ready_for_review")) else None
    approval_estimate = None
    if (not record["is_archived"] and record["status"] == "ready_for_review"
            and record["service"] == "Bodywork & Paint" and not record.get("historical_job_ref")):
        with connect() as db:
            approval_estimate = approval_estimate_evidence(db, work_id)
    return render_template("native_draft_review.html", record=record, guide=guide,
                           csrf=session["csrf"], error=error, plan_stages=PLAN_STAGES,
                           approval_estimate=approval_estimate), status


# Vehicle details are edited in their own versioned operation, rather than
# silently changing a historical work record or reassigning ownership.
VEHICLE_KEYS = ("make", "model", "model_year", "registration")


def _vehicle_tables(db):
    db.execute("""CREATE TABLE IF NOT EXISTS hq_vehicle_edit_audit(
        id INTEGER PRIMARY KEY AUTOINCREMENT, vehicle_id TEXT NOT NULL,
        changed_fields TEXT NOT NULL, changed_at TEXT NOT NULL)""")


def _vehicle_revision(db, vehicle_id):
    return db.execute(
        "SELECT COALESCE(MAX(id),0) FROM hq_vehicle_edit_audit WHERE vehicle_id=?",
        (vehicle_id,)).fetchone()[0]


def _vehicle_fields(payload):
    values = {
        "make": _field(payload, "make", 60, True),
        "model": _field(payload, "model", 60, True),
        "model_year": _field(payload, "model_year", 4),
        "registration": _field(payload, "registration", 20).upper(),
    }
    year = values["model_year"]
    if year and (len(year) != 4 or not year.isascii() or not year.isdecimal()
                 or not 1950 <= int(year) <= date.today().year + 1):
        raise ValueError("Enter a valid vehicle year or leave it blank")
    if not re.fullmatch(r"[A-Z0-9 -]*", values["registration"]):
        raise ValueError("Enter a valid registration using letters, numbers, spaces or hyphens")
    return values


def native_vehicle_record(vehicle_id):
    """Owner-facing vehicle snapshot, including durable revision and lock state."""
    if not isinstance(vehicle_id, str) or not HEX_ID.fullmatch(vehicle_id):
        raise ValueError("Invalid vehicle reference")
    with connect() as db:
        _schema(db)
        _vehicle_tables(db)
        db.execute("BEGIN")
        row = db.execute("""SELECT v.*,c.name AS customer_name,
            (SELECT COALESCE(MAX(a.id),0) FROM hq_vehicle_edit_audit a
             WHERE a.vehicle_id=v.id) AS revision,
            EXISTS(SELECT 1 FROM hq_work_records w WHERE w.vehicle_id=v.id
                AND w.status NOT IN ('draft','ready_for_review')) AS locked
            FROM hq_vehicles v JOIN hq_customers c ON c.id=v.customer_id
            WHERE v.id=?""", (vehicle_id,)).fetchone()
    if row is None:
        raise LookupError("Vehicle not found")
    return dict(row)


def update_native_vehicle(vehicle_id, payload, expected_revision):
    """Owner-only vehicle correction under a SQLite write lock.

    Only vehicles with exclusively editable draft work may be updated.
    Approved/closed work retains its historical vehicle identity until a
    separately approved correction/versioning workflow is implemented.
    """
    if not isinstance(vehicle_id, str) or not HEX_ID.fullmatch(vehicle_id):
        raise ValueError("Invalid vehicle reference")
    if type(expected_revision) is not int or not 0 <= expected_revision < 2**63 - 1:
        raise ValueError("Invalid vehicle revision")
    values = _vehicle_fields(payload)
    with connect() as db:
        db.execute("PRAGMA foreign_keys=ON")
        _schema(db)
        _vehicle_tables(db)
        db.execute("BEGIN IMMEDIATE")
        row = db.execute("SELECT * FROM hq_vehicles WHERE id=?", (vehicle_id,)).fetchone()
        if row is None:
            raise LookupError("Vehicle not found")
        changed = [k for k in VEHICLE_KEYS if values[k] != row[k]]
        if not changed:
            return _vehicle_revision(db, vehicle_id)
        if db.execute("""SELECT 1 FROM hq_work_records WHERE vehicle_id=?
            AND status NOT IN ('draft','ready_for_review') LIMIT 1""",
            (vehicle_id,)).fetchone() is not None:
            raise ValueError("A linked job is approved or closed. Vehicle details are locked to protect the work history.")
        if _vehicle_revision(db, vehicle_id) != expected_revision:
            raise StaleWorkRecordError("This vehicle changed since you opened the editor. Reload before saving.")
        registration = values["registration"]
        if registration and db.execute("""SELECT 1 FROM hq_vehicles
            WHERE id != ? AND replace(upper(registration),' ','') =
                replace(upper(?),' ','') LIMIT 1""",
            (vehicle_id, registration)).fetchone() is not None:
            raise ValueError("That registration is already used by another HQ vehicle. Review the existing record.")
        db.execute("""UPDATE hq_vehicles SET make=?, model=?, model_year=?, registration=?
            WHERE id=?""", (*(values[k] for k in VEHICLE_KEYS), vehicle_id))
        # Store only changed field names. Never copy registration or vehicle
        # identifiers into a second audit column beyond the stable vehicle ID.
        db.execute("""INSERT INTO hq_vehicle_edit_audit(vehicle_id,changed_fields,changed_at)
            VALUES (?,?,?)""", (vehicle_id, ",".join(changed), _now()))
        return _vehicle_revision(db, vehicle_id)


@native_work.route("/hq/vehicles/<vehicle_id>/edit", methods=["GET", "POST"])
@required
def edit_vehicle(vehicle_id):
    try:
        current = native_vehicle_record(vehicle_id)
    except (ValueError, LookupError):
        abort(404)
    if request.method == "POST":
        if request.content_length is None or request.content_length > 8192:
            abort(413)
        if not secrets.compare_digest(request.form.get("csrf", ""), session.get("csrf", "not-set")):
            abort(403)
        raw_revision = request.form.get("revision", "")
        if not re.fullmatch(r"[0-9]{1,18}", raw_revision):
            abort(400)
        try:
            update_native_vehicle(vehicle_id, request.form.to_dict(flat=True), int(raw_revision))
        except StaleWorkRecordError as exc:
            current = native_vehicle_record(vehicle_id)
            return render_template("native_vehicle.html", vehicle=current, csrf=session["csrf"],
                                   values={}, error=str(exc)), 409
        except ValueError as exc:
            current = native_vehicle_record(vehicle_id)
            return render_template("native_vehicle.html", vehicle=current, csrf=session["csrf"],
                                   values=request.form, error=str(exc)), 400
        except (OSError, sqlite3.Error):
            current_app.logger.exception("Native vehicle edit unavailable")
            abort(503)
        return redirect(url_for(".edit_vehicle", vehicle_id=vehicle_id, saved="1"), 303)
    return render_template("native_vehicle.html", vehicle=current, csrf=session["csrf"],
                           values={}, error=None)


@native_work.route("/hq/work/<work_id>/work-list", methods=["GET", "POST"])
@required
def job_work_list(work_id):
    from hq_job_work_list import snapshot, save
    try:
        current = snapshot(work_id)
        if request.method == "POST":
            if request.content_length is None or request.content_length > 20000:
                abort(413)
            if not secrets.compare_digest(request.form.get("csrf", ""), session.get("csrf", "not-set")):
                abort(403)
            raw_version = request.form.get("version", "")
            if not re.fullmatch(r"[0-9]{1,18}", raw_version):
                abort(400)
            submitted = request.form.get("items", "")
            try:
                save(work_id, submitted, int(raw_version))
            except StaleWorkRecordError as exc:
                return render_template("hq_job_work_list.html", job=snapshot(work_id), csrf=session["csrf"],
                                       submitted=submitted, error=str(exc), conflict=True), 409
            except ValueError as exc:
                return render_template("hq_job_work_list.html", job=snapshot(work_id), csrf=session["csrf"],
                                       submitted=submitted, error=str(exc)), 400
            return redirect(url_for(".job_work_list", work_id=work_id, saved="1"), 303)
        return render_template("hq_job_work_list.html", job=current, csrf=session["csrf"])
    except LookupError:
        abort(404)
    except (OSError, sqlite3.Error):
        current_app.logger.exception("Job work list unavailable")
        abort(503)


@native_work.route("/hq/work/<work_id>/progress", methods=["GET", "POST"])
@required
def edit_work_progress(work_id):
    """Save an internal milestone on a canonical HQ job, never a booking/payment."""
    try:
        current = work_progress_snapshot(work_id)
    except (ValueError, LookupError):
        abort(404)
    except (OSError, sqlite3.Error):
        current_app.logger.exception("Work progress store unavailable")
        abort(503)
    if request.method == "POST":
        if request.content_length is None or request.content_length > 8192:
            abort(413)
        if not secrets.compare_digest(request.form.get("csrf", ""), session.get("csrf", "not-set")):
            abort(403)
        raw_revision = request.form.get("revision", "")
        if not re.fullmatch(r"[0-9]{1,18}", raw_revision):
            abort(400)
        try:
            record_work_progress(work_id, request.form.get("stage", ""),
                                 int(raw_revision), session.get("google_sub"))
        except StaleWorkRecordError as exc:
            latest = work_progress_snapshot(work_id)
            return render_template("hq_work_progress.html", work=latest,
                                   stages=WORK_STAGES, csrf=session["csrf"],
                                   error=str(exc)), 409
        except ValueError as exc:
            latest = work_progress_snapshot(work_id)
            return render_template("hq_work_progress.html", work=latest,
                                   stages=WORK_STAGES, csrf=session["csrf"],
                                   error=str(exc)), 400
        except (OSError, sqlite3.Error, RuntimeError):
            current_app.logger.exception("Work progress write unavailable")
            abort(503)
        return redirect(url_for(".edit_work_progress", work_id=work_id, saved="1"), 303)
    return render_template("hq_work_progress.html", work=current,
                           stages=WORK_STAGES, csrf=session["csrf"], error=None)


@native_work.route("/hq/work/<work_id>/time", methods=["GET", "POST"])
@required
def edit_work_time(work_id):
    """Owner-only actual-time ledger; public enquiries never see this page."""
    offset = 0
    if request.method == "GET":
        raw_offset = request.args.get("history_offset", "0")
        if not re.fullmatch(r"[0-9]{1,7}", raw_offset):
            abort(400)
        offset = int(raw_offset)
        if offset > 1000000 or offset % 100:
            abort(400)
    try:
        saved_entry_id = request.args.get("entry") if request.method == "GET" and request.args.get("saved") == "1" else None
        current = time_ledger_snapshot(work_id, offset, saved_entry_id=saved_entry_id,
                                       missing_rates=request.args.get("rates") == "missing")
    except (ValueError, LookupError):
        abort(404)
    except (OSError, sqlite3.Error):
        current_app.logger.exception("Work time store unavailable")
        abort(503)
    if request.method == "POST":
        if request.content_length is None or request.content_length > 8192:
            abort(413)
        if not secrets.compare_digest(request.form.get("csrf", ""), session.get("csrf", "not-set")):
            abort(403)
        revision = request.form.get("revision", "")
        if not re.fullmatch(r"[0-9]{1,18}", revision):
            abort(400)
        try:
            entry_id = append_work_time(work_id, request.form.to_dict(flat=True), int(revision),
                                        session.get("google_sub"))
        except (StaleWorkRecordError, ValueError) as exc:
            latest = time_ledger_snapshot(work_id)
            timer = timer_snapshot(work_id)
            operation = request.form.get("operation_id", "")
            values = request.form
            status = 409 if isinstance(exc, StaleWorkRecordError) else 400
            error = str(exc)
            # Another device may have finished a different session while this
            # form was open. Never relabel the submitted minutes as that timer.
            earlier_values = None
            if "earlier_start" in request.form or "earlier_end" in request.form:
                # An invalid dated entry must stay in its own form: reusing it as
                # manual labour would lose its interval and overlap validation.
                if not isinstance(exc, TimeEntryAlreadyUsedError):
                    earlier_values = request.form
                operation = timer["id"] if timer and timer["state"] == "review" else uuid.uuid4().hex
                values = {"minutes": str(timer["active_seconds"] // 60)} if timer and timer["state"] == "review" else {}
            elif timer and timer["state"] == "review" and operation != timer["id"]:
                operation = timer["id"]
                values = {"minutes": str(timer["active_seconds"] // 60)}
                error = "A different timer is awaiting review. Your previous submission was not saved. Review the measured time and select the activity again."
                status = 409
            elif isinstance(exc, TimeEntryAlreadyUsedError):
                # A previous operation may have been saved, reversed or discarded.
                # Never offer its submitted values again as a fresh manual entry.
                operation = timer["id"] if timer and timer["state"] == "review" else uuid.uuid4().hex
                values = {"minutes": str(timer["active_seconds"] // 60)} if timer and timer["state"] == "review" else {}
                error = "Previous submission not saved again. The time entry or timer was already used, corrected or closed. Check the ledger and timer history before recording any new labour."
                status = 409
            return render_template("hq_work_time.html", work=latest, stages=WORK_STAGES,
                csrf=session["csrf"], operation_id=operation,
                values=values, earlier_values=earlier_values, error=error, timer=timer,
                timer_operation=uuid.uuid4().hex, allowance_operation=uuid.uuid4().hex,
                timer_history=timer_history(work_id)), status, {"Cache-Control": "no-store"}
        except (OSError, sqlite3.Error, RuntimeError):
            current_app.logger.exception("Work time write unavailable")
            abort(503)
        return redirect(url_for(".edit_work_time", work_id=work_id, saved="1", entry=entry_id, _anchor="savedTime"), 303)
    timer = timer_snapshot(work_id)
    review = timer and timer["state"] == "review"
    # Keep the timer usable if the optional combined-cost view is unavailable.
    # The cost snapshot is internally consistent; never mix different work revisions.
    costs = None
    try:
        candidate = cost_overview_snapshot(work_id)
        if candidate["revision"] == current["revision"]:
            costs = candidate
    except (ValueError, LookupError, OSError, sqlite3.Error, RuntimeError):
        current_app.logger.warning("Timer combined cost overview unavailable")
    response = current_app.make_response(render_template("hq_work_time.html", work=current, stages=WORK_STAGES,
        csrf=session["csrf"], operation_id=timer["id"] if review else uuid.uuid4().hex,
        values={"minutes": str(timer["active_seconds"] // 60)} if review else {},
        error=None, timer=timer, timer_operation=uuid.uuid4().hex, allowance_operation=uuid.uuid4().hex,
        timer_history=timer_history(work_id), combined_costs=costs))
    response.headers["Cache-Control"] = "no-store"
    return response


@native_work.get("/hq/work/<work_id>/timer/status")
@required
def job_timer_live_status(work_id):
    try:
        response = jsonify(timer_live_status(work_id))
    except (ValueError, LookupError):
        abort(404)
    except (OSError, sqlite3.Error, RuntimeError):
        current_app.logger.exception("Timer live status unavailable")
        abort(503)
    response.headers["Cache-Control"] = "no-store"
    return response


@native_work.post("/hq/work/<work_id>/timer")
@required
def change_job_timer(work_id):
    if request.content_length is None or request.content_length > 2048:
        abort(413)
    if not secrets.compare_digest(request.form.get("csrf", ""), session.get("csrf", "not-set")):
        abort(403)
    revision = request.form.get("timer_revision", "")
    if not re.fullmatch(r"-1|[0-9]{1,18}", revision):
        abort(400)
    try:
        timer_transition(work_id, request.form.get("action", ""), int(revision),
                         request.form.get("operation_id", ""), request.form.get("timer_session", ""),
                         request.form.get("allowance_minutes", ""), request.form.get("reason", ""))
    except StaleWorkRecordError:
        return redirect(url_for(".edit_work_time", work_id=work_id, conflict="1"), 303)
    except (ValueError, LookupError) as exc:
        current = time_ledger_snapshot(work_id)
        timer = timer_snapshot(work_id)
        review = timer and timer["state"] == "review"
        return render_template("hq_work_time.html", work=current, stages=WORK_STAGES,
            csrf=session["csrf"], operation_id=timer["id"] if review else uuid.uuid4().hex,
            values={"minutes": str(timer["active_seconds"] // 60)} if review else {},
            error=str(exc), timer=timer, timer_operation=uuid.uuid4().hex, allowance_operation=uuid.uuid4().hex,
                 timer_history=timer_history(work_id)), 400
    except (OSError, sqlite3.Error):
        abort(503)
    anchor = "timerReview" if request.form.get("action") == "finish" else "serverTimer"
    return redirect(url_for(".edit_work_time", work_id=work_id, _anchor=anchor), 303)


@native_work.route("/hq/work/<work_id>/time/<entry_id>/void", methods=["POST"])
@required
def void_work_time_entry(work_id, entry_id):
    if request.content_length is None or request.content_length > 2048:
        abort(413)
    if not secrets.compare_digest(request.form.get("csrf", ""), session.get("csrf", "not-set")):
        abort(403)
    revision = request.form.get("revision", "")
    if not re.fullmatch(r"[0-9]{1,18}", revision):
        abort(400)
    try:
        void_work_time(work_id, entry_id, int(revision), session.get("google_sub"))
    except StaleWorkRecordError:
        return redirect(url_for(".edit_work_time", work_id=work_id, conflict="1"), 303)
    except (ValueError, LookupError):
        abort(400)
    except (OSError, sqlite3.Error, RuntimeError):
        current_app.logger.exception("Work time reversal unavailable")
        abort(503)
    return redirect(url_for(".edit_work_time", work_id=work_id, voided="1"), 303)


@native_work.post("/hq/work/<work_id>/time/<entry_id>/restore")
@required
def restore_work_time_entry(work_id, entry_id):
    if request.content_length is None or request.content_length > 2048:
        abort(413)
    if not secrets.compare_digest(request.form.get("csrf", ""), session.get("csrf", "not-set")):
        abort(403)
    revision = request.form.get("revision", "")
    if not re.fullmatch(r"[0-9]{1,18}", revision) or request.form.get("confirm") != "yes":
        abort(400)
    try:
        restore_voided_work_time(work_id, entry_id, int(revision), session.get("google_sub"))
    except StaleWorkRecordError:
        return redirect(url_for(".edit_work_time", work_id=work_id, conflict="1", history="1"), 303)
    except ValueError:
        return redirect(url_for(".edit_work_time", work_id=work_id, restore_blocked="1", history="1"), 303)
    except LookupError:
        abort(404)
    except (OSError, sqlite3.Error, RuntimeError):
        current_app.logger.exception("Restoring reversed work time is unavailable")
        abort(503)
    return redirect(url_for(".edit_work_time", work_id=work_id, restored="1"), 303)


@native_work.post("/hq/work/<work_id>/time/<entry_id>/rate")
@required
def correct_time_entry_rate(work_id, entry_id):
    if request.content_length is None or request.content_length > 2048:
        abort(413)
    if not secrets.compare_digest(request.form.get("csrf", ""), session.get("csrf", "not-set")):
        abort(403)
    revision = request.form.get("revision", "")
    if not re.fullmatch(r"[0-9]{1,18}", revision):
        abort(400)
    rate_filter = "missing" if request.args.get("rates") == "missing" else None
    try:
        correct_work_time_rate(work_id, entry_id, request.form.to_dict(flat=True),
                               int(revision), session.get("google_sub"))
    except StaleWorkRecordError:
        return redirect(url_for(".edit_work_time", work_id=work_id, conflict="1", rates=rate_filter, _anchor="rateResult"), 303)
    except (ValueError, LookupError):
        return redirect(url_for(".edit_work_time", work_id=work_id, rate_invalid="1", rates=rate_filter, _anchor="rateResult"), 303)
    except (OSError, sqlite3.Error, RuntimeError):
        current_app.logger.exception("Work time rate correction unavailable")
        abort(503)
    return redirect(url_for(".edit_work_time", work_id=work_id, rate_corrected="1", rates=rate_filter, _anchor="rateResult"), 303)


@native_work.post("/hq/work/<work_id>/time/<entry_id>/minutes")
@required
def correct_time_entry_minutes(work_id, entry_id):
    if request.content_length is None or request.content_length > 2048:
        abort(413)
    if not secrets.compare_digest(request.form.get("csrf", ""), session.get("csrf", "not-set")):
        abort(403)
    revision = request.form.get("revision", "")
    if not re.fullmatch(r"[0-9]{1,18}", revision):
        abort(400)
    try:
        correct_work_time_minutes(work_id, entry_id, request.form.to_dict(flat=True),
                                  int(revision), session.get("google_sub"))
    except StaleWorkRecordError:
        return redirect(url_for(".edit_work_time", work_id=work_id, conflict="1"), 303)
    except (ValueError, LookupError):
        return redirect(url_for(".edit_work_time", work_id=work_id, minutes_invalid="1"), 303)
    except (OSError, sqlite3.Error, RuntimeError):
        current_app.logger.exception("Work time minutes correction unavailable")
        abort(503)
    return redirect(url_for(".edit_work_time", work_id=work_id, minutes_corrected="1"), 303)


@native_work.route("/hq/work/<work_id>/materials", methods=["GET", "POST"])
@required
def edit_work_materials(work_id):
    """Actual material-use ledger; never an automatic stock or finance write."""
    offset = 0
    if request.method == "GET":
        raw_offset = request.args.get("history_offset", "0")
        if not re.fullmatch(r"[0-9]{1,7}", raw_offset):
            abort(400)
        offset = int(raw_offset)
        if offset > 1000000 or offset % 100:
            abort(400)
    try:
        current = material_ledger_snapshot(work_id, offset)
    except (ValueError, LookupError):
        abort(404)
    except (OSError, sqlite3.Error):
        current_app.logger.exception("Materials ledger unavailable")
        abort(503)
    if request.method == "POST":
        if request.content_length is None or request.content_length > 8192:
            abort(413)
        if not secrets.compare_digest(request.form.get("csrf", ""), session.get("csrf", "not-set")):
            abort(403)
        raw_revision = request.form.get("revision", "")
        if not re.fullmatch(r"[0-9]{1,18}", raw_revision):
            abort(400)
        try:
            append_work_material(work_id, request.form.to_dict(flat=True), int(raw_revision),
                                 session.get("google_sub"))
        except (StaleWorkRecordError, ValueError) as exc:
            latest = material_ledger_snapshot(work_id)
            status = 409 if isinstance(exc, StaleWorkRecordError) else 400
            used = isinstance(exc, MaterialEntryAlreadyUsedError)
            return render_template("hq_work_materials.html", work=latest, units=UNITS,
                csrf=session["csrf"], operation_id=uuid.uuid4().hex if used else request.form.get("operation_id", ""),
                values={} if used else request.form, error=str(exc)), status, {"Cache-Control": "no-store"}
        except (OSError, sqlite3.Error, RuntimeError):
            current_app.logger.exception("Material usage write unavailable")
            abort(503)
        return redirect(url_for(".edit_work_materials", work_id=work_id, saved="1"), 303)
    return render_template("hq_work_materials.html", work=current, units=UNITS,
        csrf=session["csrf"], operation_id=uuid.uuid4().hex, values={}, error=None)


@native_work.route("/hq/work/<work_id>/materials/<entry_id>/void", methods=["POST"])
@required
def void_work_material_entry(work_id, entry_id):
    if request.content_length is None or request.content_length > 2048:
        abort(413)
    if not secrets.compare_digest(request.form.get("csrf", ""), session.get("csrf", "not-set")):
        abort(403)
    raw_revision = request.form.get("revision", "")
    if not re.fullmatch(r"[0-9]{1,18}", raw_revision):
        abort(400)
    try:
        void_work_material(work_id, entry_id, int(raw_revision), session.get("google_sub"))
    except StaleWorkRecordError:
        return redirect(url_for(".edit_work_materials", work_id=work_id, conflict="1"), 303)
    except (ValueError, LookupError):
        abort(400)
    except (OSError, sqlite3.Error, RuntimeError):
        current_app.logger.exception("Material reversal unavailable")
        abort(503)
    return redirect(url_for(".edit_work_materials", work_id=work_id, voided="1"), 303)


@native_work.post("/hq/work/<work_id>/materials/<entry_id>/cost")
@required
def correct_material_entry_cost(work_id, entry_id):
    if request.content_length is None or request.content_length > 2048:
        abort(413)
    if not secrets.compare_digest(request.form.get("csrf", ""), session.get("csrf", "not-set")):
        abort(403)
    revision = request.form.get("revision", "")
    if not re.fullmatch(r"[0-9]{1,18}", revision):
        abort(400)
    try:
        correct_work_material_cost(work_id, entry_id, request.form.to_dict(flat=True),
                                   int(revision), session.get("google_sub"))
    except StaleWorkRecordError:
        return redirect(url_for(".edit_work_materials", work_id=work_id, conflict="1"), 303)
    except (ValueError, LookupError):
        return redirect(url_for(".edit_work_materials", work_id=work_id, cost_invalid="1"), 303)
    except (OSError, sqlite3.Error, RuntimeError):
        current_app.logger.exception("Material cost correction unavailable")
        abort(503)
    return redirect(url_for(".edit_work_materials", work_id=work_id, cost_corrected="1"), 303)


@native_work.route("/hq/work/archived", methods=["GET"])
@required
def archived_work_index():
    """Owner-only list of archived native records, never a public endpoint."""
    raw_offset = request.args.get("offset", "0")
    if not re.fullmatch(r"[0-9]{1,6}", raw_offset) or int(raw_offset) > 100000:
        abort(400)
    try:
        listing = list_archived_work(int(raw_offset))
    except (OSError, sqlite3.Error):
        current_app.logger.exception("Archived work list unavailable")
        abort(503)
    return render_template("hq_work_archive.html", listing=listing, current=None,
                           csrf=session["csrf"], error=None)


@native_work.route("/hq/work/<work_id>/archive", methods=["GET", "POST"])
@required
def archive_work(work_id):
    """Versioned archive/restore. No lifecycle, payment or provider side effects."""
    try:
        current = archived_work_snapshot(work_id)
    except (ValueError, LookupError):
        abort(404)
    except (OSError, sqlite3.Error):
        current_app.logger.exception("Native work archive unavailable")
        abort(503)
    if request.method == "POST":
        if request.content_length is None or request.content_length > 2048:
            abort(413)
        if not secrets.compare_digest(request.form.get("csrf", ""), session.get("csrf", "not-set")):
            abort(403)
        raw_revision = request.form.get("revision", "")
        if not re.fullmatch(r"[0-9]{1,18}", raw_revision):
            abort(400)
        try:
            set_work_archived(work_id, request.form.get("action", ""),
                              int(raw_revision), request.form.get("operation_id", ""))
        except (StaleWorkRecordError, ValueError) as exc:
            latest = archived_work_snapshot(work_id)
            return render_template("hq_work_archive.html", current=latest,
                listing=None, csrf=session["csrf"], operation_id=uuid.uuid4().hex,
                error=str(exc)), 409 if isinstance(exc, StaleWorkRecordError) else 400
        except (OSError, sqlite3.Error):
            current_app.logger.exception("Native work archive write unavailable")
            abort(503)
        return redirect(url_for(".archive_work", work_id=work_id, saved="1"), 303)
    return render_template("hq_work_archive.html", current=current, listing=None,
                           csrf=session["csrf"], operation_id=uuid.uuid4().hex,
                           error=None)


@native_work.get("/hq/work/<work_id>/costs")
@required
def work_cost_overview(work_id):
    """Private, point-in-time recorded-cost report; never infer final profit."""
    try:
        snapshot = cost_overview_snapshot(work_id)
    except (ValueError, LookupError):
        abort(404)
    except (OSError, sqlite3.Error):
        current_app.logger.exception("Native work cost overview unavailable")
        abort(503)
    from hq_price_resolution import DISPUTE_STATES, extra_history
    try:
        with closing(connect()) as db:
            extras = extra_history(db, work_id, limit=1)
    except (OSError, sqlite3.Error):
        current_app.logger.exception("Extra charge marker unavailable")
        extras = []
    response = current_app.make_response(render_template(
        "hq_work_cost_overview.html", work=snapshot, price_extra=extras[0] if extras else None,
        extra_states=DISPUTE_STATES))
    response.headers["Cache-Control"] = "no-store"
    return response


@native_work.get("/hq/work/<work_id>/costs.pdf")
@required
def work_cost_review_pdf(work_id):
    """Serve a real private PDF for in-app and mobile browsers without Print."""
    from flask import send_file
    from hq_work_cost_pdf import render

    try:
        snapshot = cost_overview_snapshot(work_id)
    except (ValueError, LookupError):
        abort(404)
    except (OSError, sqlite3.Error):
        current_app.logger.exception("Native work cost PDF unavailable")
        abort(503)
    try:
        pdf = render(snapshot)
    except (OSError, ValueError):
        current_app.logger.exception("Native work cost PDF rendering unavailable")
        abort(503)

    response = send_file(pdf, mimetype="application/pdf",
                         as_attachment=request.args.get("download") == "1",
                         download_name="tommy-tints-private-cost-review.pdf",
                         conditional=False, etag=False, max_age=0)
    # Never cache an owner cost report in the PWA, browser or edge.
    response.headers.update({"Cache-Control": "private, no-store",
                             "Referrer-Policy": "no-referrer",
                             "X-Content-Type-Options": "nosniff",
                             "X-Robots-Tag": "noindex, nofollow"})
    return response


@native_work.route("/hq/work/<work_id>/expenses", methods=["GET", "POST"])
@required
def edit_work_expenses(work_id):
    """Canonical owner-only job allocations; never a payment, invoice or stock write."""
    try:
        current = expense_ledger_snapshot(work_id)
    except (ValueError, LookupError):
        abort(404)
    except (OSError, sqlite3.Error):
        current_app.logger.exception("Expenses ledger unavailable")
        abort(503)
    if request.method == "POST":
        if request.content_length is None or request.content_length > 8192:
            abort(413)
        if not secrets.compare_digest(request.form.get("csrf", ""), session.get("csrf", "not-set")):
            abort(403)
        revision = request.form.get("revision", "")
        if not re.fullmatch(r"[0-9]{1,18}", revision):
            abort(400)
        try:
            append_work_expense(work_id, request.form.to_dict(flat=True), int(revision),
                                session.get("google_sub"))
        except (StaleWorkRecordError, ValueError) as exc:
            latest = expense_ledger_snapshot(work_id)
            status = 409 if isinstance(exc, StaleWorkRecordError) else 400
            return render_template("hq_work_expenses.html", work=latest,
                expense_types=EXPENSE_TYPES, csrf=session["csrf"],
                operation_id=request.form.get("operation_id", ""), values=request.form,
                error=str(exc)), status
        except (OSError, sqlite3.Error, RuntimeError):
            current_app.logger.exception("Expense allocation unavailable")
            abort(503)
        return redirect(url_for(".edit_work_expenses", work_id=work_id, saved="1"), 303)
    return render_template("hq_work_expenses.html", work=current,
        expense_types=EXPENSE_TYPES, csrf=session["csrf"],
        operation_id=uuid.uuid4().hex, values={}, error=None)


@native_work.route("/hq/work/<work_id>/expenses/<entry_id>/void", methods=["POST"])
@required
def void_work_expense_entry(work_id, entry_id):
    if request.content_length is None or request.content_length > 2048:
        abort(413)
    if not secrets.compare_digest(request.form.get("csrf", ""), session.get("csrf", "not-set")):
        abort(403)
    revision = request.form.get("revision", "")
    if not re.fullmatch(r"[0-9]{1,18}", revision):
        abort(400)
    try:
        void_work_expense(work_id, entry_id, int(revision), session.get("google_sub"))
    except StaleWorkRecordError:
        return redirect(url_for(".edit_work_expenses", work_id=work_id, conflict="1"), 303)
    except (ValueError, LookupError):
        abort(400)
    except (OSError, sqlite3.Error, RuntimeError):
        current_app.logger.exception("Expense reversal unavailable")
        abort(503)
    return redirect(url_for(".edit_work_expenses", work_id=work_id, voided="1"), 303)


@native_work.post("/hq/work/<work_id>/expenses/<entry_id>/cost")
@required
def correct_expense_entry_cost(work_id, entry_id):
    if request.content_length is None or request.content_length > 2048:
        abort(413)
    if not secrets.compare_digest(request.form.get("csrf", ""), session.get("csrf", "not-set")):
        abort(403)
    revision = request.form.get("revision", "")
    if not re.fullmatch(r"[0-9]{1,18}", revision):
        abort(400)
    try:
        correct_work_expense_cost(work_id, entry_id, request.form.to_dict(flat=True),
                                  int(revision), session.get("google_sub"))
    except StaleWorkRecordError:
        return redirect(url_for(".edit_work_expenses", work_id=work_id, conflict="1"), 303)
    except (ValueError, LookupError):
        return redirect(url_for(".edit_work_expenses", work_id=work_id, cost_invalid="1"), 303)
    except (OSError, sqlite3.Error, RuntimeError):
        current_app.logger.exception("Expense cost correction unavailable")
        abort(503)
    return redirect(url_for(".edit_work_expenses", work_id=work_id, cost_corrected="1"), 303)


@native_work.get('/hq/timer')
@required
def timer_jobs():
    from hq_core_records import search_work_records
    query=request.args.get('q','')
    offset=request.args.get('offset','0')
    recovery_offset=request.args.get('recovery_offset','0')
    if (not re.fullmatch(r"[0-9]{1,6}", offset)
            or not re.fullmatch(r"[0-9]{1,6}", recovery_offset)
            or int(recovery_offset) > 100000):
        abort(400)
    try:
        page=search_work_records(query=query,kind='job',limit=50,offset=int(offset),match_all_terms=True)
    except ValueError:
        abort(400)
    except (OSError, sqlite3.Error, RuntimeError):
        current_app.logger.exception('Timer job lookup unavailable')
        abort(503)
    try:
        unfinished = open_timer_jobs(offset=int(recovery_offset))
    except (OSError, sqlite3.Error, RuntimeError):
        current_app.logger.exception('Timer recovery unavailable')
        abort(503)
    # Alert storage failure must not prevent recovering or stopping a timer.
    import hq_timer_alerts
    try:
        alerts = hq_timer_alerts.inbox()
    except (OSError, sqlite3.Error, RuntimeError):
        current_app.logger.warning("Timer alert summary unavailable")
        alerts = None
    response = current_app.make_response(render_template('timer_jobs.html',page=page,query=query,
        unfinished=unfinished,alerts=alerts,csrf=session["csrf"]))
    response.headers["Cache-Control"] = "no-store"
    return response


@native_work.get("/hq/timer/alerts")
@required
def timer_alert_inbox():
    import hq_timer_alerts
    try:
        alerts = hq_timer_alerts.inbox()
    except (OSError, sqlite3.Error, RuntimeError):
        current_app.logger.exception("Timer alert inbox unavailable")
        abort(503)
    response = current_app.make_response(render_template("timer_alerts.html",
        alerts=alerts, csrf=session["csrf"]))
    response.headers["Cache-Control"] = "no-store"
    return response


@native_work.post("/hq/timer/alerts")
@required
def update_timer_alert_inbox():
    import hq_timer_alerts
    if request.content_length is None or request.content_length > 2048:
        abort(413)
    if not secrets.compare_digest(request.form.get("csrf", ""), session.get("csrf", "not-set")):
        abort(403)
    try:
        action = request.form.get("action")
        if action == "scan":
            hq_timer_alerts.scan()
        elif action == "acknowledge":
            hq_timer_alerts.acknowledge(request.form.get("alert_id", ""), session.get("google_sub"))
        else:
            abort(400)
    except (ValueError, LookupError):
        abort(400)
    except (OSError, sqlite3.Error, RuntimeError):
        current_app.logger.exception("Timer alert update unavailable")
        abort(503)
    return redirect(url_for(".timer_alert_inbox"), 303)


@native_work.cli.command("scan-timer-alerts")
def scan_timer_alerts_command():
    """One local scan; no network or messages. Invoke from a trusted worker."""
    import click
    import hq_timer_alerts
    click.echo("Timer alerts created: " + str(hq_timer_alerts.scan()))



@native_work.get("/hq/timer/alerts/push/")
@required
def timer_push_devices():
    import hq_timer_push as push
    try:
        records = push.devices(session.get("google_sub"))
        import hq_timer_push_preview as preview
        readiness = preview.summary(session.get("google_sub"))
        import hq_today_push as today_push
        today_readiness = today_push.summary(session.get("google_sub"))
        from hq_today_webpush import reviewed_transport, reviewed_test_transport, configuration_status
        manual_today_ready = reviewed_transport() is not None
        manual_test_ready = reviewed_test_transport() is not None
        today_configuration_status = configuration_status()
    except (ValueError, OSError, sqlite3.Error, RuntimeError):
        abort(503)
    response = current_app.make_response(render_template("timer_push_devices.html",
        devices=records, readiness=readiness, today_readiness=today_readiness, manual_today_ready=manual_today_ready, manual_test_ready=manual_test_ready, today_configuration_status=today_configuration_status, public_key=push.public_key(), csrf=session["csrf"], operation_id=uuid.uuid4().hex))
    response.headers["Cache-Control"] = "no-store"
    return response


@native_work.post("/hq/timer/alerts/push/")
@required
def update_timer_push_devices():
    import hq_timer_push as push
    if request.content_length is None or request.content_length > 8192:
        abort(413)
    if not secrets.compare_digest(request.form.get("csrf", ""), session.get("csrf", "not-set")):
        abort(403)
    actor = session.get("google_sub")
    try:
        action = request.form.get("action")
        if action == "enroll":
            push.enroll(actor, endpoint=request.form.get("endpoint"),
                p256dh=request.form.get("p256dh"), auth_key=request.form.get("auth_key"),
                application_key=request.form.get("application_key"), consent=request.form.get("consent"),
                operation_id=request.form.get("operation_id"))
            response = jsonify(enrolled=True)
            response.headers["Cache-Control"] = "no-store"
            return response
        if action in ("today_send_reviewed", "today_push_test"):
            # Never infer authority from a posted identity or device selection.
            from hq_auth import active_session
            from hq_today_webpush import reviewed_transport, reviewed_test_transport
            from hq_today_delivery import dispatch_once
            from hq_owner_push_test import dispatch_test_once
            authenticated = active_session()
            if authenticated is None or authenticated["subject"] != actor:
                abort(403)
            revision = request.form.get("revision", "")
            consent_revision = request.form.get("consent_revision", "")
            device = request.form.get("device_id", "")
            test = action == "today_push_test"
            if (not re.fullmatch(r"[0-9a-f]{64}", device) or
                    not re.fullmatch(r"[0-9]{1,18}", revision) or
                    (not test and not re.fullmatch(r"[0-9]{1,18}", consent_revision)) or
                    request.form.get("choice") != ("send_test" if test else "send_reviewed")):
                abort(400)
            transport = reviewed_test_transport() if test else reviewed_transport()
            if transport is None:
                abort(503)
            if test:
                outcome = dispatch_test_once(actor, device, int(revision), transport=transport)
            else:
                outcome = dispatch_once(actor, device, int(revision), int(consent_revision), transport=transport)
            page = "hq_owner_push_test_result.html" if test else "hq_today_delivery_result.html"
            response = current_app.make_response(render_template(page, outcome=outcome))
            response.headers["Cache-Control"] = "no-store"
            return response
        if action == "today_consent":
            import hq_today_push as today_push
            revision = request.form.get("revision", "")
            consent_revision = request.form.get("consent_revision", "")
            choice = request.form.get("choice")
            if (not re.fullmatch(r"[0-9]{1,18}", revision) or
                    not re.fullmatch(r"[0-9]{1,18}", consent_revision) or choice not in ("enable", "disable")):
                abort(400)
            today_push.set_consent(actor, request.form.get("device_id"), int(revision),
                                   int(consent_revision), choice == "enable")
            return redirect(url_for(".timer_push_devices"), 303)
        if action == "preview_consent":
            import hq_timer_push_preview as preview
            revision = request.form.get("revision", "")
            consent_revision = request.form.get("consent_revision", "")
            choice = request.form.get("choice")
            if (not re.fullmatch(r"[0-9]{1,18}", revision) or
                    not re.fullmatch(r"[0-9]{1,18}", consent_revision) or choice not in ("enable", "disable")):
                abort(400)
            preview.set_consent(actor, request.form.get("device_id"), int(revision),
                                int(consent_revision), choice == "enable")
            return redirect(url_for(".timer_push_devices"), 303)
        if action == "revoke":
            revision = request.form.get("revision", "")
            if not re.fullmatch(r"[0-9]{1,18}", revision):
                abort(400)
            push.revoke(actor, request.form.get("device_id"), int(revision))
            return redirect(url_for(".timer_push_devices"), 303)
        abort(400)
    except (ValueError, LookupError):
        abort(400)
    except (OSError, sqlite3.Error, RuntimeError):
        current_app.logger.warning("Private timer device enrollment unavailable")
        abort(503)


@native_work.get("/hq/timer/alerts/push/sw.js")
def timer_push_worker():
    # Public static code only. The default service worker scope is this narrow
    # device setup path; it cannot intercept owner or customer app navigation.
    response = current_app.send_static_file("timer-push-sw.js")
    response.headers["Cache-Control"] = "no-store"
    return response


# Private planned lead assignment, separate from actual labour and payroll.
from hq_staff_allocation import register as register_staff_allocation
register_staff_allocation(native_work)

# Private workshop physical material inventory, separate from job costing.
from hq_workshop_stock import register as register_workshop_stock
register_workshop_stock(native_work)

# Private, customer-safe saved labour valuation and PDF.
import hq_labour_breakdown  # noqa: E402,F401

# Private versioned worksheet-equivalent price resolution scenarios.
from hq_price_resolution import register as register_price_resolution
register_price_resolution(native_work)

import hq_grouped_job_pdf  # noqa: E402,F401

import hq_material_usage_calculator  # noqa: E402,F401

import hq_job_price_room  # noqa: E402,F401

from hq_job_directory import job_directory_return_url, register_job_directory
register_job_directory(native_work)
