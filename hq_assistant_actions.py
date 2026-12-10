"""Typed, owner-confirmed actions. Chat text can propose, never execute."""
import hashlib
import json
import re
import secrets
import uuid
from decimal import Decimal, ROUND_CEILING
from datetime import datetime, timezone
from flask import current_app, session
from itsdangerous import BadSignature, URLSafeTimedSerializer

from contextlib import closing
from customer_request_store import connect, storage_ready
from hq_native_work import (native_work_record, update_native_work, _tables, create_native_work,
    review_assistant_draft, workshop_plan_for_record, save_workshop_plan, PLAN_STAGES)
from hq_core_records import _schema, StaleWorkRecordError, set_draft_financials, private_quote_price_guard, private_job_completion_guard, change_work_status, private_handover_guard, private_handover_evidence, record_private_handover
from hq_customer_directory import (review_standalone_customer, create_standalone_customer,
    CustomerCreationConflict, review_standalone_vehicle, create_standalone_vehicle,
    VehicleCreationConflict)
from hq_work_time import (append_work_time, _validate_payload as validate_time_payload,
    time_ledger_snapshot, correct_work_time_rate, correct_work_time_minutes)
from hq_work_timer import snapshot as timer_snapshot
from hq_work_expenses import EXPENSE_TYPES, _payload as validate_expense_payload, expense_ledger_snapshot, append_work_expense, correct_work_expense_cost
from hq_work_materials import material_ledger_snapshot, correct_work_material_cost, _payload as validate_material_payload
from hq_work_progress import WORK_STAGES, work_progress_snapshot, record_work_progress
from hq_material_usage_calculator import (number, quote_kits, save_product,
    tables as material_tables, preview as preview_material, post_preview as post_material, post_reviewed_batch)

_QUOTE_PRICE_KIND = "private_draft_quote_price"
_QUOTE_PRICE_COMMAND = re.compile(r"(?:please\s+)?set\s+draft\s+quote\s+price\b", re.I)
_QUOTE_PRICE_PATTERN = re.compile(r"(?:please\s+)?set\s+draft\s+quote\s+price\s+((?:HQ-)?[0-9a-f]{32}):\s*£([0-9]{1,7}(?:\.[0-9]{1,2})?)", re.I)

_EXPENSE_KIND = "actual_job_expense"
_EXPENSE_CORRECTION_KIND = "actual_job_expense_correction"
_MATERIAL_CORRECTION_KIND = "actual_job_material_cost_correction"
_TIME_CORRECTION_KIND = "actual_job_time_correction"
_EXPENSE_COMMAND = re.compile(r"(?:please\s+)?record\s+job\s+expense\b", re.I)
_EXPENSE_PATTERN = re.compile(
    r"(?:please\s+)?record\s+job\s+expense\s+((?:HQ-)?[0-9a-f]{32}):\s*"
    r"([a-z_]{1,40})\s*\|\s*£([0-9]{1,7}(?:\.[0-9]{1,2})?)\s*\|\s*([^|\n]{1,100})\|\s*([^|\n]{1,160})", re.I)

_KIND = "clearcoat_kit_price"
_WORK_KIND = "draft_work_scope_append"
_MATERIAL_KIND = "measured_material_usage"
_TIMER_KIND = "finished_timer_review"
_STAGE_KIND = "internal_work_stage"
_COMPLETION_KIND = "private_job_completion"
_HANDOVER_KIND = "private_physical_handover"
_VEHICLE_KIND = "create_native_vehicle"
_VEHICLE_COMMAND = re.compile(r"(?:please\s+)?(?:create|add)\s+(?:a\s+)?(?:new\s+)?vehicle\b", re.I)
_VEHICLE_PATTERN = re.compile(r"(?:please\s+)?create\s+vehicle\s+for\s+([0-9a-f]{32}):\s*([^|\n]{1,60})\|([^|\n]{1,60})\|([^|\n]{0,6})\|([^|\n]{1,20})", re.I)
_CONTACT_KIND = "create_native_contact"
_CONTACT_COMMAND = re.compile(r"(?:please\s+)?(?:create|add)\s+(?:a\s+)?(?:new\s+)?customer\b", re.I)
_CONTACT_PATTERN = re.compile(r"(?:please\s+)?create\s+(?:a\s+)?(?:new\s+)?customer:\s*([^|\n]{1,160})\|([^|\n]{0,254})\|([^|\n]{0,40})", re.I)
_PLAN_KIND = "draft_workshop_estimate"
_PLAN_COMMAND = re.compile(r"(?:please\s+)?set\s+draft\s+estimate\b", re.I)
_PLAN_PATTERN = re.compile(
    r"(?:please\s+)?set\s+draft\s+estimate\s+((?:HQ-)?[0-9a-f]{32}):\s*"
    r"([0-9]{1,5})\s*min(?:utes)?\s*\|\s*£([0-9]{1,7}(?:\.[0-9]{1,2})?)\s*materials\s*\|\s*"
    r"£([0-9]{1,7}(?:\.[0-9]{1,2})?)\s*/\s*h", re.I)
_PLAN_STAGE_PATTERN = re.compile(
    r"(?:please\s+)?set\s+draft\s+estimate\s+((?:HQ-)?[0-9a-f]{32}):\s*"
    + r"\s*\|\s*".join(key + r"=([0-9]{1,5})" for key in PLAN_STAGES)
    + r"\s*\|\s*£([0-9]{1,7}(?:\.[0-9]{1,2})?)\s*materials\s*\|\s*"
      r"£([0-9]{1,7}(?:\.[0-9]{1,2})?)\s*/\s*h\s*\|\s*nonoverlap", re.I)
_CREATE_KIND = "create_native_draft"
_CREATE_COMMAND = re.compile(r"(?:please\s+)?create\s+draft\s+(?:job|quote)\b", re.I)
_CREATE_PATTERN = re.compile(r"(?:please\s+)?create\s+draft\s+(job|quote)\s+for\s+([^:\n]{1,40}):\s*([^|\n]{1,80})\|\s*(retail|trade|maintenance)\s*\|\s*([^\n]+)", re.I)
_STAGE_COMMAND = re.compile(r"(?:please\s+)?record\s+work\s+stage\b", re.I)
_STAGE_PATTERN = re.compile(r"(?:please\s+)?record\s+work\s+stage\s+((?:HQ-)?[0-9a-f]{32}):\s*([a-z_]{1,40})", re.I)
_TIMER_COMMAND = re.compile(r"(?:please\s+)?review\s+finished\s+timer\b", re.I)
_TIMER_PATTERN = re.compile(r"(?:please\s+)?review\s+finished\s+timer\s+((?:HQ-)?[0-9a-f]{32}):\s*([a-z_]{1,40})(?:\s*\|\s*£([0-9]{1,5}(?:\.[0-9]{1,2})?)/h\s+internal\s+cost)?", re.I)

_EARLIER_KIND = "earlier_job_time"
_EARLIER_COMMAND = re.compile(r"(?:please\s+)?record\s+earlier\s+time\b", re.I)
_EARLIER_ISO = r"([0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}(?:Z|[+-][0-9]{2}:[0-9]{2}))"
_EARLIER_PATTERN = re.compile(
    r"(?:please\s+)?record\s+earlier\s+time\s+((?:HQ-)?[0-9a-f]{32}):\s*"
    + _EARLIER_ISO + r"\s*\|\s*" + _EARLIER_ISO
    + r"\s*\|\s*([0-9]{1,4})\s*min\s*\|\s*([a-z_]{1,40})"
      r"\s*\|\s*(unknown|£[0-9]{1,5}(?:\.[0-9]{1,2})?/h internal cost)"
      r"\s*\|\s*nonoverlap", re.I)

_MATERIAL_COMMAND = re.compile(r"(?:please\s+)?record\s+measured\s+material\b", re.I)
_MATERIAL_PATTERN = re.compile(
    r"(?:please\s+)?record\s+measured\s+material\s+((?:HQ-)?[0-9a-f]{32}):\s*"
    r"([0-9]{1,9}(?:\.[0-9]{1,3})?)\s*(ml|g|each|m|sqm)\s+of\s+([^\n:|]{1,100})",
    re.I)
_DIRECT_MATERIAL_PATTERN = re.compile(
    r"(?:please\s+)?record\s+measured\s+material\s+((?:HQ-)?[0-9a-f]{32}):\s*"
    r"([0-9]{1,9}(?:\.[0-9]{1,3})?)\s*(ml|g|each|m|sqm)\s+of\s+([^\n:|]{1,100})"
    r"\s*\|\s*actual cost\s+£([0-9]{1,7}(?:\.[0-9]{1,2})?)"
    r"\s*\|\s*source\s+([^\x00-\x1f\x7f|]{1,100})", re.I)
_WORK_COMMAND = re.compile(r"(?:please\s+)?add\s+to\s+draft\s+(job|quote)\b", re.I)
_WORK_PATTERN = re.compile(r"(?:please\s+)?add\s+to\s+draft\s+(job|quote)\s+([^:\n]{1,40}):\s*(.+)", re.I | re.S)
_AMOUNT = r"(?P<price>[0-9]{1,9}(?:\.[0-9]{1,2})?)"
_PATTERNS = (
    r"(?:please )?(?:update|change|set)\s+(?:the )?(?P<kit>[^£?!;\n]{1,130}?)(?:'s)?(?:\s+(?:kit )?price)?\s+to\s+£\s*" + _AMOUNT,
    r"(?:my |the )?(?P<kit>[^£?!;\n]{1,130}?)\s+(?:price is|costs?|is now|is)\s+£\s*" + _AMOUNT,
    r"(?:please )?(?:update|change|set)\s+(?:the )?price\s+of\s+(?:my |the )?(?P<kit>[^£?!;\n]{1,130}?)\s+to\s+£\s*" + _AMOUNT,
    r"(?:i paid )?£\s*" + _AMOUNT + r"\s+for (?:my |the )?(?P<kit>[^£?!;\n]{1,130}?)(?:[.,]?(?: please)? (?:can you )?update (?:it|the price))",
)
_GENERIC = {"clearcoat", "clear coat", "clearcoat kit", "clear coat kit"}
_SPLIT_DESCRIPTORS = re.compile(r"\b(?:clear\s*coat|kit)\b|\b\d+(?:\.\d+)?\s*(?:litres?|l|ml)\b")


def _normal(value):
    return " ".join(value.casefold().replace("’", "'").split())


def _alias(value):
    return " ".join(_SPLIT_DESCRIPTORS.sub(" ", _normal(value)).split())


def _audience(sid):
    if not isinstance(sid, str) or not sid:
        raise ValueError("Sign in again to review this change.")
    return hashlib.sha256(sid.encode()).hexdigest()


def _signer():
    return URLSafeTimedSerializer(current_app.secret_key, salt="hq-assistant-approved-actions-v1")


def _format(price):
    return f"£{Decimal(price):,.2f}"


def _preview_reply(reply, action=None):
    result = dict(reply=reply, mode="hq_action_local", actions_executed=0)
    if action is not None:
        result["action"] = action
    return result


def _draft_record(kind, target):
    """Exact native ID, or one unambiguous open native draft by registration."""
    if re.fullmatch(r"(?:HQ-)?[0-9a-f]{32}", target, re.I):
        ident = target.removeprefix("HQ-").removeprefix("hq-").lower()
    else:
        reg = target.upper().replace(" ", "")
        if not re.fullmatch(r"[A-Z0-9]{2,20}", reg):
            raise ValueError("Use the exact HQ work ID or vehicle registration.")
        with closing(connect()) as db, db:
            _schema(db)
            _tables(db)
            matches = db.execute("""SELECT w.id FROM hq_work_records w
                JOIN hq_native_work_details d ON d.work_id=w.id
                JOIN hq_vehicles v ON v.id=w.vehicle_id
                LEFT JOIN hq_work_archive_state a ON a.work_id=w.id
                WHERE replace(upper(v.registration),' ','')=? AND w.kind=?
                AND w.source_request_id='HQ-'||w.id
                AND w.status IN ('draft','ready_for_review')
                AND COALESCE(a.is_archived,0)=0 LIMIT 2""", (reg, kind)).fetchall()
        if len(matches) != 1:
            raise ValueError("No unique editable native draft matches that registration. Open Jobs and use the exact HQ work ID.")
        ident = matches[0]["id"]
    try:
        record = native_work_record(ident)
    except LookupError:
        raise ValueError("No matching native draft. Open Jobs and check its exact HQ work ID.") from None
    if (record["kind"] != kind or record["is_archived"] or
            record["status"] not in ("draft", "ready_for_review") or
            record.get("historical_job_ref")):
        raise ValueError("Only an active, non-historical native draft of the requested type can be amended here.")
    return record


def _propose_quote_price(message, sid):
    if not _QUOTE_PRICE_COMMAND.match(message):
        return None
    def local(reply, action=None):
        return dict(_preview_reply(reply, action), private_contact_review=True)
    parsed = _QUOTE_PRICE_PATTERN.fullmatch(message)
    if not parsed:
        return local("Use: Set draft quote price HQ-WORK-ID: £550. Nothing changed.")
    if not storage_ready():
        return local("Persistent HQ work storage is unavailable. Nothing changed.")
    try:
        record = _draft_record("quote", parsed[1])
        with closing(connect()) as db:
            private_quote_price_guard(db, record["id"])
        from hq_native_work import _draft_pence
        price = _draft_pence(parsed[2])
        deposit = record["deposit_pence"]
        if not 0 <= deposit <= price <= 100000000 or price == 0:
            raise ValueError("Enter a positive price within the native limit and not below the existing deposit.")
        if record["price_pence"] == price:
            return local("That proposed price is already saved. Nothing changed.")
        token = _signer().dumps(dict(kind=_QUOTE_PRICE_KIND, audience=_audience(sid),
            work_id=record["id"], revision=record["revision"], price_pence=price, deposit_pence=deposit))
        previous = "Not set" if record["price_pence"] is None else _format(Decimal(record["price_pence"]) / 100)
        return local(
            f'Private draft quote HQ-{record["id"]} · {record["customer_name"]} · {record["registration"]}\n'
            f'Current proposed price: {previous}\nNew proposed price: {_format(Decimal(price) / 100)}\n'
            f'Existing proposed deposit (unchanged): {_format(Decimal(deposit) / 100)}\n'
            'This is an owner-entered draft price, not a verified price floor, customer agreement, invoice or receipt. '
            'Review costs in Price & negotiation before confirming. No approval, booking, payment or message will be made.',
            dict(kind=_QUOTE_PRICE_KIND, token=token, work_id=record["id"]))
    except ValueError as exc:
        return local(str(exc) + " Nothing changed.")


def _apply_quote_price(review):
    _draft_record("quote", review["work_id"])
    set_draft_financials(review["work_id"], review["price_pence"], review["deposit_pence"],
                         review["revision"], assistant_price_review=True)
    return dict(reply="Private draft quote price saved. Deposit, approval, booking and payment unchanged.",
                actions_executed=1, action=_QUOTE_PRICE_KIND)


def _propose_work(message, sid):
    if not _WORK_COMMAND.match(message):
        return None
    parsed = _WORK_PATTERN.fullmatch(message)
    if not parsed or len(message) > 350:
        return _preview_reply("Use: Add to draft job REGISTRATION: extra work description (up to 350 characters in total). Nothing changed.")
    if not storage_ready():
        return _preview_reply("Persistent HQ work storage is unavailable. Nothing changed.")
    try:
        kind, target, addition = parsed.groups()
        record = _draft_record(kind.lower(), target.strip())
        addition = addition.strip()
        if not addition or any(ord(c) < 32 and c not in "\n\t" for c in addition):
            raise ValueError("Enter a non-empty work description.")
        previous = record["notes"] or ""
        # A fresh repeated request must not append the identical line again.
        if addition in previous.splitlines() or previous == addition or previous.endswith("\n" + addition):
            return _preview_reply("That description is already recorded on this draft. Nothing changed.")
        proposed = (previous + "\n" + addition).strip()
        if len(proposed) > 1500:
            raise ValueError("The resulting description exceeds the existing job-card limit. Edit the draft directly.")
        token = _signer().dumps(dict(kind=_WORK_KIND, audience=_audience(sid),
            work_id=record["id"], work_kind=record["kind"], revision=record["revision"], notes=proposed))
        if len(token) > 3800:
            raise ValueError("This review is too large. Edit the draft directly.")
    except ValueError as exc:
        return _preview_reply(str(exc) + " Nothing changed.")
    return _preview_reply(
        f'{record["kind"].title()} · {record["customer_name"]} · {record["make"]} {record["model"]} '
        f'{record["registration"]} · {record["service"]}\nHQ-{record["id"]}\n'
        f'Current draft description:\n{previous or "(empty)"}\n\nProposed draft description:\n{proposed}\n\n'
        'Confirm to save the description only. Price, approval, appointments and payments will not change. '
        'The description may appear on a later approved customer quote.',
        dict(kind=_WORK_KIND, token=token, work_id=record["id"]))


def _apply_work(review):
    record = _draft_record(review["work_kind"], review["work_id"])
    if record["revision"] != review["revision"] and record["notes"] != review["notes"]:
        raise StaleWorkRecordError("Work changed since review.")
    fields = {key: record[key] for key in ("service", "customer_tier", "preferred_date", "preferred_time")}
    fields["notes"] = review["notes"]
    update_native_work(record["id"], fields, review["revision"])
    return dict(reply="Draft description saved. No price, approval, booking or payment changed.",
                actions_executed=1, action=_WORK_KIND)


def _material_record(ident):
    try:
        record = native_work_record(ident)
    except LookupError:
        raise ValueError("No matching native job. Open Jobs and check its exact HQ work ID.") from None
    if (record["kind"] != "job" or record["is_archived"] or record.get("historical_job_ref")
            or record["status"] not in ("approved", "in_progress")):
        raise ValueError("Use an active, non-historical native job that is approved or in progress.")
    return record


def _expense_cost_text(pence):
    return _format(Decimal(pence) / 100) if pence is not None else "Unknown / not recorded"


def _review_job_expenses(message):
    if not re.match(r"(?:please\s+)?review\s+job\s+expenses\b", message, re.I):
        return None

    def reply(text):
        return dict(_preview_reply(text), private_contact_review=True)

    parsed = re.fullmatch(r"(?:please\s+)?review\s+job\s+expenses\s+((?:HQ-)?[0-9a-f]{32})[.!]?", message, re.I)
    if not parsed:
        return reply("Use: Review job expenses HQ-WORK-ID. Nothing changed.")
    if not storage_ready():
        return reply("Persistent HQ work storage is unavailable. Nothing changed.")
    ident = parsed[1].lower().removeprefix("hq-")
    try:
        _material_record(ident)
        snapshot = expense_ledger_snapshot(ident)
    except (ValueError, LookupError) as exc:
        return reply(str(exc) + " Nothing changed.")
    entries = [row for row in snapshot["entries"] if row["voided_at"] is None][:20]
    lines = [f"Private expense review — HQ-{ident} · revision {snapshot['revision']}"]
    for row in entries:
        lines.append(f"{row['entry_id']} · {row['description']} · {_expense_cost_text(row['allocated_cost_pence'])}")
    if not entries:
        lines.append("No active entries in this recent history window.")
    if snapshot["history_truncated"] or snapshot["entry_count"] > len(entries):
        lines.append("This is a limited recent list; use the native expense ledger for more history.")
    lines.append(f"To review a correction: Correct job expense HQ-{ident} entry ENTRY-ID: £12.50 | corrected evidence or reason")
    lines.append(f"Native expense ledger: /hq/work/{ident}/expenses. Nothing changed.")
    return reply("\n".join(lines))


def _propose_expense_correction(message, sid):
    if not re.match(r"(?:please\s+)?correct\s+job\s+expense\b", message, re.I):
        return None

    def reply(text, action=None):
        return dict(_preview_reply(text, action), private_contact_review=True)

    parsed = re.fullmatch(
        r"(?:please\s+)?correct\s+job\s+expense\s+((?:HQ-)?[0-9a-f]{32})\s+entry\s+([0-9a-f]{32}):\s*"
        r"(£[0-9]{1,7}(?:\.[0-9]{1,2})?|unknown)\s*\|\s*([^\x00-\x1f\x7f|]{1,160})", message, re.I)
    if not parsed or len(message) > 400:
        return reply("Use: Correct job expense HQ-WORK-ID entry ENTRY-ID: £12.50 | corrected evidence or reason. Use unknown only if the cost is genuinely unknown. Nothing changed.")
    if not storage_ready():
        return reply("Persistent HQ work storage is unavailable. Nothing changed.")
    try:
        ident = parsed[1].lower().removeprefix("hq-")
        entry_id = parsed[2].lower()
        amount = "" if parsed[3].lower() == "unknown" else parsed[3][1:]
        reason = parsed[4].strip()
        if not reason:
            raise ValueError("Enter the corrected evidence or reason.")
        record = _material_record(ident)
        operation = uuid.uuid4().hex
        cost = validate_expense_payload(dict(operation_id=operation, expense_type="other",
            description="Cost correction", allocated_cost_pounds=amount))["allocated_cost_pence"]
        snapshot = expense_ledger_snapshot(ident)
        if not snapshot["can_edit_expenses"] or snapshot["revision"] != record["revision"]:
            raise ValueError("The job changed. Request a fresh review.")
        with closing(connect()) as db, db:
            entry = db.execute("""SELECT entry_id,description,expense_type,allocated_cost_pence,source_note
                FROM hq_work_expense_entries WHERE work_id=? AND entry_id=? AND voided_at IS NULL""",
                (ident, entry_id)).fetchone()
        if not entry:
            raise ValueError("No matching active expense in this job. Review the native expense ledger.")
        if entry["allocated_cost_pence"] == cost:
            raise ValueError("Enter a changed cost.")
        form = dict(operation_id=operation, allocated_cost_pounds=amount, reason=reason)
        token = _signer().dumps(dict(kind=_EXPENSE_CORRECTION_KIND, audience=_audience(sid),
            work_id=ident, entry_id=entry_id, revision=record["revision"], form=form))
    except (ValueError, LookupError) as exc:
        return reply(str(exc) + " Nothing changed.")
    return reply(
        f"Job HQ-{ident} · {record['customer_name']} · {record['registration']}\n"
        f"Expense {entry_id} · {EXPENSE_TYPES[entry['expense_type']]} · {entry['description']}\n"
        f"{_expense_cost_text(entry['allocated_cost_pence'])} → {_expense_cost_text(cost)}\n"
        f"Original source: {entry['source_note'] or 'Not recorded'}\n"
        f"Correction evidence: {reason}\n"
        "Confirm to replace only this allocation while retaining its original history. "
        "No payment, bank movement, invoice, or customer price changes.",
        dict(kind=_EXPENSE_CORRECTION_KIND, token=token, work_id=ident))


def _apply_expense_correction(review, actor):
    ident = review["work_id"]
    _material_record(ident)
    correct_work_expense_cost(ident, review["entry_id"], review["form"], review["revision"], actor)
    return dict(reply="Expense cost correction saved to the existing ledger; original history retained. No payment, bank movement or customer price changed.",
                actions_executed=1, action=_EXPENSE_CORRECTION_KIND, work_id=ident)



def _saved_time_evidence(entry):
    """Show posting time separately from any explicitly saved work interval."""
    try:
        saved = datetime.fromisoformat(entry["created_at"])
        if saved.tzinfo is None or saved.utcoffset() is None:
            raise ValueError("No time zone")
        saved_text = saved.astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")
    except (ValueError, TypeError, KeyError, OverflowError):
        saved_text = "Unknown / not recorded"
    label = f"Entry saved: {saved_text} (posting time, not work time)"
    start, end = entry.get("started_at"), entry.get("ended_at")
    if type(start) is int and type(end) is int and 0 < start < end:
        try:
            fmt = lambda value: datetime.fromtimestamp(value, timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")
            return label + f" · Recorded work interval: {fmt(start)} to {fmt(end)}"
        except (ValueError, OSError, OverflowError):
            pass
    return label + " · Work interval: not recorded in this ledger entry"


def _review_job_time(message):
    if not re.match(r"(?:please\s+)?review\s+job\s+time\b", message, re.I):
        return None

    def reply(text):
        return dict(_preview_reply(text), private_contact_review=True)

    parsed = re.fullmatch(r"(?:please\s+)?review\s+job\s+time\s+((?:HQ-)?[0-9a-f]{32})[.!]?", message, re.I)
    if not parsed:
        return reply("Use: Review job time HQ-WORK-ID. Nothing changed.")
    if not storage_ready():
        return reply("Persistent HQ work storage is unavailable. Nothing changed.")
    ident = parsed[1].lower().removeprefix("hq-")
    try:
        _material_record(ident)
        snapshot = time_ledger_snapshot(ident)
    except (ValueError, LookupError) as exc:
        return reply(str(exc) + " Nothing changed.")
    entries = [row for row in snapshot["entries"] if row["voided_at"] is None][:20]
    lines = [f"Private time review — HQ-{ident} · revision {snapshot['revision']}"]
    for row in entries:
        lines.append(f"Entry ID {row['entry_id']} · {row['stage']} · {row['minutes']} min · internal hourly cost {_expense_cost_text(row['hourly_cost_pence'])} · {_saved_time_evidence(row)}")
    if not entries:
        lines.append("No active entries in this recent history window.")
    if snapshot["history_truncated"] or snapshot["entry_count"] > len(entries):
        lines.append("This is a limited recent list; use the native time ledger for more history.")
    lines.append(f"Correct job time HQ-{ident} entry ENTRY-ID: 45 min | corrected reason")
    lines.append(f"Correct job time HQ-{ident} entry ENTRY-ID: £25/h internal cost | corrected reason")
    lines.append(f"Native time ledger: /hq/work/{ident}/time. Nothing changed.")
    return reply("\n".join(lines))


def _propose_time_correction(message, sid):
    if not re.match(r"(?:please\s+)?correct\s+job\s+time\b", message, re.I):
        return None

    def reply(text, action=None):
        return dict(_preview_reply(text, action), private_contact_review=True)

    parsed = re.fullmatch(
        r"(?:please\s+)?correct\s+job\s+time\s+((?:HQ-)?[0-9a-f]{32})\s+entry\s+([0-9a-f]{32}):\s*"
        r"([0-9]{1,4}\s+min|£[0-9]{1,5}(?:\.[0-9]{1,2})?/h internal cost|unknown)\s*\|\s*"
        r"([^\x00-\x1f\x7f|]{1,160})", message, re.I)
    if not parsed or len(message) > 400:
        return reply("Use: Correct job time HQ-WORK-ID entry ENTRY-ID: 45 min | reason, or £25/h internal cost | reason. Explicit unknown clears only the rate. Nothing changed.")
    if not storage_ready():
        return reply("Persistent HQ work storage is unavailable. Nothing changed.")
    try:
        ident = parsed[1].lower().removeprefix("hq-")
        entry_id = parsed[2].lower()
        value, reason = parsed[3].lower(), parsed[4].strip()
        if not reason:
            raise ValueError("Enter a correction reason.")
        record = _material_record(ident)
        snapshot = time_ledger_snapshot(ident)
        if not snapshot["can_edit_time"] or snapshot["revision"] != record["revision"]:
            raise ValueError("The job changed. Request a fresh review.")
        entry = next((row for row in snapshot["entries"] if row["entry_id"] == entry_id and row["voided_at"] is None), None)
        if not entry:
            raise ValueError("No matching active time entry in recent job history. Review the native time ledger.")
        form = dict(operation_id=uuid.uuid4().hex, reason=reason)
        fields = dict(operation_id=form["operation_id"], minutes=str(entry["minutes"]),
                      stage=entry["stage"], note=entry["note"])
        old_rate = entry["hourly_cost_pence"]
        if value.endswith("min"):
            mode = "minutes"
            form["minutes"] = value.split()[0]
            fields["minutes"] = form["minutes"]
            fields["hourly_cost_pence"] = str(old_rate) if old_rate is not None else ""
        else:
            mode = "rate"
            form["hourly_cost_pounds"] = "" if value == "unknown" else value[1:].split("/")[0]
            fields["hourly_cost_pounds"] = form["hourly_cost_pounds"]
        validated = validate_time_payload(fields)
        minutes, rate = validated["minutes"], validated["hourly_cost_pence"]
        if mode == "minutes" and minutes >= entry["minutes"]:
            raise ValueError("Corrected minutes must be less than the saved entry. Additional work needs a separate reviewed entry.")
        if mode == "rate" and rate == old_rate:
            raise ValueError("Enter a changed internal hourly cost.")
        token = _signer().dumps(dict(kind=_TIME_CORRECTION_KIND, audience=_audience(sid),
            work_id=ident, entry_id=entry_id, revision=record["revision"], mode=mode, form=form))
    except (ValueError, LookupError) as exc:
        return reply(str(exc) + " Nothing changed.")

    def allocated(m, r):
        return _expense_cost_text((m*r + 30)//60 if r is not None else None)

    return reply(
        f"Job HQ-{ident} · {record['customer_name']} · {record['registration']}\n"
        f"Time entry ID {entry_id} · {entry['stage']}\n"
        f"{_saved_time_evidence(entry)}\n"
        f"Saved minutes: {entry['minutes']} → {minutes}\n"
        f"Internal hourly cost (not selling rate): {_expense_cost_text(old_rate)} → {_expense_cost_text(rate)}\n"
        f"Allocated labour cost: {allocated(entry['minutes'], old_rate)} → {allocated(minutes, rate)}\n"
        f"Correction reason: {reason}\n"
        "Confirm to correct only this saved entry. Original measured timer evidence and history are retained. "
        "No customer price, payment or booking changes.",
        dict(kind=_TIME_CORRECTION_KIND, token=token, work_id=ident))


def _apply_time_correction(review, actor):
    ident = review["work_id"]
    _material_record(ident)
    if review["mode"] == "minutes":
        correct = correct_work_time_minutes
    elif review["mode"] == "rate":
        correct = correct_work_time_rate
    else:
        raise ValueError("Invalid time correction review.")
    replacement = correct(ident, review["entry_id"], review["form"], review["revision"], actor)
    # The native operation journal can return a previously replaced ID; only
    # claim a successful current save if that replacement is still active.
    saved = time_ledger_snapshot(ident, saved_entry_id=replacement)["saved_entry"]
    if not saved or saved["operation_id"] != review["form"]["operation_id"]:
        raise StaleWorkRecordError("This time correction has since been reversed or corrected. Request a fresh review.")
    return dict(reply="Time correction saved to the existing ledger; original measured evidence and history retained. No customer price or payment changed.",
                actions_executed=1, action=_TIME_CORRECTION_KIND, work_id=ident)


def _review_job_materials(message):
    if not re.match(r"(?:please\s+)?review\s+job\s+materials\b", message, re.I):
        return None

    def reply(text):
        return dict(_preview_reply(text), private_contact_review=True)

    parsed = re.fullmatch(r"(?:please\s+)?review\s+job\s+materials\s+((?:HQ-)?[0-9a-f]{32})[.!]?", message, re.I)
    if not parsed:
        return reply("Use: Review job materials HQ-WORK-ID. Nothing changed.")
    if not storage_ready():
        return reply("Persistent HQ work storage is unavailable. Nothing changed.")
    ident = parsed[1].lower().removeprefix("hq-")
    try:
        _material_record(ident)
        snapshot = material_ledger_snapshot(ident)
    except (ValueError, LookupError) as exc:
        return reply(str(exc) + " Nothing changed.")
    entries = [row for row in snapshot["entries"] if row["voided_at"] is None][:20]
    lines = [f"Private material review — HQ-{ident} · revision {snapshot['revision']}"]
    for row in entries:
        quantity = Decimal(row["quantity_milli"]) / 1000
        lines.append(f"{row['entry_id']} · {row['material_name']} · {quantity:f} {row['unit']} · {_expense_cost_text(row['actual_cost_pence'])}")
    if not entries:
        lines.append("No active entries in this recent history window.")
    if snapshot["history_truncated"] or snapshot["entry_count"] > len(entries):
        lines.append("This is a limited recent list; use the native material ledger for more history.")
    lines.append(f"To review a cost correction: Correct job material HQ-{ident} entry ENTRY-ID: £3.25 | corrected evidence or reason")
    lines.append(f"Native material ledger: /hq/work/{ident}/materials. Nothing changed.")
    return reply("\n".join(lines))


def _propose_material_correction(message, sid):
    if not re.match(r"(?:please\s+)?correct\s+job\s+material\b", message, re.I):
        return None

    def reply(text, action=None):
        return dict(_preview_reply(text, action), private_contact_review=True)

    parsed = re.fullmatch(
        r"(?:please\s+)?correct\s+job\s+material\s+((?:HQ-)?[0-9a-f]{32})\s+entry\s+([0-9a-f]{32}):\s*"
        r"(£[0-9]{1,7}(?:\.[0-9]{1,2})?|unknown)\s*\|\s*([^\x00-\x1f\x7f|]{1,160})", message, re.I)
    if not parsed or len(message) > 400:
        return reply("Use: Correct job material HQ-WORK-ID entry ENTRY-ID: £3.25 | corrected evidence or reason. Use unknown only if cost is genuinely unknown. Nothing changed.")
    if not storage_ready():
        return reply("Persistent HQ work storage is unavailable. Nothing changed.")
    try:
        ident = parsed[1].lower().removeprefix("hq-")
        entry_id = parsed[2].lower()
        amount = "" if parsed[3].lower() == "unknown" else parsed[3][1:]
        reason = parsed[4].strip()
        if not reason:
            raise ValueError("Enter the corrected evidence or reason.")
        record = _material_record(ident)
        operation = uuid.uuid4().hex
        cost = validate_material_payload(dict(operation_id=operation, material_name="cost correction",
            quantity="1", unit="each", actual_cost_pounds=amount))["actual_cost_pence"]
        snapshot = material_ledger_snapshot(ident)
        if not snapshot["can_edit_materials"] or snapshot["revision"] != record["revision"]:
            raise ValueError("The job changed. Request a fresh review.")
        entry = next((row for row in snapshot["entries"] if row["entry_id"] == entry_id and row["voided_at"] is None), None)
        if not entry:
            raise ValueError("No matching active material in the recent job history. Review the native material ledger.")
        if entry["actual_cost_pence"] == cost:
            raise ValueError("Enter a changed cost.")
        form = dict(operation_id=operation, actual_cost_pounds=amount, reason=reason)
        token = _signer().dumps(dict(kind=_MATERIAL_CORRECTION_KIND, audience=_audience(sid),
            work_id=ident, entry_id=entry_id, revision=record["revision"], form=form))
    except (ValueError, LookupError) as exc:
        return reply(str(exc) + " Nothing changed.")
    quantity = Decimal(entry["quantity_milli"]) / 1000
    return reply(
        f"Job HQ-{ident} · {record['customer_name']} · {record['registration']}\n"
        f"Material {entry_id} · {entry['material_name']} · {quantity:f} {entry['unit']}\n"
        f"Allocated total cost: {_expense_cost_text(entry['actual_cost_pence'])} → {_expense_cost_text(cost)}\n"
        f"Original source: {entry['source_note'] or 'Not recorded'}\n"
        f"Correction evidence: {reason}\n"
        "Confirm to replace only this cost allocation while retaining original quantity, source and history. "
        "No stock movement, catalogue price, payment or customer price changes.",
        dict(kind=_MATERIAL_CORRECTION_KIND, token=token, work_id=ident))


def _apply_material_correction(review, actor):
    ident = review["work_id"]
    _material_record(ident)
    correct_work_material_cost(ident, review["entry_id"], review["form"], review["revision"], actor)
    return dict(reply="Material cost correction saved to the existing ledger; original quantity and history retained. No stock movement or customer price changed.",
                actions_executed=1, action=_MATERIAL_CORRECTION_KIND, work_id=ident)


def _propose_expense(message, sid):
    if not _EXPENSE_COMMAND.match(message):
        return None

    def reply(text, action=None):
        return dict(_preview_reply(text, action), private_contact_review=True)

    parsed = _EXPENSE_PATTERN.fullmatch(message)
    if not parsed or len(message) > 400:
        return reply("Use: Record job expense HQ-WORK-ID: disposal | £12.50 | Waste disposal | Owner-reviewed source reference. Use an exact job, supported category (overhead, subcontractor, transport, disposal, other), known allocated amount, description and evidence note. Nothing changed.")
    if not storage_ready():
        return reply("Persistent HQ work storage is unavailable. Nothing changed.")
    try:
        target, category, amount, description, note = parsed.groups()
        ident = target.lower().removeprefix("hq-")
        record = _material_record(ident)
        form = dict(operation_id=uuid.uuid4().hex, expense_type=category.lower(),
                    allocated_cost_pounds=amount, description=description, source_note=note)
        fields = validate_expense_payload(form)
        if not fields["source_note"]:
            raise ValueError("Enter an owner-reviewed source reference or allocation basis.")
        snapshot = expense_ledger_snapshot(ident)
        if not snapshot["can_edit_expenses"] or snapshot["revision"] != record["revision"]:
            raise ValueError("The job changed. Request a fresh review.")
        # Inspect all active lines, not the limited recent history list.
        with closing(connect()) as db, db:
            duplicate = db.execute("""SELECT 1 FROM hq_work_expense_entries
                WHERE work_id=? AND voided_at IS NULL AND expense_type=?
                AND allocated_cost_pence=? AND lower(description)=lower(?) LIMIT 1""",
                (ident, fields["expense_type"], fields["allocated_cost_pence"], fields["description"])).fetchone()
        if duplicate:
            raise ValueError("A matching allocated expense is already recorded. Review the native expense ledger before recording another.")
        token = _signer().dumps(dict(kind=_EXPENSE_KIND, audience=_audience(sid),
            work_id=ident, revision=record["revision"], form=form))
    except (ValueError, LookupError) as exc:
        return reply(str(exc) + " Nothing changed.")
    return reply(
        f'Job HQ-{ident} · {record["customer_name"]} · {record["registration"]}\n'
        f'{EXPENSE_TYPES[fields["expense_type"]]}: {fields["description"]} · {_format(Decimal(fields["allocated_cost_pence"])/100)}\n'
        f'Owner-entered source: {fields["source_note"]}\n'
        'Confirm only if this is an actual job-specific allocation not already included in other costs. '
        'This is a private job cost entry, not verification of an invoice or payment, a bank transaction, or a customer price change.',
        dict(kind=_EXPENSE_KIND, token=token, work_id=ident))


def _apply_expense(review, actor):
    ident = review["work_id"]
    _material_record(ident)
    fields = validate_expense_payload(review["form"])
    entry = append_work_expense(ident, review["form"], review["revision"], actor)
    with closing(connect()) as db, db:
        active = db.execute("""SELECT expense_type,description,allocated_cost_pence,source_note
            FROM hq_work_expense_entries WHERE work_id=? AND entry_id=? AND voided_at IS NULL""",
            (ident, entry)).fetchone()
    if not active or any(active[key] != fields[key] for key in
                         ("expense_type", "description", "allocated_cost_pence", "source_note")):
        raise ValueError("That reviewed expense is no longer active or has been corrected. Review the native expense ledger.")
    return dict(reply="Allocated job expense saved to the existing expense ledger. No payment, bank movement or customer price changed.",
                actions_executed=1, action=_EXPENSE_KIND, work_id=ident)


def _propose_material(message, sid):
    if not _MATERIAL_COMMAND.match(message):
        return None
    direct = _DIRECT_MATERIAL_PATTERN.fullmatch(message)
    parsed = direct or _MATERIAL_PATTERN.fullmatch(message)
    if not parsed or len(message) > 350:
        return _preview_reply("Use: Record measured material HQ-WORK-ID: 150 ml of EXACT SAVED PRODUCT NAME. "
            "For a measured mix with an explicit total cost, append | actual cost £2.97 | source MIX REFERENCE. Nothing changed.")
    if not storage_ready():
        return _preview_reply("Persistent HQ material storage is unavailable. Nothing changed.")
    try:
        target, used, unit, name = parsed.groups()[:4]
        name = name.strip()
        ident = target.lower().removeprefix("hq-")
        record = _material_record(ident)
        used = number(used, 3, 1000000, True)
        unit = unit.lower()
        if unit == "each" and Decimal(used) != Decimal(used).to_integral_value():
            raise ValueError("Item counts must be whole numbers.")
        actor = session.get("google_sub")
        if direct:
            cost, source = direct.groups()[4:]
            if not source.strip():
                raise ValueError("Enter the actual cost source or mixing reference.")
            calculation = preview_material(ident, dict(entry_method="direct", direct_name=name,
                direct_unit=unit, direct_cost=cost, direct_source=source.strip(), used=used), actor)
            if calculation["revision"] != record["revision"]:
                raise ValueError("The job changed. Ask again for a fresh review.")
        else:
            # Exact saved catalogue name; no model, estimates, conversion or new product.
            with closing(connect()) as db, db:
                material_tables(db)
                item = db.execute(
                    "SELECT id,name,unit,revision FROM hq_material_cost_products WHERE name_key=?",
                    (name.casefold(),)).fetchone()
            if item is None:
                raise ValueError("Use the exact saved product name from the job material calculator.")
            if unit != item["unit"]:
                raise ValueError("The measurement unit does not match the saved product.")
            calculation = preview_material(ident, dict(product=item["id"], used=used), actor)
            if (calculation["revision"] != record["revision"] or calculation["product_revision"] != item["revision"]
                    or calculation["unit"] != unit or calculation["name"] != item["name"]):
                raise ValueError("The job or product changed. Ask again for a fresh review.")
        # A new chat request repeating existing usage is not a retry of the original review.
        # Fail closed for identical active quantity/name/unit; genuine repeated applications
        # can be reviewed explicitly in the existing job material editor.
        with closing(connect()) as db, db:
            duplicate = db.execute("""SELECT 1 FROM hq_work_material_entries
                WHERE work_id=? AND voided_at IS NULL AND lower(material_name)=lower(?)
                AND unit=? AND quantity_milli=? LIMIT 1""",
                (ident, calculation["name"], unit, int(Decimal(used) * 1000))).fetchone()
        if duplicate:
            raise ValueError("Matching measured usage is already recorded. Review the job ledger before adding another identical entry.")
        token = _signer().dumps(dict(kind=_MATERIAL_KIND, audience=_audience(sid), calculation=calculation))
        if len(token) > 3800:
            raise ValueError("This review is too large. Use the job material calculator.")
    except (ValueError, LookupError) as exc:
        return _preview_reply(str(exc) + " Nothing changed.")
    return _preview_reply(
        f'Job · {record["customer_name"]} · {record["make"]} {record["model"]} {record["registration"]}\n'
        f'HQ-{ident}\nMeasured usage: {calculation["used"]} {unit} of {calculation["name"]}\n'
        f'Allocated material cost: {_format(Decimal(calculation["cost_pence"]) / 100)}\n'
        + (f'Owner-entered total, not unit price. Source: {calculation["source_note"]}\n' if direct else '')
        + 'Confirm only if this quantity was actually used and is not already recorded. '
        'This adds one job cost entry, not a stock deduction, cash payment or customer charge. '
        'The actual usage date can be reviewed separately in Finance.',
        dict(kind=_MATERIAL_KIND, token=token, work_id=ident))


def _propose_material_batch(message, sid):
    if not re.match(r"(?:please\s+)?record\s+measured\s+materials\b", message, re.I):
        return None
    match = re.fullmatch(r"(?:please\s+)?record\s+measured\s+materials\s+((?:HQ-)?[0-9a-f]{32}):\s*(.+)", message, re.I | re.S)
    usage = ("Use: Record measured materials HQ-WORK-ID: 150 ml of EXACT SAVED PRODUCT; "
             "100 ml of MIX NAME | actual cost £2.97 | source MIX REFERENCE. "
             "Separate two to four measured lines with semicolons. Nothing changed.")
    if not match or len(message)>1200:
        return _preview_reply(usage)
    target, lines = match.groups()
    parts = [line.strip() for line in lines.split(";")]
    if not 2<=len(parts)<=4 or not all(parts):
        return _preview_reply(usage)
    calculations = []
    keys = set()
    for part in parts:
        # Reuse the exact single-line review and its native calculation/duplicate guards.
        proposed = _propose_material(f"Record measured material {target}: {part}", sid)
        if not proposed or "action" not in proposed:
            return _preview_reply("Batch not prepared. " + (proposed["reply"] if proposed else usage))
        calculation = _signer().loads(proposed["action"]["token"])["calculation"]
        key = (calculation["name"].casefold(), calculation["unit"],
               int(Decimal(calculation["used"])*1000))
        if key in keys:
            return _preview_reply("Duplicate measured usage in this review. Nothing changed.")
        keys.add(key)
        if calculations and calculation["revision"] != calculations[0]["revision"]:
            return _preview_reply("The job changed during review. Ask again. Nothing changed.")
        calculations.append(calculation)
    ident = calculations[0]["work_id"]
    try:
        record = _material_record(ident)
        if record["revision"] != calculations[0]["revision"]:
            raise ValueError("The job changed during review. Ask again.")
        token = _signer().dumps(dict(kind=_MATERIAL_KIND, audience=_audience(sid), calculations=calculations))
        if len(token)>3800:
            raise ValueError("This review is too large. Split into smaller groups.")
    except (ValueError, LookupError) as exc:
        return _preview_reply(str(exc)+" Nothing changed.")
    lines = [f'Job HQ-{ident} · {record["customer_name"]} · {record["registration"]}']
    for data in calculations:
        basis = data.get("source_note", "Saved pack cost; measured consumption")
        lines.append(f'{data["used"]} {data["unit"]} of {data["name"]} · '
                     f'{_format(Decimal(data["cost_pence"])/100)} · {basis}')
    total = sum(data["cost_pence"] for data in calculations)
    lines.append(f'Combined allocated material cost: {_format(Decimal(total)/100)}')
    lines.append("Confirm only if every quantity was actually used and not already recorded. "
                 "All lines save together or none do. No stock deduction, payment or customer charge.")
    return _preview_reply("\n".join(lines), dict(kind=_MATERIAL_KIND, token=token, work_id=ident))


def _apply_material(review, actor):
    if "calculations" in review:
        calculations = review["calculations"]
        ident = calculations[0]["work_id"]
        _material_record(ident)
        entries = post_reviewed_batch(calculations, actor)
        return dict(reply=f"{len(entries)} measured materials saved together to the job ledger. No stock, payment or customer charge changed.",
                    actions_executed=1, action=_MATERIAL_KIND, work_id=ident)
    calculation = review["calculation"]
    ident = calculation["work_id"]
    _material_record(ident)
    entry = post_material(calculation, actor)
    # A repeated confirmation of a reversed allocation must not imply it is still active.
    with closing(connect()) as db, db:
        active = db.execute("""SELECT 1 FROM hq_work_material_entries
            WHERE work_id=? AND entry_id=? AND voided_at IS NULL""", (ident, entry)).fetchone()
    if not active:
        raise ValueError("That material entry is no longer active. Review the job material ledger.")
    return dict(reply="Measured material usage saved to the job ledger. No stock, payment or customer charge changed.",
                actions_executed=1, action=_MATERIAL_KIND)


def _propose_timer(message, sid):
    if not _TIMER_COMMAND.match(message):
        return None
    parsed = _TIMER_PATTERN.fullmatch(message)
    if not parsed:
        return _preview_reply("Use: Review finished timer HQ-WORK-ID: repair. Optionally append | £25/h internal cost (not selling rate). Activities: " + ", ".join(WORK_STAGES) + ". Nothing changed.")
    if not storage_ready():
        return _preview_reply("Persistent HQ time storage is unavailable. Nothing changed.")
    try:
        target, stage, rate = parsed.groups()
        ident = target.lower().removeprefix("hq-")
        record = _material_record(ident)
        timer = timer_snapshot(ident)
        if not timer or timer["state"] != "review":
            raise ValueError("No finished timer awaiting review. Finish the timer in the job card first.")
        minutes = timer["active_seconds"] // 60
        form = dict(operation_id=timer["id"], minutes=str(minutes), stage=stage.lower(), note="", hourly_cost_pounds=rate or "")
        fields = validate_time_payload(form)
        cost_rate = fields["hourly_cost_pence"]
        rate_summary = ("Internal hourly cost remains unknown, not zero. Review or correct the rate in the job time ledger. "
                        if cost_rate is None else
                        f"Owner-entered internal hourly cost: {_format(Decimal(cost_rate)/100)}/h; "
                        f"allocated labour cost: {_format(Decimal((minutes * cost_rate + 30)//60)/100)}. "
                        "Confirm this is the actual internal cost, not the customer selling rate. ")
        token = _signer().dumps(dict(kind=_TIMER_KIND, audience=_audience(sid),
            work_id=ident, revision=record["revision"], form=form))
    except (ValueError, LookupError) as exc:
        return _preview_reply(str(exc) + " Nothing changed.")
    return _preview_reply(
        f'Job · {record["customer_name"]} · {record["make"]} {record["model"]} {record["registration"]}\n'
        f'HQ-{ident}\nFinished timer: {timer["active_seconds"]} active seconds; {timer["break_seconds"]} break seconds.\n'
        f'Save {minutes} whole minutes to {WORK_STAGES[form["stage"]]} (breaks excluded).\n' +
        rate_summary +
        'Confirm only if this is the actual work. No price, booking or payment will change.',
        dict(kind=_TIMER_KIND, token=token, work_id=ident))


def _apply_timer(review, actor):
    ident = review["work_id"]
    _material_record(ident)
    # Native time ledger atomically verifies the reviewed timer session and exact
    # measured minutes, job revision, active state and operation replay. No new timer.
    append_work_time(ident, review["form"], review["revision"], actor)
    rate = validate_time_payload(review["form"])["hourly_cost_pence"]
    summary = ("Internal hourly cost remains unknown" if rate is None else
               f"Owner-entered internal hourly cost {_format(Decimal(rate)/100)}/h recorded")
    return dict(reply=f"Finished timer saved to actual job time. {summary}; no price, booking or payment changed.",
                actions_executed=1, action=_TIMER_KIND)



def _propose_earlier_time(message, sid):
    if not _EARLIER_COMMAND.match(message):
        return None

    def reply(text, action=None):
        return dict(_preview_reply(text, action), private_contact_review=True)

    parsed = _EARLIER_PATTERN.fullmatch(message)
    if not parsed:
        return reply("Use: Record earlier time HQ-WORK-ID: 2026-11-26T16:55+00:00 | 2026-11-26T18:00+00:00 | 60 min | repair | £25/h internal cost | nonoverlap. Use explicit dated offsets, actual minutes excluding breaks and previously saved work, or unknown for the rate. Nothing changed.")
    if not storage_ready():
        return reply("Persistent HQ time storage is unavailable. Nothing changed.")
    try:
        target, start, end, minutes, stage, rate = parsed.groups()
        ident = target.lower().removeprefix("hq-")
        record = _material_record(ident)
        form = dict(operation_id=uuid.uuid4().hex, minutes=minutes, stage=stage.lower(),
                    note="", hourly_cost_pounds="" if rate.lower() == "unknown" else rate[1:rate.index("/")],
                    earlier_start=start, earlier_end=end, earlier_confirm="yes")
        fields = validate_time_payload(form)
        cost_rate = fields["hourly_cost_pence"]
        rate_summary = ("Internal hourly cost unknown, not zero." if cost_rate is None else
                        f"Internal rate {_format(Decimal(cost_rate)/100)}/h; "
                        f"allocated labour cost {_format(Decimal((fields['minutes'] * cost_rate + 30)//60)/100)}.")
        token = _signer().dumps(dict(kind=_EARLIER_KIND, audience=_audience(sid),
            work_id=ident, revision=record["revision"], form=form))
    except (ValueError, LookupError) as exc:
        return reply(str(exc) + " Nothing changed.")
    return reply(
        f'Job HQ-{ident} · {record["customer_name"]} · {record["registration"]}\n'
        f'Earlier session: {start} to {end}; {minutes} actual minutes · {WORK_STAGES[form["stage"]]}.\n'
        + rate_summary + "\nConfirm only if breaks and all previously saved labour are excluded, "
        "including manual entries without recorded intervals. HQ checks recorded interval and timer overlaps at save. "
        "No selling price, payment or booking changes.",
        dict(kind=_EARLIER_KIND, token=token, work_id=ident))


def _apply_earlier_time(review, actor):
    ident = review["work_id"]
    _material_record(ident)
    append_work_time(ident, review["form"], review["revision"], actor)
    return dict(reply="Earlier work saved to the existing actual job time ledger. No price, payment or booking changed.",
                actions_executed=1, action=_EARLIER_KIND, work_id=ident)


def _propose_stage(message, sid):
    if not _STAGE_COMMAND.match(message):
        return None
    parsed = _STAGE_PATTERN.fullmatch(message)
    if not parsed:
        return _preview_reply("Use: Record work stage HQ-WORK-ID: paint. Stages: " + ", ".join(WORK_STAGES) + ". Nothing changed.")
    if not storage_ready():
        return _preview_reply("Persistent HQ work storage is unavailable. Nothing changed.")
    try:
        target, stage = parsed.groups()
        ident = target.lower().removeprefix("hq-")
        stage = stage.lower()
        record = _material_record(ident)
        if stage not in WORK_STAGES:
            raise ValueError("Select a supported internal work stage.")
        progress = work_progress_snapshot(ident)
        if not progress["can_record_progress"] or progress["revision"] != record["revision"]:
            raise ValueError("The job changed. Ask again for a fresh review.")
        previous = progress["current_stage"]
        if previous == stage:
            return _preview_reply("That work stage is already recorded. Nothing changed.")
        token = _signer().dumps(dict(kind=_STAGE_KIND, audience=_audience(sid),
            work_id=ident, revision=record["revision"], stage=stage))
    except (ValueError, LookupError) as exc:
        return _preview_reply(str(exc) + " Nothing changed.")
    return _preview_reply(
        f'Job · {record["customer_name"]} · {record["make"]} {record["model"]} {record["registration"]}\n'
        f'HQ-{ident}\nCurrent stage: {WORK_STAGES.get(previous, "(not recorded)")}\n'
        f'Proposed internal stage: {WORK_STAGES[stage]}\n'
        'Confirm only if this stage reflects actual work. This does not complete the job, '
        'change its status, record time or costs, notify a customer, book collection or record payment.',
        dict(kind=_STAGE_KIND, token=token, work_id=ident))


def _apply_stage(review, actor):
    ident = review["work_id"]
    _material_record(ident)
    record_work_progress(ident, review["stage"], review["revision"], actor, strict_review=True)
    return dict(reply="Internal work stage recorded. No job status, price, booking, notification or payment changed.",
                actions_executed=1, action=_STAGE_KIND)


def _propose_completion(message, sid):
    """Private owner review of the internal status transition, never handover/payment."""
    if not re.match(r"(?:please\s+)?(?:review\s+job\s+completion|complete\s+job)\b", message, re.I):
        return None

    def reply(text, action=None):
        return dict(_preview_reply(text, action), private_contact_review=True)

    parsed = re.fullmatch(r"(?:please\s+)?(?:review\s+job\s+completion|complete\s+job)\s+((?:HQ-)?[0-9a-f]{32})[.!]?", message, re.I)
    if not parsed:
        return reply("Use: Review job completion HQ-WORK-ID. Nothing changed.")
    if not storage_ready():
        return reply("Persistent HQ work storage is unavailable. Nothing changed.")
    ident = parsed[1].lower().removeprefix("hq-")
    from hq_work_cost_overview import cost_overview_snapshot
    try:
        record = native_work_record(ident)
        with connect() as db:
            _schema(db)
            guard = private_job_completion_guard(db, ident)
            if guard["status"] != "in_progress":
                raise ValueError("Only in-progress jobs can be completed here.")
            if guard["revision"] != record["revision"]:
                raise StaleWorkRecordError("The job changed. Ask again for a fresh review.")
        costs = cost_overview_snapshot(ident)
        if costs["revision"] != record["revision"]:
            raise StaleWorkRecordError("The job changed. Ask again for a fresh review.")
        actual = costs["actual_time_costs"]
        if actual["open_timer_state"]:
            raise ValueError("Finish and save or correct the open job timer before closing this job.")
        token = _signer().dumps(dict(kind=_COMPLETION_KIND, audience=_audience(sid),
            work_id=ident, revision=record["revision"]))
    except (ValueError, LookupError) as exc:
        return reply(str(exc) + " Nothing changed.")
    lines = [
        f'Private completion review — HQ-{ident} · revision {record["revision"]}',
        f'{record["customer_name"]} · {record["make"]} {record["model"]} {record["registration"]}',
        'Recorded stage: Ready for collection (internal only)',
        'Proposed job status: In progress → Completed',
        'Approved customer price: ' + _expense_cost_text(record["price_pence"]),
        'Saved working time: ' + (str(actual["saved_minutes"]) + " min" if actual["saved_minutes"] is not None else "Not recorded"),
        'Recorded combined costs: ' + _expense_cost_text(actual["recorded_cost_pence"]),
        'No open timer in the reviewed snapshot.',
        'Missing costs are not zero. Confirm only if the actual work is finished. This does not establish physical handover, payment, invoicing, final profit, collection booking or customer notification.',
        f'Native cost review: /hq/work/{ident}/costs',
    ]
    return reply("\n".join(lines), dict(kind=_COMPLETION_KIND, token=token, work_id=ident))


def _apply_completion(review):
    change_work_status(review["work_id"], "completed", review["revision"],
                       assistant_completion_review=True)
    return dict(reply="Internal job status completed. No physical handover, price, payment, invoice, booking or notification recorded.",
                actions_executed=1, action=_COMPLETION_KIND)


def _propose_handover(message, sid):
    if not re.match(r"(?:please\s+)?(?:record|retract)\s+physical\s+handover\b", message, re.I):
        return None

    def reply(text, action=None):
        return dict(_preview_reply(text, action), private_contact_review=True)

    parsed = re.fullmatch(r"(?:please\s+)?(record|retract)\s+physical\s+handover\s+((?:HQ-)?[0-9a-f]{32})[.!]?", message, re.I)
    if not parsed:
        return reply("Use: Record physical handover HQ-WORK-ID or Retract physical handover HQ-WORK-ID. Nothing changed.")
    if not storage_ready():
        return reply("Persistent HQ work storage is unavailable. Nothing changed.")
    ident = parsed[2].lower().removeprefix("hq-")
    attested = parsed[1].lower() == "record"
    try:
        record = native_work_record(ident)
        with connect() as db:
            _schema(db)
            guard = private_handover_guard(db, ident)
            if guard["revision"] != record["revision"]:
                raise StaleWorkRecordError("The job changed. Ask again for a fresh review.")
            prior = private_handover_evidence(db, ident)
            if bool(prior and prior["attested"]) == attested:
                raise ValueError("The requested handover state is already recorded or no attestation exists.")
        token = _signer().dumps(dict(kind=_HANDOVER_KIND, audience=_audience(sid),
            work_id=ident, revision=record["revision"], operation_id=uuid.uuid4().hex, attested=attested))
    except (ValueError, LookupError) as exc:
        return reply(str(exc) + " Nothing changed.")
    lines = [
        f'Private physical handover review — HQ-{ident} · revision {record["revision"]}',
        f'{record["customer_name"]} · {record["make"]} {record["model"]} {record["registration"]}',
        'Proposed: ' + ('Record owner attestation of actual vehicle handover.' if attested else
            'Retract erroneous handover attestation; original evidence remains. This is not a vehicle return.'),
        'Confirm only if accurate. Saved time is the attestation posting time, not the actual collection time.',
        'No change to job status, agreed price, invoices, payment, bookings or customer notifications.',
    ]
    return reply("\n".join(lines), dict(kind=_HANDOVER_KIND, token=token, work_id=ident))


def _apply_handover(review):
    record_private_handover(review["work_id"], review["revision"], review["operation_id"], review["attested"])
    return dict(reply=("Physical handover attestation recorded." if review["attested"] else
                       "Physical handover attestation retracted; original evidence retained.") +
                " No price, payment, invoice, booking or notification changed.",
                actions_executed=1, action=_HANDOVER_KIND)


def _propose_create(message, sid):
    if not _CREATE_COMMAND.match(message):
        return None
    parsed = _CREATE_PATTERN.fullmatch(message)
    if not parsed or len(message) > 350:
        return _preview_reply("Use: Create draft job for REGISTRATION: EXACT SERVICE | trade | work description. Nothing changed.")
    if not storage_ready():
        return _preview_reply("Persistent HQ work storage is unavailable. Nothing changed.")
    try:
        kind, target, service, tier, notes = parsed.groups()
        notes = notes.strip()
        if not notes or any(ord(c) < 32 for c in notes):
            raise ValueError("Enter a non-empty work description.")
        form, identity, reviewed = review_assistant_draft(target.strip(), dict(
            operation_id=uuid.uuid4().hex, kind=kind.lower(), service=service.strip(),
            customer_tier=tier.lower(), notes=notes))
        token = _signer().dumps(dict(kind=_CREATE_KIND, audience=_audience(sid),
            form=form, reviewed=reviewed))
        if len(token) > 3800:
            raise ValueError("This review is too large. Use the native new-work form.")
    except (ValueError, LookupError) as exc:
        return _preview_reply(str(exc) + " Nothing changed.")
    return _preview_reply(
        f'New private {form["kind"]} draft for {identity["customer_name"]} · '
        f'{identity["make"]} {identity["model"]} {identity["registration"]}\n'
        f'Existing vehicle: {identity["vehicle_id"]}\nService: {form["service"]}\n'
        f'Tier: {form["customer_tier"]}\nDescription: {form["notes"]}\n'
        'Confirm to create one unpriced draft using this existing customer and vehicle. '
        'No new contact, booking, price, customer notification or payment.',
        dict(kind=_CREATE_KIND, token=token))


def _apply_create(review):
    form = review["form"]
    ident = create_native_work(form, assistant_vehicle_review=review["reviewed"])
    record = native_work_record(ident)
    if (record["status"] != "draft" or record["is_archived"] or record.get("historical_job_ref")
            or record["price_pence"] is not None
            or any(record[key] != form[key] for key in (
                "kind", "customer_id", "vehicle_id", "service", "customer_tier", "notes"))):
        raise StaleWorkRecordError("The created draft has changed. Open Jobs to review it.")
    return dict(reply=f'Private {form["kind"]} draft HQ-{ident} saved. No price, booking or payment.',
                actions_executed=1, action=_CREATE_KIND, work_id=ident)


def _plan_record(ident):
    record = native_work_record(ident)
    if (record["status"] not in ("draft", "ready_for_review") or record["is_archived"]
            or record.get("historical_job_ref")):
        raise ValueError("Only active non-historical native drafts can have estimates changed.")
    return record


def _plan_display(fields):
    def money(key):
        value = fields[key]
        return "Not set" if value is None else _format(Decimal(value) / 100)
    minutes = fields["planned_minutes"]
    stages = json.loads(fields["planned_stage_json"]) if fields["planned_stage_json"] else {}
    detail = (" (" + ", ".join(f"{label}: {stages[key]} min" for key, label in PLAN_STAGES.items()) + ")") if stages else ""
    return ("Labour: " + ("Not set" if minutes is None else f"{minutes} minutes") + detail
            + "; estimated materials: " + money("planned_material_pence")
            + "; labour selling rate/hour: " + money("planned_sale_rate_pence"))


def _propose_plan(message, sid):
    if not _PLAN_COMMAND.match(message):
        return None
    parsed = _PLAN_PATTERN.fullmatch(message)
    detailed = _PLAN_STAGE_PATTERN.fullmatch(message)
    if not parsed and not detailed:
        return _preview_reply("Use: Set draft estimate HQ-WORK-ID: 390 min | £54 materials | £70/h. "
            "For detailed whole-minute estimates: Set draft estimate HQ-WORK-ID: prep=60 | repair=120 | colour=30 | "
            "priming=30 | paint=45 | finishing=30 | reassembly=15 | blending=0 | £54 materials | £70/h | nonoverlap. "
            "Include all stages and only non-overlapping labour and combined materials. Nothing changed.")
    if not storage_ready():
        return _preview_reply("Persistent HQ work storage is unavailable. Nothing changed.")
    try:
        if detailed:
            target, *values, materials, rate = detailed.groups()
            form = dict(stage_mode="detailed", nonoverlap="yes", planned_material=materials, planned_sale_rate=rate)
            form.update({"stage_" + key: value for key, value in zip(PLAN_STAGES, values)})
        else:
            target, minutes, materials, rate = parsed.groups()
            form = dict(planned_minutes=minutes, planned_material=materials, planned_sale_rate=rate)
        ident = target.lower().removeprefix("hq-")
        record = _plan_record(ident)
        fields = workshop_plan_for_record(form, record)
        old = {key: record[key] for key in fields}
        if old == fields:
            return _preview_reply("That estimate is already saved. Nothing changed.")
        token = _signer().dumps(dict(kind=_PLAN_KIND, audience=_audience(sid),
            work_id=ident, revision=record["revision"], form=form))
    except (ValueError, LookupError) as exc:
        return _preview_reply(str(exc) + " Nothing changed.")
    return _preview_reply(
        f'Estimate for HQ-{ident} · {record["customer_name"]} · {record["registration"]}\n'
        f'Current: {_plan_display(old)}\nProposed: {_plan_display(fields)}\n'
        'These are owner-entered estimates, not measured time, actual costs or an agreed price. '
        'The selling rate is not an internal labour cost or a verified safe floor. '
        'Confirm to save the workshop plan only; review overhead and pricing in the native draft.',
        dict(kind=_PLAN_KIND, token=token, work_id=ident))


def _apply_plan(review):
    ident = review["work_id"]
    _plan_record(ident)
    save_workshop_plan(ident, review["form"], review["revision"], assistant_review=True)
    return dict(reply="Draft workshop estimate saved. Actual costs, proposed price, status and customer commitments unchanged.",
                actions_executed=1, action=_PLAN_KIND, work_id=ident)


def _propose_vehicle(message, sid):
    if not _VEHICLE_COMMAND.match(message):
        return None

    def reply(text, action=None):
        return dict(_preview_reply(text, action), private_contact_review=True)

    parsed = _VEHICLE_PATTERN.fullmatch(message)
    if not parsed or any(ord(c) < 32 for c in message):
        return reply("Use: Create vehicle for CUSTOMER-ID: MAKE | MODEL | YEAR | REGISTRATION. Copy the exact customer ID from their HQ profile; leave year blank if unknown. Nothing changed.")
    if not storage_ready():
        return reply("Persistent HQ customer storage is unavailable. Nothing changed.")
    try:
        customer_id, make, model, year, registration = (v.strip() for v in parsed.groups())
        customer_id = customer_id.lower()
        form, name, fingerprint = review_standalone_vehicle(customer_id, dict(
            make=make, model=model, model_year=year, registration=registration,
            operation_id=uuid.uuid4().hex))
        token = _signer().dumps(dict(kind=_VEHICLE_KIND, audience=_audience(sid),
                                     customer_id=customer_id, form=form,
                                     customer_fingerprint=fingerprint))
        if len(token) > 3800:
            raise ValueError("This review is too large. Use the native vehicle form.")
    except (ValueError, LookupError) as exc:
        return reply(str(exc) + " Nothing changed.")
    return reply(
        f'Existing customer: {name} (HQ ID {customer_id})\n'
        f'New vehicle: {form["make"]} {form["model"]}\n'
        f'Year: {form["model_year"] or "(not supplied)"}\n'
        f'Registration: {form["registration"]}\n'
        'Confirm to create one private vehicle. No job, account, booking or message will be created.',
        dict(kind=_VEHICLE_KIND, token=token))


def _apply_vehicle(review, actor):
    try:
        ident = create_standalone_vehicle(review["customer_id"], review["form"], actor,
                                          assistant_customer_fingerprint=review["customer_fingerprint"])
    except VehicleCreationConflict as exc:
        raise StaleWorkRecordError("This vehicle review changed. Request a fresh review.") from exc
    return dict(reply="Private vehicle saved. No job, booking or message created.",
                actions_executed=1, action=_VEHICLE_KIND, vehicle_id=ident,
                customer_id=review["customer_id"])


def _propose_contact(message, sid):
    if not _CONTACT_COMMAND.match(message):
        return None

    def reply(text, action=None):
        return dict(_preview_reply(text, action), private_contact_review=True)

    parsed = _CONTACT_PATTERN.fullmatch(message)
    if not parsed or any(ord(c) < 32 for c in message):
        return reply("Use: Create customer: NAME | EMAIL | PHONE. Leave one contact field blank if unknown. Nothing changed.")
    if not storage_ready():
        return reply("Persistent HQ customer storage is unavailable. Nothing changed.")
    try:
        name, email, phone = (value.strip() for value in parsed.groups())
        form = review_standalone_customer(dict(name=name, email=email, phone=phone,
                                              operation_id=uuid.uuid4().hex))
        token = _signer().dumps(dict(kind=_CONTACT_KIND, audience=_audience(sid), form=form))
        if len(token) > 3800:
            raise ValueError("This review is too large. Use the native customer form.")
    except (ValueError, LookupError) as exc:
        return reply(str(exc) + " Nothing changed.")
    return reply(
        f'New private HQ customer: {form["name"]}\n'
        f'Email: {form["email"] or "(not supplied)"}\n'
        f'Telephone: {form["phone"] or "(not supplied)"}\n'
        'Confirm to create a standalone internal contact. No customer account, vehicle, job, '
        'historical linkage, booking or message will be created.',
        dict(kind=_CONTACT_KIND, token=token))


def _apply_contact(review, actor):
    try:
        ident = create_standalone_customer(review["form"], actor)
    except CustomerCreationConflict as exc:
        raise StaleWorkRecordError("This contact submission changed. Request a fresh review.") from exc
    return dict(reply="Private customer saved. No account, job, booking or message created.",
                actions_executed=1, action=_CONTACT_KIND, customer_id=ident)


_PRICE_COMMAND = re.compile(r"(?:please\s+)?review\s+price\b", re.I)
_PRICE_PATTERN = re.compile(r"(?:please\s+)?review\s+price\s+((?:HQ-)?[0-9a-f]{32}):\s*(.+)", re.I)
_PRICE_EXAMPLE = ("Use: Review price HQ-WORK-ID: hours=6.5 | materials=54 | other=0 | monthly=6100 | "
                  "growth=0 | debt=0 | drawings=0 | capacity=100 | rate=70 | offer=550 | reviewed. "
                  "Example values only. Enter reviewed totals and non-overlapping commitments; zero only if known. "
                  "All amounts are pounds, capacity is monthly billable hours. To use the saved workshop estimate, "
                  "replace hours, materials and rate with plan=saved (all other inputs still required). "
                  "Append | prepare draft offer after reviewed to request a private draft-price review from a saved plan. "
                  "Alternatively use the native Price & negotiation screen.")


def _propose_price(message, sid):
    if not _PRICE_COMMAND.match(message):
        return None

    def reply(text, action=None):
        # Financial assumptions are private, like local customer intake.
        return dict(_preview_reply(text, action), private_contact_review=True)

    parsed = _PRICE_PATTERN.fullmatch(message)
    if not parsed or len(message) > 500:
        return reply(_PRICE_EXAMPLE)
    if not storage_ready():
        return reply("Persistent HQ work storage is unavailable. Nothing changed.")
    # Import lazily: the native price-room blueprint also imports native_work.
    from hq_job_price_room import FIELDS, calculate_for_work
    from hq_work_cost_overview import cost_overview_snapshot
    try:
        target, raw = parsed.groups()
        ident = target.lower().removeprefix("hq-")
        parts = [part.strip() for part in raw.split("|")]
        prepare_offer = parts[-1].lower().rstrip(".") == "prepare draft offer"
        if prepare_offer:
            parts.pop()
        if not parts or parts[-1].lower().rstrip(".") != "reviewed":
            return reply(_PRICE_EXAMPLE)
        values = {}
        use_saved = False
        for part in parts[:-1]:
            if part.lower() == "plan=saved":
                if use_saved:
                    return reply(_PRICE_EXAMPLE)
                use_saved = True
                continue
            match = re.fullmatch(r"([a-z]+)\s*=\s*([0-9]{1,8}(?:\.[0-9]{1,6})?)", part)
            if not match or match[1] in values:
                return reply(_PRICE_EXAMPLE)
            values[match[1]] = match[2]
        required_fields = set(FIELDS) - ({"hours", "materials", "rate"} if use_saved else set())
        if set(values) != required_fields:
            return reply(_PRICE_EXAMPLE)
        if prepare_offer and not use_saved:
            return reply("Save the workshop estimate and use plan=saved before preparing a draft offer. Nothing changed.")
        cost = cost_overview_snapshot(ident)
        if (cost["source_request_id"] != "HQ-" + ident or cost["is_archived"]
                or cost.get("historical_cost_baseline") is not None
                or cost["status"] not in ("draft", "ready_for_review", "approved", "in_progress")):
            return reply("Use an exact active native job or quote, not archived, historical or closed work. Nothing changed.")
        plan_note = ""
        if use_saved:
            plan = cost.get("workshop_plan_comparison") or {}
            minutes = plan.get("planned_minutes")
            materials = plan.get("planned_material_pence")
            rate = plan.get("planned_sale_rate_pence")
            if not minutes or materials is None or rate is None:
                return reply("Saved workshop estimate is incomplete. Save labour, materials and selling rate or enter all scenario values explicitly. Nothing changed.")
            # Conservative fractional-hour conversion, never understate a whole-minute plan.
            values.update(hours=str((Decimal(minutes) / 60).quantize(Decimal(".000001"), rounding=ROUND_CEILING)),
                          materials=str(Decimal(materials) / 100), rate=str(Decimal(rate) / 100))
            plan_note = (f'Saved workshop estimate: {minutes} minutes (hours rounded up to six decimal places), '
                         f'{_format(values["materials"])} estimated materials, {_format(values["rate"])}/hour selling rate. '
                         'These are estimates, not actual costs. Review remaining work and costs before negotiating.\n')
        result = calculate_for_work(values, cost)
    except (ValueError, LookupError) as exc:
        return reply(str(exc) + " Nothing changed.")
    price = cost["price_pence"]
    recorded = "Not set" if price is None else _format(Decimal(price) / 100)
    classification = "Recorded approved price" if cost["status"] in ("approved", "in_progress") else "Saved draft price"
    warning = (" An unsaved timer may contain further work." if cost["actual_time_costs"]["open_timer_state"] else "")
    summary = (
        f'Private scenario for HQ-{ident}, record revision {cost["revision"]}.\n' + plan_note +
        f'{classification}: {recorded}; trial offer: {_format(values["offer"])}.\n'
        f'Owner-entered planning floor: {_format(result["floor"])}; '
        f'{"room" if result["meets"] else "shortfall"}: '
        f'{_format(result["room"] if result["meets"] else result["shortfall"])}.\n'
        f'Monthly recovery: {_format(result["recovery"])}/billable hour; '
        f'effective return after entered direct costs: {_format(result["effective"])}/hour.\n'
        'Based only on reviewed inputs and known recorded cost lower bounds. Unknown or unrecorded costs, '
        'taxes and remaining work can change this scenario; it is not verified profitability.' + warning +
        ' The recorded price is not proof of a customer agreement or payment. No price, agreement, payment or job record was changed.')
    if not prepare_offer:
        return reply(summary + " Use Price & negotiation on the exact job to review again.")
    if not result["meets"]:
        return reply(summary + " Below the reviewed planning floor; no draft offer prepared.")
    if cost["actual_time_costs"]["open_timer_state"]:
        return reply(summary + " Review the open timer before preparing a draft offer.")
    try:
        record = _draft_record("quote", ident)
        if record["revision"] != cost["revision"]:
            raise ValueError("The quotation changed since calculation. Request a fresh review.")
        with closing(connect()) as db:
            private_quote_price_guard(db, ident)
        from hq_native_work import _draft_pence
        # Reject fractions of a penny rather than silently rounding a customer offer.
        if not re.fullmatch(r"[0-9]{1,7}(?:\.[0-9]{1,2})?", values["offer"]):
            raise ValueError("Enter the offer as pounds and whole pence.")
        proposed = _draft_pence(values["offer"])
        deposit = record["deposit_pence"]
        if not 0 < proposed <= 100000000 or deposit > proposed:
            raise ValueError("The proposed price must be positive, within the native limit and not below the existing deposit.")
        if proposed == record["price_pence"]:
            return reply(summary + " That proposed price is already saved.")
        token = _signer().dumps(dict(kind=_QUOTE_PRICE_KIND, audience=_audience(sid),
            work_id=ident, revision=record["revision"], price_pence=proposed, deposit_pence=deposit))
    except (ValueError, LookupError) as exc:
        return reply(summary + " " + str(exc) + " Nothing changed.")
    return reply(summary +
        f'\nPrivate draft quote HQ-{ident} · {record["customer_name"]} · {record["registration"]}. '
        f'Confirm to save the trial offer {_format(values["offer"])} as the draft price only; '
        f'proposed deposit unchanged at {_format(Decimal(deposit) / 100)}. '
        'No customer approval, invoice, booking, payment or message.',
        dict(kind=_QUOTE_PRICE_KIND, token=token, work_id=ident))




def _review_handover_evidence(message):
    """Local, read-only review; invoices and proposed deposits are not receipts."""
    if not re.match(r"(?:please\s+)?review\s+job\s+handover\b", message, re.I):
        return None

    def reply(text):
        return dict(_preview_reply(text), private_contact_review=True)

    parsed = re.fullmatch(r"(?:please\s+)?review\s+job\s+handover\s+((?:HQ-)?[0-9a-f]{32})[.!]?", message, re.I)
    if not parsed:
        return reply("Use: Review job handover HQ-WORK-ID. Nothing changed.")
    if not storage_ready():
        return reply("Persistent HQ work storage is unavailable. Nothing changed.")
    ident = parsed[1].lower().removeprefix("hq-")

    with connect() as db:
        db.execute("BEGIN")
        record = db.execute("""SELECT w.id,w.kind,w.status,w.revision,w.price_pence,
            w.deposit_pence,w.customer_id,c.name AS customer_name,v.registration
            FROM hq_work_records w JOIN hq_customers c ON c.id=w.customer_id
            JOIN hq_vehicles v ON v.id=w.vehicle_id WHERE w.id=?""", (ident,)).fetchone()
        if not record or record["kind"] != "job":
            return reply("No matching HQ job. Check the exact job reference. Nothing changed.")

        def exists(table):
            return db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?",
                              (table,)).fetchone() is not None

        stage = None
        if exists("hq_work_stage_events"):
            stage = db.execute("""SELECT stage FROM hq_work_stage_events WHERE work_id=?
                ORDER BY revision DESC LIMIT 1""", (ident,)).fetchone()
        archived = exists("hq_work_archive_state") and db.execute("""SELECT 1
            FROM hq_work_archive_state WHERE work_id=? AND is_archived=1""",
            (ident,)).fetchone()
        handover = private_handover_evidence(db, ident) if exists("hq_work_audit") else None
        invoices = None
        mismatched = False
        if exists("hq_receivables"):
            mismatched = db.execute("""SELECT 1 FROM hq_receivables
                WHERE work_id=? AND customer_id<>? LIMIT 1""",
                (ident, record["customer_id"])).fetchone() is not None
            invoices = db.execute("""SELECT invoice_ref,status,amount_pence,due_date,archived
                FROM hq_receivables WHERE work_id=? AND customer_id=?
                ORDER BY archived,issue_date DESC,id LIMIT 21""",
                (ident, record["customer_id"])).fetchall()

    lines = [f'Private handover evidence — HQ-{ident} · revision {record["revision"]}',
             f'{record["customer_name"]} · {record["registration"]}',
             f'Internal job status: {record["status"]}' + (" (archived)" if archived else ""),
             "Recorded work stage: " + (WORK_STAGES.get(stage["stage"], "Unrecognised recorded stage")
                                         if stage else "Not recorded"),
             ("Physical handover: owner-attested; saved " + handover["saved_at"] +
              " (posting time, not collection time)." if handover and handover["attested"] else
              "Physical handover: prior attestation retracted; not established." if handover else
              "Physical handover: not established by job completion or work-stage evidence.")]
    price_label = ("Agreed customer price: " if record["status"] in ("approved", "in_progress", "completed")
                   else "Recorded price (not established as agreed): ")
    lines.append(price_label + _expense_cost_text(record["price_pence"]))
    lines.append("Recorded proposed deposit (not a receipt): " + _expense_cost_text(record["deposit_pence"]))
    if invoices is None:
        lines.append("Native invoice ledger not initialised; invoice evidence unavailable.")
    elif not invoices:
        lines.append("No exact linked native invoice found. This is not proof that no invoice exists.")
    else:
        lines.append("Exact linked native invoice evidence (face amounts, not balances):")
        for invoice in invoices[:20]:
            label = invoice["status"] + (" / archived" if invoice["archived"] else "")
            lines.append(f'{invoice["invoice_ref"]} · {label} · '
                         f'{_expense_cost_text(invoice["amount_pence"])} · due {invoice["due_date"]}')
        if len(invoices) > 20:
            lines.append("More linked invoices exist; open the native receivables ledger for the full review.")
    if mismatched:
        lines.append("A linked invoice has a different customer ID; excluded pending reconciliation.")
    lines.extend([
        "Verified receipts and outstanding balance: not established by this review. "
        "Do not subtract a proposed deposit or infer payment from status, invoice amount or bank settlement.",
        "Review the native invoice ledger: /hq/finance/receivables",
        "No handover, invoice, price, payment, booking or notification recorded. Nothing changed.",
    ])
    return reply("\n".join(lines))


def _review_recorded_job_costs(message):
    """Private local read of the same snapshot used by the native cost report."""
    if not re.match(r"(?:please\s+)?review\s+(?:recorded\s+)?job\s+costs\b", message, re.I):
        return None

    def reply(text):
        # Do not persist this private financial information in assistant memory.
        return dict(_preview_reply(text), private_contact_review=True)

    parsed = re.fullmatch(r"(?:please\s+)?review\s+(?:recorded\s+)?job\s+costs\s+((?:HQ-)?[0-9a-f]{32})[.!]?", message, re.I)
    if not parsed:
        return reply("Use: Review recorded job costs HQ-WORK-ID. Use the exact HQ job reference. Nothing changed.")
    if not storage_ready():
        return reply("Persistent HQ work storage is unavailable. Nothing changed.")
    ident = parsed[1].lower().removeprefix("hq-")
    from hq_work_cost_overview import cost_overview_snapshot
    try:
        work = cost_overview_snapshot(ident)
    except (ValueError, LookupError):
        return reply("No matching HQ job. Check the exact HQ work ID. Nothing changed.")
    if work["kind"] != "job":
        return reply("The reference is not a job. Check the exact HQ job ID. Nothing changed.")

    def money(pence):
        return _format(Decimal(pence) / 100) if pence is not None else "Unknown / not recorded"

    lines = [f'Private recorded cost review — HQ-{ident} · revision {work["revision"]}',
             f'{work["make"]} {work["model"]} · {work["registration"]}',
             f'Job status: {work["status"]}' + (" (archived)" if work["is_archived"] else "")]
    actual = work["actual_time_costs"]
    minutes = actual["saved_minutes"]
    lines.append("Saved working time: " + (f"{minutes} min" if minutes is not None else "Not recorded"))
    for key, label in (("labour", "Internal labour"), ("material", "Materials"), ("expense", "Other expenses / allocated overhead")):
        count = work[f"{key}_entry_count"]
        unknown = work[f"{key}_unknown_count"]
        total = work[f"{key}_recorded_total_pence"]
        known = work[f"{key}_known_pence"]
        line = f"{label}: {money(total)} ({count} active entries)"
        if unknown:
            line += f"; {unknown} missing cost(s); known portion: {money(known)}"
        lines.append(line)
    recorded = actual["recorded_cost_pence"]
    if recorded is None:
        lines.append("Combined recorded cost incomplete; known costs so far: " + money(actual["known_cost_pence"]))
    else:
        lines.append("Combined recorded allocations: " + money(recorded))
    lines.append("Approved customer price: " + money(actual["approved_price_pence"]))
    if work["historical_cost_baseline"] is not None:
        lines.append("Historical aggregate evidence is separate; do not add it to the detailed ledgers.")
    if actual["open_timer_state"]:
        lines.append("There is an unsaved timer (" + actual["open_timer_state"] + "); its time is excluded.")
    if actual["recorded_contribution_pence"] is not None:
        lines.append("Approved price less recorded allocations: " + money(actual["recorded_contribution_pence"]) + " (entered costs only).")
    elif actual["known_cost_shortfall_pence"] is not None:
        lines.append("Known costs already exceed approved price by " + money(actual["known_cost_shortfall_pence"]) + "; other costs remain unknown.")
    else:
        lines.append("Price comparison unavailable until recorded costs and approved price are suitable for comparison.")
    lines.append("Missing costs are not zero. Not final profit, an invoice, a new customer charge or proof of payment. Nothing changed.")
    lines.append(f"Open the native job cost report: /hq/work/{ident}/costs")
    return reply("\n".join(lines))


_QUOTE_BRIEF_REQUEST = re.compile(
    r"(?:(?:can|could|would)\s+you\s+)?(?:please\s+)?"
    r"(?:prepare|draft)\s+(?:me\s+)?(?:a\s+)?quote(?:\s+brief)?\s+(?:for|from)\s+",
    re.I,
)


def _review_quote_brief(message):
    """Build a private brief from one native draft job, never a quote or price."""
    matched = _QUOTE_BRIEF_REQUEST.match(message)
    if not matched:
        return None

    def reply(text):
        # Do not persist job scope/pricing inputs or send them to speech or the model.
        return dict(_preview_reply(text), private_contact_review=True)

    target = message[matched.end():].strip().rstrip(".!?").strip()
    target = re.sub(r"^(?:the\s+)?job\s+", "", target, flags=re.I)
    target = re.sub(r"\s+job$", "", target, flags=re.I)
    is_id = re.fullmatch(r"(?:HQ-)?[0-9a-f]{32}", target, re.I)
    registration = target.upper().replace(" ", "")
    is_registration = (re.fullmatch(r"[A-Z0-9]{2,12}", registration)
                       and re.search(r"[A-Z]", registration) and re.search(r"[0-9]", registration))
    if len(message) > 180 or not (is_id or is_registration):
        return reply("Use “Prepare a quote for job HQ-WORK-ID” or the exact vehicle registration. "
                     "I won't guess which job you mean. Nothing changed.")
    if not storage_ready():
        return reply("Persistent HQ work storage is unavailable. Nothing changed.")
    try:
        record = _draft_record("job", target)
    except ValueError as exc:
        return reply(str(exc) + " Nothing changed.")

    scope = (record.get("notes") or "").strip()
    display_scope = " ".join(scope.split())
    if len(display_scope) > 380:
        display_scope = display_scope[:380] + "… (open job for full scope)"
    missing = []
    for key, label in (("planned_minutes", "estimated labour time"),
                       ("planned_material_pence", "estimated materials"),
                       ("planned_sale_rate_pence", "labour selling rate")):
        if record[key] is None:
            missing.append(label)
    if not scope:
        missing.append("job scope")
    source = record["id"]
    lines = [
        f'Private quote brief from saved native job HQ-{source} · revision {record["revision"]}',
        f'{record["make"]} {record["model"]} · {record["registration"]}',
        f'Saved service: {record["service"]} · saved tier: {record["customer_tier"]}',
        "Saved scope: " + (display_scope or "Not recorded"),
        "Saved workshop estimate: " + _plan_display(record),
        ("Still to enter or confirm: " + ", ".join(missing) + ".") if missing else
        "Saved inputs shown for review; this does not certify a selling price.",
        f"Source: native job review /hq/work/{source}/review",
        "No quote or price was saved or sent. Missing inputs were not estimated.",
    ]
    return reply("\n".join(lines))


def propose(message, sid):
    """Review only. Exact saved names or a unique product alias; never creates a kit."""
    if not isinstance(message, str):
        return None
    raw = message.strip().replace("’", "'")
    quote_brief = _review_quote_brief(raw)
    if quote_brief is not None:
        return quote_brief
    handover = _propose_handover(raw, sid)
    if handover is not None:
        return handover
    handover_review = _review_handover_evidence(raw)
    if handover_review is not None:
        return handover_review
    cost_review = _review_recorded_job_costs(raw)
    if cost_review is not None:
        return cost_review
    quote_price = _propose_quote_price(raw, sid)
    if quote_price is not None:
        return quote_price
    price = _propose_price(raw, sid)
    if price is not None:
        return price
    vehicle = _propose_vehicle(raw, sid)
    if vehicle is not None:
        return vehicle
    contact = _propose_contact(raw, sid)
    if contact is not None:
        return contact
    plan = _propose_plan(raw, sid)
    if plan is not None:
        return plan
    create = _propose_create(raw, sid)
    if create is not None:
        return create
    work = _propose_work(raw, sid)
    if work is not None:
        return work
    completion = _propose_completion(raw, sid)
    if completion is not None:
        return completion
    stage = _propose_stage(raw, sid)
    if stage is not None:
        return stage
    earlier = _propose_earlier_time(raw, sid)
    if earlier is not None:
        return earlier
    timer = _propose_timer(raw, sid)
    if timer is not None:
        return timer
    time_review = _review_job_time(raw)
    if time_review is not None:
        return time_review
    time_correction = _propose_time_correction(raw, sid)
    if time_correction is not None:
        return time_correction
    expense_review = _review_job_expenses(raw)
    if expense_review is not None:
        return expense_review
    expense_correction = _propose_expense_correction(raw, sid)
    if expense_correction is not None:
        return expense_correction
    expense = _propose_expense(raw, sid)
    if expense is not None:
        return expense
    material_review = _review_job_materials(raw)
    if material_review is not None:
        return material_review
    material_correction = _propose_material_correction(raw, sid)
    if material_correction is not None:
        return material_correction
    batch = _propose_material_batch(raw, sid)
    if batch is not None:
        return batch
    material = _propose_material(raw, sid)
    if material is not None:
        return material
    if len(message) > 350:
        return None
    parsed = next((m for pattern in _PATTERNS if (m := re.fullmatch(
        pattern + r"(?:\s+now|\s+please)?(?:[.,]? (?:please |can you )?update (?:it|the price))?[.!?]?", raw, re.IGNORECASE))), None)
    if not parsed:
        return None
    kit_text = _normal(re.sub(r"^(?:price of (?:my |the )?|my |the )", "", parsed["kit"], flags=re.I))
    kit_text = re.sub(r"(?:'s)? (?:kit )?price$|'s$", "", kit_text)
    clear_intent = bool(re.search(r"\bclear\s*coat\b", kit_text))
    if not storage_ready():
        if clear_intent:
            return _preview_reply("Saved kit prices are unavailable. Nothing changed.")
        return None
    kits = quote_kits()
    if kit_text in _GENERIC:
        matches = kits
    else:
        exact = [item for item in kits if _normal(item["name"]) == kit_text]
        # If a volume was provided, it has to agree with the saved actual kit size.
        size = re.search(r"\b(\d+(?:\.\d+)?)\s*(litres?|l|ml)\b", kit_text)
        matches = exact or [item for item in kits if _alias(kit_text) and _alias(item["name"]) == _alias(kit_text)]
        if size:
            ml = Decimal(size[1]) * (1 if size[2] == "ml" else 1000)
            matches = [item for item in matches if Decimal(item["basis"]["clear_ml"]) +
                       Decimal(item["basis"]["hardener_ml"]) == ml]
    if not matches:
        if not clear_intent and not any(_alias(kit_text) and _alias(item["name"]) == _alias(kit_text) for item in kits):
            return None
        return _preview_reply("I couldn't match that to a saved clearcoat kit. Try its exact saved name, or set it up in Quick Quotes first. Nothing changed.")
    if len(matches) != 1:
        return _preview_reply("More than one saved clearcoat kit matches. Tell me the exact kit name from Quick Quotes. Nothing changed.")
    kit = matches[0]
    price = number(parsed["price"], 2, 1000000)
    basis = kit["basis"]
    old_price = basis["purchase_price"]
    if Decimal(price) == Decimal(old_price):
        return _preview_reply(f'{kit["name"]} is already saved at {_format(price)}. Nothing changed.')
    form = dict(operation=uuid.uuid4().hex, product_id=kit["id"], product_revision=str(kit["revision"]),
                name=kit["name"], price=price, unit="ml", method="clearcoat_kit",
                clear_ml=basis["clear_ml"], hardener_ml=basis["hardener_ml"])
    token = _signer().dumps(dict(kind=_KIND, audience=_audience(sid), form=form))
    return _preview_reply(
        f'{kit["name"]}: {_format(old_price)} → {_format(price)} for the full clear and hardener kit. '
        'Confirm to use this price for future costing. Saved jobs and quotes won’t change.',
        dict(kind=_KIND, token=token))


def apply(payload, sid, actor):
    """Apply only the reviewed snapshot through the existing revisioned catalogue."""
    if (not isinstance(payload, dict) or set(payload) != {"token", "decision"}
            or payload["decision"] != "confirm" or not isinstance(payload["token"], str)):
        raise ValueError("Confirm the change from its review card.")
    if not storage_ready():
        raise RuntimeError("Persistent HQ storage required.")
    try:
        review = _signer().loads(payload["token"], max_age=600)
    except BadSignature:
        raise ValueError("That review expired or is invalid. Ask again for a fresh review.") from None
    if (review.get("kind") not in (_KIND, _WORK_KIND, _MATERIAL_KIND, _TIMER_KIND, _STAGE_KIND, _CREATE_KIND, _PLAN_KIND, _CONTACT_KIND, _VEHICLE_KIND, _EXPENSE_KIND, _EXPENSE_CORRECTION_KIND, _MATERIAL_CORRECTION_KIND, _TIME_CORRECTION_KIND, _QUOTE_PRICE_KIND, _EARLIER_KIND, _COMPLETION_KIND, _HANDOVER_KIND) or
            not secrets.compare_digest(review["audience"], _audience(sid))):
        raise ValueError("That review belongs to another HQ session. Ask again in this session.")
    if review["kind"] == _QUOTE_PRICE_KIND:
        return _apply_quote_price(review)
    if review["kind"] == _VEHICLE_KIND:
        return _apply_vehicle(review, actor)
    if review["kind"] == _CONTACT_KIND:
        return _apply_contact(review, actor)
    if review["kind"] == _PLAN_KIND:
        return _apply_plan(review)
    if review["kind"] == _CREATE_KIND:
        return _apply_create(review)
    if review["kind"] == _WORK_KIND:
        return _apply_work(review)
    if review["kind"] == _EXPENSE_CORRECTION_KIND:
        return _apply_expense_correction(review, actor)
    if review["kind"] == _EXPENSE_KIND:
        return _apply_expense(review, actor)
    if review["kind"] == _TIME_CORRECTION_KIND:
        return _apply_time_correction(review, actor)
    if review["kind"] == _MATERIAL_CORRECTION_KIND:
        return _apply_material_correction(review, actor)
    if review["kind"] == _MATERIAL_KIND:
        return _apply_material(review, actor)
    if review["kind"] == _HANDOVER_KIND:
        return _apply_handover(review)
    if review["kind"] == _COMPLETION_KIND:
        return _apply_completion(review)
    if review["kind"] == _STAGE_KIND:
        return _apply_stage(review, actor)
    if review["kind"] == _EARLIER_KIND:
        return _apply_earlier_time(review, actor)
    if review["kind"] == _TIMER_KIND:
        return _apply_timer(review, actor)
    form = review["form"]
    save_product(form, actor)
    return dict(reply=f'{form["name"]} kit price saved at {_format(form["price"])} for future costing.',
                actions_executed=1, action=_KIND)
