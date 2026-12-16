"""Native owner-managed service prices and owner-reviewed customer service enquiries.

Records share customer_requests.sqlite3 and canonical HQ customer/vehicle IDs.
No legacy workbook import, automatic trade entitlement, booking or payment.
"""
import hashlib
import json
import re
import secrets
import sqlite3
import uuid
from contextlib import closing
from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation

from flask import Blueprint, abort, current_app, redirect, render_template, request, session
from customer_request_store import SERVICES, connect, storage_ready
from hq_auth import required
from hq_core_records import _schema, _audit_work, StaleWorkRecordError
from hq_native_work import _tables
from hq_customer_portal import active_customer, _digest as portal_digest, _now as portal_now

service_quotes = Blueprint("service_quotes", __name__)
HEX = re.compile(r"[0-9a-f]{32}\Z")
TIERS = ("retail", "trade", "maintenance")
STATUSES = ("submitted", "reviewing", "quoted", "declined", "closed")
# Trusted in-process callers of create_request retain their API;
# every customer HTTP mutation supplies a session explicitly, even if absent.
_INTERNAL_REQUEST = object()


def _now():
    return datetime.now(timezone.utc).isoformat()


def _db():
    if not storage_ready():
        raise RuntimeError("Persistent HQ storage is unavailable")
    db = connect()
    db.execute("PRAGMA foreign_keys=ON")
    _schema(db)
    db.execute("""CREATE TABLE IF NOT EXISTS hq_service_prices (
        service TEXT PRIMARY KEY,
        retail_pence INTEGER, trade_pence INTEGER, maintenance_pence INTEGER,
        published INTEGER NOT NULL DEFAULT 0 CHECK(published IN (0,1)),
        revision INTEGER NOT NULL DEFAULT 0, updated_at TEXT NOT NULL
    )""")
    db.execute("""CREATE TABLE IF NOT EXISTS hq_service_prices_audit (
        id TEXT PRIMARY KEY, service TEXT NOT NULL, revision INTEGER NOT NULL,
        action TEXT NOT NULL, actor TEXT NOT NULL, created_at TEXT NOT NULL
    )""")
    db.execute("""CREATE TABLE IF NOT EXISTS hq_service_quote_requests (
        id TEXT PRIMARY KEY, operation_id TEXT NOT NULL UNIQUE,
        fingerprint TEXT NOT NULL, customer_id TEXT NOT NULL REFERENCES hq_customers(id),
        vehicle_id TEXT NOT NULL REFERENCES hq_vehicles(id),
        requested_tier TEXT NOT NULL CHECK(requested_tier IN ('retail','trade','maintenance')),
        services_json TEXT NOT NULL, owner_prices_json TEXT NOT NULL,
        notes TEXT NOT NULL,
        status TEXT NOT NULL CHECK(status IN ('submitted','reviewing','quoted','declined','closed')),
        approved_total_pence INTEGER, public_note TEXT NOT NULL DEFAULT '',
        revision INTEGER NOT NULL DEFAULT 0, created_at TEXT NOT NULL, updated_at TEXT NOT NULL
    )""")
    db.execute("""CREATE INDEX IF NOT EXISTS hq_service_quote_customer
        ON hq_service_quote_requests(customer_id,created_at)""")
    db.execute("""CREATE TABLE IF NOT EXISTS hq_service_quote_audit (
        id TEXT PRIMARY KEY, request_id TEXT NOT NULL REFERENCES hq_service_quote_requests(id),
        revision INTEGER NOT NULL, action TEXT NOT NULL, actor TEXT NOT NULL, created_at TEXT NOT NULL
    )""")
    db.execute("""CREATE TABLE IF NOT EXISTS hq_service_quote_work_links (
        request_id TEXT PRIMARY KEY REFERENCES hq_service_quote_requests(id),
        work_id TEXT NOT NULL UNIQUE REFERENCES hq_work_records(id),
        request_revision INTEGER NOT NULL, customer_tier TEXT NOT NULL,
        approved_total_pence INTEGER NOT NULL, services_json TEXT NOT NULL,
        actor TEXT NOT NULL, created_at TEXT NOT NULL
    )""")
    db.execute("""CREATE TABLE IF NOT EXISTS hq_service_quote_lines (
        work_id TEXT NOT NULL REFERENCES hq_work_records(id),
        position INTEGER NOT NULL CHECK(position BETWEEN 0 AND 4),
        service TEXT NOT NULL, description TEXT NOT NULL DEFAULT '',
        amount_pence INTEGER CHECK(amount_pence BETWEEN 1 AND 100000000),
        PRIMARY KEY(work_id,position), UNIQUE(work_id,service)
    )""")
    db.execute("""CREATE TABLE IF NOT EXISTS hq_service_quote_responses (
        request_id TEXT NOT NULL REFERENCES hq_service_quote_requests(id),
        quote_revision INTEGER NOT NULL, customer_id TEXT NOT NULL REFERENCES hq_customers(id),
        amount_pence INTEGER NOT NULL, public_note TEXT NOT NULL,
        decision TEXT NOT NULL CHECK(decision IN ('accepted','declined')),
        created_at TEXT NOT NULL, PRIMARY KEY(request_id,quote_revision)
    )""")
    db.execute("""CREATE TABLE IF NOT EXISTS hq_native_quote_publications (
        work_id TEXT NOT NULL REFERENCES hq_work_records(id),
        work_revision INTEGER NOT NULL,
        customer_id TEXT NOT NULL REFERENCES hq_customers(id),
        vehicle_id TEXT NOT NULL REFERENCES hq_vehicles(id),
        price_pence INTEGER NOT NULL, deposit_pence INTEGER NOT NULL,
        public_note TEXT NOT NULL, published_at TEXT NOT NULL,
        decision TEXT CHECK(decision IN ('accepted','declined')),
        response_at TEXT, PRIMARY KEY(work_id,work_revision)
    )""")
    db.execute("""CREATE TABLE IF NOT EXISTS hq_native_quote_publication_lines (
        work_id TEXT NOT NULL, work_revision INTEGER NOT NULL,
        position INTEGER NOT NULL CHECK(position BETWEEN 0 AND 4),
        service TEXT NOT NULL, amount_pence INTEGER NOT NULL CHECK(amount_pence BETWEEN 1 AND 100000000),
        PRIMARY KEY(work_id,work_revision,position),
        FOREIGN KEY(work_id,work_revision) REFERENCES hq_native_quote_publications(work_id,work_revision)
    )""")
    return db


def _id(value, name):
    if not isinstance(value, str) or not HEX.fullmatch(value):
        raise ValueError("Invalid " + name)
    return value


def _pence(value, *, optional=False):
    if optional and value == "":
        return None
    if not isinstance(value, str) or not re.fullmatch(r"[0-9]{1,7}(?:\.[0-9]{1,2})?", value):
        raise ValueError("Enter pounds with up to two decimal places")
    try:
        amount = int(Decimal(value) * 100)
    except InvalidOperation:
        raise ValueError("Invalid price")
    if not 1 <= amount <= 100000000:
        raise ValueError("Prices must be above zero and no more than £1,000,000")
    return amount


def save_service_price(service, retail, trade, maintenance, published, revision, actor="owner"):
    """Owner-maintained prices; no automatic historical Cost Library import."""
    if service not in SERVICES or not isinstance(service, str):
        raise ValueError("Choose a supported service")
    if type(revision) is not int or not 0 <= revision <= 100000000:
        raise ValueError("Invalid revision")
    if published not in (True, False) or type(published) is not bool:
        raise ValueError("Invalid publication state")
    prices = [_pence(v, optional=True) for v in (retail, trade, maintenance)]
    if published and prices[0] is None:
        # Retail indicative price can be unknown, but a published service must
        # have a considered tariff before presenting it in the request selector.
        raise ValueError("Enter an owner-reviewed retail tariff before publishing")
    with _db() as db:
        db.execute("BEGIN IMMEDIATE")
        existing = db.execute("SELECT * FROM hq_service_prices WHERE service=?", (service,)).fetchone()
        previous_rev = existing["revision"] if existing else 0
        same = bool(existing) and (
            existing["retail_pence"], existing["trade_pence"],
            existing["maintenance_pence"], existing["published"]) == (
                *prices, int(published))
        if same:
            return previous_rev  # exact retries are safe
        if revision != previous_rev:
            raise ValueError("Service pricing changed elsewhere; reload before saving")
        timestamp = _now()
        if existing:
            db.execute("""UPDATE hq_service_prices SET retail_pence=?,trade_pence=?,
                maintenance_pence=?,published=?,revision=revision+1,updated_at=?
                WHERE service=? AND revision=?""",
                (*prices, int(published), timestamp, service, revision))
        else:
            db.execute("""INSERT INTO hq_service_prices VALUES (?,?,?,?,?,1,?)""",
                       (service, *prices, int(published), timestamp))
        db.execute("INSERT INTO hq_service_prices_audit VALUES (?,?,?,?,?,?)",
                   (uuid.uuid4().hex, service, previous_rev + 1,
                    "tariff_saved", str(actor)[:100], timestamp))
        return previous_rev + 1


def catalogue():
    with _db() as db:
        entries = {row["service"]: dict(row) for row in db.execute(
            "SELECT * FROM hq_service_prices")}
        return [entries.get(s, {"service": s, "retail_pence": None, "trade_pence": None,
                               "maintenance_pence": None, "published": 0, "revision": 0})
                for s in sorted(SERVICES)]


def public_services():
    with _db() as db:
        return [dict(row) for row in db.execute("""SELECT service,retail_pence
            FROM hq_service_prices WHERE published=1 ORDER BY service""")]


def customer_quote_tier(customer_id):
    """Never accept a tariff classification from customer form data."""
    if not customer_id:
        return "retail"
    from hq_customer_account_types import BASIS, account_status
    account = account_status(customer_id)
    tier = account.get("tier")
    if tier in TIERS and account.get("reviewed") is True and account.get("basis") == BASIS[tier]:
        return tier
    return "retail"


def visible_service_prices(tier):
    column = {"retail": "retail_pence", "trade": "trade_pence",
              "maintenance": "maintenance_pence"}[tier]
    with _db() as db:
        return [dict(row) for row in db.execute(
            "SELECT service," + column + " AS customer_price_pence "
            "FROM hq_service_prices WHERE published=1 ORDER BY service")]


def _require_active_portal_session(db, customer_id, sid):
    """Recheck the same session inside the write lock, before any replay or mutation."""
    if not isinstance(sid, str) or not re.fullmatch(r"[A-Za-z0-9_-]{43,60}", sid):
        raise LookupError("Customer session not found")
    if not db.execute("""SELECT 1 FROM hq_customer_portal_sessions
        WHERE sid_hash=? AND customer_id=? AND revoked_at IS NULL AND expires_at>?""",
        (portal_digest(sid), customer_id, portal_now())).fetchone():
        raise LookupError("Customer session not found")


def create_request(customer_id, operation_id, vehicle_id, requested_tier, services, notes,
                   *, sid=_INTERNAL_REQUEST):
    _id(customer_id, "customer")
    _id(operation_id, "request")
    _id(vehicle_id, "vehicle")
    if requested_tier not in TIERS:
        raise ValueError("Choose Retail, Trade or Maintenance")
    if not isinstance(services, list) or not 1 <= len(services) <= 5:
        raise ValueError("Select 1 to 5 services")
    if any(not isinstance(service, str) or service not in SERVICES for service in services):
        raise ValueError("Choose supported services")
    if len(set(services)) != len(services):
        raise ValueError("Duplicate service category")
    if not isinstance(notes, str) or len(notes.strip()) > 1000:
        raise ValueError("Notes must be 1,000 characters or fewer")
    normal = sorted(services)
    notes = notes.strip()
    payload = {"vehicle": vehicle_id, "tier": requested_tier,
               "services": normal, "notes": notes}
    fingerprint = hashlib.sha256(json.dumps(
        payload, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
    with _db() as db:
        db.execute("BEGIN IMMEDIATE")
        if sid is not _INTERNAL_REQUEST:
            _require_active_portal_session(db, customer_id, sid)
        prior = db.execute("""SELECT id,customer_id,fingerprint FROM hq_service_quote_requests
            WHERE operation_id=?""", (operation_id,)).fetchone()
        if prior:
            if prior["customer_id"] != customer_id or prior["fingerprint"] != fingerprint:
                raise ValueError("Request ID already used for different details")
            return prior["id"]
        if not db.execute("SELECT 1 FROM hq_vehicles WHERE id=? AND customer_id=?",
                          (vehicle_id, customer_id)).fetchone():
            raise ValueError("Vehicle is not linked to your account")
        one_hour_ago = (datetime.now(timezone.utc) - timedelta(hours=1)).isoformat()
        if db.execute("""SELECT count(*) FROM hq_service_quote_requests
            WHERE customer_id=? AND created_at>?""",
            (customer_id, one_hour_ago)).fetchone()[0] >= 5:
            raise ValueError("Too many requests; contact Tommy Tints")
        query = ",".join("?" for _ in normal)
        available = {row["service"]: row for row in db.execute(
            "SELECT * FROM hq_service_prices WHERE published=1 AND service IN ("+query+")",
            normal)}
        if len(available) != len(normal):
            raise ValueError("A selected service is no longer available; reload")
        # Private owner tariff snapshot. Customer-facing responses omit this field.
        owner_prices = {service: available[service][requested_tier + "_pence"]
                        for service in normal}
        ident, timestamp = uuid.uuid4().hex, _now()
        db.execute("""INSERT INTO hq_service_quote_requests
            (id,operation_id,fingerprint,customer_id,vehicle_id,requested_tier,
             services_json,owner_prices_json,notes,status,created_at,updated_at)
            VALUES (?,?,?,?,?,?,?,?,?,'submitted',?,?)""",
            (ident, operation_id, fingerprint, customer_id, vehicle_id,
             requested_tier, json.dumps(normal), json.dumps(owner_prices),
             notes, timestamp, timestamp))
        db.execute("INSERT INTO hq_service_quote_audit VALUES (?,?,?,?,?,?)",
                   (uuid.uuid4().hex, ident, 0, "submitted", "customer", timestamp))
        return ident


def review_request(ident, revision, status, approved_pounds, public_note, actor="owner"):
    _id(ident, "service request")
    if type(revision) is not int or not 0 <= revision <= 100000000:
        raise ValueError("Invalid revision")
    if status not in ("reviewing", "quoted", "declined", "closed"):
        raise ValueError("Invalid review stage")
    if not isinstance(public_note, str) or len(public_note.strip()) > 400:
        raise ValueError("Public note too long")
    note = public_note.strip()
    approved = _pence(approved_pounds) if status == "quoted" else None
    with _db() as db:
        db.execute("BEGIN IMMEDIATE")
        row = db.execute("SELECT * FROM hq_service_quote_requests WHERE id=?",
                         (ident,)).fetchone()
        if not row:
            raise LookupError("Service request not found")
        if (row["status"], row["approved_total_pence"], row["public_note"]) == (
                status, approved, note):
            return row["revision"]
        if db.execute("SELECT 1 FROM hq_service_quote_work_links WHERE request_id=?",
                      (ident,)).fetchone():
            raise ValueError("This enquiry already has a native HQ quote; edit the linked quote instead")
        if row["revision"] != revision:
            raise ValueError("Request changed; reload before updating")
        if row["status"] in ("declined", "closed"):
            raise ValueError("Final requests cannot be reopened")
        timestamp = _now()
        db.execute("""UPDATE hq_service_quote_requests SET status=?,
            approved_total_pence=?,public_note=?,revision=revision+1,updated_at=?
            WHERE id=? AND revision=?""", (status, approved, note, timestamp, ident, revision))
        db.execute("INSERT INTO hq_service_quote_audit VALUES (?,?,?,?,?,?)",
                   (uuid.uuid4().hex, ident, revision + 1,
                    status, str(actor)[:100], timestamp))
        return revision + 1



def withdraw_pending_request(customer_id, ident, revision, sid):
    """Close only an unquoted, unlinked enquiry, retaining its original evidence."""
    _id(customer_id, "customer")
    _id(ident, "service request")
    if type(revision) is not int or not 0 <= revision <= 100000000:
        raise ValueError("Invalid enquiry revision")
    with _db() as db:
        db.execute("BEGIN IMMEDIATE")
        _require_active_portal_session(db, customer_id, sid)
        row = db.execute("""SELECT q.* FROM hq_service_quote_requests q
            JOIN hq_vehicles v ON v.id=q.vehicle_id AND v.customer_id=q.customer_id
            WHERE q.id=? AND q.customer_id=?""", (ident, customer_id)).fetchone()
        if not row:
            raise LookupError("Service request not found")
        if db.execute("SELECT 1 FROM hq_service_quote_work_links WHERE request_id=?",
                      (ident,)).fetchone():
            raise ValueError("A native quote already exists; contact Tommy Tints")
        if row["status"] == "closed" and row["revision"] == revision + 1 and db.execute(
            """SELECT 1 FROM hq_service_quote_audit WHERE request_id=? AND revision=?
                AND action='customer_withdrawn' AND actor=?""",
            (ident, revision + 1, customer_id)).fetchone():
            return
        if row["revision"] != revision or row["status"] not in ("submitted", "reviewing"):
            raise ValueError("Enquiry changed; reload. Reviewed quotes must be answered separately.")
        timestamp = _now()
        db.execute("""UPDATE hq_service_quote_requests SET status='closed',
            revision=revision+1,updated_at=? WHERE id=? AND revision=?""",
            (timestamp, ident, revision))
        db.execute("INSERT INTO hq_service_quote_audit VALUES (?,?,?,?,?,?)",
                   (uuid.uuid4().hex, ident, revision + 1, "customer_withdrawn", customer_id, timestamp))


def respond_to_service_quote(customer_id, ident, revision, decision, *, sid):
    """Record the customer's response to exactly one reviewed enquiry revision.
    This is not a job approval, booking or payment.
    """
    _id(customer_id, "customer")
    _id(ident, "service request")
    if type(revision) is not int or not 0 <= revision <= 100000000:
        raise ValueError("Invalid quote revision")
    if decision not in ("accepted", "declined"):
        raise ValueError("Choose accept or decline")
    with _db() as db:
        db.execute("BEGIN IMMEDIATE")
        _require_active_portal_session(db, customer_id, sid)
        row = db.execute("""SELECT * FROM hq_service_quote_requests
            WHERE id=? AND customer_id=?""", (ident, customer_id)).fetchone()
        if not row:
            raise LookupError("Service request not found")
        if row["revision"] != revision or row["status"] != "quoted" or row["approved_total_pence"] is None:
            raise ValueError("Quote changed; reload and review the current price")
        if not db.execute("SELECT 1 FROM hq_vehicles WHERE id=? AND customer_id=?",
                          (row["vehicle_id"], customer_id)).fetchone():
            raise ValueError("Vehicle ownership has changed; contact Tommy Tints")
        existing = db.execute("""SELECT decision FROM hq_service_quote_responses
            WHERE request_id=? AND quote_revision=?""", (ident, revision)).fetchone()
        if existing:
            if existing["decision"] == decision:
                return  # Exact replay.
            raise ValueError("Response already saved; contact Tommy Tints to request a new quote")
        if db.execute("SELECT 1 FROM hq_service_quote_work_links WHERE request_id=?",
                      (ident,)).fetchone():
            raise ValueError("A native quote already exists; contact Tommy Tints to review its current terms")
        now = _now()
        db.execute("""INSERT INTO hq_service_quote_responses VALUES (?,?,?,?,?,?,?)""",
                   (ident, revision, customer_id, row["approved_total_pence"],
                    row["public_note"], decision, now))
        db.execute("INSERT INTO hq_service_quote_audit VALUES (?,?,?,?,?,?)",
                   (uuid.uuid4().hex, ident, revision, "customer_" + decision,
                    customer_id, now))


def _linked_native_quote(db, ident):
    return db.execute("""SELECT w.id AS work_id,w.revision,w.kind,w.status,
        w.price_pence,w.deposit_pence,q.customer_id,q.vehicle_id
        FROM hq_service_quote_work_links l
        JOIN hq_service_quote_requests q ON q.id=l.request_id
        JOIN hq_work_records w ON w.id=l.work_id
          AND w.customer_id=q.customer_id AND w.vehicle_id=q.vehicle_id
        JOIN hq_vehicles v ON v.id=q.vehicle_id AND v.customer_id=q.customer_id
        LEFT JOIN hq_work_archive_state a ON a.work_id=w.id
        WHERE l.request_id=? AND COALESCE(a.is_archived,0)=0""", (ident,)).fetchone()


def _balanced_public_lines(db, work_id, services, total):
    """Only public category and allocated selling price; never private scope."""
    rows = db.execute("""SELECT position,service,amount_pence
        FROM hq_service_quote_lines WHERE work_id=? ORDER BY position""", (work_id,)).fetchall()
    if (not isinstance(services, list) or not 1 <= len(services) <= 5
            or any(not isinstance(x, str) or x not in SERVICES for x in services)
            or len(set(services)) != len(services) or len(rows) != len(services)
            or any(x["position"] != i or x["service"] != services[i]
                   or type(x["amount_pence"]) is not int
                   or not 1 <= x["amount_pence"] <= 100000000 for i, x in enumerate(rows))
            or sum(x["amount_pence"] for x in rows) != total):
        return []
    return [{"service": x["service"], "amount_pence": x["amount_pence"]} for x in rows]


def _published_lines(db, work_id, revision):
    return [dict(x) for x in db.execute("""SELECT service,amount_pence
        FROM hq_native_quote_publication_lines WHERE work_id=? AND work_revision=?
        ORDER BY position""", (work_id, revision))]


def approved_service_terms(db, ident):
    """Shared customer page/PDF reconciliation, within the caller's read snapshot.

    Revised terms require accepted, immutable itemised publication evidence.
    Legacy original-price quotes retain the previously supported manual path.
    """
    work = _linked_native_quote(db, ident)
    if not work or work["kind"] != "job" or work["status"] not in ("approved", "in_progress", "completed"):
        return None
    original = db.execute("""SELECT services_json,approved_total_pence,public_note,status
        FROM hq_service_quote_requests WHERE id=?""", (ident,)).fetchone()
    if original["status"] != "quoted" or not work["price_pence"]:
        return None
    lines = _balanced_public_lines(db, work["work_id"], json.loads(original["services_json"]), work["price_pence"])
    if not lines:
        return None
    pub = db.execute("""SELECT * FROM hq_native_quote_publications WHERE work_id=?
        ORDER BY work_revision DESC LIMIT 1""", (work["work_id"],)).fetchone()
    note = original["public_note"]
    if pub:
        if (pub["decision"] != "accepted" or pub["customer_id"] != work["customer_id"]
                or pub["vehicle_id"] != work["vehicle_id"]
                or pub["price_pence"] != work["price_pence"]
                or pub["deposit_pence"] != work["deposit_pence"]
                or pub["work_revision"] >= work["revision"]):
            return None
        saved = _published_lines(db, work["work_id"], pub["work_revision"])
        if saved and saved != lines:
            return None
        if not saved and original["approved_total_pence"] != work["price_pence"]:
            return None  # Never reconstruct a revised itemised publication from later data.
        note = pub["public_note"]
    elif original["approved_total_pence"] != work["price_pence"]:
        return None
    return {"total_pence": work["price_pence"], "public_note": note, "lines": lines}


def publish_native_quote(ident, revision, public_note, actor="owner"):
    """Explicitly publish current native draft terms, never private work notes."""
    _id(ident, "service request")
    if type(revision) is not int or not 0 <= revision <= 100000000:
        raise ValueError("Invalid work revision")
    if not isinstance(public_note, str) or not 1 <= len(public_note.strip()) <= 400:
        raise ValueError("Enter customer-visible scope and terms (maximum 400 characters)")
    note = public_note.strip()
    with _db() as db:
        db.execute("BEGIN IMMEDIATE")
        row = _linked_native_quote(db, ident)
        if not row:
            raise LookupError("Linked native quote not found")
        if row["kind"] != "quote" or row["status"] != "ready_for_review":
            raise ValueError("Only a ready-for-review native quote can be published")
        if row["revision"] != revision:
            raise ValueError("Native quote changed; reload before publishing")
        if row["price_pence"] is None or not 0 < row["price_pence"] <= 100000000 or not 0 <= row["deposit_pence"] <= row["price_pence"]:
            raise ValueError("Set valid native price and planned deposit first")
        existing = db.execute("""SELECT public_note FROM hq_native_quote_publications
            WHERE work_id=? AND work_revision=?""", (row["work_id"], revision)).fetchone()
        if existing:
            if existing["public_note"] == note:
                return
            raise ValueError("This revision is already published; revise the native draft before publishing changed terms")
        now = _now()
        db.execute("""INSERT INTO hq_native_quote_publications
            (work_id,work_revision,customer_id,vehicle_id,price_pence,deposit_pence,public_note,published_at)
            VALUES (?,?,?,?,?,?,?,?)""", (row["work_id"], revision,row["customer_id"],row["vehicle_id"],
            row["price_pence"],row["deposit_pence"],note,now))
        services = json.loads(db.execute("SELECT services_json FROM hq_service_quote_requests WHERE id=?",
                                         (ident,)).fetchone()[0])
        lines = _balanced_public_lines(db, row["work_id"], services, row["price_pence"])
        db.executemany("""INSERT INTO hq_native_quote_publication_lines
            (work_id,work_revision,position,service,amount_pence) VALUES (?,?,?,?,?)""",
            [(row["work_id"], revision, i, line["service"], line["amount_pence"])
             for i, line in enumerate(lines)])
        db.execute("INSERT INTO hq_service_quote_audit VALUES (?,?,?,?,?,?)",
                   (uuid.uuid4().hex,ident,revision,"native_quote_published",str(actor)[:100],now))


def respond_to_native_quote(customer_id, ident, revision, decision, *, sid):
    _id(customer_id, "customer")
    _id(ident, "service request")
    if type(revision) is not int or not 0 <= revision <= 100000000 or decision not in ("accepted","declined"):
        raise ValueError("Invalid quote response")
    with _db() as db:
        db.execute("BEGIN IMMEDIATE")
        _require_active_portal_session(db, customer_id, sid)
        row = _linked_native_quote(db, ident)
        if not row or row["customer_id"] != customer_id:
            raise LookupError("Linked native quote not found")
        pub = db.execute("""SELECT * FROM hq_native_quote_publications
            WHERE work_id=? AND work_revision=? AND customer_id=? AND vehicle_id=?""",
            (row["work_id"],revision,customer_id,row["vehicle_id"])).fetchone()
        if not pub:
            raise LookupError("Published native quote not found")
        if row["revision"] != revision or row["kind"] != "quote" or row["status"] != "ready_for_review" or (row["price_pence"],row["deposit_pence"]) != (pub["price_pence"],pub["deposit_pence"]):
            raise ValueError("Native quote changed; reload and review newly published terms")
        if pub["decision"]:
            if pub["decision"] == decision:
                return
            raise ValueError("Response already saved; ask Tommy Tints to revise the quote")
        now = _now()
        db.execute("""UPDATE hq_native_quote_publications SET decision=?,response_at=?
            WHERE work_id=? AND work_revision=? AND decision IS NULL""",
            (decision,now,row["work_id"],revision))
        db.execute("INSERT INTO hq_service_quote_audit VALUES (?,?,?,?,?,?)",
                   (uuid.uuid4().hex,ident,revision,"native_quote_"+decision,customer_id,now))


def _publication_view(db, ident):
    row = _linked_native_quote(db, ident)
    if not row:
        return None, None
    pub = db.execute("""SELECT work_revision,price_pence,deposit_pence,public_note,published_at,decision,response_at
        FROM hq_native_quote_publications WHERE work_id=? AND customer_id=? AND vehicle_id=?
        ORDER BY work_revision DESC LIMIT 1""",
        (row["work_id"],row["customer_id"],row["vehicle_id"])).fetchone()
    current = None
    if pub:
        current = dict(pub)
        current["lines"] = _published_lines(db, row["work_id"], pub["work_revision"])
        current["current"] = (row["kind"] == "quote" and row["status"] == "ready_for_review"
            and row["revision"] == pub["work_revision"]
            and (row["price_pence"],row["deposit_pence"]) == (pub["price_pence"],pub["deposit_pence"]))
    return row, current


def convert_approved_service_quote(ident, revision, confirmed_tier, actor="owner"):
    """Explicit owner action; canonical IDs, no J number, booking or payment."""
    _id(ident, "service request")
    if type(revision) is not int or not 0 <= revision <= 100000000:
        raise ValueError("Invalid revision")
    if not isinstance(confirmed_tier, str) or confirmed_tier not in TIERS:
        raise ValueError("Owner must select the verified pricing tier")
    with _db() as db:
        _tables(db)
        db.execute("BEGIN IMMEDIATE")
        row = db.execute("SELECT * FROM hq_service_quote_requests WHERE id=?",
                         (ident,)).fetchone()
        if not row:
            raise LookupError("Service request not found")
        linked = db.execute("""SELECT work_id,request_revision,customer_tier
            FROM hq_service_quote_work_links WHERE request_id=?""",
            (ident,)).fetchone()
        if linked:
            if linked["request_revision"] != revision or linked["customer_tier"] != confirmed_tier:
                raise StaleWorkRecordError("An HQ quote already exists for this enquiry; open the linked quote")
            return linked["work_id"]
        if row["revision"] != revision:
            raise StaleWorkRecordError("Enquiry changed; reload before creating a quote")
        if row["status"] != "quoted" or row["approved_total_pence"] is None:
            raise ValueError("Save an owner-reviewed quoted price before creating an HQ quote")
        if not 1 <= row["approved_total_pence"] <= 100000000:
            raise ValueError("Invalid owner-approved price")
        response = db.execute("""SELECT decision FROM hq_service_quote_responses
            WHERE request_id=? AND quote_revision=?""", (ident, revision)).fetchone()
        if response and response["decision"] == "declined":
            raise ValueError("Customer declined this quote revision; review new terms before conversion")
        services = json.loads(row["services_json"])
        if (not isinstance(services, list) or not 1 <= len(services) <= 5
                or any(not isinstance(item, str) or item not in SERVICES for item in services)
                or len(set(services)) != len(services)):
            raise ValueError("Enquiry services need review")
        if not db.execute("SELECT 1 FROM hq_vehicles WHERE id=? AND customer_id=?",
                          (row["vehicle_id"], row["customer_id"])).fetchone():
            raise ValueError("Enquiry vehicle ownership has changed; review required")
        now, work_id = _now(), uuid.uuid4().hex
        notes = ("Source service enquiry: " + ident + "\n"
                 + "Selected services: " + ", ".join(services) + "\n"
                 + "Customer scope: " + row["notes"])
        db.execute("""INSERT INTO hq_work_records
            (id,source_request_id,customer_id,vehicle_id,kind,service,notes,
             preferred_date,preferred_time,status,price_pence,deposit_pence,revision,created_at)
            VALUES (?,?,?,?,?,?,?,?,?,'ready_for_review',?,0,0,?)""",
            (work_id, "HQ-" + work_id, row["customer_id"], row["vehicle_id"],
             "quote", services[0], notes, "", "", row["approved_total_pence"], now))
        db.execute("INSERT INTO hq_native_work_details VALUES (?,?,?)",
                   (work_id, confirmed_tier, now))
        # Preserve every selected service without guessing its price allocation.
        # Unpriced lines require an explicit, balanced owner save before display.
        db.executemany("""INSERT INTO hq_service_quote_lines
            (work_id,position,service,description,amount_pence)
            VALUES (?,?,?,'',NULL)""",
            [(work_id, position, service) for position, service in enumerate(services)])
        db.execute("INSERT INTO hq_native_work_events VALUES (?,?,?,?,?)",
                   (uuid.uuid4().hex, work_id, "service_enquiry_quote_created", 0, now))
        db.execute("""INSERT INTO hq_service_quote_work_links
            (request_id,work_id,request_revision,customer_tier,approved_total_pence,
             services_json,actor,created_at) VALUES (?,?,?,?,?,?,?,?)""",
            (ident, work_id, revision, confirmed_tier, row["approved_total_pence"],
             row["services_json"], str(actor)[:100], now))
        _audit_work(db, work_id, 0, "service_enquiry_origin", {},
                    {"request_id": ident, "kind": "quote", "owner_tier": confirmed_tier})
        db.execute("INSERT INTO hq_service_quote_audit VALUES (?,?,?,?,?,?)",
                   (uuid.uuid4().hex, ident, revision, "native_quote_created",
                    str(actor)[:100], now))
        # New native work is not linked to any Sheet row or sync outbox.
    return work_id



def linked_quote_lines(ident):
    """Read the linked native quote and each requested service's allocation.

    Older linked quotes are shown using their frozen enquiry snapshot; simply
    opening the page never backfills or changes a production record.
    """
    _id(ident, "service request")
    with _db() as db:
        row = db.execute("""SELECT l.request_id,l.work_id,l.services_json,
            l.approved_total_pence,l.customer_tier,w.price_pence AS work_price_pence,
            w.deposit_pence,w.kind,w.status AS work_status,w.revision AS work_revision,
            COALESCE(a.is_archived,0) AS is_archived,
            c.name AS customer_name,v.make,v.model,v.registration
            FROM hq_service_quote_work_links l
            JOIN hq_service_quote_requests q ON q.id=l.request_id
            JOIN hq_work_records w ON w.id=l.work_id
            JOIN hq_customers c ON c.id=q.customer_id
            JOIN hq_vehicles v ON v.id=q.vehicle_id
            LEFT JOIN hq_work_archive_state a ON a.work_id=w.id
            WHERE l.request_id=?""", (ident,)).fetchone()
        if row is None:
            raise LookupError("Linked native quote not found")
        services = json.loads(row["services_json"])
        if (not isinstance(services, list) or not 1 <= len(services) <= 5
                or len(set(services)) != len(services)
                or any(not isinstance(x, str) or x not in SERVICES for x in services)):
            raise ValueError("Source service list needs review")
        existing = [dict(x) for x in db.execute("""SELECT position,service,description,amount_pence
            FROM hq_service_quote_lines WHERE work_id=? ORDER BY position""",
            (row["work_id"],))]
        if existing and (len(existing) != len(services)
                         or any(x["position"] != i or x["service"] != services[i]
                                for i, x in enumerate(existing))):
            raise ValueError("Saved service lines differ from the original enquiry; review required")
        lines = existing or [{"position": i, "service": service, "description": "",
                              "amount_pence": None} for i, service in enumerate(services)]
        data = dict(row)
        data["lines"] = lines
        data["fully_allocated"] = (all(x["amount_pence"] is not None for x in lines)
                                   and sum(x["amount_pence"] or 0 for x in lines)
                                   == row["work_price_pence"])
        data["editable"] = (row["kind"] == "quote"
                            and row["work_status"] in ("draft", "ready_for_review")
                            and not row["is_archived"])
        return data


def save_linked_quote_lines(ident, expected_revision, entries, actor="owner", *, revised=False):
    """Allocate a confirmed customer quote to its original services atomically.

    The sum MUST equal the current native draft amount. A changed total
    requires explicit revised-draft acknowledgement. No implicit repricing, new job, sheet sync,
    stock reservation, payment or customer communication is performed.
    """
    _id(ident, "service request")
    if type(expected_revision) is not int or not 0 <= expected_revision <= 100000000:
        raise ValueError("Invalid work revision")
    if not isinstance(entries, list):
        raise ValueError("Invalid service lines")
    with _db() as db:
        _tables(db)
        db.execute("BEGIN IMMEDIATE")
        row = db.execute("""SELECT l.work_id,l.services_json,l.approved_total_pence,
            w.price_pence,w.kind,w.status,w.revision,
            COALESCE(a.is_archived,0) AS is_archived
            FROM hq_service_quote_work_links l
            JOIN hq_work_records w ON w.id=l.work_id
            LEFT JOIN hq_work_archive_state a ON a.work_id=w.id
            WHERE l.request_id=?""", (ident,)).fetchone()
        if row is None:
            raise LookupError("Linked native quote not found")
        services = json.loads(row["services_json"])
        if (not isinstance(services, list) or not 1 <= len(services) <= 5
                or len(set(services)) != len(services)
                or any(not isinstance(x, str) or x not in SERVICES for x in services)):
            raise ValueError("Original enquiry services require review")
        if len(entries) != len(services):
            raise ValueError("Provide an amount for every requested service")
        proposed = []
        for i, (service, entry) in enumerate(zip(services, entries)):
            if not isinstance(entry, dict) or entry.get("service") != service:
                raise ValueError("Original service selection cannot be changed")
            description = entry.get("description", "")
            if not isinstance(description, str) or len(description.strip()) > 200:
                raise ValueError("Line description must be 200 characters or fewer")
            amount = _pence(entry.get("price"))
            proposed.append({"position": i, "service": service,
                             "description": description.strip(), "amount_pence": amount})
        total = sum(item["amount_pence"] for item in proposed)
        if row["price_pence"] != row["approved_total_pence"] and revised is not True:
            raise ValueError("HQ work amount differs from the customer quote; explicitly confirm revised draft allocation")
        if total != row["price_pence"]:
            raise ValueError("Service line total must match the current native quote amount")
        previous = [dict(x) for x in db.execute("""SELECT position,service,description,amount_pence
            FROM hq_service_quote_lines WHERE work_id=? ORDER BY position""",
            (row["work_id"],))]
        if previous == proposed:
            return row["revision"]  # Safe exact retry, including across DB connections.
        if row["kind"] != "quote" or row["status"] not in ("draft", "ready_for_review"):
            raise ValueError("Only unapproved native quotes permit line changes")
        if row["is_archived"]:
            raise ValueError("Restore the archived quote before editing its lines")
        if row["revision"] != expected_revision:
            raise StaleWorkRecordError("The HQ work record changed; reload its service lines")
        db.execute("DELETE FROM hq_service_quote_lines WHERE work_id=?", (row["work_id"],))
        db.executemany("""INSERT INTO hq_service_quote_lines
            (work_id,position,service,description,amount_pence) VALUES (?,?,?,?,?)""",
            [(row["work_id"], item["position"], item["service"],
              item["description"], item["amount_pence"]) for item in proposed])
        changed = db.execute("""UPDATE hq_work_records SET revision=revision+1
            WHERE id=? AND revision=?""", (row["work_id"], expected_revision))
        if changed.rowcount != 1:
            raise StaleWorkRecordError("HQ work changed; reload before saving")
        revision = expected_revision + 1
        # Work audit deliberately excludes free-form descriptions/PII. The
        # editable descriptions live only in the protected canonical records.
        audit_lines = lambda values: [
            {"service": x["service"], "amount_pence": x["amount_pence"],
             "description_sha256": hashlib.sha256(x["description"].encode()).hexdigest()}
            for x in values]
        _audit_work(db, row["work_id"], revision, "service_line_allocation",
                    {"lines": audit_lines(previous)},
                    {"lines": audit_lines(proposed), "verified_total_pence": total,
                     "original_quote_pence": row["approved_total_pence"]})
        db.execute("INSERT INTO hq_native_work_events VALUES (?,?,?,?,?)",
                   (uuid.uuid4().hex, row["work_id"], "service_lines_saved",
                    revision, _now()))
        return revision


def customer_requests(customer_id):
    _id(customer_id, "customer")
    with _db() as db:
        rows = db.execute("""SELECT q.id,q.requested_tier,q.services_json,q.status,
            q.approved_total_pence,q.public_note,q.created_at,q.revision,v.make,v.model,v.registration,
            r.decision AS customer_decision,r.created_at AS response_at,
            l.work_id IS NOT NULL AS already_linked,
            EXISTS (SELECT 1 FROM hq_service_quote_audit a WHERE a.request_id=q.id
                AND a.revision=q.revision AND a.action='customer_withdrawn' AND a.actor=q.customer_id) AS customer_withdrawn,
            CASE WHEN w.status IN ('approved','in_progress','completed','cancelled')
                THEN w.id ELSE NULL END AS linked_work_id,
            CASE WHEN w.status IN ('approved','in_progress','completed','cancelled')
                THEN w.status ELSE NULL END AS linked_status,
            CASE WHEN w.status IN ('approved','in_progress','completed','cancelled')
                THEN w.price_pence ELSE NULL END AS linked_price_pence
            FROM hq_service_quote_requests q JOIN hq_vehicles v ON v.id=q.vehicle_id
            LEFT JOIN hq_service_quote_work_links l ON l.request_id=q.id
            LEFT JOIN hq_work_records w ON w.id=l.work_id
                AND w.customer_id=q.customer_id AND w.vehicle_id=q.vehicle_id
                AND NOT EXISTS (SELECT 1 FROM hq_work_archive_state a WHERE a.work_id=w.id AND a.is_archived=1)
            LEFT JOIN hq_service_quote_responses r ON r.request_id=q.id
                AND r.quote_revision=q.revision AND r.customer_id=q.customer_id
            WHERE q.customer_id=? AND v.customer_id=q.customer_id ORDER BY q.created_at DESC,q.id DESC LIMIT 100""",
            (customer_id,)).fetchall()
        result = []
        for raw in rows:
            item = {**dict(raw), "services": json.loads(raw["services_json"]),
                    "approved_lines": []}
            terms = approved_service_terms(db, item["id"])
            if terms:
                item["approved_lines"] = terms["lines"]
            _, item["native_publication"] = _publication_view(db, item["id"])
            result.append(item)
        return result


def owner_requests():
    with _db() as db:
        rows = db.execute("""SELECT q.*,c.name AS customer_name,
            v.make,v.model,v.registration,l.work_id AS linked_work_id,
            l.customer_tier AS confirmed_tier,w.status AS linked_work_status,
            EXISTS (SELECT 1 FROM hq_service_quote_audit a WHERE a.request_id=q.id
                AND a.revision=q.revision AND a.action='customer_withdrawn' AND a.actor=q.customer_id) AS customer_withdrawn,
            r.decision AS customer_decision,r.created_at AS response_at,
            (SELECT count(*) FROM hq_service_quote_responses h
                WHERE h.request_id=q.id AND h.quote_revision<>q.revision) AS prior_response_count
            FROM hq_service_quote_requests q
            JOIN hq_customers c ON c.id=q.customer_id
            JOIN hq_vehicles v ON v.id=q.vehicle_id
            LEFT JOIN hq_service_quote_work_links l ON l.request_id=q.id
            LEFT JOIN hq_work_records w ON w.id=l.work_id
            LEFT JOIN hq_service_quote_responses r ON r.request_id=q.id
                AND r.quote_revision=q.revision AND r.customer_id=q.customer_id
            ORDER BY q.created_at DESC,q.id DESC LIMIT 100""").fetchall()
        result = []
        for r in rows:
            item = {**dict(r), "services": json.loads(r["services_json"]),
                    "owner_prices": json.loads(r["owner_prices_json"])}
            native, item["native_publication"] = _publication_view(db, item["id"])
            item["publish_revision"] = (native["revision"] if native and native["kind"] == "quote"
                and native["status"] == "ready_for_review" else None)
            item["publish_price"] = native["price_pence"] if native else None
            item["publish_deposit"] = native["deposit_pence"] if native else None
            result.append(item)
        return result


def _csrf(name):
    if not secrets.compare_digest(request.form.get("csrf", ""),
                                  session.get(name, "missing")):
        abort(403)
    if request.content_length is None or request.content_length > 10000:
        abort(413)


@service_quotes.after_request
def private_headers(response):
    response.headers["Cache-Control"] = "private, no-store"
    response.headers["X-Robots-Tag"] = "noindex, nofollow"
    return response


@service_quotes.route("/hq/services", methods=["GET", "POST"])
@required
def owner_catalogue():
    error = None
    if request.method == "POST":
        _csrf("csrf")
        revision = request.form.get("revision", "")
        if not re.fullmatch(r"(?:0|[1-9][0-9]{0,8})", revision):
            abort(400)
        try:
            save_service_price(request.form.get("service"),
                               request.form.get("retail", ""), request.form.get("trade", ""),
                               request.form.get("maintenance", ""),
                               request.form.get("published") == "1", int(revision),
                               session.get("google_sub", "owner"))
            return redirect("/hq/services?saved=1", code=303)
        except ValueError as exc:
            error = str(exc)
        except (sqlite3.Error, OSError, RuntimeError):
            current_app.logger.exception("Service catalogue unavailable")
            abort(503)
    try:
        return render_template("hq_services.html", services=catalogue(),
                               csrf=session.get("csrf"), error=error), (409 if error else 200)
    except (sqlite3.Error, OSError, RuntimeError):
        current_app.logger.exception("Service catalogue unavailable")
        abort(503)


@service_quotes.route("/book/services", methods=["GET", "POST"])
def customer_catalogue():
    ident = active_customer()
    error = None
    if request.method == "POST":
        if not ident:
            return redirect("/customer/login")
        _csrf("customer_portal_csrf")
        try:
            create_request(ident, request.form.get("operation_id"),
                           request.form.get("vehicle_id"), customer_quote_tier(ident),
                           request.form.getlist("services"), request.form.get("notes", ""),
                           sid=session.get("customer_portal_sid"))
            return redirect("/customer/service-enquiries?saved=1", code=303)
        except (ValueError, LookupError) as exc:
            error = str(exc)
        except (sqlite3.Error, OSError, RuntimeError):
            current_app.logger.exception("Service enquiry unavailable")
            abort(503)
    try:
        with _db() as db:
            vehicles = [dict(v) for v in db.execute(
                "SELECT id,make,model,registration FROM hq_vehicles WHERE customer_id=? ORDER BY make,model",
                (ident,))] if ident else []
        tier = customer_quote_tier(ident)
        return render_template("customer_services.html", services=visible_service_prices(tier),
                               vehicles=vehicles, customer_active=bool(ident),
                               csrf=session.get("customer_portal_csrf"),
                               operation_id=uuid.uuid4().hex, error=error), (409 if error else 200)
    except (sqlite3.Error, OSError, RuntimeError):
        current_app.logger.exception("Service catalogue unavailable")
        abort(503)


@service_quotes.route("/customer/service-enquiries", methods=["GET", "POST"])
def customer_index():
    ident = active_customer()
    if not ident:
        return redirect("/customer/login")
    error = None
    if request.method == "POST":
        _csrf("customer_portal_csrf")
        revision = request.form.get("revision", "")
        if not re.fullmatch(r"(?:0|[1-9][0-9]{0,8})", revision):
            abort(400)
        try:
            if request.form.get("action") == "withdraw_pending":
                if request.form.get("confirm_withdraw") != "yes":
                    raise ValueError("Confirm withdrawal before saving")
                withdraw_pending_request(ident, request.form.get("request_id"),
                                         int(revision), session.get("customer_portal_sid"))
                return redirect("/customer/service-enquiries?withdrawn=1", code=303)
            responder = respond_to_native_quote if request.form.get("action") == "native_response" else respond_to_service_quote
            responder(ident, request.form.get("request_id"), int(revision), request.form.get("decision"),
                      sid=session.get("customer_portal_sid"))
            return redirect("/customer/service-enquiries?responded=1", code=303)
        except LookupError:
            abort(404)
        except ValueError as exc:
            error = str(exc)
        except (sqlite3.Error, OSError, RuntimeError):
            current_app.logger.exception("Customer quote response unavailable")
            abort(503)
    try:
        enquiries = customer_requests(ident)
        # Only use the canonical work ID from the customer/vehicle-scoped join.
        # Appointment status remains owned by the existing availability ledger.
        if any(e["linked_work_id"] for e in enquiries):
            from hq_appointment_requests import customer_availability_snapshot
            eligible_works, appointments = customer_availability_snapshot(ident)
            eligible_ids = {work["id"] for work in eligible_works}
            latest_by_work = {}
            for appointment in appointments:
                latest_by_work.setdefault(appointment["work_id"], appointment)
            for entry in enquiries:
                work_id = entry["linked_work_id"]
                entry["availability_eligible"] = (
                    entry["linked_status"] in ("approved", "in_progress")
                    and work_id in eligible_ids)
                entry["booking"] = latest_by_work.get(work_id) if work_id else None
        return render_template("customer_service_enquiries.html",
                               enquiries=enquiries,
                               csrf=session.get("customer_portal_csrf"), error=error), (409 if error else 200)
    except (sqlite3.Error, OSError, RuntimeError):
        current_app.logger.exception("Customer service requests unavailable")
        abort(503)


def _owner_service_inbox(error=None, status=200):
    enquiries = owner_requests()
    reference = request.args.get("reference", "").strip().lower()
    invalid_reference = bool(reference and not re.fullmatch(r"[0-9a-f]{10}(?:[0-9a-f]{22})?", reference))
    totals = None
    matches = []
    selected = None
    try:
        # Report the whole pending queue, not just the preview's ten rows.
        with closing(connect()) as db:
            with db:
                db.execute("BEGIN")
                totals = db.execute("""SELECT COUNT(*) AS count, MIN(created_at) AS oldest
                    FROM customer_requests WHERE status IN ('new', 'reviewing')""").fetchone()
                recent_bookings = db.execute("""SELECT id, kind, name, service, status, created_at
                    FROM customer_requests
                    ORDER BY CASE WHEN status IN ('new','reviewing') THEN 0 ELSE 1 END,
                    CASE WHEN status IN ('new','reviewing') THEN created_at END ASC,
                    created_at DESC, id LIMIT 10""").fetchall()
                if reference and not invalid_reference:
                    matches = db.execute("""SELECT id, kind, name, service, status FROM customer_requests
                        WHERE id GLOB ? ORDER BY id LIMIT 11""",
                        (reference + ("*" if len(reference) == 10 else ""),)).fetchall()
                    if len(matches) == 1:
                        selected = db.execute("""SELECT id, kind, name, service, status, created_at,
                            email, phone, vehicle_make, vehicle_model, registration, preferred_date,
                            preferred_time, notes FROM customer_requests WHERE id=?""",
                            (matches[0]["id"],)).fetchone()
    except (sqlite3.Error, OSError, RuntimeError):
        current_app.logger.warning("Public Bookings overview unavailable")
        recent_bookings = None
    return render_template("hq_service_enquiries.html", enquiries=enquiries,
                           recent_bookings=recent_bookings, totals=totals, reference=reference,
                           invalid_reference=invalid_reference, reference_matches=matches,
                           selected_booking=selected, csrf=session.get("csrf"),
                           error=error), status, {"Cache-Control": "private, no-store"}


@service_quotes.route("/hq/service-enquiries", methods=["GET", "POST"])
@required
def owner_index():
    error = None
    if request.method == "POST":
        _csrf("csrf")
        revision = request.form.get("revision", "")
        if not re.fullmatch(r"(?:0|[1-9][0-9]{0,8})", revision):
            abort(400)
        try:
            if request.form.get("action") == "publish_native":
                publish_native_quote(request.form.get("request_id"), int(revision),
                                     request.form.get("public_note", ""), session.get("google_sub", "owner"))
            else:
                review_request(request.form.get("request_id"), int(revision),
                               request.form.get("status"),
                               request.form.get("approved_pounds", ""),
                               request.form.get("public_note", ""),
                               session.get("google_sub", "owner"))
            return redirect("/hq/service-enquiries?saved=1", code=303)
        except (ValueError, LookupError) as exc:
            error = str(exc)
        except (sqlite3.Error, OSError, RuntimeError):
            current_app.logger.exception("Owner service inbox unavailable")
            abort(503)
    try:
        return _owner_service_inbox(error, 409 if error else 200)
    except (sqlite3.Error, OSError, RuntimeError):
        current_app.logger.exception("Owner service inbox unavailable")
        abort(503)



@service_quotes.route("/hq/service-enquiries/<ident>/lines", methods=["GET", "POST"])
@required
def owner_service_lines(ident):
    """Owner-only, revisioned allocation editor; never changes approved totals."""
    error = None
    form_values = {}
    if request.method == "POST":
        _csrf("csrf")
        raw_revision = request.form.get("revision", "")
        if not re.fullmatch(r"(?:0|[1-9][0-9]{0,8})", raw_revision):
            abort(400)
        form_values = request.form
        try:
            # Read the immutable service list, then recheck it under the write
            # transaction in save_linked_quote_lines.
            quote = linked_quote_lines(ident)
            entries = [
                {"service": item["service"],
                 "description": request.form.get("description_" + str(i), ""),
                 "price": request.form.get("price_" + str(i), "")}
                for i, item in enumerate(quote["lines"])
            ]
            save_linked_quote_lines(ident, int(raw_revision), entries,
                                    session.get("google_sub", "owner"),
                                    revised=request.form.get("revised") == "1")
            return redirect("/hq/service-enquiries/" + ident + "/lines?saved=1", code=303)
        except (ValueError, StaleWorkRecordError) as exc:
            error = str(exc)
        except LookupError:
            abort(404)
        except (sqlite3.Error, OSError, RuntimeError):
            current_app.logger.exception("Service lines could not be saved")
            abort(503)
    try:
        return render_template("hq_service_lines.html", quote=linked_quote_lines(ident),
                               csrf=session.get("csrf"), form_values=form_values,
                               error=error), (409 if error else 200)
    except LookupError:
        abort(404)
    except ValueError as exc:
        return str(exc), 409
    except (sqlite3.Error, OSError, RuntimeError):
        current_app.logger.exception("Service lines unavailable")
        abort(503)

@service_quotes.post("/hq/service-enquiries/<ident>/create-work")
@required
def owner_create_service_work(ident):
    _csrf("csrf")
    raw_revision = request.form.get("revision", "")
    if not re.fullmatch(r"(?:0|[1-9][0-9]{0,8})", raw_revision):
        abort(400)
    try:
        work_id = convert_approved_service_quote(
            ident, int(raw_revision), request.form.get("customer_tier"),
            session.get("google_sub", "owner"))
    except (StaleWorkRecordError, ValueError) as exc:
        return render_template("hq_service_enquiries.html",
                               enquiries=owner_requests(), csrf=session.get("csrf"),
                               error=str(exc)), (409 if isinstance(exc, StaleWorkRecordError) else 400)
    except LookupError:
        abort(404)
    except (sqlite3.Error, OSError, RuntimeError):
        current_app.logger.exception("Service enquiry conversion unavailable")
        abort(503)
    return redirect("/hq/work/" + work_id + "/edit?created=1", code=303)
