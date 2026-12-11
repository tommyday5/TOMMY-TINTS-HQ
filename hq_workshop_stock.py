"""Private workshop consumable quantities and reported purchases, not cash or job costing."""
import hashlib
import json
import re
import secrets
import sqlite3
from contextlib import closing
from datetime import datetime, timezone
from decimal import Decimal
from fractions import Fraction
from urllib.parse import urlencode

from flask import abort, redirect, render_template, request, session
from customer_request_store import connect, storage_ready
from hq_auth import required
from hq_workshop_groups import GROUPS, assign as assign_group, schema as groups_schema
from hq_core_records import _schema, StaleWorkRecordError
from hq_work_materials import _tables as material_tables, post_stock_usage, reverse_stock_usage

UNITS = ("ml", "g", "each", "m")
MAX_Q = 1000000000  # thousandths of a stock unit
MAX_COST = 100000000  # pence


def tables(db):
    _schema(db)
    material_tables(db)
    db.execute("""CREATE TABLE IF NOT EXISTS hq_workshop_stock (
        id TEXT PRIMARY KEY, label TEXT NOT NULL, label_key TEXT NOT NULL UNIQUE,
        unit TEXT NOT NULL, quantity INTEGER NOT NULL CHECK(quantity>=0),
        revision INTEGER NOT NULL, archived INTEGER NOT NULL CHECK(archived IN(0,1)))""")
    groups_schema(db)
    db.execute("""CREATE TABLE IF NOT EXISTS hq_workshop_stock_events (
        operation TEXT PRIMARY KEY, item_id TEXT NOT NULL REFERENCES hq_workshop_stock(id),
        revision INTEGER NOT NULL, action TEXT NOT NULL, delta INTEGER NOT NULL,
        balance INTEGER NOT NULL, purchase_pence INTEGER, reference TEXT NOT NULL,
        work_id TEXT REFERENCES hq_work_records(id), reverses TEXT UNIQUE,
        payload TEXT NOT NULL, actor_hash TEXT NOT NULL, created_at TEXT NOT NULL,
        UNIQUE(item_id,revision))""")


def ref(value):
    if not isinstance(value,str) or not re.fullmatch(r"[0-9a-f]{32}",value):
        raise ValueError("Invalid reference")
    return value


def number(value, places, maximum):
    if not isinstance(value,str) or not re.fullmatch(
        r"(?:0|[1-9][0-9]{0,8})(?:\.[0-9]{1,"+str(places)+r"})?",value):
        raise ValueError("Enter a valid exact non-negative amount")
    result=int(Decimal(value)*10**places)
    if result>maximum:
        raise ValueError("Amount exceeds the allowed limit")
    return result


def _pounds(pence):
    return f"£{pence // 100}.{pence % 100:02d}"


def _round_ratio(numerator, denominator):
    """Round a non-negative exact ratio to nearest integer, ties up."""
    return (2 * numerator + denominator) // (2 * denominator)


def _receipt_cost_preview(db, item, receipt, raw_used, *, include_exact=False):
    if item["archived"]:
        raise ValueError("Select an active stock item")
    receipt = ref(receipt)
    used = number(raw_used, 3, MAX_Q)
    if item["unit"] == "each" and used % 1000:
        raise ValueError("Enter a whole number of items used")
    row = db.execute("""SELECT p.* FROM hq_workshop_stock_events p
        WHERE p.operation=? AND p.item_id=? AND p.action='purchase' AND p.delta>0
        AND p.purchase_pence IS NOT NULL AND p.purchase_pence>=0
        AND NOT EXISTS(SELECT 1 FROM hq_workshop_stock_events reversed WHERE reversed.reverses=p.operation)""",
        (receipt, item["id"])).fetchone()
    if row is None:
        raise ValueError("Select one unreversed receipt for this material with recorded quantity and cost")
    received, cost = row["delta"], row["purchase_pence"]
    if used > received:
        raise ValueError("Quantity used exceeds the selected receipt; review another receipt separately")
    per_unit_display = _round_ratio(100000 * cost, received)
    preview = dict(
        reference=row["reference"], cost=_pounds(cost), received=format(Decimal(received)/1000, "f"),
        receipt=receipt, used_amount=used, total_pence=_round_ratio(cost * used, received),
        used=format(Decimal(used)/1000, "f"), total=_pounds(_round_ratio(cost * used, received)),
        per_unit=("less than £0.0001" if cost and not per_unit_display else
                  f"£{per_unit_display // 10000}.{per_unit_display % 10000:04d}"),
    )
    if include_exact:
        preview["exact_pence"] = Fraction(cost * used, received)
    return preview


def reviewed_receipt_estimate_batch(db, selections):
    """Read-only estimate contract; caller supplies explicit (item, receipt, used) triples.

    A receipt may appear only once: edit its selected quantity rather than add
    overlapping estimates. No customer price, stock availability or cash inference.
    Caller must hold one consistent read transaction. No partial result on failure.
    """
    if not isinstance(selections, (list, tuple)) or not 1 <= len(selections) <= 12:
        raise ValueError("Select between one and twelve reviewed receipt estimates")
    seen = set()
    lines = []
    exact = Fraction(0)
    for selection in selections:
        if not isinstance(selection, (list, tuple)) or len(selection) != 3:
            raise ValueError("Select an exact material, receipt and quantity")
        item_id, receipt, used = selection
        item_id, receipt = ref(item_id), ref(receipt)
        if receipt in seen:
            raise ValueError("Receipt already selected; review its combined quantity instead")
        item = db.execute("SELECT * FROM hq_workshop_stock WHERE id=?", (item_id,)).fetchone()
        if item is None:
            raise ValueError("Select an existing stock item")
        preview = _receipt_cost_preview(db, item, receipt, used, include_exact=True)
        if preview["used_amount"] <= 0:
            raise ValueError("Enter a positive estimated quantity used")
        exact += preview.pop("exact_pence")
        seen.add(receipt)
        lines.append(dict(preview, item_id=item_id, material=item["label"], unit=item["unit"]))
    total = _round_ratio(exact.numerator, exact.denominator)
    if total > MAX_COST:
        raise ValueError("Combined estimate exceeds the allowed limit")
    return dict(lines=lines, total_pence=total, total=_pounds(total))


def reviewed_paint_mix_estimate(db, selections, raw_mix, coverage):
    """Manual mix cost plus explicitly non-overlapping receipt costs; no writes.

    Each selected receipt must be reviewed as additional, included or unknown.
    Unknown overlap withholds the combined figure instead of guessing.
    """
    mix = number(raw_mix, 2, MAX_COST)
    if not isinstance(coverage, (tuple, list)) or len(coverage) != len(selections):
        raise ValueError("Review paint mix overlap for every selected receipt")
    if any(value not in ("additional", "included", "") for value in coverage):
        raise ValueError("Review paint mix overlap for every selected receipt")
    reviewed = reviewed_receipt_estimate_batch(db, selections)
    for line, decision in zip(reviewed["lines"], coverage):
        line["mix_coverage"] = decision
    result = dict(lines=reviewed["lines"], receipt_subtotal=reviewed["total"],
                  paint_mix=_pounds(mix), total=None, total_pence=None)
    if "" in coverage:
        return result
    additional = [selection for selection, decision in zip(selections, coverage)
                  if decision == "additional"]
    extra = reviewed_receipt_estimate_batch(db, additional)["total_pence"] if additional else 0
    total = mix + extra
    if total > MAX_COST:
        raise ValueError("Combined estimate exceeds the allowed limit")
    return dict(result, total=_pounds(total), total_pence=total,
                additional_subtotal=_pounds(extra))


def quote_receipt_batch_handoff(selections, *, raw_mix=None, coverage=None):
    """Revalidate explicit receipt choices in a consistent, read-only snapshot."""
    if not storage_ready():
        raise ValueError("Workshop Stock is unavailable")
    with closing(connect()) as db:
        db.execute("PRAGMA query_only=ON")
        db.execute("BEGIN")
        if raw_mix is None:
            if coverage is not None:
                raise ValueError("Paint mix cost is missing")
            return reviewed_receipt_estimate_batch(db, selections)
        result = reviewed_paint_mix_estimate(db, selections, raw_mix, coverage)
        if result["total_pence"] is None:
            raise ValueError("Review unresolved paint mix overlap")
        return result


def quote_receipt_handoff(item_id, receipt, used):
    """Read selected receipt evidence for a private estimate; never bootstrap/write here."""
    item_id = ref(item_id)
    if not storage_ready():
        raise ValueError("Workshop Stock is unavailable")
    with closing(connect()) as db:
        item = db.execute("SELECT * FROM hq_workshop_stock WHERE id=?", (item_id,)).fetchone()
        if item is None:
            raise ValueError("Select an existing stock item")
        preview = _receipt_cost_preview(db, item, receipt, used)
        if preview["used_amount"] <= 0:
            raise ValueError("Enter a positive estimated quantity used")
        return dict(preview, material=item["label"], unit=item["unit"])


def note(value, limit, required=False):
    value=" ".join((value or "").split())
    if len(value)>limit or (required and not value):
        raise ValueError("Enter a valid name or evidence reference")
    return value


def purchase_links(db):
    """Active evidence links, including stale sources until explicitly withdrawn."""
    if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='hq_workshop_stock_events'").fetchone():
        return []
    return db.execute("""SELECT e.* FROM hq_workshop_stock_events e
        WHERE e.action='link_purchase' AND NOT EXISTS (
            SELECT 1 FROM hq_workshop_stock_events x WHERE x.reverses=e.operation)""").fetchall()


def purchase_debit(db, ref_id, split_line=None):
    from hq_native_finance import transaction_archived
    from hq_finance_splits import active as split_active, latest, validate_lines
    tx = db.execute("SELECT * FROM finance_transactions WHERE id=?", (ref_id,)).fetchone()
    if not tx or tx["amount"] >= 0 or transaction_archived(db, ref_id):
        raise ValueError("Select an active materials debit.")
    if split_active(db, ref_id):
        event = latest(db, ref_id)
        if event["revision"] != tx["revision"]:
            raise ValueError("Split revision changed; review the transaction.")
        lines = validate_lines(json.loads(event["payload"])["lines"], tx["amount"])
        if type(split_line) is not int or not 1 <= split_line <= len(lines):
            raise ValueError("Select the exact numbered materials split line.")
        line = lines[split_line-1]
        if line["category"] != "materials":
            raise ValueError("Select a materials split line.")
        return dict(tx, split_line=split_line, split_value=line, split_revision=event["revision"])
    if split_line is not None or tx["category"] != "materials" or not tx["reviewed"]:
        raise ValueError("Select a reviewed, active, unsplit materials debit.")
    return dict(tx)


def purchase_amount(tx):
    return -tx["split_value"]["pence"] if "split_value" in tx else -tx["amount"]


def purchase_conflict(db, ref_id, split_line):
    for link in purchase_links(db):
        previous = json.loads(link["payload"])
        if previous["transaction"] == ref_id and (
                split_line is None or previous.get("split_line") is None or
                previous.get("split_line") == split_line or not purchase_current(db, link)):
            return True
    return False


def purchase_digest(tx):
    return hashlib.sha256(json.dumps(tx, sort_keys=True).encode()).hexdigest()


def purchase_current(db, link):
    fields = json.loads(link["payload"])
    try:
        return purchase_digest(purchase_debit(db, fields["transaction"], fields.get("split_line"))) == fields["transaction_digest"]
    except ValueError:
        return False


def stock_count_known(db, item_id):
    """A catalogue-only row has no physical baseline until an unreversed count."""
    return bool(db.execute("""SELECT 1 FROM hq_workshop_stock_events e
        WHERE e.item_id=? AND e.action IN ('create','count')
        AND NOT EXISTS(SELECT 1 FROM hq_workshop_stock_events r WHERE r.reverses=e.operation)
        LIMIT 1""", (item_id,)).fetchone())


def apply(db, form, actor, item_id):
    op=ref(form.get("operation"))
    if not actor or form.get("confirm")!="yes":
        raise ValueError("Explicit owner confirmation required")
    raw_rev=form.get("revision","")
    if not re.fullmatch(r"[0-9]{1,10}",raw_rev):
        raise ValueError("Reload the current revision")
    rev=int(raw_rev)
    action=form.get("action")
    fields={"action":action,"revision":rev}
    if item_id is None:
        if action not in ("create","create_catalogue") or rev!=0:
            raise ValueError("Invalid creation")
        item_id=op
        unit=form.get("unit")
        if unit not in UNITS:
            raise ValueError("Select a stock unit")
        if action == "create_catalogue":
            if any(form.get(key) for key in ("quantity", "purchase_cost", "reference")):
                raise ValueError("Add the material separately from a count or received purchase")
            group = form.get("service_group")
            if group not in dict(GROUPS):
                raise ValueError("Choose a workshop service group")
            pack = form.get("catalogue_pack", "")
            pack_size = number(pack, 3, MAX_Q) if pack else None
            if pack_size is not None and (pack_size <= 0 or (unit == "each" and pack_size % 1000)):
                raise ValueError("Enter a positive pack size in the selected unit")
            fields.update(label=note(form.get("label"),100,True), unit=unit,
                          quantity=0, reference="Catalogue only — physical count not entered",
                          service_group=group, catalogue_pack=pack_size)
        else:
            fields.update(label=note(form.get("label"),100,True),unit=unit,
                          quantity=number(form.get("quantity"),3,MAX_Q),
                          reference=note(form.get("reference"),180,True))
    else:
        ref(item_id)
        if action=="rename":
            fields["label"]=note(form.get("label"),100,True)
        elif action in ("purchase","usage","waste","count"):
            qty=number(form.get("quantity"),3,MAX_Q)
            if action!="count" and qty==0:
                raise ValueError("Movement quantity must be positive")
            fields.update(quantity=qty,reference=note(form.get("reference"),180,True))
            if action=="purchase":
                raw=form.get("purchase_cost","")
                fields["purchase_pence"]=None if raw=="" else number(raw,2,MAX_COST)
            if action=="usage":
                if form.get("allocation_receipt"):
                    if not form.get("cost_job"):
                        raise ValueError("Choose a job before saving a receipt-based allocation")
                    fields["allocation_receipt"]=ref(form.get("allocation_receipt"))
                if form.get("cost_job"):
                    choice=form["cost_job"].split(":")
                    if len(choice)!=2 or not re.fullmatch(r"[0-9]{1,18}",choice[1]) or form.get("work_id"):
                        raise ValueError("Select one job for combined usage")
                    if form.get("confirm_cost")!="yes":
                        raise ValueError("Confirm the material is not already recorded on this job")
                    fields.update(work_id=ref(choice[0]),job_revision=int(choice[1]))
                    if form.get("completed_review") == "yes":
                        fields["completed_review"] = True
                    raw=form.get("actual_cost","")
                    fields["actual_cost_pence"]=None if raw=="" else number(raw,2,MAX_COST)
                elif form.get("work_id"):
                    fields["work_id"]=ref(form.get("work_id"))
        elif action in ("link_purchase","unlink_purchase"):
            fields.update(target=ref(form.get("target")),reference=note(form.get("reference"),180,True))
            if action=="link_purchase":
                choice=form.get("purchase_debit","").split(":")
                if len(choice) not in (2,3):
                    raise ValueError("Select exact purchase debit evidence")
                fields["transaction"]=ref(choice[0])
                fields["transaction_digest"]=choice[1]
                if len(choice)==3:
                    if not re.fullmatch(r"[1-5]",choice[2]):
                        raise ValueError("Select exact numbered split line")
                    fields["split_line"]=int(choice[2])
                if not re.fullmatch(r"[0-9a-f]{64}",fields["transaction_digest"]):
                    raise ValueError("Reload the exact debit evidence")
        elif action in ("link_cost","unlink_cost"):
            fields.update(target=ref(form.get("target")),reference=note(form.get("reference"),180,True))
            if not re.fullmatch(r"[0-9]{1,18}",form.get("job_revision","")):
                raise ValueError("Reload the linked job revision")
            fields["job_revision"]=int(form["job_revision"])
            if form.get("completed_review")=="yes":
                fields["completed_review"]=True
            if action=="link_cost":
                if form.get("confirm_cost")!="yes":
                    raise ValueError("Confirm this stock usage is not already costed")
                raw=form.get("actual_cost","")
                fields["actual_cost_pence"]=None if raw=="" else number(raw,2,MAX_COST)
        elif action=="reverse":
            fields.update(target=ref(form.get("target")),reference=note(form.get("reference"),180,True))
            if form.get("job_revision"):
                if not re.fullmatch(r"[0-9]{1,18}",form["job_revision"]):
                    raise ValueError("Reload linked job revision")
                fields["job_revision"]=int(form["job_revision"])
            if form.get("completed_review") == "yes":
                if "job_revision" not in fields:
                    raise ValueError("Select the linked job for completed-job reversal")
                fields["completed_review"] = True
        elif action not in ("archive","restore"):
            raise ValueError("Invalid movement")
    fields["item_id"]=item_id
    payload=json.dumps(fields,sort_keys=True)
    actor_hash=hashlib.sha256(actor.encode()).hexdigest()
    prior=db.execute("SELECT payload,actor_hash FROM hq_workshop_stock_events WHERE operation=?",(op,)).fetchone()
    if prior:
        if prior["payload"]!=payload or prior["actor_hash"]!=actor_hash:
            raise ValueError("Operation already used with different details")
        return item_id
    row=db.execute("SELECT * FROM hq_workshop_stock WHERE id=?",(item_id,)).fetchone()
    label=fields.get("label")
    if label and db.execute("SELECT 1 FROM hq_workshop_stock WHERE label_key=? AND id<>?",
                            (label.casefold(),item_id)).fetchone():
        raise ValueError("Stock name already exists; use the saved material below instead")
    purchase=None
    work_id=None
    reverses=None
    reference=fields.get("reference","")
    if action in ("create","create_catalogue"):
        if row:
            raise ValueError("Stock item already exists")
        balance=delta=fields["quantity"]
        db.execute("INSERT INTO hq_workshop_stock VALUES(?,?,?,?,?,1,0)",
                   (item_id,label,label.casefold(),fields["unit"],balance))
        if action == "create_catalogue":
            assign_group(db, item_id, fields["service_group"], "0")
    else:
        if not row:
            raise LookupError("Stock item not found")
        if row["revision"]!=rev:
            raise ValueError("Stock changed; reload before saving")
        if row["archived"] and action!="restore":
            raise ValueError("Restore this item before editing")
        if action in ("usage", "waste") and not stock_count_known(db, item_id):
            raise ValueError("Record a physical count before deducting usage or waste")
        if "allocation_receipt" in fields:
            allocation = _receipt_cost_preview(db, row, fields["allocation_receipt"], form.get("quantity"))
            if fields["actual_cost_pence"] != allocation["total_pence"]:
                raise ValueError("Receipt-based cost no longer matches; preview again or enter the usage manually")
        balance=row["quantity"]
        delta=0
        if action=="rename":
            db.execute("UPDATE hq_workshop_stock SET label=?,label_key=? WHERE id=?",
                       (label,label.casefold(),item_id))
        elif action=="archive":
            if balance:
                raise ValueError("Stock must be zero before archiving")
            db.execute("UPDATE hq_workshop_stock SET archived=1 WHERE id=?",(item_id,))
        elif action=="restore":
            if not row["archived"]:
                raise ValueError("Item is already active")
            db.execute("UPDATE hq_workshop_stock SET archived=0 WHERE id=?",(item_id,))
        elif action in ("link_purchase","unlink_purchase"):
            from hq_job_expense_evidence import active_links, current as expense_current
            links = purchase_links(db)
            if action=="link_purchase":
                target=db.execute("""SELECT * FROM hq_workshop_stock_events
                    WHERE operation=? AND item_id=? AND action='purchase' AND purchase_pence>0""",
                    (fields["target"],item_id)).fetchone()
                if not target or db.execute("SELECT 1 FROM hq_workshop_stock_events WHERE reverses=?",
                        (fields["target"],)).fetchone():
                    raise ValueError("Select an unreversed purchase with a known positive cost")
                split_line=fields.get("split_line")
                tx=purchase_debit(db,fields["transaction"],split_line)
                if purchase_digest(tx)!=fields["transaction_digest"] or purchase_amount(tx)!=target["purchase_pence"]:
                    raise ValueError("Debit changed or does not equal the recorded purchase cost")
                if (any(json.loads(l["payload"])["target"]==fields["target"] for l in links)
                        or purchase_conflict(db,fields["transaction"],split_line)):
                    raise ValueError("Purchase or debit already linked; withdraw that evidence first")
                for link in active_links(db):
                    if link["transaction_id"] != fields["transaction"]:
                        continue
                    previous=json.loads(link["payload"])["data"]
                    if (split_line is None or previous.get("split_line") is None or
                            previous.get("split_line")==split_line or not expense_current(db,link)):
                        raise ValueError("Debit or split line already linked to a job expense")
            else:
                target=next((l for l in links if l["operation"]==fields["target"] and l["item_id"]==item_id),None)
                if not target:
                    raise ValueError("Select an active purchase evidence link")
                reverses=target["operation"]
        elif action in ("link_cost","unlink_cost"):
            # These events never change physical stock. The original usage is
            # the durable link target, so ordinary stock reversal still works.
            target=db.execute("""SELECT * FROM hq_workshop_stock_events
                WHERE operation=? AND item_id=? AND action=?""",
                (fields["target"],item_id,"usage" if action=="link_cost" else "link_cost")).fetchone()
            if not target or not target["work_id"] or db.execute(
                    "SELECT 1 FROM hq_workshop_stock_events WHERE reverses=?", (fields["target"],)).fetchone():
                raise ValueError("Select an unreversed job-linked movement")
            work_id=target["work_id"]
            stock_op=target["operation"] if action=="link_cost" else json.loads(target["payload"])["target"]
            original=db.execute("""SELECT * FROM hq_workshop_stock_events
                WHERE operation=? AND item_id=? AND work_id=? AND action='usage' AND delta<0""",
                (stock_op,item_id,work_id)).fetchone()
            if not original or db.execute("SELECT 1 FROM hq_workshop_stock_events WHERE reverses=?",(stock_op,)).fetchone():
                raise ValueError("Original stock usage is missing or reversed")
            if action=="link_cost":
                try:
                    post_stock_usage(db,stock_op,work_id,fields["job_revision"],{
                        "operation_id":op,"material_name":row["label"],"unit":row["unit"],
                        "quantity":str(Decimal(-original["delta"])/1000),
                        "actual_cost_pence":"" if fields["actual_cost_pence"] is None else str(fields["actual_cost_pence"]),
                        "source_note":"Existing stock usage "+stock_op},actor,
                        late=fields.get("completed_review",False),existing_stock=True)
                except StaleWorkRecordError as exc:
                    raise ValueError(str(exc)) from exc
            else:
                if not db.execute("SELECT 1 FROM hq_workshop_stock_material_links WHERE stock_operation=?",(stock_op,)).fetchone():
                    raise ValueError("No active cost link remains")
                reverse_stock_usage(db,stock_op,fields["job_revision"],actor,late=fields.get("completed_review",False))
                db.execute("DELETE FROM hq_workshop_stock_material_links WHERE stock_operation=?",(stock_op,))
                reverses=target["operation"]
        elif action=="reverse":
            target=db.execute("""SELECT * FROM hq_workshop_stock_events
                WHERE operation=? AND item_id=? AND action IN ('purchase','usage','waste','count')""",
                (fields["target"],item_id)).fetchone()
            # A physical stocktake resets quantity: older changes cannot be
            # reversed through it. Only the most recent quantity event may be reversed.
            latest=db.execute("""SELECT operation FROM hq_workshop_stock_events
                WHERE item_id=? AND action IN ('purchase','usage','waste','count','reverse')
                ORDER BY revision DESC LIMIT 1""",(item_id,)).fetchone()
            if (not target or not latest or latest["operation"]!=target["operation"]
                or db.execute("SELECT 1 FROM hq_workshop_stock_events WHERE reverses=?",
                              (fields["target"],)).fetchone()):
                raise ValueError("Only the latest unreversed movement can be reversed; use a new physical count otherwise")
            if any(json.loads(l["payload"])["target"]==target["operation"] for l in purchase_links(db)):
                raise ValueError("Withdraw purchase debit evidence before reversing the physical receipt")
            delta=-target["delta"]
            reverses=target["operation"]
            if fields.get("completed_review") and not db.execute(
                    "SELECT 1 FROM hq_workshop_stock_material_links WHERE stock_operation=?", (reverses,)).fetchone():
                raise ValueError("Completed review requires a linked job material")
            reverse_stock_usage(db,reverses,fields.get("job_revision"),actor,
                                late=fields.get("completed_review", False))
        elif action=="count":
            delta=fields["quantity"]-balance
        elif action=="purchase":
            delta=fields["quantity"]
            purchase=fields["purchase_pence"]
            if db.execute("""SELECT 1 FROM hq_workshop_stock_events e WHERE e.item_id=?
                AND e.action='purchase' AND lower(e.reference)=lower(?)
                AND NOT EXISTS(SELECT 1 FROM hq_workshop_stock_events x WHERE x.reverses=e.operation)""",
                (item_id,reference)).fetchone():
                raise ValueError("Purchase reference already used for this item")
        else:
            delta=-fields["quantity"]
            work_id=fields.get("work_id")
            if work_id and not db.execute("""SELECT 1 FROM hq_work_records w
                LEFT JOIN hq_work_archive_state a ON a.work_id=w.id
                WHERE w.id=? AND w.kind='job' AND COALESCE(a.is_archived,0)=0""",
                (work_id,)).fetchone():
                raise ValueError("Select an existing unarchived HQ job")
        balance+=delta
        if not 0<=balance<=MAX_Q:
            raise ValueError("Movement would result in invalid stock; check the physical count")
        if action=="usage" and "job_revision" in fields:
            if fields.get("completed_review") and db.execute("""SELECT 1
                FROM hq_workshop_stock_events e WHERE e.item_id=? AND e.work_id=?
                AND e.action='usage' AND e.delta=?
                AND NOT EXISTS(SELECT 1 FROM hq_workshop_stock_events x WHERE x.reverses=e.operation)""",
                (item_id, work_id, delta)).fetchone():
                raise ValueError("Matching stock usage already recorded for this job; review before deducting again")
            try:
                post_stock_usage(db,op,work_id,fields["job_revision"],{
                    "operation_id":op,"material_name":row["label"],"unit":row["unit"],
                    "quantity":str(Decimal(fields["quantity"])/1000),
                    "actual_cost_pence":"" if fields["actual_cost_pence"] is None else str(fields["actual_cost_pence"]),
                    "source_note":"Stock usage "+op+(" · allocated from receipt "+fields["allocation_receipt"]
                        if "allocation_receipt" in fields else "")},actor, late=fields.get("completed_review", False))
            except StaleWorkRecordError as exc:
                raise ValueError(str(exc)) from exc
        db.execute("UPDATE hq_workshop_stock SET quantity=?,revision=? WHERE id=?",
                   (balance,rev+1,item_id))
    db.execute("""INSERT INTO hq_workshop_stock_events
        (operation,item_id,revision,action,delta,balance,purchase_pence,reference,work_id,
         reverses,payload,actor_hash,created_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)""",
        (op,item_id,rev+1,action,delta,balance,purchase,reference,work_id,reverses,
         payload,actor_hash,datetime.now(timezone.utc).isoformat()))
    return item_id


def register(bp):
    from hq_workshop_restock import register as register_restock
    register_restock(bp)
    @bp.get("/hq/workshop-stock/estimate")
    @required
    def workshop_estimate():
        if not storage_ready():
            abort(503)
        if len(request.query_string) > 8192:
            abort(413)
        choices = request.args.getlist("receipt_choice")
        quantities = request.args.getlist("used")
        error, result, handoff = None, None, None
        selected = []
        mix_values = request.args.getlist("paint_mix")
        mix = mix_values[0] if len(mix_values) == 1 else ""
        coverage = request.args.getlist("mix_coverage")
        submitted = bool(choices or quantities or mix_values or coverage)
        if len(mix_values) > 1 or (coverage and len(coverage) != len(choices)):
            error = "Review one paint mix amount and one overlap choice per row."
        if submitted:
            if not 1 <= len(choices) == len(quantities) <= 12:
                error = "Review one to twelve receipt and quantity pairs."
            else:
                selected = list(zip(choices, quantities))
        try:
            with closing(connect()) as db:
                db.execute("PRAGMA query_only=ON")
                db.execute("BEGIN")
                options = [dict(r) for r in db.execute("""SELECT s.id AS item_id,s.label,s.unit,
                    p.operation,p.reference,p.delta,p.purchase_pence,p.created_at
                    FROM hq_workshop_stock_events p JOIN hq_workshop_stock s ON s.id=p.item_id
                    WHERE s.archived=0 AND p.action='purchase' AND p.delta>0
                    AND p.purchase_pence IS NOT NULL AND p.purchase_pence>=0
                    AND NOT EXISTS(SELECT 1 FROM hq_workshop_stock_events r WHERE r.reverses=p.operation)
                    ORDER BY p.created_at DESC,p.operation LIMIT 201""")]
                truncated = len(options) > 200
                options = options[:200]
                for opt in options:
                    opt["choice"] = opt["item_id"] + ":" + opt["operation"]
                    opt["received"] = format(Decimal(opt["delta"])/1000, "f")
                    opt["cost"] = _pounds(opt["purchase_pence"])
                available_choices = {opt["choice"] for opt in options}
                if submitted and error is None:
                    try:
                        triples, reviewed_coverage = [], []
                        for i, (choice, quantity) in enumerate(selected):
                            decision = coverage[i] if coverage else ""
                            if not choice and not quantity and not decision:
                                continue
                            if not mix and decision:
                                raise ValueError("Enter the manual paint mix amount or clear its overlap choices")
                            parts = choice.split(":")
                            if len(parts) != 2 or not quantity:
                                raise ValueError("Choose a receipt and enter a quantity for every used row")
                            if choice not in available_choices:
                                raise ValueError("A selected receipt is no longer in the available list. Choose it again or clear that row before reviewing.")
                            triples.append((parts[0], parts[1], quantity))
                            reviewed_coverage.append(decision)
                        result = (reviewed_paint_mix_estimate(db, triples, mix, reviewed_coverage)
                                  if mix else reviewed_receipt_estimate_batch(db, triples))
                        if result["total_pence"] is not None:
                            args = [("page", "calculator"), ("quote_batch", "1")]
                            for item_id, receipt, used in triples:
                                args.extend([("quote_stock", item_id), ("quote_receipt", receipt), ("quote_used", used)])
                            if mix:
                                args.append(("quote_paint_mix", mix))
                                args.extend(("quote_mix_coverage", decision) for decision in reviewed_coverage)
                            handoff = "/?" + urlencode(args) + "#receipt-quote-handoff"
                    except ValueError as exc:
                        error = str(exc)
                return render_template("hq_workshop_estimate.html", options=options,
                    truncated=truncated, available_choices=available_choices, selected=(selected + [("", "")]*12)[:12],
                    mix=mix, coverage=(coverage + [""]*12)[:12],
                    result=result, handoff=handoff, error=error), (400 if error else 200), {
                    "Cache-Control":"private, no-store", "Referrer-Policy":"no-referrer",
                    "X-Robots-Tag":"noindex, nofollow"}
        except (sqlite3.Error, OSError):
            abort(503)

    @bp.route("/hq/workshop-stock",methods=["GET","POST"])
    @bp.route("/hq/workshop-stock/<item_id>",methods=["GET","POST"])
    @required
    def workshop_stock(item_id=None):
        if not storage_ready():
            abort(503)
        if item_id is not None:
            try:
                ref(item_id)
            except ValueError:
                abort(404)
        csrf=session.get("csrf")
        actor=session.get("google_sub")
        if not csrf or not actor:
            abort(403)
        error=None
        status=200
        try:
            with closing(connect()) as db, db:
                tables(db)
                from hq_native_finance import schema as finance_schema
                from hq_finance_splits import tables as split_tables
                from hq_job_expense_evidence import schema as job_expense_schema
                finance_schema(db)
                split_tables(db)
                job_expense_schema(db)
                db.commit()
                if request.method=="POST":
                    if request.content_length is None or request.content_length>8192:
                        abort(413)
                    if not secrets.compare_digest(request.form.get("csrf",""),csrf):
                        abort(403)
                    db.execute("BEGIN IMMEDIATE")
                    try:
                        if request.form.get("action") == "classify":
                            assign_group(db, item_id, request.form.get("service_group"),
                                         request.form.get("group_revision"))
                            saved=item_id
                        else:
                            saved=apply(db,request.form,actor,item_id)
                    except ValueError as exc:
                        db.rollback()
                        error,status=str(exc),409
                    else:
                        return redirect("/hq/workshop-stock/"+saved,303)
                db.execute("BEGIN")
                item=None
                events=[]
                items=[]
                jobs=[]
                latest=None
                debit_options=[]
                purchase_evidence={}
                receipt_options=[]
                receipt_preview=None
                preview_error=None
                preview_receipt=""
                preview_usage=""
                if item_id is None:
                    items=[dict(r) for r in db.execute("""SELECT s.*, COALESCE(g.service_group,'unallocated') AS service_group
                        FROM hq_workshop_stock s LEFT JOIN hq_workshop_stock_groups g ON g.item_id=s.id
                        ORDER BY s.archived,s.label_key""")]
                    for row in items:
                        row["count_known"] = stock_count_known(db, row["id"])
                else:
                    item=db.execute("""SELECT s.*, COALESCE(g.service_group,'unallocated') AS service_group,
                        COALESCE(g.revision,0) AS group_revision
                        FROM hq_workshop_stock s LEFT JOIN hq_workshop_stock_groups g ON g.item_id=s.id
                        WHERE s.id=?""",(item_id,)).fetchone()
                    if not item:
                        abort(404)
                    item = dict(item)
                    item["count_known"] = stock_count_known(db, item_id)
                    catalogue = db.execute("""SELECT payload FROM hq_workshop_stock_events
                        WHERE item_id=? AND action='create_catalogue'""", (item_id,)).fetchone()
                    item["catalogue_pack"] = json.loads(catalogue["payload"]).get("catalogue_pack") if catalogue else None
                    events=[dict(r) for r in db.execute("""SELECT e.*, l.entry_id AS material_entry_id, w.revision AS job_revision, w.status AS job_status,
                        EXISTS(SELECT 1 FROM hq_workshop_stock_events x WHERE x.reverses=e.operation) AS reversed,
                        EXISTS(SELECT 1 FROM hq_workshop_stock_events x WHERE x.reverses=json_extract(e.payload,'$.target')) AS source_reversed
                        FROM hq_workshop_stock_events e
                        LEFT JOIN hq_workshop_stock_material_links l ON l.stock_operation=CASE WHEN e.action='link_cost' THEN json_extract(e.payload,'$.target') ELSE e.operation END
                        LEFT JOIN hq_work_records w ON w.id=e.work_id
                        WHERE e.item_id=? ORDER BY e.revision DESC LIMIT 100""",(item_id,))]
                    if not item["archived"]:
                        receipt_options = db.execute("""SELECT p.* FROM hq_workshop_stock_events p
                            WHERE p.item_id=? AND p.action='purchase' AND p.delta>0
                            AND p.purchase_pence IS NOT NULL AND p.purchase_pence>=0
                            AND NOT EXISTS(SELECT 1 FROM hq_workshop_stock_events r WHERE r.reverses=p.operation)
                            ORDER BY p.revision DESC LIMIT 50""", (item_id,)).fetchall()
                    if request.method == "GET" and ("preview_receipt" in request.args or "preview_usage" in request.args):
                        receipts = request.args.getlist("preview_receipt")
                        quantities = request.args.getlist("preview_usage")
                        if len(receipts) == 1 and len(quantities) == 1:
                            preview_receipt, preview_usage = receipts[0][:32], quantities[0][:16]
                            try:
                                receipt_preview = _receipt_cost_preview(db, item, receipts[0], quantities[0])
                            except ValueError as exc:
                                preview_error = str(exc)
                        else:
                            preview_error = "Choose one receipt and enter one quantity used"
                    for link in purchase_links(db):
                        if link["item_id"]==item_id:
                            payload=json.loads(link["payload"])
                            purchase_evidence[payload["target"]]=dict(operation=link["operation"],
                                transaction=payload["transaction"], split_line=payload.get("split_line"),
                                current=purchase_current(db,link))
                    from hq_finance_splits import active as split_active
                    for tx in db.execute("""SELECT id FROM finance_transactions WHERE amount<0
                        AND ((reviewed=1 AND category='materials') OR EXISTS (
                            SELECT 1 FROM finance_split_events s WHERE s.transaction_id=finance_transactions.id))
                        ORDER BY day DESC,id LIMIT 100"""):
                        for line in (range(1,6) if split_active(db,tx["id"]) else (None,)):
                            try:
                                value=purchase_debit(db,tx["id"],line)
                            except ValueError:
                                continue
                            debit_options.append(dict(value,digest=purchase_digest(value),
                                match_pence=purchase_amount(value), choice_line=line))
                    latest=db.execute("""SELECT operation,action FROM hq_workshop_stock_events
                        WHERE item_id=? AND action IN ('purchase','usage','waste','count','reverse')
                        ORDER BY revision DESC LIMIT 1""",(item_id,)).fetchone()
                    jobs=[dict(r) for r in db.execute("""SELECT w.id,w.service,w.revision,w.status,v.registration
                        FROM hq_work_records w JOIN hq_vehicles v ON v.id=w.vehicle_id
                        LEFT JOIN hq_work_archive_state a ON a.work_id=w.id
                        WHERE w.kind='job' AND COALESCE(a.is_archived,0)=0
                        ORDER BY w.created_at DESC LIMIT 200""")]
                return render_template("hq_workshop_stock.html",item=item,items=items,
                    events=events,jobs=jobs,latest=latest,units=UNITS,groups=GROUPS,csrf=csrf,error=error,
                    debit_options=debit_options,purchase_evidence=purchase_evidence,
                    receipt_options=receipt_options,receipt_preview=receipt_preview,preview_error=preview_error,
                    preview_receipt=preview_receipt,preview_usage=preview_usage,
                    operation=lambda:secrets.token_hex(16)),status,{"Cache-Control":"private, no-store","X-Robots-Tag":"noindex, nofollow"}
        except LookupError:
            abort(404)
        except (sqlite3.Error,OSError):
            abort(503)
