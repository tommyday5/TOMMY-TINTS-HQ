"""Read-only Google Sheets connector using a dedicated service account.

Credentials are supplied via a Railway secret; never commit or expose them.
"""
import json
import os
import re
from collections import Counter
from functools import lru_cache
import requests
from google.auth.transport.requests import Request
from google.oauth2 import service_account
from hq_pricing_adapter import settings_from_values, library_from_values, jobs_for_timer
from hq_sheet_link_preflight import (FIRST_HEADER_ROW, MAX_ROWS,
    candidate_has_typed_inputs, complete_trailing_blank_rows, verify_unformatted_candidate)

SPREADSHEET_ID="1B0XULUDiMlVuW9u0kUOYem8WelBtOH-Xey_wWVYdb2M"
SCOPES=["https://www.googleapis.com/auth/spreadsheets.readonly"]
RANGES={"settings":"'Settings'!A4:C60","library":"'Cost Library'!A4:L500",
        "jobs":"'Jobs'!A4:AO600"}

def configured():
    return bool(os.environ.get("HQ_GOOGLE_SERVICE_ACCOUNT_JSON"))

@lru_cache(maxsize=1)
def _credentials():
    raw=os.environ.get("HQ_GOOGLE_SERVICE_ACCOUNT_JSON")
    if not raw:
        raise RuntimeError("Read-only Google Sheets service account not configured")
    info=json.loads(raw)
    if info.get("type")!="service_account" or not info.get("client_email"):
        raise ValueError("Invalid service account configuration")
    return service_account.Credentials.from_service_account_info(info,scopes=SCOPES)

def read_workbook():
    credentials=_credentials()
    credentials.refresh(Request())
    url="https://sheets.googleapis.com/v4/spreadsheets/"+SPREADSHEET_ID+"/values:batchGet"
    response=requests.get(url,params=[("ranges",r) for r in RANGES.values()],
                          headers={"Authorization":"Bearer "+credentials.token},timeout=15)
    response.raise_for_status()
    ranges=response.json().get("valueRanges",[])
    if len(ranges)!=3:
        raise ValueError("Missing Google Sheets ranges")
    settings=settings_from_values(ranges[0].get("values",[]))
    library=library_from_values(ranges[1].get("values",[]))
    jobs=jobs_for_timer(ranges[2].get("values",[]))
    return {"rates":{k:str(v) for k,v in settings.items()},
            "services":{k:{name:str(v) for name,v in item.items()} for k,item in library.items()},
            "jobs":jobs,"source":"Google Sheets (read-only)"}

JOB_REFERENCES = "'Jobs'!A4:A"


def _oauth_batch(access_token, ranges, *, job_details=False):
    if not access_token:
        raise ValueError("Missing authorised Google access token")
    params = [("ranges", value) for value in ranges]
    if job_details:
        params.extend([("valueRenderOption", "UNFORMATTED_VALUE"),
                       ("dateTimeRenderOption", "SERIAL_NUMBER")])
    response = requests.get(
        "https://sheets.googleapis.com/v4/spreadsheets/" + SPREADSHEET_ID + "/values:batchGet",
        params=params, headers={"Authorization": "Bearer " + access_token}, timeout=15)
    response.raise_for_status()
    return response.json()


def _reference_counts(detail_rows, ref_range):
    """Count the complete J column, including references below the detail window."""
    address = ref_range.get("range", "") if isinstance(ref_range, dict) else ""
    match = re.fullmatch(r"(?:'Jobs'|Jobs)!A4:A([1-9][0-9]{0,7})", address) if isinstance(address, str) else None
    if not match or int(match[1]) < 600 or ref_range.get("majorDimension", "ROWS") != "ROWS":
        return None
    refs = ref_range.get("values")
    if (not isinstance(refs, list) or not refs or refs[0] != ["Job ID"]
            or len(refs) > int(match[1]) - 3):
        return None
    keys = []
    for row in refs[1:]:
        if not isinstance(row, list) or len(row) > 1 or (row and not isinstance(row[0], str)):
            return None
        keys.append(row[0].strip().upper() if row else "")
    # Cross-check both ranges from the same provider response. Blank trailing
    # rows are omitted independently by the Values API.
    detail_refs = [str(row[0] or "").strip().upper() if row else "" for row in detail_rows[1:]]
    for index in range(max(len(detail_refs), min(len(keys), 596))):
        if (detail_refs[index] if index < len(detail_refs) else "") != (keys[index] if index < len(keys) else ""):
            return None
    return dict(Counter(key for key in keys if key))


def _job_details(payload, ranges):
    if not isinstance(payload, dict) or payload.get("spreadsheetId") != SPREADSHEET_ID:
        raise ValueError("Jobs workbook identity changed")
    if not isinstance(ranges, list) or not ranges or not isinstance(ranges[0], dict):
        raise ValueError("Missing Jobs source")
    detail = ranges[0]
    rows = detail.get("values")
    if (detail.get("majorDimension", "ROWS") != "ROWS" or detail.get("range") not in (RANGES["jobs"], "Jobs!A4:AO600")
            or not isinstance(rows, list) or not 1 <= len(rows) <= 597
            or any(not isinstance(row, list) or len(row) > 41 for row in rows)
            or not rows[0] or rows[0][0] != "Job ID"):
        raise ValueError("Jobs source range or header changed")
    counts = _reference_counts(rows, ranges[1]) if len(ranges) == 2 else None
    return jobs_for_timer(rows, include_job_labels=True, reference_counts=counts), counts


def read_job_comparison_source(access_token):
    """One owner-requested Jobs read, independent of pricing and finance."""
    payload = _oauth_batch(access_token, (RANGES["jobs"], JOB_REFERENCES), job_details=True)
    if not isinstance(payload, dict):
        raise ValueError("Missing Jobs source")
    return _job_details(payload, payload.get("valueRanges", []))


def read_workbook_with_access_token(access_token, *, include_job_labels=False, include_price_guidance=False, trader_customer=None):
    """Read HQ using a user-consented, short-lived OAuth access token."""
    if include_price_guidance:
        if include_job_labels:
            raise ValueError("Choose one owner view")
        from hq_price_guidance import price_source_inputs
        requested = [RANGES["settings"], RANGES["library"], "'Settings'!E26:F30"]
        if trader_customer:
            requested.extend(["'Customers'!A4:A200", "'Customers'!H4:H200"])
        payload = _oauth_batch(access_token, requested, job_details=True)
        ranges = payload.get("valueRanges", [])
        if (payload.get("spreadsheetId") != SPREADSHEET_ID or len(ranges) != len(requested)
                or any(item.get("range") not in (name, name.replace("'", "")) for name, item in zip(requested, ranges))):
            raise ValueError("Pricing workbook source changed")
        settings_rows, library_rows, special_rows = [r.get("values", []) for r in ranges[:3]]
        settings, service_inputs = price_source_inputs(settings_rows, special_rows, library_rows)
        services = {key: {name: str(v) for name, v in item.items()}
                    for key, item in library_from_values(library_rows).items()}
        for name, item in services.items():
            item["guidance_inputs"] = service_inputs.get(name, {})
        loyalty = None
        if trader_customer:
            names, discounts = [r.get("values", []) for r in ranges[3:]]
            if names[:1] == [["Customer"]] and discounts[:1] == [["Loyalty Discount"]]:
                matches = [i for i, row in enumerate(names[1:], 1) if row and isinstance(row[0], str)
                           and row[0].strip().casefold() == trader_customer.strip().casefold()]
                if len(matches) == 1 and matches[0] < len(discounts) and discounts[matches[0]]:
                    value = discounts[matches[0]][0]
                    if type(value) in (int, float) and 0 <= value <= 1:
                        loyalty = str(value)
        return {"customer_loyalty": loyalty,
                "rates": {key: str(value) for key, value in settings_from_values(settings_rows).items()},
                "services": services, "price_settings": settings, "source": "Google Sheets (user OAuth, read-only)"}
    requested = list(RANGES.values())
    if include_job_labels:
        requested.append(JOB_REFERENCES)
    payload = _oauth_batch(access_token, requested, job_details=include_job_labels)
    ranges = payload.get("valueRanges", [])
    if len(ranges) < 3 or len(ranges) > len(requested):
        raise ValueError("Missing Google Sheets ranges")
    result = {
        "rates": {k: str(v) for k, v in settings_from_values(ranges[0].get("values", [])).items()},
        "services": {k: {name: str(v) for name, v in item.items()}
                     for k, item in library_from_values(ranges[1].get("values", [])).items()},
        "source": "Google Sheets (user OAuth, read-only)",
    }
    if include_job_labels:
        result["jobs"], result["reference_counts"] = _job_details(payload, ranges[2:])
    else:
        result["jobs"] = jobs_for_timer(ranges[2].get("values", []))
    return result


def read_finance(access_token=None):
    """Read effective formula results and formulas together; never write cells."""
    from hq_finance import RANGES, finance_snapshot
    if not access_token:
        credentials = _credentials()
        if not credentials.valid:
            credentials.refresh(Request())
        access_token = credentials.token
    response = requests.get(
        'https://sheets.googleapis.com/v4/spreadsheets/' + SPREADSHEET_ID,
        params=[('ranges', r) for r in RANGES] + [('includeGridData','true'),
            ('fields','sheets(properties(title),data(startRow,startColumn,rowData(values(effectiveValue,formattedValue,userEnteredValue))))')],
        headers={'Authorization':'Bearer '+access_token}, timeout=15)
    response.raise_for_status()
    return finance_snapshot(response.json())


def read_job_link_snapshot(access_token, *, selected_row):
    """Owner-initiated read of the existing Jobs tab's raw A:AJ GridData.

    This must be called only after a verified owner POST and read-only consent.
    The unredacted Google response stays server-side; callers must return
    only hq_sheet_link_preflight's fixed, aggregate result and no row values.
    No spreadsheet writes, local storage or provider status changes occur here.
    """
    if not isinstance(access_token, str) or not access_token:
        raise ValueError("Missing authorised read-only Google token")
    url = "https://sheets.googleapis.com/v4/spreadsheets/" + SPREADSHEET_ID
    response = requests.get(
        url,
        params=[
            ("ranges", "'Jobs'!A4:AJ"),
            ("includeGridData", "true"),
            ("fields", "spreadsheetId,sheets(properties(sheetId,title,gridProperties(rowCount,columnCount)),data(startRow,startColumn,rowData(values(userEnteredValue,formattedValue,effectiveValue))))"),
        ],
        headers={"Authorization": "Bearer " + access_token},
        timeout=(3, 15),
    )
    response.raise_for_status()
    snapshot = response.json()
    if not isinstance(snapshot, dict):
        raise ValueError("Malformed Jobs GridData evidence")
    # Always independently compare the full reference scan and the chosen
    # mapped inputs against a FORMULA-rendered read, including when GridData
    # returns the full row count. Google may also trim trailing blank RowData;
    # in that case the candidate must already have raw GridData evidence, and
    # the second read must prove the omitted A:AJ tail is blank.
    sheets = snapshot.get("sheets")
    if not isinstance(sheets, list) or len(sheets) != 1:
        return snapshot
    sheet = sheets[0]
    if not isinstance(sheet, dict):
        return snapshot
    properties = sheet.get("properties")
    blocks = sheet.get("data")
    if not isinstance(properties, dict) or not isinstance(blocks, list) or len(blocks) != 1:
        return snapshot
    grid = properties.get("gridProperties")
    if not isinstance(grid, dict) or not isinstance(blocks[0], dict):
        return snapshot
    count = grid.get("rowCount")
    rows = blocks[0].get("rowData")
    if (type(count) is not int or not FIRST_HEADER_ROW < count <= MAX_ROWS
            or not isinstance(rows, list) or
            not 1 <= len(rows) <= count - FIRST_HEADER_ROW + 1):
        return snapshot
    if (type(selected_row) is not int or
            not FIRST_HEADER_ROW < selected_row <= FIRST_HEADER_ROW + len(rows) - 1):
        # Fail closed in the existing preflight without a second provider call.
        return snapshot
    tail_response = requests.get(
        url + "/values/'Jobs'!A4:AJ" + str(count),
        params=[("majorDimension", "ROWS"), ("valueRenderOption", "FORMULA")],
        headers={"Authorization": "Bearer " + access_token},
        timeout=(3, 15),
    )
    tail_response.raise_for_status()
    completed = complete_trailing_blank_rows(
        snapshot, tail_response.json(), candidate_row=selected_row)
    # FORMULA-rendered cells may display dates/prices as formatted strings,
    # so they cannot establish that a *previously occupied* numeric/boolean
    # input stayed unchanged. Only when needed, make a separate unformatted
    # read and compare exact raw values without modifying the source.
    if candidate_has_typed_inputs(snapshot, candidate_row=selected_row):
        typed_response = requests.get(
            url + "/values/'Jobs'!A4:AJ" + str(count),
            params=[("majorDimension", "ROWS"),
                    ("valueRenderOption", "UNFORMATTED_VALUE"),
                    ("dateTimeRenderOption", "SERIAL_NUMBER")],
            headers={"Authorization": "Bearer " + access_token},
            timeout=(3, 15),
        )
        typed_response.raise_for_status()
        verify_unformatted_candidate(
            snapshot, typed_response.json(), candidate_row=selected_row)
    return completed
