"""Owner job history across HQ and the complete original Jobs worksheet."""
import json
import re
import sqlite3
import time
from datetime import datetime, timezone

import requests
from flask import current_app, has_request_context
from google.auth.exceptions import GoogleAuthError
from customer_request_store import connect
from hq_core_records import _schema, work_search_source
from hq_pricing_adapter import jobs_for_timer
from hq_sheets_live import SPREADSHEET_ID, _oauth_batch, _credentials, configured, Request


def read_sheet_history():
    entry = current_app.extensions["hq_sheets_connection"]()
    token = entry[0] if entry and entry[1] > time.time() else None
    if not token and configured():
        credentials = _credentials()
        if not credentials.valid:
            credentials.refresh(Request())
        token = credentials.token
    if not token:
        raise ValueError("Sheets connection needed")
    payload = _oauth_batch(token, ["'Jobs'!A4:AO"], job_details=True)
    ranges = payload.get("valueRanges", [])
    if payload.get("spreadsheetId") != SPREADSHEET_ID or len(ranges) != 1:
        raise ValueError("Unexpected worksheet")
    sheet = ranges[0]
    rows = sheet.get("values", [])
    if (not re.fullmatch(r"(?:'Jobs'|Jobs)!A4:AO\d+", sheet.get("range", ""))
            or not rows or rows[0][:3] != ["Job ID", "Date", "Customer"]
            or "Vehicle/Reg" not in rows[0] or "Status" not in rows[0]):
        raise ValueError("Unexpected Jobs layout")
    # Retain populated rows even when the workshop has not assigned a J number.
    rows = [rows[0]] + [[r[0] or f"Sheet row {n}", *r[1:]] if r else []
                        for n, r in enumerate(rows[1:], 5)]
    records = jobs_for_timer(rows, include_job_labels=True)
    return [r for r in records.values() if not r["worksheet"]["reference_only"]]


def history_snapshot():
    with connect() as db:
        db.execute("CREATE TABLE IF NOT EXISTS hq_job_history_snapshot (id INTEGER PRIMARY KEY, loaded REAL, rows TEXT)")
        prior = db.execute("SELECT loaded,rows FROM hq_job_history_snapshot WHERE id=1").fetchone()
    now = time.time()
    if prior and now - prior["loaded"] < 300:
        return json.loads(prior["rows"]), "Worksheet synced within the last five minutes."
    try:
        rows = read_sheet_history()
    except (ValueError, RuntimeError, OSError, requests.RequestException, GoogleAuthError, sqlite3.Error):
        if prior:
            day = datetime.fromtimestamp(prior["loaded"], timezone.utc).strftime("%d %b %Y at %H:%M UTC")
            return json.loads(prior["rows"]), f"Using the last saved worksheet from {day}. Live refresh unavailable."
        return [], "Worksheet history unavailable. Check the Google Sheets connection in HQ."
    with connect() as db:
        db.execute("""INSERT INTO hq_job_history_snapshot VALUES(1,?,?) ON CONFLICT(id) DO UPDATE
            SET loaded=excluded.loaded, rows=excluded.rows WHERE excluded.loaded>=loaded""",
            (now, json.dumps(rows)))
    return rows, "Worksheet synced just now."


def sheet_results(term, status=""):
    rows, notice = history_snapshot()
    terms = term.casefold().split()
    matches = []
    for row in rows:
        fields = [row["job_id"], row["customer_label"], row["vehicle_label"], row["status"], *row["services"]]
        haystack = " ".join(fields).casefold()
        if status and row["status"].casefold() != status:
            continue
        if not all((word.upper() == row["job_id"] if re.fullmatch(r"j\d+", word)
                    else word in haystack or word in row["vehicle_label"].casefold().replace(" ", "")) for word in terms):
            continue
        detail = row["worksheet"]
        price = detail["quoted_price_pence"]
        parts = [*fields, detail.get("job_date"), f"Quoted £{price / 100:,.2f}" if price is not None else None,
                 f"Actual hours {detail['actual_hours']}" if detail.get("actual_hours") is not None else None]
        for key, label in (("actual_materials_pence", "Actual materials"), ("actual_consumables_pence", "Actual consumables")):
            value = detail.get(key)
            if value is not None:
                parts.append(f"{label} £{value / 100:,.2f}")
        matches.append(" · ".join(str(p) for p in parts if p))
    return list(reversed(matches)), notice


def native_history(term, archived):
    with connect() as db:
        _schema(db)
        db.execute("BEGIN")
        source, args, ref = work_search_source(db, query=term, kind="job", archived=archived,
                                              match_all_terms=True, exact_job_refs=True)
        return [dict(row) for row in db.execute(f"""SELECT w.id,c.name,v.make,v.model,v.registration,
            w.service,w.status,{ref} AS job_ref""" + source +
            " AND v.customer_id=w.customer_id ORDER BY w.created_at DESC,w.id DESC", args)]


def historical_reply(term, status):
    if not has_request_context():
        return ""
    matches, notice = sheet_results(term, status)
    lines = [f"Original worksheet: {len(matches)} matching rows.", *matches[:12], notice]
    return "\n" + "\n".join(lines)
