"""Private spending-report allocations of unchanged Monzo debits."""
from collections import Counter
from datetime import datetime, timezone

from customer_request_store import storage_ready
from hq_finance_splits import categories, validate_lines
from hq_monzo_sheet_classifications import Conflict, DIGEST, ID, fingerprint, tables as proposal_tables
from hq_native_finance import validate_explicit_direction
from hq_work_progress import _actor_fingerprint


def _schema(db):
    proposal_tables(db)
    db.execute("""CREATE TABLE IF NOT EXISTS hq_spending_report_uses (
        source_id TEXT NOT NULL, revision INTEGER NOT NULL, proposal_revision INTEGER NOT NULL,
        enabled INTEGER NOT NULL CHECK(enabled IN (0,1)), operation TEXT NOT NULL UNIQUE,
        actor TEXT NOT NULL, created TEXT NOT NULL, PRIMARY KEY(source_id,revision))""")


def report_use_states(db):
    if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='hq_spending_report_uses'").fetchone():
        return {}
    return {r["source_id"]: dict(revision=r["revision"], proposal_revision=r["proposal_revision"],
                                enabled=bool(r["enabled"])) for r in db.execute("""
        SELECT u.* FROM hq_spending_report_uses u JOIN (
            SELECT source_id,MAX(revision) AS revision FROM hq_spending_report_uses GROUP BY source_id
        ) newest USING (source_id,revision)""")}


def _proposals(db):
    latest = {row["source_id"]: dict(row) for row in db.execute("""
        SELECT e.source_id,e.revision,e.category,e.evidence,l.evidence AS legacy_evidence
        FROM monzo_sheet_classification_events e JOIN (
            SELECT source_id,MAX(revision) AS revision FROM monzo_sheet_classification_events GROUP BY source_id
        ) newest USING (source_id,revision)
        LEFT JOIN monzo_sheet_classification_legacy_evidence l USING (source_id,revision)""")}
    for row in db.execute("""SELECT s.* FROM monzo_sheet_classification_split_lines s JOIN (
        SELECT source_id,MAX(revision) AS revision FROM monzo_sheet_classification_events GROUP BY source_id
        ) newest USING (source_id,revision) ORDER BY source_id,position"""):
        latest[row["source_id"]].setdefault("lines", []).append(dict(category=row["category"], pence=row["pence"]))
    return latest


def _verified_lines(entry, proposal, revision):
    if proposal is None or proposal["revision"] != revision:
        raise Conflict("The proposed classification has changed. Review it again.")
    for key in ("evidence", "legacy_evidence"):
        if not DIGEST.fullmatch(entry.get(key) or "") or entry[key] != proposal[key]:
            raise Conflict("The source or workbook override changed. Review the current transaction.")
    if entry["pence"] >= 0 or entry["kind"].strip().casefold() == "pot transfer":
        raise ValueError("Choose an outgoing payment outside pots for the spending report.")
    if proposal["category"] == "split":
        lines = validate_lines(proposal.get("lines"), entry["pence"])
    else:
        if proposal["category"] == "unclassified":
            raise ValueError("Choose a specific category before using it in the report.")
        if proposal["category"] not in categories():
            raise ValueError("Unrecognised proposed category.")
        lines = [dict(category=proposal["category"], pence=entry["pence"])]
    if all(line["category"] == "unclassified" for line in lines):
        raise ValueError("Choose a specific category for at least one portion.")
    for line in lines:
        validate_explicit_direction(line["category"], line["pence"])
        if line["category"] == "customer_income":
            raise ValueError("Customer income requires a credit.")
    return lines


def set_report_use(db, entry, proposal_revision, expected_use_revision, enable, actor):
    """Write inside a caller-owned connection context, serializing the consent and proposal reads."""
    ref = entry.get("ref", "")
    if not storage_ready():
        raise ValueError("Persistent HQ storage is required.")
    if (not ID.fullmatch(ref) or type(enable) is not bool or not actor
            or type(proposal_revision) is not int or not 1 <= proposal_revision < 2**63
            or type(expected_use_revision) is not int or not 0 <= expected_use_revision < 2**63-1):
        raise ValueError("Invalid spending report review.")
    _schema(db)
    db.execute("BEGIN IMMEDIATE")
    actor = _actor_fingerprint(actor)
    operation = fingerprint([ref, proposal_revision, expected_use_revision, enable, actor,
                             entry.get("evidence"), entry.get("legacy_evidence")])
    prior = db.execute("SELECT revision FROM hq_spending_report_uses WHERE operation=?", (operation,)).fetchone()
    if prior:
        return prior["revision"]
    last = db.execute("SELECT * FROM hq_spending_report_uses WHERE source_id=? ORDER BY revision DESC LIMIT 1",
                      (ref,)).fetchone()
    if (last["revision"] if last else 0) != expected_use_revision:
        raise Conflict("Report use changed. Reload the expense review.")
    if enable:
        _verified_lines(entry, _proposals(db).get(ref), proposal_revision)
        if last and last["enabled"] and last["proposal_revision"] == proposal_revision:
            raise Conflict("This version is already used in the spending report.")
    elif not last or not last["enabled"] or last["proposal_revision"] != proposal_revision:
        raise Conflict("This version is no longer in use.")
    revision = expected_use_revision + 1
    db.execute("INSERT INTO hq_spending_report_uses VALUES(?,?,?,?,?,?,?)",
               (ref, revision, proposal_revision, int(enable), operation, actor, datetime.now(timezone.utc).isoformat()))
    return revision

# Only an explicit HQ allocation can confirm a business use. A rule about a
# fuel retailer or a software vendor is useful evidence to review, even if the
# original bank category is broad.
OPERATING = {
    "materials": "Materials", "fuel": "Fuel", "insurance": "Insurance",
    "rent_utilities": "Rent and utilities", "subscriptions": "Subscriptions",
    "vehicle": "Vehicle costs", "processor_fee": "Processing fees",
}
OTHER_OUTFLOWS = {
    "director_drawings": "Director drawings", "director_loan_repayment": "Director loan repayment",
    "loan_repayment": "Loan repayment", "internal_transfer": "Internal transfer",
    "customer_refund": "Customer refund"
}
SOURCE_HINTS = {
    "fuel": "Fuel", "materials": "Materials", "workshop materials": "Materials",
    "valeting water": "Valeting water", "rent / unit": "Workshop rent",
    "rent/unit": "Workshop rent", "rent and utilities": "Rent and utilities",
    "insurance": "Insurance", "software": "Software", "subscriptions": "Subscriptions",
    "processor fee": "Processing fees", "processing fees": "Processing fees",
    "bank fees": "Bank fees", "payment fees / software": "Payment fees or software",
    "paint": "Paint", "consumables": "Consumables",
}
BUCKETS = {
    "confirmed": "Owner-confirmed operating spend",
    "suggested": "Possible operating spend",
    "other": "Transfers, drawings and other cash out",
    "review": "Unresolved cash out",
}
QUEUE_SIZE = 12


def _norm(value):
    return " ".join((value or "").strip().lower().replace("_", " ").split())


SOURCE_OTHER = {_norm(k): v for k, v in OTHER_OUTFLOWS.items()}


def _source_purpose(entry):
    override = entry.get("legacy_category")
    original = override or entry.get("category") or "Purpose unknown"
    normal = _norm(original)
    source = "Workbook override" if override else "Bank category"
    if normal in SOURCE_OTHER:
        return "other", SOURCE_OTHER[normal], source
    if override:
        if normal in SOURCE_HINTS:
            return "suggested", SOURCE_HINTS[normal], source
        return "review", original, source
    if entry.get("rule_issue"):
        basis = "Conflicting payee rules" if entry["rule_issue"] == "conflict" else "Payee rule needs review"
        return "review", original, basis
    hint = entry.get("bill_detail")
    if hint:
        if _norm(hint) in SOURCE_HINTS:
            return "suggested", SOURCE_HINTS[_norm(hint)], "Workbook payee rule"
        return "review", hint, "Workbook payee rule"
    if normal in SOURCE_HINTS:
        return "suggested", SOURCE_HINTS[normal], source
    return "review", original, source


def _approved_purpose(category):
    if category in OPERATING:
        return "confirmed", OPERATING[category]
    if category in OTHER_OUTFLOWS:
        return "other", OTHER_OUTFLOWS[category]
    return "review", category.replace("_", " ").capitalize()


def expense_report(db, entries, start, end, page=1):
    """Overlay owner-confirmed classifications in memory. Each raw debit contributes exactly once."""
    if not db.in_transaction:
        db.execute("BEGIN")
    uses = report_use_states(db)
    proposals = _proposals(db) if uses else {}
    groups = {bucket: Counter() for bucket in BUCKETS}
    bucket_counts = Counter()
    total = count = calibrated = stale_count = 0
    queue = []
    view = []
    for entry in entries:
        in_period = start <= entry["day"] <= end
        ref = entry.get("ref", "")
        active = uses.get(ref)
        lines = None
        stale = False
        if active and active["enabled"]:
            try:
                lines = _verified_lines(entry, proposals.get(ref), active["proposal_revision"])
            except ValueError:
                stale = True
        if entry["pence"] >= 0 or _norm(entry["kind"]) == "pot transfer":
            view.append(entry)
            continue
        source_bucket, purpose, basis = _source_purpose(entry)
        if lines:
            labels = {_approved_purpose(line["category"])[1] for line in lines}
            display = next(iter(labels)) if len(labels) == 1 else "Split payment"
            # The payee/history reader keeps exactly one row for each payment;
            # the expense buckets separately allocate the exact signed portions.
            view.append(dict(entry, reader_category=display, bill_detail=None))
        elif stale or entry.get("rule_issue") or source_bucket == "other":
            view.append(dict(entry, hold_review=True))
        elif basis == "Workbook payee rule" and source_bucket == "suggested" and _norm(entry.get("category")) != "bills":
            view.append(dict(entry, reader_category=purpose))
        elif basis == "Workbook payee rule" and source_bucket == "review":
            view.append(dict(entry, hold_review=True))
        elif entry.get("legacy_category"):
            view.append(dict(entry, bill_detail=None))
        else:
            view.append(entry)
        if not in_period:
            continue
        total -= entry["pence"]
        count += 1
        unresolved_share = None
        if lines:
            calibrated += 1
            buckets = set()
            unresolved_share = 0
            for line in lines:
                bucket, label = _approved_purpose(line["category"])
                buckets.add(bucket)
                if bucket == "review":
                    unresolved_share -= line["pence"]
                groups[bucket][label] -= line["pence"]
            bucket_counts.update(buckets)
            if "review" not in buckets:
                continue
            purpose = "Review allocated portion" if len(lines) > 1 else display
            basis = "Confirmed HQ allocation"
        else:
            bucket = source_bucket
            if stale:
                stale_count += 1
                bucket, purpose, basis = "review", "Approval needs review", "Source or proposal changed"
            bucket_counts[bucket] += 1
            groups[bucket][purpose] -= entry["pence"]
            if bucket == "other" and not stale:
                continue
        queue.append(dict(ref=ref, name=entry.get("name") or "Unknown payee", day=entry["day"],
                          pence=-entry["pence"], purpose=purpose, basis=basis, stale=stale, unresolved_share=unresolved_share,
                          category=entry.get("legacy_category") or entry.get("category") or "Unclassified"))

    rows = [dict(key=key, label=label, pence=sum(groups[key].values()), count=bucket_counts[key],
                 details=sorted(groups[key].items(), key=lambda item: (-item[1], item[0].casefold())))
            for key, label in BUCKETS.items()]
    queue.sort(key=lambda item: (not item["stale"], -item["pence"], item["ref"]))
    page_count = max(1, (len(queue) + QUEUE_SIZE - 1) // QUEUE_SIZE)
    page = max(1, min(page_count, page))
    offset = (page - 1) * QUEUE_SIZE
    return view, dict(groups=rows, total=total, count=count, calibrated=calibrated,
                      stale_count=stale_count, queue_count=len(queue), page=page, pages=page_count,
                      queue=queue[offset:offset + QUEUE_SIZE])
