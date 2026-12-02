"""Typed, owner-confirmed actions. Chat text can propose, never execute."""
import hashlib
import re
import secrets
import uuid
from decimal import Decimal
from flask import current_app
from itsdangerous import BadSignature, URLSafeTimedSerializer

from customer_request_store import storage_ready
from hq_material_usage_calculator import number, quote_kits, save_product

_KIND = "clearcoat_kit_price"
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


def propose(message, sid):
    """Review only. Exact saved names or a unique product alias; never creates a kit."""
    if not isinstance(message, str) or len(message) > 350:
        return None
    raw = message.strip().replace("’", "'")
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
    if (review.get("kind") != _KIND or
            not secrets.compare_digest(review["audience"], _audience(sid))):
        raise ValueError("That review belongs to another HQ session. Ask again in this session.")
    form = review["form"]
    save_product(form, actor)
    return dict(reply=f'{form["name"]} kit price saved at {_format(form["price"])} for future costing.',
                actions_executed=1, action=_KIND)
