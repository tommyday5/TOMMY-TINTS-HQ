"""Owner-only canonical HQ customer directory and customer work history.

Read-only views of HQ's existing SQLite records. Search never queries Sheets,
touches providers, or exposes customer data to public bookings clients.
"""
import os
import re
import secrets
import sqlite3
import hashlib
import hmac
import json
import uuid
from datetime import datetime, timezone

from flask import Blueprint, abort, current_app, redirect, render_template, request, session, url_for
from customer_request_store import connect
from hq_auth import required
from hq_core_records import _schema
from customer_edits import _tables as customer_edit_tables
from hq_work_progress import _actor_fingerprint
from hq_customer_archive import (
    _tables as _archive_tables, archive_status, set_archived,
    StaleCustomerArchive, CustomerArchiveRetryConflict,
)

customer_directory = Blueprint("customer_directory", __name__)
HEX_ID = re.compile(r"[0-9a-f]{32}\Z")
PAGE_SIZE = 25


def find_customers(query="", offset=0, archived=False):
    """A single-snapshot, bounded active or archived customer lookup."""
    if not isinstance(query, str) or len(query) > 80:
        raise ValueError("Enter a search of 80 characters or fewer")
    if type(offset) is not int or not 0 <= offset <= 100000:
        raise ValueError("Invalid page offset")
    if type(archived) is not bool:
        raise ValueError("Invalid archive scope")
    term = query.strip()
    clause = (" WHERE EXISTS" if archived else " WHERE NOT EXISTS") + (
        " (SELECT 1 FROM hq_customer_archive_state a "
        "WHERE a.customer_id=c.id AND a.is_archived=1)")
    args = []
    if term:
        clause += """ AND (
            instr(lower(c.name),lower(?))>0 OR
            instr(lower(c.email),lower(?))>0 OR
            instr(lower(c.phone),lower(?))>0 OR
            EXISTS(SELECT 1 FROM hq_vehicles v WHERE v.customer_id=c.id
                   AND instr(lower(v.registration),lower(?))>0))"""
        args = [term] * 4
    with connect() as db:
        _schema(db)
        _archive_tables(db)
        db.execute("BEGIN")
        total = db.execute("SELECT count(*) FROM hq_customers c" + clause, args).fetchone()[0]
        rows = db.execute("""SELECT c.id,c.name,c.email,c.phone,
            (SELECT count(*) FROM hq_vehicles v WHERE v.customer_id=c.id) AS vehicles,
            (SELECT count(*) FROM hq_work_records w WHERE w.customer_id=c.id) AS works
            FROM hq_customers c""" + clause +
            " ORDER BY c.name COLLATE NOCASE,c.id LIMIT ? OFFSET ?",
            (*args, PAGE_SIZE, offset)).fetchall()
    return total, [dict(row) for row in rows]


def customer_snapshot(customer_id):
    """Owner-facing profile with canonical IDs; no unverified financial totals."""
    if not isinstance(customer_id, str) or not HEX_ID.fullmatch(customer_id):
        raise ValueError("Invalid HQ customer reference")
    with connect() as db:
        _schema(db)
        db.execute("BEGIN")
        row = db.execute("""SELECT id,name,email,phone,source_request_id,created_at
            FROM hq_customers WHERE id=?""", (customer_id,)).fetchone()
        if row is None:
            raise LookupError("HQ customer not found")
        vehicles = [dict(v) for v in db.execute("""SELECT id,make,model,model_year,
            registration FROM hq_vehicles WHERE customer_id=?
            ORDER BY make COLLATE NOCASE,model COLLATE NOCASE,id""", (customer_id,))]
        work = [dict(w) for w in db.execute("""SELECT id,source_request_id,kind,
            service,status,preferred_date,preferred_time,revision
            FROM hq_work_records WHERE customer_id=?
            ORDER BY created_at DESC,id DESC LIMIT 100""", (customer_id,))]
        work_count = db.execute(
            "SELECT count(*) FROM hq_work_records WHERE customer_id=?", (customer_id,)
        ).fetchone()[0]
    return dict(row), vehicles, work, work_count


@customer_directory.after_request
def private_headers(response):
    response.headers["Cache-Control"] = "private, no-store"
    response.headers["X-Robots-Tag"] = "noindex, nofollow"
    return response


@customer_directory.route("/hq/customers", methods=["GET", "POST"])
@required
def directory():
    query, offset, scope = "", 0, "active"
    if request.method == "POST":
        if request.content_length is None or request.content_length > 1200:
            abort(413)
        if not secrets.compare_digest(request.form.get("csrf", ""),
                                      session.get("csrf", "not-set")):
            abort(403)
        query = request.form.get("q", "")
        scope = request.form.get("scope", "active")
        if scope not in ("active", "archived"):
            abort(400)
        raw_offset = request.form.get("offset", "0")
        if not re.fullmatch(r"(?:0|[1-9][0-9]{0,5})", raw_offset):
            abort(400)
        offset = int(raw_offset)
    try:
        total, customers = find_customers(query, offset, archived=(scope == "archived"))
    except ValueError:
        abort(400)
    except (OSError, sqlite3.Error):
        current_app.logger.exception("HQ customer directory unavailable")
        abort(503)
    return render_template("hq_customer_directory.html", query=query, offset=offset,
                           page_size=PAGE_SIZE, total=total, customers=customers,
                           scope=scope, csrf=session["csrf"])


@customer_directory.get("/hq/customers/<customer_id>")
@required
def profile(customer_id):
    try:
        customer, vehicles, work, work_count = customer_snapshot(customer_id)
        archived, archive_revision = archive_status(customer_id)
    except (ValueError, LookupError):
        abort(404)
    except (OSError, sqlite3.Error):
        current_app.logger.exception("HQ customer profile unavailable")
        abort(503)
    from hq_property_jobs import property_jobs
    return render_template("hq_customer_profile.html", property_cards=property_jobs(customer=customer_id), customer=customer,
                           vehicles=vehicles, work=work, work_count=work_count,
                           archived=archived, archive_revision=archive_revision,
                           operation_id=uuid.uuid4().hex, csrf=session["csrf"])


@customer_directory.post("/hq/customers/<customer_id>/archive")
@required
def change_customer_directory_archive(customer_id):
    """Hide/restore a customer from the active directory, not from linked records."""
    if not HEX_ID.fullmatch(customer_id):
        abort(404)
    if request.content_length is None or request.content_length > 2048:
        abort(413)
    if not secrets.compare_digest(request.form.get("csrf", ""),
                                  session.get("csrf", "not-set")):
        abort(403)
    archived_value = request.form.get("archived", "")
    revision_value = request.form.get("revision", "")
    if archived_value not in ("0", "1") or not re.fullmatch(r"(?:0|[1-9][0-9]{0,17})", revision_value):
        abort(400)
    try:
        set_archived(customer_id, archived_value == "1", int(revision_value),
                     request.form.get("operation_id", ""), session.get("google_sub"))
    except LookupError:
        abort(404)
    except StaleCustomerArchive as exc:
        abort(409, description=str(exc))
    except CustomerArchiveRetryConflict as exc:
        abort(409, description=str(exc))
    except ValueError:
        abort(400)
    except (OSError, sqlite3.Error):
        current_app.logger.exception("HQ customer archive unavailable")
        abort(503)
    return redirect(url_for(".profile", customer_id=customer_id), code=303)


class CustomerCreationConflict(Exception):
    """An idempotency token was reused for a different owner-entered contact."""


def _new_customer_fields(payload):
    """Validate a standalone owner-created contact, without claiming Sheets identity."""
    if not hasattr(payload, "get"):
        raise ValueError("Invalid contact submission")
    fields = {}
    limits = {"name": 160, "email": 254, "phone": 40,
              "address": 240, "postcode": 12}
    for key, limit in limits.items():
        value = payload.get(key, "")
        if not isinstance(value, str) or len(value) > limit + 20:
            raise ValueError("Invalid " + key)
        fields[key] = value.strip()
        if len(fields[key]) > limit:
            raise ValueError("Oversized " + key)
    fields["email"] = fields["email"].casefold()
    fields["postcode"] = " ".join(fields["postcode"].upper().split())
    if not fields["name"]:
        raise ValueError("Enter a customer name")
    if not fields["email"] and not fields["phone"] and payload.get("contact_unknown") != "yes":
        raise ValueError("Enter an email address or telephone number, or explicitly confirm contact details are not recorded")
    if fields["email"] and not re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", fields["email"]):
        raise ValueError("Enter a valid customer email")
    if fields["phone"] and not re.fullmatch(r"[+0-9 ()-]{7,40}", fields["phone"]):
        raise ValueError("Enter a valid customer telephone number")
    if fields["phone"] and len(re.sub(r"\D", "", fields["phone"])) < 7:
        raise ValueError("Enter a valid customer telephone number")
    operation_id = payload.get("operation_id", "")
    if not isinstance(operation_id, str) or not HEX_ID.fullmatch(operation_id):
        raise ValueError("Invalid customer submission identifier")
    return fields, operation_id


def _customer_creation_tables(db):
    db.execute("""CREATE TABLE IF NOT EXISTS hq_standalone_customer_creations(
        operation_id TEXT PRIMARY KEY,
        customer_id TEXT NOT NULL UNIQUE REFERENCES hq_customers(id),
        payload_fingerprint TEXT NOT NULL,
        actor_fingerprint TEXT NOT NULL,
        created_at TEXT NOT NULL)""")
    db.execute("""CREATE TABLE IF NOT EXISTS hq_standalone_customer_events(
        event_id TEXT PRIMARY KEY,
        customer_id TEXT NOT NULL REFERENCES hq_customers(id),
        event_type TEXT NOT NULL CHECK(event_type='created'),
        actor_fingerprint TEXT NOT NULL,
        occurred_at TEXT NOT NULL)""")


def _check_customer_collision(db, fields):
    """Shared contact collision checks; never silently merge existing records."""
    if fields["email"] and db.execute("""SELECT 1 FROM hq_customers
        WHERE lower(trim(email))=? LIMIT 1""", (fields["email"],)).fetchone():
        raise ValueError("Email already exists in HQ. Select the existing customer.")
    if fields["phone"]:
        digits = re.sub(r"\D", "", fields["phone"])
        if any(re.sub(r"\D", "", row[0] or "") == digits for row in db.execute(
                "SELECT phone FROM hq_customers WHERE phone <> ''")):
            raise ValueError("Telephone number already exists in HQ. Select the existing customer.")
    if not fields["email"] and not fields["phone"] and db.execute(
            "SELECT 1 FROM hq_customers WHERE lower(trim(name))=lower(trim(?))",
            (fields["name"],)).fetchone():
        raise ValueError("That name already exists in HQ. Review the existing customer before creating an unidentified duplicate.")


def review_standalone_customer(payload):
    """Validate an owner-entered contact and check duplicates without creating it."""
    fields, operation_id = _new_customer_fields(payload)
    with connect() as db:
        _schema(db)
        _check_customer_collision(db, fields)
    return dict(fields, operation_id=operation_id)


def create_standalone_customer(payload, owner_identity):
    """Idempotent native contact CREATE. Never creates a job, Sheets link or account."""
    with connect() as db:
        db.execute("PRAGMA foreign_keys=ON")
        _schema(db)
        db.execute("BEGIN IMMEDIATE")
        return insert_customer(db, payload, owner_identity)


def insert_customer(db, payload, owner_identity):
    """Create a canonical customer inside the caller's write transaction."""
    customer_edit_tables(db)
    _customer_creation_tables(db)
    fields, operation_id = _new_customer_fields(payload)
    secret = current_app.secret_key
    if not isinstance(secret, str) or not secret:
        raise RuntimeError("Persistent HQ owner session secret required")
    encoded = json.dumps(fields, sort_keys=True, separators=(",", ":")).encode()
    fingerprint = hmac.new(secret.encode(), encoded, hashlib.sha256).hexdigest()
    actor = _actor_fingerprint(owner_identity)
    prior = db.execute("""SELECT customer_id,payload_fingerprint
        FROM hq_standalone_customer_creations WHERE operation_id=?""",
        (operation_id,)).fetchone()
    if prior is not None:
        if not hmac.compare_digest(prior["payload_fingerprint"], fingerprint):
            raise CustomerCreationConflict(
                "This form was already used with different details. Open a new form.")
        return prior["customer_id"]
    _check_customer_collision(db, fields)
    customer_id = uuid.uuid4().hex
    now = datetime.now(timezone.utc).isoformat()
    db.execute("""INSERT INTO hq_customers
        (id,source_request_id,name,email,phone,created_at)
        VALUES (?,NULL,?,?,?,?)""",
        (customer_id, fields["name"], fields["email"], fields["phone"], now))
    if fields["address"] or fields["postcode"]:
        db.execute("""INSERT INTO hq_customer_addresses(customer_id,address,postcode)
            VALUES (?,?,?)""",
            (customer_id, fields["address"], fields["postcode"]))
    db.execute("""INSERT INTO hq_standalone_customer_creations
        VALUES (?,?,?,?,?)""",
        (operation_id, customer_id, fingerprint, actor, now))
    db.execute("""INSERT INTO hq_standalone_customer_events
        VALUES (?,?,?,?,?)""",
        (uuid.uuid4().hex, customer_id, "created", actor, now))
    return customer_id


@customer_directory.route("/hq/customers/new", methods=["GET", "POST"])
@required
def new_customer():
    """Owner-facing contact creation without forcing a fictional vehicle or job."""
    if request.method == "GET":
        return render_template("hq_customer_create.html", browser_key=os.environ.get("HQ_GOOGLE_MAPS_BROWSER_KEY", ""), csrf=session["csrf"],
                               operation_id=uuid.uuid4().hex, values={}, error=None)
    if request.content_length is None or request.content_length > 8192:
        abort(413)
    if not secrets.compare_digest(request.form.get("csrf", ""),
                                  session.get("csrf", "not-set")):
        abort(403)
    payload = request.form.to_dict(flat=True)
    try:
        customer_id = create_standalone_customer(payload, session.get("google_sub"))
    except (ValueError, CustomerCreationConflict) as exc:
        return render_template("hq_customer_create.html", browser_key=os.environ.get("HQ_GOOGLE_MAPS_BROWSER_KEY", ""), csrf=session["csrf"],
            operation_id=payload.get("operation_id", ""),
            values=payload, error=str(exc)), (409 if isinstance(exc, CustomerCreationConflict) else 400)
    except (OSError, sqlite3.Error):
        current_app.logger.exception("HQ standalone customer creation unavailable")
        abort(503)
    return redirect(url_for(".profile", customer_id=customer_id), code=303)


class VehicleCreationConflict(Exception):
    """An owner reused a vehicle-creation operation for a different submission."""


def _vehicle_creation_tables(db):
    db.execute("""CREATE TABLE IF NOT EXISTS hq_standalone_vehicle_creations(
        operation_id TEXT PRIMARY KEY,
        vehicle_id TEXT NOT NULL UNIQUE REFERENCES hq_vehicles(id),
        customer_id TEXT NOT NULL REFERENCES hq_customers(id),
        payload_fingerprint TEXT NOT NULL,
        actor_fingerprint TEXT NOT NULL,
        created_at TEXT NOT NULL)""")
    db.execute("""CREATE TABLE IF NOT EXISTS hq_standalone_vehicle_events(
        event_id TEXT PRIMARY KEY,
        vehicle_id TEXT NOT NULL REFERENCES hq_vehicles(id),
        customer_id TEXT NOT NULL REFERENCES hq_customers(id),
        event_type TEXT NOT NULL CHECK(event_type='created'),
        actor_fingerprint TEXT NOT NULL,
        occurred_at TEXT NOT NULL)""")


def _vehicle_customer_identity(db, customer_id):
    row = db.execute("SELECT id,name,email,phone FROM hq_customers WHERE id=?",
                     (customer_id,)).fetchone()
    if row is None:
        raise LookupError("HQ customer not found")
    return dict(row)


def _vehicle_customer_fingerprint(customer):
    secret = current_app.secret_key
    if not isinstance(secret, str) or not secret:
        raise RuntimeError("Persistent HQ session secret required")
    return hmac.new(secret.encode(), json.dumps(customer, sort_keys=True,
                    separators=(",", ":")).encode(), hashlib.sha256).hexdigest()


def _check_vehicle_creation(db, customer_id, fields):
    customer = _vehicle_customer_identity(db, customer_id)
    if db.execute("""SELECT 1 FROM hq_customer_archive_state
        WHERE customer_id=? AND is_archived=1""", (customer_id,)).fetchone():
        raise ValueError("Restore this archived customer before adding vehicles")
    registration = fields["registration"]
    if registration:
        normalised = registration.replace(" ", "").replace("-", "")
        if db.execute("""SELECT 1 FROM hq_vehicles WHERE
            replace(replace(upper(registration),' ',''),'-','')=? LIMIT 1""",
            (normalised,)).fetchone():
            raise ValueError(
                "That registration already exists in HQ. Open the existing vehicle instead.")
    elif db.execute("""SELECT 1 FROM hq_vehicles
        WHERE customer_id=? AND registration=''
        AND lower(trim(make))=lower(trim(?))
        AND lower(trim(model))=lower(trim(?))
        AND model_year=? LIMIT 1""",
        (customer_id, fields["make"], fields["model"],
         fields["model_year"])).fetchone():
        raise ValueError(
            "An unregistered vehicle with these details already belongs to this customer. Review it first.")
    return customer


def review_standalone_vehicle(customer_id, payload):
    """Read-only owner review using the same validation and collision checks as creation."""
    from hq_native_work import _vehicle_fields
    if not isinstance(customer_id, str) or not HEX_ID.fullmatch(customer_id):
        raise ValueError("Invalid HQ customer reference")
    fields = _vehicle_fields(payload)
    if not fields["registration"].replace(" ", "").replace("-", ""):
        raise ValueError("Use the native vehicle form if the registration is unknown")
    operation_id = payload.get("operation_id", "")
    if not isinstance(operation_id, str) or not HEX_ID.fullmatch(operation_id):
        raise ValueError("Invalid vehicle submission identifier")
    with connect() as db:
        _schema(db)
        _archive_tables(db)
        db.execute("BEGIN")
        customer = _check_vehicle_creation(db, customer_id, fields)
    return (dict(fields, operation_id=operation_id), customer["name"],
            _vehicle_customer_fingerprint(customer))


def create_standalone_vehicle(customer_id, payload, owner_identity, *, assistant_customer_fingerprint=None):
    """Create a vehicle for an existing HQ customer, independently of any job.

    Atomic, idempotent and owner-gated by the calling route. Never creates
    work, allocates a historical J-series number or sends provider writes.
    """
    from hq_native_work import _vehicle_fields
    if not isinstance(customer_id, str) or not HEX_ID.fullmatch(customer_id):
        raise ValueError("Invalid HQ customer reference")
    if not hasattr(payload, "get"):
        raise ValueError("Invalid vehicle submission")
    operation_id = payload.get("operation_id", "")
    if not isinstance(operation_id, str) or not HEX_ID.fullmatch(operation_id):
        raise ValueError("Invalid vehicle submission identifier")
    fields = _vehicle_fields(payload)
    secret = current_app.secret_key
    if not isinstance(secret, str) or not secret:
        raise RuntimeError("Persistent HQ session secret required")
    raw = json.dumps({"customer_id": customer_id, **fields},
                     sort_keys=True, separators=(",", ":")).encode()
    fingerprint = hmac.new(secret.encode(), raw, hashlib.sha256).hexdigest()
    actor = _actor_fingerprint(owner_identity)
    with connect() as db:
        db.execute("PRAGMA foreign_keys=ON")
        _schema(db)
        _archive_tables(db)
        _vehicle_creation_tables(db)
        db.execute("BEGIN IMMEDIATE")
        prior = db.execute("""SELECT vehicle_id,customer_id,payload_fingerprint
            FROM hq_standalone_vehicle_creations WHERE operation_id=?""",
            (operation_id,)).fetchone()
        if prior is not None:
            if prior["customer_id"] != customer_id or not hmac.compare_digest(
                    prior["payload_fingerprint"], fingerprint):
                raise VehicleCreationConflict(
                    "This vehicle form was already submitted with different details. Open a new form.")
            return prior["vehicle_id"]
        customer = _check_vehicle_creation(db, customer_id, fields)
        if assistant_customer_fingerprint is not None and not hmac.compare_digest(
                _vehicle_customer_fingerprint(customer), assistant_customer_fingerprint):
            raise VehicleCreationConflict("Customer details changed. Request a fresh vehicle review.")
        vehicle_id = uuid.uuid4().hex
        now = datetime.now(timezone.utc).isoformat()
        db.execute("""INSERT INTO hq_vehicles
            (id,customer_id,make,model,model_year,registration,created_at)
            VALUES (?,?,?,?,?,?,?)""",
            (vehicle_id, customer_id, fields["make"], fields["model"],
             fields["model_year"], fields["registration"], now))
        db.execute("""INSERT INTO hq_standalone_vehicle_creations
            (operation_id,vehicle_id,customer_id,payload_fingerprint,actor_fingerprint,created_at)
            VALUES (?,?,?,?,?,?)""",
            (operation_id, vehicle_id, customer_id, fingerprint, actor, now))
        db.execute("""INSERT INTO hq_standalone_vehicle_events
            (event_id,vehicle_id,customer_id,event_type,actor_fingerprint,occurred_at)
            VALUES (?,?,?,'created',?,?)""",
            (uuid.uuid4().hex, vehicle_id, customer_id, actor, now))
    return vehicle_id


@customer_directory.route("/hq/customers/<customer_id>/vehicles/new", methods=["GET", "POST"])
@required
def new_vehicle(customer_id):
    """Responsive owner-only form, tied to the canonical customer directory."""
    try:
        customer, _, _, _ = customer_snapshot(customer_id)
        archived, _ = archive_status(customer_id)
    except (ValueError, LookupError):
        abort(404)
    except (OSError, sqlite3.Error):
        current_app.logger.exception("HQ vehicle creation unavailable")
        abort(503)
    if request.method == "GET":
        values = {}
        request_ref = request.args.get("vehicle_request", "")
        if request_ref:
            from hq_portal_vehicle_additions import owner_prefill
            try:
                values = owner_prefill(request_ref, customer_id)
            except (ValueError, LookupError):
                abort(404)
            except (sqlite3.Error, OSError):
                current_app.logger.exception("Vehicle request prefill unavailable")
                abort(503)
        return render_template("hq_vehicle_create.html", customer=customer,
            archived=archived, csrf=session["csrf"],
            operation_id=uuid.uuid4().hex, values=values, error=None)
    if request.content_length is None or request.content_length > 8192:
        abort(413)
    if not secrets.compare_digest(request.form.get("csrf", ""),
                                  session.get("csrf", "not-set")):
        abort(403)
    payload = request.form.to_dict(flat=True)
    try:
        create_standalone_vehicle(customer_id, payload, session.get("google_sub"))
    except (ValueError, VehicleCreationConflict) as exc:
        return render_template("hq_vehicle_create.html", customer=customer,
            archived=archived, csrf=session["csrf"],
            operation_id=payload.get("operation_id", ""),
            values=payload, error=str(exc)), (
                409 if isinstance(exc, VehicleCreationConflict) else 400)
    except LookupError:
        abort(404)
    except (OSError, sqlite3.Error, RuntimeError):
        current_app.logger.exception("HQ vehicle creation write unavailable")
        abort(503)
    return redirect(url_for(".profile", customer_id=customer_id,
                            vehicle_created="1"), code=303)
