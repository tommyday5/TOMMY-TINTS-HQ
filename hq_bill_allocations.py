"""Owner-reported instalments against canonical bills; never a cash posting."""
import hashlib
import json
import re
import sqlite3
import uuid
from datetime import date, datetime, timezone
from zoneinfo import ZoneInfo
from flask import abort, redirect, render_template, request, session
from hq_auth import required
from customer_request_store import connect, storage_ready
import secrets

HEX = re.compile(r"[0-9a-f]{32}")


class Conflict(ValueError):
    pass


def tables(db):
    db.execute("""CREATE TABLE IF NOT EXISTS hq_bill_allocations (
        id TEXT PRIMARY KEY, bill_id TEXT NOT NULL REFERENCES finance_bills(id),
        amount INTEGER NOT NULL CHECK(amount>0), paid_on TEXT NOT NULL,
        evidence TEXT NOT NULL, created TEXT NOT NULL, reversed_at TEXT, reason TEXT)""")
    db.execute("""CREATE TABLE IF NOT EXISTS hq_bill_allocation_operations (
        id TEXT PRIMARY KEY, fingerprint TEXT NOT NULL, created TEXT NOT NULL)""")
    db.execute("CREATE INDEX IF NOT EXISTS hq_bill_allocations_bill ON hq_bill_allocations(bill_id)")


def active_total(db, bill_id):
    return db.execute("SELECT COALESCE(SUM(amount),0) FROM hq_bill_allocations WHERE bill_id=? AND reversed_at IS NULL",
                      (bill_id,)).fetchone()[0]


def active_by_bill(db):
    return {r["bill_id"]: dict(amount=r["amount"], last_date=r["last_date"])
            for r in db.execute("""SELECT bill_id,SUM(amount) amount,MAX(paid_on) last_date
              FROM hq_bill_allocations WHERE reversed_at IS NULL GROUP BY bill_id""")}


def save(bill_id, data):
    from hq_native_finance import schema, audit
    from hq_native_finance import day
    if not storage_ready():
        raise ValueError("Persistent storage required.")
    if not HEX.fullmatch(bill_id):
        raise ValueError("Invalid bill.")
    operation = data.get("operation", "")
    if not HEX.fullmatch(operation):
        raise ValueError("Invalid operation.")
    if data.get("confirm") != "yes":
        raise ValueError("Explicit confirmation required.")
    rev = int(data.get("revision", "-1"))
    action = data.get("action")
    if action not in ("add", "reverse") or rev < 0:
        raise ValueError("Invalid action or revision.")
    fingerprint = hashlib.sha256(json.dumps([bill_id, dict(data)], sort_keys=True).encode()).hexdigest()
    stamp = datetime.now(timezone.utc).isoformat()
    today = datetime.now(ZoneInfo("Europe/London")).date().isoformat()
    with connect() as db:
        schema(db)
        db.commit()
        db.execute("BEGIN IMMEDIATE")
        prior = db.execute("SELECT fingerprint FROM hq_bill_allocation_operations WHERE id=?", (operation,)).fetchone()
        if prior:
            if prior["fingerprint"] != fingerprint:
                raise Conflict("Operation already used for different values.")
            return
        bill = db.execute("SELECT * FROM finance_bills WHERE id=?", (bill_id,)).fetchone()
        if not bill or bill["revision"] != rev:
            raise Conflict("Bill changed or unavailable; reload before saving.")
        if action == "add":
            if bill["status"] != "planned" or bill["archived"]:
                raise ValueError("Only active planned bills can receive allocations.")
            raw = data.get("amount", "")
            if not re.fullmatch(r"\d{1,8}(?:\.\d{1,2})?", raw):
                raise ValueError("Enter pounds with up to two decimal places.")
            whole, _, fraction = raw.partition(".")
            amount = int(whole)*100 + int(fraction.ljust(2,"0") or "0")
            paid_on = day(data.get("paid_on"))
            evidence = data.get("evidence","").strip()
            if not 1 <= len(evidence) <= 160 or paid_on > today:
                raise ValueError("Enter a dated payment already made and an evidence reference.")
            if not 0 < amount <= bill["amount"] - active_total(db,bill_id):
                raise ValueError("Allocation must not exceed the remaining bill.")
            if db.execute("""SELECT 1 FROM hq_bill_allocations
                WHERE reversed_at IS NULL AND evidence=? COLLATE NOCASE""",(evidence,)).fetchone():
                raise Conflict("Evidence reference already allocated. Review the existing entry.")
            db.execute("INSERT INTO hq_bill_allocations VALUES(?,?,?,?,?,?,NULL,NULL)",
                       (operation,bill_id,amount,paid_on,evidence,stamp))
        else:
            ref = data.get("allocation","")
            reason = data.get("reason","").strip()
            if not HEX.fullmatch(ref) or not 1 <= len(reason) <= 160:
                raise ValueError("Choose an allocation and enter a correction reason.")
            row = db.execute("SELECT * FROM hq_bill_allocations WHERE id=? AND bill_id=?", (ref,bill_id)).fetchone()
            if not row or row["reversed_at"]:
                raise Conflict("Allocation unavailable or already reversed.")
            db.execute("UPDATE hq_bill_allocations SET reversed_at=?,reason=? WHERE id=?",
                       (stamp,reason,ref))
        db.execute("UPDATE finance_bills SET revision=revision+1 WHERE id=?", (bill_id,))
        state = {k:bill[k] for k in ("name","amount","due","status","status_date","archived")}
        db.execute("INSERT INTO finance_bill_history VALUES(?,?,?,?,?)",
                   (uuid.uuid4().hex,bill_id,rev+1,json.dumps(state,sort_keys=True),stamp))
        audit(db,"bill_allocation",bill_id,rev+1)
        db.execute("INSERT INTO hq_bill_allocation_operations VALUES(?,?,?)",(operation,fingerprint,stamp))


def register(bp):
    @bp.route("/hq/finance/bills/<bill_id>/allocations", methods=["GET","POST"])
    @required
    def bill_allocations(bill_id):
        from hq_native_finance import schema
        if not HEX.fullmatch(bill_id):
            abort(404)
        if not storage_ready():
            abort(503)
        error = None
        status = 200
        if request.method == "POST":
            token = session.get("csrf")
            if not token or not secrets.compare_digest(request.form.get("csrf",""),token):
                abort(403)
            try:
                if not request.content_length or request.content_length > 4096:
                    raise ValueError("Invalid submission size.")
                # CSRF is transport metadata, not part of the operation identity.
                data = request.form.to_dict()
                data.pop("csrf",None)
                save(bill_id,data)
                return redirect(request.path,code=303)
            except Conflict as exc:
                error,status = str(exc),409
            except (ValueError,TypeError):
                error,status = "Check amount, date, evidence, confirmation and bill status.",400
            except sqlite3.Error:
                abort(503)
        with connect() as db:
            schema(db)
            bill = db.execute("SELECT * FROM finance_bills WHERE id=?",(bill_id,)).fetchone()
            if not bill:
                abort(404)
            rows = db.execute("SELECT * FROM hq_bill_allocations WHERE bill_id=? ORDER BY created,id",(bill_id,)).fetchall()
            total = active_total(db,bill_id)
        return render_template("hq_bill_allocations.html",bill=bill,rows=rows,total=total,
                               operation=uuid.uuid4().hex,csrf=session.get("csrf",""),
                               error=error,today=datetime.now(ZoneInfo("Europe/London")).date().isoformat(),
                               new_id=lambda: uuid.uuid4().hex),status,{"Cache-Control":"no-store"}
