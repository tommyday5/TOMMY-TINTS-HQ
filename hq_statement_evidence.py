"""Owner-approved statement evidence register, separate from all cash ledgers.

Explicit mapped CSV and statement balances are owner-supplied, not authenticated
bank evidence. No allocation, payment, provider call, or canonical cash import.
"""
import csv
import hashlib
import io
import json
import secrets
import sqlite3
from contextlib import closing
from datetime import date, datetime, timezone
from zoneinfo import ZoneInfo

from flask import abort, render_template, request, session
from customer_request_store import connect, storage_ready
from hq_auth import required
from hq_reconciliation_contracts import normalise_monzo_rows, preview_bank_rollforward
from hq_transaction_preview import preview_export, _unique_json_object


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":"),
                                      ensure_ascii=True).encode()).hexdigest()


def schema(db):
    db.execute("""CREATE TABLE IF NOT EXISTS finance_statement_evidence (
        id TEXT PRIMARY KEY, account_ref TEXT NOT NULL, start_day TEXT NOT NULL,
        end_day TEXT NOT NULL, opening INTEGER NOT NULL, closing INTEGER NOT NULL,
        source_digest TEXT NOT NULL, manifest TEXT NOT NULL, created_at TEXT NOT NULL,
        actor TEXT NOT NULL)""")
    db.execute("""CREATE TABLE IF NOT EXISTS finance_statement_events (
        batch_id TEXT NOT NULL, evidence_id TEXT NOT NULL, amount INTEGER NOT NULL,
        occurred_at TEXT NOT NULL, PRIMARY KEY(batch_id,evidence_id))""")
    db.execute("""CREATE TABLE IF NOT EXISTS finance_statement_withdrawals (
        batch_id TEXT PRIMARY KEY, reason TEXT NOT NULL, actor TEXT NOT NULL,
        created_at TEXT NOT NULL)""")


def prepare(csv_text, mapping, account, start, end, opening, closing_balance):
    start_day, end_day = date.fromisoformat(start), date.fromisoformat(end)
    if start_day.isoformat() != start or end_day.isoformat() != end or start_day > end_day:
        raise ValueError("Invalid statement period.")
    if (end_day - start_day).days > 366:
        raise ValueError("Use a statement period of at most 367 days.")
    result = preview_export("monzo", csv_text, mapping=mapping, scope_ref=account)
    if not result["canonical_preview_valid"] or result["exact_duplicate_rows"]:
        raise ValueError("Explicit complete mapping and no duplicate rows required.")
    reader = csv.DictReader(io.StringIO(csv_text.removeprefix("\ufeff"), newline=""), strict=True)
    rows = []
    for row in reader:
        rows.append({key: int(row[column]) if key == "amount_pence" else row[column]
                     for key, column in mapping.items()})
    canonical = normalise_monzo_rows(rows, account_ref=account)
    events = canonical["events"]
    for event in events:
        day = datetime.fromisoformat(event["occurred_at"]).astimezone(ZoneInfo("Europe/London")).date()
        if not start_day <= day <= end_day:
            raise ValueError("A transaction falls outside the declared UK statement period.")
    if type(opening) is not int or type(closing_balance) is not int:
        raise ValueError("Use exact integer pence for both balances.")
    roll = preview_bank_rollforward(canonical, opening_pence=opening, closing_pence=closing_balance)
    manifest = dict(account=account, start=start, end=end, opening=opening,
                    closing=closing_balance, mapping=mapping,
                    source_digest=hashlib.sha256(csv_text.encode("utf-8")).hexdigest(),
                    event_digest=canonical["canonical_event_digest"], count=len(events),
                    rollforward=roll)
    return dict(manifest=manifest, stamp=digest(manifest), events=events)


def save(preview, approval, actor):
    if not secrets.compare_digest(preview["stamp"], approval or ""):
        raise ValueError("Preview changed. Review the exact statement again.")
    m = preview["manifest"]
    if not m["rollforward"]["arithmetically_consistent"]:
        raise ValueError("Opening plus mapped movement does not equal closing balance.")
    with closing(connect()) as db, db:
        schema(db)
        db.commit()
        db.execute("BEGIN IMMEDIATE")
        existing = db.execute("SELECT id FROM finance_statement_evidence WHERE id=?",
                              (approval,)).fetchone()
        if existing:
            if db.execute("SELECT 1 FROM finance_statement_withdrawals WHERE batch_id=?",
                          (approval,)).fetchone():
                raise ValueError("This exact statement was withdrawn; review its history.")
            return approval
        overlap = db.execute("""SELECT 1 FROM finance_statement_evidence s
            LEFT JOIN finance_statement_withdrawals w ON w.batch_id=s.id
            WHERE w.batch_id IS NULL AND s.account_ref=? AND s.start_day<=?
            AND s.end_day>=? LIMIT 1""", (m["account"], m["end"], m["start"])).fetchone()
        if overlap:
            raise ValueError("An active statement overlaps this account period.")
        for event in preview["events"]:
            previous = db.execute("""SELECT e.amount,e.occurred_at,w.batch_id AS withdrawn
                FROM finance_statement_events e LEFT JOIN finance_statement_withdrawals w
                ON w.batch_id=e.batch_id WHERE e.evidence_id=?""",
                (event["evidence_id"],)).fetchall()
            if any(r["withdrawn"] is None for r in previous):
                raise ValueError("A transaction is already present in active statement evidence.")
            if any(r["amount"] != event["amount_pence"] or
                   r["occurred_at"] != event["occurred_at"] for r in previous):
                raise ValueError("Conflicting historical transaction evidence requires investigation.")
        stamp = datetime.now(timezone.utc).isoformat()
        db.execute("INSERT INTO finance_statement_evidence VALUES(?,?,?,?,?,?,?,?,?,?)",
                   (approval, m["account"], m["start"], m["end"], m["opening"],
                    m["closing"], m["source_digest"], json.dumps(m,sort_keys=True), stamp, actor))
        db.executemany("INSERT INTO finance_statement_events VALUES(?,?,?,?)",
                       [(approval,e["evidence_id"],e["amount_pence"],e["occurred_at"])
                        for e in preview["events"]])
    return approval


def withdraw(batch, reason, actor):
    reason = reason.strip()
    if not 1 <= len(reason) <= 500:
        raise ValueError("Provide a withdrawal reason.")
    with closing(connect()) as db, db:
        schema(db)
        db.commit()
        db.execute("BEGIN IMMEDIATE")
        if not db.execute("SELECT 1 FROM finance_statement_evidence WHERE id=?", (batch,)).fetchone():
            raise ValueError("Statement not found.")
        old = db.execute("SELECT reason FROM finance_statement_withdrawals WHERE batch_id=?",
                         (batch,)).fetchone()
        if old:
            if old["reason"] != reason:
                raise ValueError("Statement already withdrawn; original reason retained.")
            return
        db.execute("INSERT INTO finance_statement_withdrawals VALUES(?,?,?,?)",
                   (batch,reason,actor,datetime.now(timezone.utc).isoformat()))


def listing():
    with closing(connect()) as db, db:
        schema(db)
        return [dict(r) for r in db.execute("""SELECT s.*,w.reason AS withdrawal_reason
            FROM finance_statement_evidence s LEFT JOIN finance_statement_withdrawals w
            ON w.batch_id=s.id ORDER BY s.created_at DESC LIMIT 100""")]



def statement_review(batch):
    """Review retained events and adjacent periods without any bank verification."""
    with closing(connect()) as db, db:
        schema(db)
        db.commit()
        db.execute("BEGIN")
        return _statement_review(db, batch)


def _statement_review(db, batch):
    row = db.execute("""SELECT s.*,w.reason AS withdrawal_reason
        FROM finance_statement_evidence s LEFT JOIN finance_statement_withdrawals w
        ON w.batch_id=s.id WHERE s.id=?""", (batch,)).fetchone()
    if row is None:
        return None
    statement = dict(row)
    manifest = json.loads(statement["manifest"])
    rows = db.execute("""SELECT evidence_id,amount,occurred_at
        FROM finance_statement_events WHERE batch_id=?
        ORDER BY occurred_at,evidence_id LIMIT 501""", (batch,)).fetchall()
    prefix = "monzo:" + statement["account_ref"] + ":"
    if len(rows) > 500 or any(not r["evidence_id"].startswith(prefix) for r in rows):
        raise ValueError("Retained event evidence is inconsistent.")
    canonical = normalise_monzo_rows([
        dict(transaction_id=r["evidence_id"][len(prefix):], amount_pence=r["amount"],
             currency="GBP", booked_at=r["occurred_at"]) for r in rows
    ], account_ref=statement["account_ref"])
    roll = preview_bank_rollforward(canonical, opening_pence=statement["opening"],
                                    closing_pence=statement["closing"])
    if (digest(manifest) != batch or manifest["account"] != statement["account_ref"]
            or manifest["start"] != statement["start_day"] or manifest["end"] != statement["end_day"]
            or manifest["opening"] != statement["opening"] or manifest["closing"] != statement["closing"]
            or manifest["source_digest"] != statement["source_digest"]
            or manifest["count"] != len(rows)
            or manifest["event_digest"] != canonical["canonical_event_digest"]
            or manifest["rollforward"] != roll or not roll["arithmetically_consistent"]):
        raise ValueError("Retained statement evidence is inconsistent.")
    neighbours = []
    if statement["withdrawal_reason"] is None:
        for direction, condition, ordering in (
                ("Previous", "s.end_day < ?", "s.end_day DESC"),
                ("Next", "s.start_day > ?", "s.start_day ASC")):
            boundary = statement["start_day"] if direction == "Previous" else statement["end_day"]
            # Conditions and ordering are fixed internal constants, never form input.
            neighbour = db.execute(f"""SELECT s.id,s.start_day,s.end_day,s.opening,s.closing
                FROM finance_statement_evidence s LEFT JOIN finance_statement_withdrawals w
                ON w.batch_id=s.id WHERE w.batch_id IS NULL AND s.account_ref=?
                AND {condition} ORDER BY {ordering},s.id LIMIT 1""",
                (statement["account_ref"], boundary)).fetchone()
            if neighbour is None:
                neighbours.append(dict(direction=direction, status="No retained adjacent evidence"))
                continue
            n = dict(neighbour)
            if direction == "Previous":
                days = (date.fromisoformat(statement["start_day"]) -
                        date.fromisoformat(n["end_day"])).days - 1
                difference = statement["opening"] - n["closing"]
            else:
                days = (date.fromisoformat(n["start_day"]) -
                        date.fromisoformat(statement["end_day"])).days - 1
                difference = n["opening"] - statement["closing"]
            status = ("Coverage gap" if days else
                      "Balance mismatch" if difference else "Adjacent balances agree")
            neighbours.append(dict(direction=direction, status=status, days=days,
                                   difference=difference if not days else None, **n))
    return dict(statement=statement, events=canonical["events"], roll=roll,
                neighbours=neighbours)


# These links compare two retained evidence sets. Neither one authenticates Monzo.
def link_schema(db):
    db.execute("""CREATE TABLE IF NOT EXISTS finance_statement_settlement_links (
        id INTEGER PRIMARY KEY, batch_id TEXT NOT NULL, source_id TEXT NOT NULL,
        state TEXT NOT NULL CHECK(state IN ('linked','withdrawn')),
        manifest TEXT NOT NULL, evidence TEXT NOT NULL, actor TEXT NOT NULL,
        operation TEXT NOT NULL UNIQUE, created_at TEXT NOT NULL)""")
    db.execute("""CREATE INDEX IF NOT EXISTS finance_statement_link_source
        ON finance_statement_settlement_links(source_id,id)""")


def latest_link(db, source):
    return db.execute("""SELECT * FROM finance_statement_settlement_links
        WHERE source_id=? ORDER BY id DESC LIMIT 1""", (source,)).fetchone()


def settlement_amounts(data):
    """Exact documented economics; withheld fees are not separate bank debits."""
    gross, fee, net = (data.get(k) for k in ("gross", "fee", "net"))
    if (any(type(x) is not int for x in (gross, fee, net))
            or not 0 <= fee < gross or net != gross - fee):
        raise ValueError("Documented gross less fee must equal positive net.")
    return dict(gross=gross, fee=fee, net=net)


def link_preview(db, batch, source, review=None):
    review = review if review is not None else _statement_review(db, batch)
    if not review or review["statement"]["withdrawal_reason"] is not None:
        raise ValueError("Choose active retained statement evidence.")
    events = [e for e in review["events"] if e["transaction_id"] == source]
    if len(events) != 1 or events[0]["amount_pence"] <= 0:
        raise ValueError("Choose one exact positive retained transaction ID.")
    event = events[0]
    # Query only pre-existing proposals. No provider/worksheet fetch or settlement writes.
    from hq_square_invoice_evidence import digest as proposal_digest
    proposals = []
    for table, key, kind in (
        ("hq_square_settlement_reviews","allocation_id","Square payment"),
        ("hq_square_batch_reviews","source_id","Square combined payout"),
        ("hq_dna_payout_reviews","payout_id","DNA payout"),
    ):
        if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (table,)).fetchone():
            continue
        # Identifiers above are fixed internal constants.
        rows = db.execute(f"""SELECT e.* FROM {table} e
            WHERE e.source_id=? AND e.state='proposed' AND NOT EXISTS
            (SELECT 1 FROM {table} n WHERE n.{key}=e.{key} AND n.id>e.id)
            LIMIT 2""", (source,)).fetchall()
        proposals.extend((kind, dict(r)) for r in rows)
    if len(proposals) != 1:
        raise ValueError("Exactly one active settlement proposal with this transaction ID is required.")
    kind, row = proposals[0]
    data = json.loads(row["evidence"])
    day = datetime.fromisoformat(event["occurred_at"]).astimezone(ZoneInfo("Europe/London")).date().isoformat()
    if (proposal_digest(data) != row["manifest"] or data.get("source_id") != source
            or type(data.get("net")) is not int or data["net"] != event["amount_pence"]
            or data.get("source_date") != day):
        raise ValueError("Settlement proposal amount, date or retained digest differs.")
    evidence = dict(batch=batch, source=source, account=event["account_ref"],
                    occurred_at=event["occurred_at"], amount_pence=event["amount_pence"],
                    proposal_kind=kind, proposal_id=row["id"], proposal_manifest=row["manifest"],
                    reference=data.get("reference"))
    amounts = settlement_amounts(data)
    stamp = digest(evidence)
    previous = latest_link(db, source)
    return dict(evidence=evidence, stamp=stamp, amounts=amounts,
                approval=digest([stamp, previous["id"] if previous else None]))


def save_link(db, batch, source, stamp, operation, actor):
    current = link_preview(db, batch, source)
    prior = db.execute("SELECT * FROM finance_statement_settlement_links WHERE operation=?", (operation,)).fetchone()
    active = latest_link(db, source)
    if prior:
        previous = db.execute("""SELECT id FROM finance_statement_settlement_links
            WHERE source_id=? AND id<? ORDER BY id DESC LIMIT 1""", (source,prior["id"])).fetchone()
        original_approval = digest([current["stamp"], previous["id"] if previous else None])
        if (active and prior["id"] == active["id"] and prior["state"] == "linked"
                and prior["manifest"] == current["stamp"] and prior["actor"] == actor
                and secrets.compare_digest(original_approval, stamp)):
            return
        raise ValueError("Operation already used or link withdrawn.")
    if not secrets.compare_digest(current["approval"], stamp):
        raise ValueError("Evidence or link history changed; review the exact link again.")
    if active and active["state"] == "linked":
        raise ValueError("Withdraw the existing link before saving another.")
    db.execute("""INSERT INTO finance_statement_settlement_links
        (batch_id,source_id,state,manifest,evidence,actor,operation,created_at)
        VALUES(?,?,'linked',?,?,?,?,?)""",
        (batch,source,current["stamp"],json.dumps(current["evidence"],sort_keys=True),actor,operation,
         datetime.now(timezone.utc).isoformat()))


def withdraw_link(db, batch, source, target, reason, operation, actor):
    reason = reason.strip()
    if not 1 <= len(reason) <= 500:
        raise ValueError("Provide a withdrawal reason.")
    prior = db.execute("SELECT * FROM finance_statement_settlement_links WHERE operation=?", (operation,)).fetchone()
    if prior:
        if (prior["state"] == "withdrawn" and prior["actor"] == actor
                and prior["batch_id"] == batch and prior["source_id"] == source
                and json.loads(prior["evidence"]) == dict(withdraws=target,reason=reason)):
            return
        raise ValueError("Operation already used.")
    active = latest_link(db, source)
    if not active or active["state"] != "linked" or active["id"] != target or active["batch_id"] != batch:
        raise ValueError("Link changed; reload before withdrawing.")
    db.execute("""INSERT INTO finance_statement_settlement_links
        (batch_id,source_id,state,manifest,evidence,actor,operation,created_at)
        VALUES(?,?,'withdrawn',?,?,?,?,?)""",
        (batch,source,active["manifest"],json.dumps(dict(withdraws=target,reason=reason)),actor,operation,
         datetime.now(timezone.utc).isoformat()))


def settlement_native_context(db, review, source, amounts):
    """Join two existing explicit approvals; do not post another cash movement."""
    from hq_statement_native import latest, native, evidence
    from hq_finance_splits import active as split_active
    event = next((e for e in review["events"] if e["transaction_id"] == source), None)
    if event is None or review["statement"]["withdrawal_reason"] is not None:
        return dict(status="Statement unavailable", current=False)
    row = latest(db, event["evidence_id"])
    if not row or row["state"] != "linked":
        return dict(status="Native deposit comparison required", current=False)
    record = native(db, row["native_id"])
    result = dict(native_id=row["native_id"], current=False)
    try:
        if (row["batch"] != review["statement"]["id"]
                or evidence(review,event,record) != json.loads(row["evidence"])["data"]):
            raise ValueError("Native comparison changed.")
        assignment = record.get("account_assignment") or {}
        if (assignment.get("account_ref") != event["account_ref"]
                or assignment.get("transaction_revision") != record["revision"]):
            return dict(result, status="Current explicit account attribution required")
        if (not record["reviewed"] or record["category"] != "settlement"
                or split_active(db,record["id"])):
            return dict(result, status="Review native deposit as settlement, not gross customer income")
        if record["amount"] != amounts["net"]:
            raise ValueError("Net deposit changed.")
    except (ValueError,TypeError,KeyError,OverflowError):
        return dict(result,status="Native comparison changed; review again")
    return dict(result,status="Current owner-reviewed net deposit agreement",current=True)


def link_history(db, batch, review):
    # Preserve access to every current link, even after many historical edits.
    rows = db.execute("""SELECT e.*, NOT EXISTS
        (SELECT 1 FROM finance_statement_settlement_links n
        WHERE n.source_id=e.source_id AND n.id>e.id) AS latest
        FROM finance_statement_settlement_links e WHERE e.batch_id=?
        AND (e.id IN (SELECT id FROM finance_statement_settlement_links
                      WHERE batch_id=? ORDER BY id DESC LIMIT 100)
             OR (e.state='linked' AND NOT EXISTS
                 (SELECT 1 FROM finance_statement_settlement_links n
                  WHERE n.source_id=e.source_id AND n.id>e.id)))
        ORDER BY e.id DESC""", (batch,batch)).fetchall()
    history = []
    for r in rows:
        item = dict(r)
        item["data"] = json.loads(item["evidence"])
        item["active"] = bool(item["latest"] and item["state"] == "linked")
        item["current_agreement"] = False
        if item["active"]:
            try:
                current = link_preview(db,batch,item["source_id"],review)
                item["current_agreement"] = current["stamp"] == item["manifest"]
                if item["current_agreement"]:
                    item["amounts"] = current["amounts"]
                    item["native_context"] = settlement_native_context(db,review,item["source_id"],current["amounts"])
            except (ValueError,TypeError,KeyError,OverflowError):
                pass
        item["operation"] = secrets.token_hex(16)
        history.append(item)
    return history



def register(bp):
    @bp.route("/hq/finance/statement-evidence/<batch>", methods=["GET","POST"])
    @required
    def statement_evidence_detail(batch):
        if not storage_ready():
            abort(503)
        if len(batch) != 64 or any(c not in "0123456789abcdef" for c in batch):
            abort(404)
        review = preview = None
        links = []
        error = notice = None
        status = 200
        try:
            with closing(connect()) as db, db:
                schema(db)
                link_schema(db)
                from hq_statement_native import schema as native_schema
                from hq_finance_splits import tables as split_tables
                native_schema(db)
                split_tables(db)
                db.commit()
                db.execute("BEGIN IMMEDIATE" if request.method == "POST" else "BEGIN")
                if request.method == "POST":
                    request.max_content_length = 4096
                    csrf = session.get("csrf")
                    actor = session.get("google_sub")
                    if not csrf or not actor or not secrets.compare_digest(request.form.get("csrf",""),csrf):
                        abort(403)
                    action = request.form.get("action")
                    source = request.form.get("source","")
                    operation = request.form.get("operation","")
                    try:
                        if action == "preview_link":
                            preview = link_preview(db,batch,source)
                            preview["operation"] = secrets.token_hex(16)
                        elif action in ("save_link","withdraw_link"):
                            if (request.form.get("confirm") != "yes" or len(operation) != 32
                                    or any(ch not in "0123456789abcdef" for ch in operation)):
                                raise ValueError("Explicit confirmation and fresh operation required.")
                            if action == "save_link":
                                save_link(db,batch,source,request.form.get("stamp",""),operation,actor)
                                notice = "Evidence link saved; no bank verification or allocation."
                            else:
                                withdraw_link(db,batch,source,int(request.form.get("target","")),
                                              request.form.get("reason",""),operation,actor)
                                notice = "Evidence link withdrawn; history retained."
                        else:
                            raise ValueError("Unknown action.")
                    except (ValueError,TypeError,KeyError,OverflowError) as exc:
                        error = "Link review not saved. Check the exact active transaction, proposal, date, amount, approval and history."
                        status = 409
                review = _statement_review(db,batch)
                if review is None:
                    abort(404)
                links = link_history(db,batch,review)
        except (ValueError,TypeError,KeyError,OverflowError):
            review = preview = None
            links = []
            error = "Retained evidence is inconsistent. No totals or continuity claims are shown."
            status = 409
        except (sqlite3.Error,OSError):
            review = preview = None
            links = []
            error = "Persistent evidence unavailable."
            status = 503
        return render_template("finance_statement_detail.html", review=review, error=error,
                               preview=preview,links=links,notice=notice,
                               csrf=session.get("csrf","")), status, {"Cache-Control":"no-store"}


    @bp.route("/hq/finance/statement-evidence", methods=["GET","POST"])
    @required
    def statement_evidence():
        if not storage_ready():
            abort(503)
        form = {}
        preview = None
        notice = None
        error = None
        status = 200
        if request.method == "POST":
            request.max_content_length = 160000
            if not secrets.compare_digest(request.form.get("csrf",""),session.get("csrf","not-set")):
                abort(403)
            try:
                form = request.form.to_dict()
                actor = session.get("google_sub")
                if not actor:
                    abort(403)
                action = form.get("action")
                if action == "withdraw":
                    if form.get("confirm") != "yes":
                        raise ValueError("Explicit withdrawal confirmation required.")
                    withdraw(form.get("batch",""),form.get("reason",""),actor)
                    notice = "Statement withdrawn; evidence and reason retained."
                    form = {}
                elif action in ("preview","save"):
                    mapping = json.loads(form.get("mapping",""),object_pairs_hook=_unique_json_object)
                    if not isinstance(mapping,dict) or set(mapping) != {"transaction_id","amount_pence","currency","booked_at"}:
                        raise ValueError("Supply the four exact column mappings.")
                    preview = prepare(form.get("csv_text",""),mapping,form.get("account",""),
                                      form.get("start",""),form.get("end",""),
                                      int(form.get("opening","")),int(form.get("closing","")))
                    if action == "save":
                        if form.get("confirm") != "yes":
                            raise ValueError("Explicit statement evidence approval required.")
                        save(preview,form.get("stamp",""),actor)
                        notice = "Owner-supplied statement evidence saved; no bank verification or allocation."
                        form, preview = {}, None
                else:
                    raise ValueError("Unknown action.")
            except (ValueError,TypeError,KeyError,OverflowError,csv.Error):
                error = "Statement review not saved. Check mapping, period, exact balances, overlap, approval and duplicates."
                status = 400
            except (sqlite3.Error,OSError):
                error = "Persistent storage unavailable; no successful save confirmed."
                status = 503
        try:
            rows = listing()
        except (sqlite3.Error,OSError):
            rows = []
            status = 503
            error = "Statement register unavailable."
        return render_template("finance_statement_evidence.html", form=form, preview=preview,
                               rows=rows, notice=notice,error=error,csrf=session.get("csrf","")), status, {"Cache-Control":"no-store"}
