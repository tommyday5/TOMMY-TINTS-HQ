"""Owner-reviewed comparison of retained statement movements to native records.

Explicitly approved missing native movements retain source provenance.
No new bank cash event, payment allocation, bank authentication or change to
the retained statement. An exact date/amount match is a candidate, never automatic.
"""
from contextlib import closing
from datetime import datetime, timezone
import json
import re
import secrets
import sqlite3
from zoneinfo import ZoneInfo

from flask import abort, render_template, request, session
from customer_request_store import connect, storage_ready
from hq_auth import required
from hq_statement_evidence import schema as statement_schema, _statement_review, digest
from hq_work_progress import _actor_fingerprint
from hq_transaction_accounts import tables as account_tables, current as account_current, scope_allows

HEX = re.compile(r"[0-9a-f]{32}\Z")
BATCH = re.compile(r"[0-9a-f]{64}\Z")


def schema(db):
    from hq_native_finance import schema as native_schema
    native_schema(db)
    statement_schema(db)
    account_tables(db)
    db.execute("""CREATE TABLE IF NOT EXISTS finance_statement_native_links(
        id INTEGER PRIMARY KEY, batch TEXT NOT NULL, source TEXT NOT NULL,
        native_id TEXT NOT NULL, state TEXT NOT NULL CHECK(state IN ('linked','withdrawn')),
        evidence TEXT NOT NULL, operation TEXT NOT NULL UNIQUE,
        actor TEXT NOT NULL, created_at TEXT NOT NULL)""")
    db.execute("CREATE INDEX IF NOT EXISTS statement_native_source ON finance_statement_native_links(source,id)")
    db.execute("CREATE INDEX IF NOT EXISTS statement_native_record ON finance_statement_native_links(native_id,id)")
    db.execute("""CREATE TABLE IF NOT EXISTS finance_statement_native_origins (
        source TEXT PRIMARY KEY, batch TEXT NOT NULL, native_id TEXT NOT NULL UNIQUE,
        approval TEXT NOT NULL, operation TEXT NOT NULL UNIQUE, actor TEXT NOT NULL,
        payload TEXT NOT NULL, created_at TEXT NOT NULL)""")

    db.execute("""CREATE TABLE IF NOT EXISTS finance_statement_native_batches (
        operation TEXT PRIMARY KEY, batch TEXT NOT NULL, approval TEXT NOT NULL,
        actor TEXT NOT NULL, manifest TEXT NOT NULL, created_at TEXT NOT NULL)""")

def latest(db, source):
    return db.execute("SELECT * FROM finance_statement_native_links WHERE source=? ORDER BY id DESC LIMIT 1",
                      (source,)).fetchone()


def active(db):
    return db.execute("""SELECT e.* FROM finance_statement_native_links e
        WHERE e.state='linked' AND NOT EXISTS(SELECT 1 FROM finance_statement_native_links n
        WHERE n.source=e.source AND n.id>e.id)""").fetchall()


def native(db, ref):
    from hq_native_finance import transaction_archived
    row = db.execute("SELECT * FROM finance_transactions WHERE id=?", (ref,)).fetchone()
    if not row or transaction_archived(db, ref):
        return None
    record = dict(row)
    assignment = account_current(db,ref)
    if assignment:
        record['account_assignment'] = assignment
    return record


def uk_day(event):
    return datetime.fromisoformat(event["occurred_at"]).astimezone(ZoneInfo("Europe/London")).date().isoformat()


def evidence(review, event, record):
    if not record or not event["amount_pence"] or record["amount"] != event["amount_pence"] or record["day"] != uk_day(event):
        raise ValueError("Choose an active native record with identical signed pence and UK date.")
    if not scope_allows(record, record.get("account_assignment"), review["statement"]["account_ref"]):
        raise ValueError("Account attribution differs or is stale; review the native transaction account.")
    return dict(batch=review["statement"]["id"], source=event["evidence_id"],
                event=event, native=record)


def preview(db, batch, source, ref):
    review = _statement_review(db, batch)
    if not review or review["statement"]["withdrawal_reason"] is not None:
        raise ValueError("Active retained statement required.")
    event = next((e for e in review["events"] if e["evidence_id"] == source), None)
    if event is None or not HEX.fullmatch(ref):
        raise ValueError("Select exact source and native record.")
    from hq_supplier_statement_links import reserved
    if reserved(db,ref=ref,source=source):
        raise ValueError("Withdraw the supplier evidence link before replacing this comparison.")
    origin = db.execute("SELECT native_id FROM finance_statement_native_origins WHERE source=?", (source,)).fetchone()
    reverse_origin = db.execute("SELECT source FROM finance_statement_native_origins WHERE native_id=?", (ref,)).fetchone()
    if (origin and origin["native_id"] != ref) or (reverse_origin and reverse_origin["source"] != source):
        raise ValueError("Use the original statement-created native record; restore or correct it first.")
    data = evidence(review, event, native(db, ref))
    previous = latest(db, source)
    if previous and previous["state"] == "linked":
        raise ValueError("Withdraw previous comparison first.")
    if any(row["native_id"] == ref for row in active(db)):
        raise ValueError("Native record is already linked to a statement movement.")
    return dict(data=data, approval=digest([data, previous["id"] if previous else None]))


def save(db, batch, source, ref, approval, op, actor):
    prior = db.execute("SELECT * FROM finance_statement_native_links WHERE operation=?", (op,)).fetchone()
    if prior:
        current = latest(db, source)
        if (current and current["id"] == prior["id"] and prior["state"] == "linked"
                and prior["actor"] == actor and prior["batch"] == batch and prior["source"] == source
                and prior["native_id"] == ref and json.loads(prior["evidence"])["approval"] == approval):
            review = _statement_review(db, batch)
            event = next((e for e in review["events"] if e["evidence_id"] == source), None) if review else None
            if (review is None or review["statement"]["withdrawal_reason"] is not None
                    or event is None or evidence(review, event, native(db, ref)) != json.loads(prior["evidence"])["data"]):
                raise ValueError("Previously approved evidence changed; withdraw and review again.")
            return
        raise ValueError("Operation already used or superseded.")
    proposal = preview(db,batch,source,ref)
    if not secrets.compare_digest(proposal["approval"],approval):
        raise ValueError("Evidence changed; review again.")
    db.execute("""INSERT INTO finance_statement_native_links
        (batch,source,native_id,state,evidence,operation,actor,created_at)
        VALUES(?,?,?,'linked',?,?,?,?)""",
        (batch,source,ref,json.dumps(proposal,sort_keys=True),op,actor,datetime.now(timezone.utc).isoformat()))


def distinct_movement_proof(db, review, event):
    """Allow equal amounts only when every existing candidate is already
    accounted for by a different, current movement in this exact statement.
    None means unresolved ambiguity; an empty list means no duplicates.
    """
    by_source = {e["evidence_id"]: e for e in review["events"]}
    links = {r["native_id"]: r for r in active(db)}
    proof = []
    matches = db.execute("SELECT id FROM finance_transactions WHERE day=? AND amount=? ORDER BY id",
                         (uk_day(event), event["amount_pence"])).fetchall()
    for match in matches:
        ref = match["id"]
        link = links.get(ref)
        if not link or link["batch"] != review["statement"]["id"] or link["source"] == event["evidence_id"]:
            return None
        other = by_source.get(link["source"])
        if not other:
            return None
        try:
            if evidence(review, other, native(db, ref)) != json.loads(link["evidence"])["data"]:
                return None
        except (ValueError, TypeError, KeyError):
            return None
        proof.append(dict(native_id=ref, source=link["source"], comparison_id=link["id"]))
    return proof


def creation_available(db, review, event):
    from hq_supplier_statement_links import reserved
    source = event["evidence_id"]
    if review["statement"]["withdrawal_reason"] is not None or not 0 < abs(event["amount_pence"]) <= 1000000000:
        return False
    if latest(db, source) or reserved(db, source=source) or db.execute(
            "SELECT 1 FROM finance_statement_native_origins WHERE source=?", (source,)).fetchone():
        return False
    # Archived, unlinked, stale and other-account candidates still block.
    return distinct_movement_proof(db, review, event) is not None


def creation_preview(db, batch, source, description, category="unclassified"):
    """A single owner-reviewed source movement; never a bank-verified receipt."""
    from hq_native_finance import CATEGORIES, money, text, validate_explicit_direction
    description = text(description)
    review = _statement_review(db, batch)
    if not review or review["statement"]["withdrawal_reason"] is not None:
        raise ValueError("Active retained statement required.")
    event = next((e for e in review["events"] if e["evidence_id"] == source), None)
    if not event or not money(event["amount_pence"], signed=True):
        raise ValueError("Choose a nonzero retained movement.")
    if not creation_available(db, review, event):
        raise ValueError("Source history or possible native duplicate; review the existing register.")
    if category not in CATEGORIES:
        raise ValueError("Choose an existing native classification.")
    validate_explicit_direction(category, event["amount_pence"])
    if category == "customer_income" and event["amount_pence"] < 0:
        raise ValueError("Customer income must be incoming; review refunds separately.")
    if category in ("materials", "fuel", "insurance", "rent_utilities", "equipment",
                    "subscriptions", "vehicle", "creditor_payment", "director_drawings") and event["amount_pence"] > 0:
        raise ValueError("Expense classification must be outgoing; review refunds separately.")
    data = dict(batch=batch, source=source, event=event,
                account=review["statement"]["account_ref"], day=uk_day(event),
                description=description, amount=event["amount_pence"],
                category=category, reviewed=int(category != "unclassified"))
    proof = distinct_movement_proof(db, review, event)
    if proof is None:
        raise ValueError("Unresolved equal-amount native movements.")
    if proof:
        data["distinct_movements"] = proof
    return dict(data=data, approval=digest(data))


def create_native(db, batch, source, description, approval, op, actor, category="unclassified"):
    from hq_native_finance import capture_transaction, audit
    from hq_transaction_accounts import set_account
    if not HEX.fullmatch(op):
        raise ValueError("Operation required.")
    prior = db.execute("SELECT * FROM finance_statement_native_origins WHERE operation=?", (op,)).fetchone()
    if prior:
        old = json.loads(prior["payload"])
        current = latest(db, source)
        review = _statement_review(db, batch)
        event = next((e for e in review["events"] if e["evidence_id"] == source), None) if review else None
        if (prior["actor"] == actor and prior["batch"] == batch and prior["source"] == source
                and prior["approval"] == approval and old["description"] == description.strip()
                and old["category"] == category
                and current and current["state"] == "linked" and current["native_id"] == prior["native_id"]
                and current["id"] == old["comparison_id"] and current["batch"] == batch
                and review and review["statement"]["withdrawal_reason"] is None and event
                and evidence(review, event, native(db, prior["native_id"])) == json.loads(current["evidence"])["data"]):
            return prior["native_id"]
        raise ValueError("Creation already used or evidence changed.")
    proposal = creation_preview(db, batch, source, description, category)
    if not secrets.compare_digest(proposal["approval"], approval):
        raise ValueError("Creation evidence changed; preview again.")
    data = proposal["data"]
    ref = secrets.token_hex(16)
    # The route handles validation failures without aborting its outer transaction.
    # A savepoint ensures no orphan transaction/account/comparison can survive.
    db.execute("SAVEPOINT statement_create")
    try:
        db.execute("INSERT INTO finance_transactions VALUES(?,?,?,?,?,?,?)",
                   (ref, data["day"], data["description"], data["amount"], data["category"], data["reviewed"], 1))
        capture_transaction(db, db.execute("SELECT * FROM finance_transactions WHERE id=?", (ref,)).fetchone(), "saved")
        audit(db, "transaction", ref, 1)
        set_account(db, ref, 1, 0, data["account"], "Owner-approved retained statement creation",
                    secrets.token_hex(16), actor)
        comparison = preview(db, batch, source, ref)
        save(db, batch, source, ref, comparison["approval"], secrets.token_hex(16), actor)
        db.execute("INSERT INTO finance_statement_native_origins VALUES(?,?,?,?,?,?,?,?)",
                   (source, batch, ref, approval, op, actor, json.dumps(dict(data, comparison_id=latest(db, source)["id"]), sort_keys=True),
                    datetime.now(timezone.utc).isoformat()))
    except Exception:
        db.execute("ROLLBACK TO statement_create")
        db.execute("RELEASE statement_create")
        raise
    db.execute("RELEASE statement_create")
    return ref


def withdraw(db, batch, source, target, reason, op, actor):
    reason = reason.strip()
    if not 1 <= len(reason) <= 500:
        raise ValueError("Provide a reason.")
    prior = db.execute("SELECT * FROM finance_statement_native_links WHERE operation=?", (op,)).fetchone()
    data = dict(target=target,reason=reason)
    if prior:
        if prior["state"] == "withdrawn" and prior["actor"] == actor and prior["batch"] == batch and prior["source"] == source and json.loads(prior["evidence"]) == data:
            return
        raise ValueError("Operation already used.")
    current = latest(db,source)
    if not current or current["id"] != target or current["batch"] != batch or current["state"] != "linked":
        raise ValueError("Comparison changed; reload.")
    db.execute("""INSERT INTO finance_statement_native_links
        (batch,source,native_id,state,evidence,operation,actor,created_at)
        VALUES(?,?,?,'withdrawn',?,?,?,?)""",
        (batch,source,current["native_id"],json.dumps(data,sort_keys=True),op,actor,datetime.now(timezone.utc).isoformat()))


def report(db, review):
    from hq_native_finance import ACTIVE_TRANSACTION_SQL
    batch = review["statement"]["id"]
    links = {r["source"]:dict(r) for r in active(db)}
    used = {r["native_id"] for r in links.values()}
    result = []
    for event in review["events"]:
        link = links.get(event["evidence_id"])
        status = "Unmatched"
        candidates = []
        if link:
            status = "Changed or withdrawn evidence"
            try:
                saved = json.loads(link["evidence"])["data"]
                if (review["statement"]["withdrawal_reason"] is None and
                    evidence(review,event,native(db,link["native_id"])) == saved):
                    status = "Owner-reviewed agreement"
            except (ValueError,TypeError,KeyError):
                pass
        elif review["statement"]["withdrawal_reason"] is None and event["amount_pence"]:
            rows = db.execute("SELECT t.* FROM finance_transactions t WHERE "+ACTIVE_TRANSACTION_SQL+
                              " AND t.day=? AND t.amount=? ORDER BY t.id LIMIT 51",
                              (uk_day(event),event["amount_pence"])).fetchall()
            if len(rows)>50:
                status = "Too many candidates; inspect native register"
            else:
                candidates = [dict(r) for r in rows if r["id"] not in used and
                              scope_allows(dict(r), account_current(db,r["id"]), review["statement"]["account_ref"])]
        origin = db.execute("SELECT native_id FROM finance_statement_native_origins WHERE source=?",
                            (event["evidence_id"],)).fetchone()
        can_create = not link and not candidates and creation_available(db, review, event)
        result.append(dict(event=event,link=link,status=status,candidates=candidates,
                           origin=origin["native_id"] if origin else None,can_create=can_create))
    history = [dict(r, data=json.loads(r["evidence"])) for r in db.execute(
        "SELECT * FROM finance_statement_native_links WHERE batch=? ORDER BY id DESC LIMIT 100",(batch,))]
    return result,history


def batch_preview(db, batch):
    """Conservative bounded one-to-one suggestions; never infer cash or identity."""
    from collections import Counter
    review = _statement_review(db, batch)
    if not review or review["statement"]["withdrawal_reason"] is not None:
        raise ValueError("Active retained statement required.")
    events = review["events"]
    counts = Counter((uk_day(e), e["amount_pence"]) for e in events)
    proposals = []
    for event in sorted(events, key=lambda e: (e["occurred_at"], e["evidence_id"])):
        source = event["evidence_id"]
        key = (uk_day(event), event["amount_pence"])
        if not key[1] or counts[key] != 1 or latest(db, source):
            continue
        # Count even archived and other-account records to avoid guessing.
        candidates = db.execute("SELECT id FROM finance_transactions WHERE day=? AND amount=? LIMIT 2", key).fetchall()
        if len(candidates) != 1:
            continue
        ref = candidates[0]["id"]
        record = native(db, ref)
        assignment = record.get("account_assignment") if record else None
        if not assignment or assignment["account_ref"] != review["statement"]["account_ref"]:
            continue
        try:
            p = preview(db, batch, source, ref)
        except ValueError:
            continue
        proposals.append(p)
        if len(proposals) == 20:
            break
    if not proposals:
        raise ValueError("No unambiguous account-attributed candidates. Review individual movements.")
    return dict(proposals=proposals, approval=digest([batch, proposals]))


def batch_save(db, batch, approval, operation, actor):
    """Explicitly approve the entire displayed list, or write nothing."""
    if not HEX.fullmatch(operation):
        raise ValueError("Operation required.")
    prior = db.execute("SELECT * FROM finance_statement_native_batches WHERE operation=?", (operation,)).fetchone()
    if prior:
        if (prior["batch"], prior["approval"], prior["actor"]) != (batch, approval, actor):
            raise ValueError("Operation already used.")
        proposals = json.loads(prior["manifest"])
    else:
        plan = batch_preview(db, batch)
        if not secrets.compare_digest(plan["approval"], approval):
            raise ValueError("Batch changed; preview again.")
        proposals = plan["proposals"]
    db.execute("SAVEPOINT statement_batch")
    try:
        for p in proposals:
            data = p["data"]
            source = data["source"]
            child = digest([operation, source])[:32]
            if prior:
                current = latest(db, source)
                if not current or current["operation"] != child:
                    raise ValueError("A prior comparison changed; review individually.")
            save(db, batch, source, data["native"]["id"], p["approval"], child, actor)
        if not prior:
            db.execute("INSERT INTO finance_statement_native_batches VALUES(?,?,?,?,?,?)",
                       (operation,batch,approval,actor,json.dumps(proposals,sort_keys=True),
                        datetime.now(timezone.utc).isoformat()))
    except Exception:
        db.execute("ROLLBACK TO statement_batch")
        db.execute("RELEASE statement_batch")
        raise
    db.execute("RELEASE statement_batch")
    return len(proposals)


def register(bp):
    @bp.route("/hq/finance/statement-evidence/<batch>/native", methods=["GET","POST"])
    @required
    def statement_native_review(batch):
        if not BATCH.fullmatch(batch):
            abort(404)
        if not storage_ready():
            abort(503)
        proposal = error = None
        status = 200
        try:
            with closing(connect()) as db, db:
                schema(db)
                db.commit()
                db.execute("BEGIN IMMEDIATE" if request.method == "POST" else "BEGIN")
                creation = batch_plan = None
                if request.method == "POST":
                    request.max_content_length = 4096
                    csrf,actor=session.get("csrf"),session.get("google_sub")
                    if not csrf or not actor or not secrets.compare_digest(request.form.get("csrf",""),csrf):
                        abort(403)
                    actor=_actor_fingerprint(actor)
                    action=request.form.get("action")
                    source=request.form.get("source","")
                    try:
                        if action=="preview_batch":
                            batch_plan=batch_preview(db,batch)
                        elif action=="save_batch":
                            if request.form.get("confirm")!="yes":
                                raise ValueError("Explicit batch confirmation required.")
                            batch_save(db,batch,request.form.get("approval",""),request.form.get("operation",""),actor)
                            return "",303,{"Location":f"/hq/finance/statement-evidence/{batch}/native","Cache-Control":"no-store"}
                        elif action=="preview":
                            proposal=preview(db,batch,source,request.form.get("native_id",""))
                        elif action=="preview_create":
                            creation=creation_preview(db,batch,source,request.form.get("description",""),request.form.get("category","unclassified"))
                        elif action in ("save","withdraw","create"):
                            op=request.form.get("operation","")
                            if not HEX.fullmatch(op) or request.form.get("confirm")!="yes":
                                raise ValueError("Explicit confirmation required.")
                            if action=="save":
                                save(db,batch,source,request.form.get("native_id",""),request.form.get("approval",""),op,actor)
                            elif action=="create":
                                create_native(db,batch,source,request.form.get("description",""),request.form.get("approval",""),op,actor,request.form.get("category","unclassified"))
                            else:
                                withdraw(db,batch,source,int(request.form.get("target","")),request.form.get("reason",""),op,actor)
                            return "",303,{"Location":f"/hq/finance/statement-evidence/{batch}/native","Cache-Control":"no-store"}
                        else:
                            raise ValueError("Unknown action.")
                    except (ValueError,TypeError,KeyError,OverflowError):
                        error="Comparison not saved. Review exact date, signed amount, source, revision and previous links."
                        status=409
                review=_statement_review(db,batch)
                if review is None:
                    abort(404)
                rows,history=report(db,review)
        except (ValueError,TypeError,KeyError,OverflowError):
            return "Retained statement evidence is inconsistent.",409,{"Cache-Control":"no-store"}
        except (sqlite3.Error,OSError):
            return "Persistent evidence unavailable.",503,{"Cache-Control":"no-store"}
        from hq_native_finance import CATEGORIES
        return render_template("finance_statement_native.html",batch=batch,review=review,categories=CATEGORIES,
            rows=rows,history=history,proposal=proposal,creation=creation,batch_plan=batch_plan,error=error,
            csrf=session.get("csrf",""),operation=secrets.token_hex(16)),status,{"Cache-Control":"no-store"}
