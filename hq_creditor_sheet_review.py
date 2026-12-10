"""Private worksheet review and explicitly confirmed single-case handoff."""
import hashlib
import hmac
import json
import re
import uuid
import secrets
import sqlite3

from flask import abort, current_app, redirect, render_template, request, session, url_for
import requests

from hq_auth import required
from hq_sheets_live import SPREADSHEET_ID, _credentials, _oauth_batch
from google.auth.exceptions import GoogleAuthError
from google.auth.transport.requests import Request

RANGES = (
    "'Cashflow & Debt'!A4:B1003",
    "'Cashflow & Debt'!N4:W1003",
    "'Creditor Casework'!A7:Q600",
)
HEADERS = (("Creditor", "Balance"), ("Arrangement Status",), ("Case ID", "Creditor / Claimant"))


def checked_ranges(payload):
    if not isinstance(payload, dict) or payload.get("spreadsheetId") != SPREADSHEET_ID:
        raise ValueError("Unexpected workbook.")
    ranges = payload.get("valueRanges", ())
    if len(ranges) != len(RANGES):
        raise ValueError("Incomplete worksheet response.")
    result = []
    for item, expected, header, limit in zip(ranges, RANGES, HEADERS, (1000, 1000, 594)):
        rows = item.get("values", [])
        if (item.get("range", "").replace("'", "") != expected.replace("'", "")
                or item.get("majorDimension") != "ROWS" or not rows or len(rows) > limit
                or tuple(rows[0][:len(header)]) != header):
            raise ValueError("Worksheet layout or coverage changed.")
        result.append(rows[1:])
    details = ranges[1]["values"][0]
    if details[5:10] != ["Liability Scope","Include in Affordability?","Account / Reference",
                          "Arrangement Notes","Last Confirmed"]:
        raise ValueError("Worksheet evidence columns changed.")
    return result


def _cell(row, i):
    return str(row[i]).strip()[:300] if len(row) > i and row[i] is not None else ""


def _name(value):
    return " ".join(re.findall(r"[a-z0-9]+", value.casefold()))


def _refs(value):
    # Shared tokens only generate review hints. They never merge cases or totals.
    return {s for s in re.findall(r"[A-Z0-9]+", value.upper())
            if len(s) >= 6 and any(c.isdigit() for c in s)}


def _same_reference(a, b):
    # Formatting differences are ambiguity signals, never proof of identity.
    compact = lambda value: re.sub(r"[^A-Z0-9]", "", value.upper())
    left, right = compact(a), compact(b)
    return bool(left and right and (left == right or _refs(a) & _refs(b)))


def reconcile(payload, native, native_count):
    financial, details, casework = checked_ranges(payload)
    rows = []
    for offset in range(max(len(financial), len(details))):
        item = financial[offset] if len(financial) > offset else []
        meta = details[offset] if len(details) > offset else []
        name = _cell(item, 0)
        if not name:
            continue
        rows.append(dict(row=offset + 5, name=name, amount=_cell(item, 1), scope=_cell(meta, 5),
                         reference=_cell(meta, 7), status=_cell(meta, 0), date=_cell(meta, 9),
                         inclusion=_cell(meta, 6)))
    cases = []
    for offset, item in enumerate(casework):
        name = _cell(item, 1)
        if not name:
            continue
        refs = tuple(x for x in (_cell(item, 4), _cell(item, 5), _cell(item, 6)) if x)
        ref = " / ".join(refs)
        cases.append(dict(row=offset + 8, key=_cell(item, 0), name=name, reference=ref, references=refs,
                          stage=_cell(item, 9), received=_cell(item, 10), deadline=_cell(item, 11),
                          claimed=_cell(item, 14), judgment=_cell(item, 15)))
    def possible(a, b):
        return _same_reference(a["reference"], b["reference"])
    for row in rows:
        peers = [x["row"] for x in rows if x is not row and
                 (_name(row["name"]) == _name(x["name"]) or possible(row, x))]
        row["peers"] = peers
        row["support"] = [x["key"] or str(x["row"]) for x in cases if possible(row, x)
                          or any(_same_reference(row["reference"], ref) for ref in x["references"])]
        ref = _name(row["reference"])
        scope = {"business": "business", "personal": "personal"}.get(_name(row["scope"]))
        exact = [n for n in native if scope is not None and n["scope"] == scope
                 and _name(n["creditor"]) == _name(row["name"])
                 and bool(ref) and ref == _name(n["reference"])]
        candidates = [n for n in native if n not in exact and
                      (_name(row["name"]) == _name(n["creditor"]) or possible(row, n))]
        row["native"] = exact + candidates
        if row["status"].casefold() == "completed":
            row["review"] = "Reported completed — historical"
        elif len(exact) == 1 and not peers and not candidates and native_count == len(native):
            row["review"] = "Exact HQ identity"
        elif exact or candidates or peers:
            row["review"] = "Check overlaps before saving"
        elif not ref or scope is None:
            row["review"] = "Confirm reference or liability"
        else:
            row["review"] = "No match in HQ records shown"
    # Casework may contain agents, service notices and multiple references; it
    # does not carry a verified original-creditor/liability identity here.
    # Show candidates in both stores, not an inferred match or new debt.
    for case in cases:
        def reference_hint(value):
            return any(_same_reference(ref, value) for ref in case["references"])
        def hint(name, reference):
            return ("Reference overlap" if reference_hint(reference) else
                    "Name only — check separate accounts" if _name(name) == _name(case["name"]) else "")
        case["native_candidates"] = [
            dict(record=n, reason=reason) for n in native
            if (reason := hint(n["creditor"], n["reference"]))]
        case["commitment_candidates"] = [
            dict(row=r["row"], name=r["name"], reference=r["reference"],
                 scope=r["scope"], reason=reason) for r in rows
            if (reason := hint(r["name"], r["reference"]))]
        case["review"] = ("Review possible overlap — not a verified identity"
                          if case["native_candidates"] or case["commitment_candidates"] else
                          "No candidate in records shown — review source")
    return rows, cases


def _read():
    reader = current_app.extensions.get("hq_sheets_connection")
    entry = reader() if reader else None
    if entry:
        return _oauth_batch(entry[0], RANGES)
    credentials = _credentials()
    if not credentials.valid:
        credentials.refresh(Request())
    return _oauth_batch(credentials.token, RANGES)



def _transfer_form(row, cases, native_count, native, replay_id=""):
    """Only clear, single new identities qualify for the guided handoff."""
    from hq_creditor_cases import _fields
    scope = {"business": "business", "personal": "personal"}.get(_name(row["scope"]))
    # Do not silently truncate identity, invent a balance type or mark a closure.
    if (native_count != len(native) or not scope or not _name(row["reference"])
            or not _name(row["name"]) or row["peers"] or row["support"]
            or any(_name(row["name"]) == _name(c["name"]) for c in cases)
            or _name(row["status"]) not in ("open", "active", "in progress", "disputed",
                "arrangement proposed", "arrangement agreed", "arrangement active",
                "hold requested", "hold reported")
            or any(n["id"] != replay_id and (_name(n["creditor"]) == _name(row["name"])
                   or _same_reference(n["reference"], row["reference"])) for n in native)):
        raise ValueError("Source needs manual reconciliation.")
    # The source amount may be arrears, a claim or a historical observation.
    # Keep it and its date as evidence; never use it as verified current debt.
    source = f"Cashflow & Debt row {row['row']}"
    note = (f"Sheet listed amount: {row['amount'] or 'not recorded'}; "
            f"Sheet status: {row['status'] or 'not recorded'}; "
            f"Sheet last confirmed: {row['date'] or 'not recorded'}. "
            "Historical source; balance type and current liability not verified.")
    form = dict(creditor=row["name"], reference=row["reference"], scope=scope,
                status="unreviewed", inclusion="unknown", evidence=source, notes=note)
    _fields(form)
    return form


def _transfer_token(csrf, identifier, row, form):
    payload = json.dumps([csrf, identifier, {k: row[k] for k in
        ("row", "name", "reference", "scope", "amount", "status", "date", "inclusion")}, form],
        sort_keys=True, ensure_ascii=True).encode()
    key = current_app.secret_key
    if not key:
        raise ValueError('Private signing unavailable.')
    if isinstance(key, str):
        key = key.encode()
    return hmac.new(key, payload, hashlib.sha256).hexdigest()


def register(bp):
    @bp.route("/hq/finance/creditor-sheets-review", methods=["GET", "POST"])
    @required
    def creditor_sheets_review():
        rows, cases, error, truncated = None, None, None, False
        preview, transfer_id, signature = None, None, None
        code = 200
        if request.method == "POST":
            if request.content_length is None or request.content_length > 1024:
                abort(413)
            token = session.get("csrf")
            if not token or not secrets.compare_digest(request.form.get("csrf", ""), token):
                abort(403)
            try:
                from hq_creditor_cases import snapshot, save_case, ID
                native, count, *_ = snapshot()
                truncated = count > len(native)
                rows, cases = reconcile(_read(), native, count)
                action = request.form.get("action", "read")
                if action not in ("read", "preview", "confirm"):
                    abort(400)
                for row in rows:
                    try:
                        _transfer_form(row, cases, count, native)
                        row["transfer_eligible"] = True
                    except ValueError:
                        row["transfer_eligible"] = False
                if action in ("preview", "confirm"):
                    selected = next((r for r in rows if str(r["row"]) == request.form.get("row")), None)
                    try:
                        if selected is None:
                            raise ValueError("Source row unavailable.")
                        transfer_id = uuid.uuid4().hex if action == "preview" else request.form.get("transfer_id", "")
                        if not ID.fullmatch(transfer_id):
                            raise ValueError("Invalid transfer.")
                        form = _transfer_form(selected, cases, count, native,
                                              replay_id=transfer_id if action == "confirm" else "")
                        signature = _transfer_token(token, transfer_id, selected, form)
                        if action == "confirm":
                            if (request.form.get("confirm") != "yes" or not secrets.compare_digest(
                                    request.form.get("signature", ""), signature)):
                                raise ValueError("Source changed or confirmation missing.")
                            save_case(transfer_id, transfer_id, 0, form, session.get("google_sub"),
                                      sheet_transfer=True)
                            response = redirect(url_for(".creditor_cases", case=transfer_id, saved="1"), 303)
                            response.headers["Cache-Control"] = "private, no-store"
                            return response
                        preview = dict(row=selected["row"], form=form)
                    except ValueError:
                        code = 409
                        error = "Transfer not saved. Source or HQ identity needs review; refresh and compare again."
            except (ValueError, TypeError, KeyError, RuntimeError, requests.RequestException):
                error = "Could not verify the worksheet read. Check the connection or worksheet layout before reconciling."
            except (GoogleAuthError, sqlite3.Error, OSError):
                # Do not emit provider messages, workbook contents or credentials.
                error = "Could not load the worksheet or private HQ records."
        return render_template("hq_creditor_sheet_review.html", rows=rows, cases=cases, error=error,
                               truncated=truncated, preview=preview, transfer_id=transfer_id,
                               signature=signature, csrf=session.get("csrf", "")), (code if code != 200 else 503 if error else 200), {
                                   "Cache-Control": "private, no-store"}
