"""Owner-transcribed letter review; existing creditor evidence only."""
import hashlib
import hmac
import json
import re
import secrets
import sqlite3
import uuid
from datetime import date

from flask import abort, current_app, redirect, render_template, request, session, url_for
from hq_auth import required
from hq_creditor_cases import ID, SCOPES, _amount, _evidence_fields, snapshot, save_evidence
from hq_creditor_sheet_review import _same_reference

FIELDS = ("creditor", "account", "scope", "occurred_on", "document", "amount_kind",
          "amount", "hold", "external_date", "review_date", "summary")
AMOUNT_KINDS = ("not_stated", "arrears", "full_balance", "unclear")
HOLDS = ("not_stated", "requested", "reported_confirmed", "unclear")


def _norm(value):
    return " ".join(value.casefold().split())


def match_letter(identity, records, count):
    """Strict identity; fuzzy references and incomplete coverage block a match."""
    name, reference, scope = identity
    if count != len(records) or not name or not reference or scope == "unknown":
        return None, "Identity or case coverage incomplete. Review manually."
    candidates = []
    for case in records:
        same_name = _norm(case["creditor"]) == _norm(name)
        same_ref = _norm(case["reference"]) == _norm(reference)
        if (same_name and (not case["reference"] or same_ref)
                or _same_reference(case["reference"], reference)):
            candidates.append(case)
    if len(candidates) != 1:
        return None, "No unique case match. Review manually; no new case is created."
    case = candidates[0]
    if (_norm(case["creditor"]) != _norm(name)
            or _norm(case["reference"]) != _norm(reference) or case["scope"] != scope
            or case["archived"] or case["status"] == "closed_reported"):
        return None, "Case identity, liability or closure needs manual review."
    return case, "Exact existing case proposed; confirm the original letter yourself."


def letter_fields(form):
    data = {k: form.get(k, "").strip() for k in FIELDS}
    for key, limit in (("creditor",160), ("account",120), ("document",160), ("summary",350)):
        value = data[key]
        if not value or len(value) > limit or any(ord(c) < 32 or ord(c) == 127 for c in value):
            raise ValueError("Check required text and length.")
    if data["scope"] not in SCOPES or data["amount_kind"] not in AMOUNT_KINDS or data["hold"] not in HOLDS:
        raise ValueError("Choose valid letter details.")
    amount = _amount(data["amount"])
    if (amount is None) != (data["amount_kind"] == "not_stated"):
        raise ValueError("Choose the reported amount type, or leave the amount unknown.")
    for key in ("external_date", "review_date"):
        value = data[key]
        if value:
            if not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", value):
                raise ValueError("Use valid dates.")
            date.fromisoformat(value)
    labels = {"not_stated":"not stated", "arrears":"arrears", "full_balance":"full balance", "unclear":"unclear"}
    hold_labels = {"not_stated":"not stated", "requested":"requested only",
                   "reported_confirmed":"reported confirmed in letter, not independently verified", "unclear":"unclear"}
    amount_text = "not stated" if amount is None else f"£{amount//100}.{amount%100:02d} ({labels[data['amount_kind']]})"
    summary = (f"Owner-transcribed letter; reported amount: {amount_text}; "
               f"hold: {hold_labels[data['hold']]}; external deadline reported: {data['external_date'] or 'not stated'}; "
               f"internal review proposed: {data['review_date'] or 'not set'}. "
               "Evidence only; no case balance, status or dates updated. " + data["summary"])
    evidence = dict(kind="document_received", occurred_on=data["occurred_on"],
                    reference=data["document"], summary=summary, corrects_id="")
    _evidence_fields(evidence)
    return data, evidence


def _signature(data, case_id, revision, operation):
    key = current_app.secret_key
    if not key:
        raise RuntimeError("Private signing unavailable.")
    if isinstance(key, str):
        key = key.encode()
    payload = json.dumps([session.get("hq_sid"), session.get("csrf"), data, case_id, revision, operation],
                         sort_keys=True, ensure_ascii=True).encode()
    return hmac.new(key, payload, hashlib.sha256).hexdigest()


def register(bp):
    @bp.route("/hq/finance/creditor-letter-review", methods=["GET", "POST"])
    @required
    def creditor_letter_review():
        data, evidence, case, message, signature, operation = {}, None, None, "", "", ""
        code = 200
        if request.method == "POST":
            if request.content_length is None or request.content_length > 8192:
                abort(413)
            csrf = session.get("csrf")
            if not csrf or not secrets.compare_digest(request.form.get("csrf", ""), csrf):
                abort(403)
            try:
                data, evidence = letter_fields(request.form)
                identity = (data["creditor"], data["account"], data["scope"])
                action = request.form.get("action", "")
                if action == "preview":
                    records, count, *_ = snapshot()
                    case, message = match_letter(identity, records, count)
                    if case:
                        operation = uuid.uuid4().hex
                        signature = _signature(data, case["id"], case["revision"], operation)
                elif action == "confirm":
                    case_id, operation = request.form.get("case_id", ""), request.form.get("operation", "")
                    raw_revision = request.form.get("revision", "")
                    if (not ID.fullmatch(case_id) or not ID.fullmatch(operation)
                            or not re.fullmatch(r"[0-9]{1,19}", raw_revision)
                            or request.form.get("confirm") != "yes"):
                        raise ValueError("Review and explicitly confirm first.")
                    revision = int(raw_revision)
                    if not secrets.compare_digest(request.form.get("signature", ""),
                                                   _signature(data, case_id, revision, operation)):
                        raise ValueError("Preview changed. Review again.")
                    save_evidence(case_id, operation, revision, evidence, session.get("google_sub"),
                                  letter_identity=identity)
                    response = redirect(url_for(".creditor_evidence", case_id=case_id, saved="1"), 303)
                    response.headers["Cache-Control"] = "private, no-store"
                    return response
                else:
                    abort(400)
            except (ValueError, LookupError):
                case, signature, code = None, "", 409
                message = "Nothing saved. Check the letter details and refresh the review; case or evidence may have changed."
            except (sqlite3.Error, RuntimeError, OSError):
                case, signature, code = None, "", 503
                message = "Private storage unavailable; save not confirmed."
        return render_template("hq_creditor_letter_review.html", data=data, evidence=evidence, case=case,
                               message=message, signature=signature, operation=operation, fields=FIELDS,
                               csrf=session.get("csrf", "")), code, {"Cache-Control":"private, no-store"}
