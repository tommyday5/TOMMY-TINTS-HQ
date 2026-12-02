"""Property-based draft jobs and their canonical HQ customer."""
import json
import re
from flask import session
from customer_request_store import connect, storage_ready
from hq_customer_directory import _new_customer_fields, insert_customer, CustomerCreationConflict


def property_tables(db):
    db.execute("""CREATE TABLE IF NOT EXISTS hq_property_jobs(
        id TEXT PRIMARY KEY, customer_id TEXT NOT NULL REFERENCES hq_customers(id),
        address TEXT NOT NULL, details TEXT NOT NULL, fingerprint TEXT NOT NULL,
        created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP)""")


def customer_payload(values, operation):
    return dict(name=values.get("customer_name", ""), email=values.get("email", ""),
                phone=values.get("phone", ""), address=values["address"], operation_id=operation)


def resolve_customer(db, values, operation, *, save=False):
    if values["customer_id"] == "new":
        payload = customer_payload(values, operation)
        _new_customer_fields(payload)
        if save:
            try:
                return insert_customer(db, payload, session["google_sub"])
            except CustomerCreationConflict as exc:
                raise ValueError(str(exc)) from exc
        return None
    customer = db.execute("SELECT id FROM hq_customers WHERE id=?", (values["customer_id"],)).fetchone()
    if not customer:
        raise ValueError("Choose a saved customer or select Create new customer.")
    return customer["id"]


def save_property_job(values, operation, fingerprint):
    if not storage_ready():
        raise ValueError("Persistent HQ storage is required to save a job.")
    with connect() as db:
        db.execute("PRAGMA foreign_keys=ON")
        property_tables(db)
        db.execute("BEGIN IMMEDIATE")
        prior = db.execute("SELECT fingerprint FROM hq_property_jobs WHERE id=?", (operation,)).fetchone()
        if prior:
            if prior["fingerprint"] != fingerprint:
                raise ValueError("This job has already been saved with different details. Open the saved card.")
            return
        customer = resolve_customer(db, values, operation, save=True)
        details = {k:v for k,v in values.items() if k not in ("customer_name","email","phone","customer_id")}
        db.execute("INSERT INTO hq_property_jobs(id,customer_id,address,details,fingerprint) VALUES(?,?,?,?,?)",
                   (operation, customer, values["address"], json.dumps(details), fingerprint))


def property_jobs(term="", customer="", job_id=""):
    with connect() as db:
        if not db.execute("SELECT 1 FROM sqlite_master WHERE name='hq_property_jobs' AND type='table'").fetchone():
            return []
        filters, args = [], []
        for column, value in (("p.customer_id", customer), ("p.id", job_id)):
            if value:
                filters.append(column + "=?")
                args.append(value)
        for token in term.split():
            filters.append("instr(lower(p.id||' '||p.address||' '||c.name||' Residential Window Tinting '||p.details),lower(?))>0")
            args.append(re.sub(r"^hq-", "", token, flags=re.I))
        where = " WHERE " + " AND ".join(filters) if filters else ""
        rows = db.execute("""SELECT p.id,p.address,p.details,p.created_at,c.id AS customer_id,c.name
            FROM hq_property_jobs p JOIN hq_customers c ON c.id=p.customer_id""" + where +
            " ORDER BY p.created_at DESC,p.id DESC", args)
        return [dict(row) for row in rows]



def property_edit_tables(db):
    db.execute("""CREATE TABLE IF NOT EXISTS hq_property_job_edits(
        job_id TEXT NOT NULL REFERENCES hq_property_jobs(id),
        revision INTEGER NOT NULL, operation TEXT NOT NULL UNIQUE,
        actor TEXT NOT NULL, reason TEXT NOT NULL, before_details TEXT NOT NULL,
        after_details TEXT NOT NULL, occurred_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
        PRIMARY KEY(job_id,revision))""")


def property_card_snapshot(job_id):
    """Read the card and revision from one SQLite snapshot, not separate requests."""
    with connect() as db:
        db.execute("BEGIN")
        if not db.execute("SELECT 1 FROM sqlite_master WHERE name='hq_property_jobs'").fetchone():
            return None, []
        row = db.execute("""SELECT p.*,c.name FROM hq_property_jobs p JOIN hq_customers c
            ON c.id=p.customer_id WHERE p.id=?""", (job_id,)).fetchone()
        if row is None:
            return None, []
        history = []
        if db.execute("SELECT 1 FROM sqlite_master WHERE name='hq_property_job_edits'").fetchone():
            history = [dict(event) for event in db.execute(
                "SELECT revision,reason,occurred_at FROM hq_property_job_edits WHERE job_id=? ORDER BY revision DESC",
                (job_id,))]
        return dict(row), history


def edit_property_job(job_id, revision, operation, actor, reason, fields):
    """Edit draft scope only. Customer, original creation fingerprint and financial records stay intact."""
    if not storage_ready():
        raise RuntimeError("Persistent HQ storage required")
    with connect() as db:
        db.execute("PRAGMA foreign_keys=ON")
        property_tables(db)
        property_edit_tables(db)
        db.commit()
        db.execute("BEGIN IMMEDIATE")
        row = db.execute("SELECT * FROM hq_property_jobs WHERE id=?", (job_id,)).fetchone()
        if row is None:
            raise LookupError("Job not found")
        current = db.execute("SELECT coalesce(max(revision),0) FROM hq_property_job_edits WHERE job_id=?", (job_id,)).fetchone()[0]
        prior = db.execute("SELECT * FROM hq_property_job_edits WHERE operation=?", (operation,)).fetchone()
        if prior:
            if (prior["job_id"] == job_id and prior["actor"] == actor and prior["reason"] == reason
                    and prior["revision"] == revision + 1 == current
                    and all(json.loads(prior["after_details"]).get(k) == v for k,v in fields.items())):
                return
            raise ValueError("Edit already used; reload the saved card")
        if current != revision:
            raise ValueError("Card changed; reload before editing")
        before = json.loads(row["details"])
        before["address"] = row["address"]
        after = dict(before, **fields)
        db.execute("UPDATE hq_property_jobs SET address=?,details=? WHERE id=?",
                   (after["address"], json.dumps(after), job_id))
        db.execute("""INSERT INTO hq_property_job_edits
            (job_id,revision,operation,actor,reason,before_details,after_details) VALUES(?,?,?,?,?,?,?)""",
            (job_id,current+1,operation,actor,reason,json.dumps(before),json.dumps(after)))
