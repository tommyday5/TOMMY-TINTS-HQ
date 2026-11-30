"""Owner-only, read-only summary of the original Jobs worksheet's effective cells."""
import re
from datetime import datetime, timedelta
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP


MONEY_COLUMNS = {
    "quoted_price_pence": "Quoted Price",
    "minimum_pence": "Minimum £",
    "recommended_pence": "Recommended £",
    "premium_pence": "Premium £",
    "suggested_increase_pence": "Suggested Increase",
    "estimated_materials_pence": "Materials £",
    "estimated_consumables_pence": "Consumables £",
    "actual_materials_pence": "Actual Materials £",
    "actual_consumables_pence": "Actual Consumables £",
    "actual_extra_costs_pence": "Actual Extra Costs £",
    "contribution_pence": "Job Contribution £ (actual costs where entered)",
    "realised_hourly_pence": "Realised £/hr",
}
HOUR_COLUMNS = {"quoted_hours": "Quoted Hours", "actual_hours": "Actual Hours"}
SIGNED_FIELDS = {"contribution_pence", "realised_hourly_pence"}


def source_job_day(raw):
    """Read a Google serial date or the workbook's UK / ISO date text."""
    try:
        if type(raw) in (int, float) and 36526 <= raw <= 90000:
            return (datetime(1899, 12, 30) + timedelta(days=raw)).date().isoformat()
        if isinstance(raw, str):
            raw = raw.strip()
            if re.fullmatch(r"[0-9]{1,2}/[0-9]{1,2}/[0-9]{4}", raw):
                return datetime.strptime(raw, "%d/%m/%Y").date().isoformat()
            if re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", raw):
                return datetime.strptime(raw, "%Y-%m-%d").date().isoformat()
    except (ValueError, OverflowError):
        pass
    return None


def _display_job_day(raw):
    # Only the serial/ISO representations identify a calendar day across locales.
    # Preserve valid slash-delimited text as entered, including imported US dates.
    if isinstance(raw, str) and re.fullmatch(r"[0-9]{1,2}/[0-9]{1,2}/[0-9]{4}", raw.strip()):
        for date_format in ("%d/%m/%Y", "%m/%d/%Y"):
            try:
                datetime.strptime(raw.strip(), date_format)
                return raw.strip()
            except ValueError:
                continue
        return None
    return source_job_day(raw)


def _blank(value):
    return value is None or isinstance(value, str) and not value.strip()


def _number(raw, *, money, signed):
    if isinstance(raw, bool):
        return None
    text = str(raw).strip()
    if money and text.startswith("£"):
        text = text[1:].strip()
    if isinstance(raw, str) and not re.fullmatch(r"[+-]?(?:[0-9]+|[0-9]{1,3}(?:,[0-9]{3})+)(?:\.[0-9]+)?", text):
        return None
    try:
        value = Decimal(text.replace(",", ""))
        if not value.is_finite() or abs(value) > 1_000_000_000 or (value < 0 and not signed):
            return None
        if money:
            return int((value * 100).quantize(Decimal("1"), rounding=ROUND_HALF_UP))
        return format(value, "f")
    except (ValueError, InvalidOperation):
        return None


def worksheet_job_detail(record):
    """Preserve blank inputs and signed formula results, without recomputing Sheets."""
    unavailable = []
    detail = {}
    for columns, money in ((MONEY_COLUMNS, True), (HOUR_COLUMNS, False)):
        for key, heading in columns.items():
            raw = record.get(heading)
            value = None if _blank(raw) else _number(raw, money=money, signed=key in SIGNED_FIELDS)
            detail[key] = value
            if heading not in record or (not _blank(raw) and value is None):
                unavailable.append(key)

    raw_date = record.get("Date")
    detail["job_date"] = _display_job_day(raw_date)
    if "Date" not in record or (not _blank(raw_date) and detail["job_date"] is None):
        unavailable.append("job_date")

    for key, heading in (("realised_rate_status", "Realised Rate Status"), ("pricing_lesson", "Pricing Lesson"),
                         ("pricing_decision", "Decision")):
        raw = record.get(heading)
        clean = raw.strip() if isinstance(raw, str) else ""
        valid = bool(clean and not clean.startswith(("#", "=")) and len(clean) <= 1000)
        detail[key] = clean if valid else None
        if heading not in record or (not _blank(raw) and not valid):
            unavailable.append(key)

    for cost in ("materials", "consumables"):
        actual = "actual_" + cost + "_pence"
        if detail[actual] is not None:
            basis = "actual"
        elif actual not in unavailable and detail["estimated_" + cost + "_pence"] is not None:
            basis = "estimate"
        else:
            basis = "unavailable"
        detail[cost + "_basis"] = basis

    # Formula-filled rows can already have a J number before workshop details
    # are entered. Keep the row identity for duplicate detection.
    inputs = ("Date", "Customer", "Vehicle/Reg", "Status", "Quoted Price",
              "Manual Total Hours Override", "Actual Hours", "Actual Materials £",
              "Actual Consumables £", "Actual Extra Costs £",
              *(f"Service {i}" for i in range(1, 6)))
    detail["reference_only"] = all(_blank(record.get(heading)) for heading in inputs)
    detail["unavailable_fields"] = unavailable
    return detail
