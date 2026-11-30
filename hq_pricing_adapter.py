"""Read-only parsing of Tommy Tints HQ Settings, Cost Library and Jobs.

This module does not connect to Google Sheets. It accepts values fetched by an
authorised service account; the workbook remains the source of truth.
"""
from collections import Counter
from decimal import Decimal

from hq_sheet_job_values import worksheet_job_detail
from quote_engine import amount

def money_cell(value):
    if value is None or str(value).strip()=="":
        return Decimal("0")
    return amount(str(value).replace("£","").replace(",","").strip(), "sheet amount")

def settings_from_values(rows):
    values={}
    for row in rows[1:]:
        if len(row)>=2 and str(row[0]).strip():
            values[str(row[0]).strip()]=row[1]
    required=("Retail Labour Rate","Trader Labour Rate")
    if any(k not in values for k in required):
        raise ValueError("Required labour rates missing from Settings")
    return {"retail":money_cell(values["Retail Labour Rate"]),
            "trade":money_cell(values["Trader Labour Rate"])}

def library_from_values(rows):
    headers=None
    result={}
    for row in rows:
        if row and str(row[0]).strip()=="Service":
            headers=[str(c).strip() for c in row]
            continue
        if headers is None or not row or not str(row[0]).strip():
            continue
        rec=dict(zip(headers,row))
        service=str(rec.get("Service","")).strip()
        if not service:
            continue
        if service in result:
            raise ValueError("Duplicate service in Cost Library: "+service)
        result[service]={
            "hours":money_cell(rec.get("Default Hours")),
            "materials":money_cell(rec.get("Material £")),
            "consumables":money_cell(rec.get("Consumables £")),
            "retail_multiplier":money_cell(rec.get("Retail Mult.")),
            "trade_multiplier":money_cell(rec.get("Trader Mult.")),
            "pricing_method":str(rec.get("Pricing Method","")).strip(),
            "approval_rule":str(rec.get("Customer Approval Rule","")).strip(),
        }
    if not result:
        raise ValueError("No Cost Library services found")
    return result

def jobs_for_timer(rows, *, include_job_labels=False, reference_counts=None):
    headers = None
    output = {}
    for sheet_row, row in enumerate(rows, start=4):
        if row and str(row[0]).strip() == "Job ID":
            headers = [str(cell).strip() for cell in row]
            if include_job_labels:
                named = [heading for heading in headers if heading]
                if sheet_row != 4 or len(named) != len(set(named)):
                    raise ValueError("Jobs worksheet headings changed")
            continue
        if headers is None or not row:
            continue
        # An omitted trailing cell is blank. An absent header is an unknown field.
        record = dict.fromkeys(headers)
        record.update(zip(headers, row))
        reference = str(record.get("Job ID") or "").strip().upper()
        if not reference:
            continue
        key = reference
        if key in output:
            key = f"{reference} (sheet row {sheet_row})"
            while key in output:
                key += " duplicate"
        services = [str(record.get(f"Service {i}") or "").strip() for i in range(1, 6)]
        item = {"job_id": reference, "sheet_row": sheet_row, "duplicate_reference": key != reference,
                "status": str(record.get("Status") or "").strip(), "services": [name for name in services if name]}
        if include_job_labels:
            detail = worksheet_job_detail(record)
            item["worksheet"] = detail
            item["estimated_hours"] = detail["quoted_hours"]
            for field, heading in (("customer_label", "Customer"), ("vehicle_label", "Vehicle/Reg")):
                value = record.get(heading)
                item[field] = value.strip() if isinstance(value, str) else ""
        else:
            raw = record.get("Quoted Hours") or record.get("Total Hours") or ""
            item["estimated_hours"] = str(money_cell(raw))
        output[key] = item

    if include_job_labels:
        counts = reference_counts if reference_counts is not None else Counter(row["job_id"] for row in output.values())
        for row in output.values():
            row["duplicate_reference"] = counts.get(row["job_id"], 0) > 1
    return output
