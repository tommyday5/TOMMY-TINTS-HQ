"""Typed, owner-confirmed actions. Chat text can propose, never execute."""
import hashlib
import re
import secrets
import uuid
from decimal import Decimal
from flask import current_app
from itsdangerous import BadSignature, URLSafeTimedSerializer

from contextlib import closing
from customer_request_store import connect, storage_ready
from hq_native_work import native_work_record, update_native_work, _tables
from hq_core_records import _schema, StaleWorkRecordError
from hq_material_usage_calculator import number, quote_kits, save_product

_KIND = "clearcoat_kit_price"
_WORK_KIND = "draft_work_scope_append"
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


def propose(message, sid):
    """Review only. Exact saved names or a unique product alias; never creates a kit."""
    if not isinstance(message, str):
        return None
    raw = message.strip().replace("’", "'")
    work = _propose_work(raw, sid)
    if work is not None:
        return work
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
    if (review.get("kind") not in (_KIND, _WORK_KIND) or
            not secrets.compare_digest(review["audience"], _audience(sid))):
        raise ValueError("That review belongs to another HQ session. Ask again in this session.")
    if review["kind"] == _WORK_KIND:
        return _apply_work(review)
    form = review["form"]
    save_product(form, actor)
    return dict(reply=f'{form["name"]} kit price saved at {_format(form["price"])} for future costing.',
                actions_executed=1, action=_KIND)
