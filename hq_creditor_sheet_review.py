"""Private, read-only review of creditor rows. No migration or payment writes."""
import re
import secrets
import sqlite3

from flask import abort, current_app, render_template, request, session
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
        ref = " / ".join(x for x in (_cell(item, 4), _cell(item, 5), _cell(item, 6)) if x)
        cases.append(dict(row=offset + 8, key=_cell(item, 0), name=name, reference=ref,
                          stage=_cell(item, 9), received=_cell(item, 10), deadline=_cell(item, 11),
                          claimed=_cell(item, 14), judgment=_cell(item, 15)))
    def possible(a, b):
        return bool(_refs(a["reference"]) & _refs(b["reference"]))
    for row in rows:
        peers = [x["row"] for x in rows if x is not row and
                 (_name(row["name"]) == _name(x["name"]) or possible(row, x))]
        row["peers"] = peers
        row["support"] = [x["key"] or str(x["row"]) for x in cases if possible(row, x)]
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


def register(bp):
    @bp.route("/hq/finance/creditor-sheets-review", methods=["GET", "POST"])
    @required
    def creditor_sheets_review():
        rows, cases, error, truncated = None, None, None, False
        if request.method == "POST":
            if request.content_length is None or request.content_length > 1024:
                abort(413)
            token = session.get("csrf")
            if not token or not secrets.compare_digest(request.form.get("csrf", ""), token):
                abort(403)
            try:
                from hq_creditor_cases import snapshot
                native, count, *_ = snapshot()
                truncated = count > len(native)
                rows, cases = reconcile(_read(), native, count)
            except (ValueError, TypeError, KeyError, RuntimeError, requests.RequestException):
                error = "Could not verify the worksheet read. Check the connection or worksheet layout before reconciling."
            except (GoogleAuthError, sqlite3.Error, OSError):
                # Do not emit provider messages, workbook contents or credentials.
                error = "Could not load the worksheet or private HQ records."
        return render_template("hq_creditor_sheet_review.html", rows=rows, cases=cases, error=error,
                               truncated=truncated, csrf=session.get("csrf", "")), (503 if error else 200), {
                                   "Cache-Control": "private, no-store"}
