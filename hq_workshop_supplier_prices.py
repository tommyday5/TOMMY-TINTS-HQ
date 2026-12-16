"""Read-only owner shopping price estimates from private supplier data."""
import json
import os
import re

CONFIG = "HQ_OCTOBASE_SHOPPING_PRICES"
CODE = r"B(?:W[0-9]{2}|[0-9]{2,3}[A-Z]?)"
BRAND = re.compile(r"\b(?:octobase(?:\s+eco)?|octoral)\b", re.I)


def pounds(pence):
    return f"£{pence // 100:,}.{pence % 100:02d}"


def with_vat(pence):
    # Standard UK VAT, rounded half up to the nearest penny per estimate line.
    return (pence * 120 + 50) // 100


def load_prices(raw=None):
    raw = os.environ.get(CONFIG, "") if raw is None else raw
    if not raw or len(raw) > 16000:
        return None, {}
    try:
        doc = json.loads(raw)
        month, source = doc["month"], doc["rows"]
        if not re.fullmatch(r"20\d\d-(?:0[1-9]|1[0-2])", month) or not isinstance(source, list):
            return None, {}
        data = {}
        for row in source:
            if not isinstance(row, list) or len(row) != 3:
                return None, {}
            code, size, net = row
            if (not re.fullmatch(CODE, code) or type(size) is not int or not 1 <= size <= 25000
                    or (net is not None and (type(net) is not int or not 1 <= net <= 10000000))
                    or (code, size) in data):
                return None, {}
            data[code, size] = net
        return (month, data) if data else (None, {})
    except (TypeError, ValueError, KeyError):
        return None, {}


def price_label(code, size, net):
    size_label = f"{size / 1000:g} L" if size >= 1000 else f"{size} ml"
    return (f"{code} · {size_label} · {pounds(with_vat(net))} incl. VAT per pot"
            if net is not None else f"{code} · {size_label} · price not supplied")


def decorate(rows, data):
    catalog = {}
    for (code, size), net in data.items():
        catalog.setdefault(code, []).append((size, net))
    for row in rows:
        if row["archived"] or not BRAND.search(row["label"]):
            continue
        row["octobase_paint"] = True
        if row["unit"] != "ml":
            continue
        codes = set(re.findall(rf"(?<![A-Z0-9])({CODE})(?![A-Z0-9])", row["label"].upper()))
        if len(codes) != 1:
            continue
        code = codes.pop()
        row["supplier_code"] = code
        variants = catalog.get(code, [])
        if not variants:
            continue
        row["supplier_options"] = [price_label(code, size, net) for size, net in sorted(variants)]
        if row["pack_size"] is None or row["packs"] is None:
            continue
        # Restock sizes are stored in thousandths of a stock unit. Never infer a unit or scale a price.
        stored = row["pack_size"]
        key = (code, stored // 1000)
        if stored % 1000 or key not in data:
            row["supplier_line"] = "No supplier price for the selected pot size."
        elif data[key] is None:
            row["supplier_line"] = "The supplier did not list a price for this pot."
        else:
            net = data[key] * row["packs"]
            gross = with_vat(net)
            row["supplier_net_pence"] = net
            row["supplier_gross_pence"] = gross
            row["supplier_line"] = f"Estimated line total: {pounds(gross)} incl. VAT."


def paint_total(rows):
    """Price the whole saved paint checklist; ticks do not change the estimate."""
    planned = [r for r in rows if r.get("active") and not r.get("archived") and r.get("octobase_paint")]
    if not planned:
        return None
    priced = [r for r in planned if "supplier_gross_pence" in r]
    missing = len(planned) - len(priced)
    if not priced:
        return dict(priced=0, missing=missing)
    net = sum(r["supplier_net_pence"] for r in priced)
    gross = sum(r["supplier_gross_pence"] for r in priced)
    return dict(priced=len(priced), missing=missing, net=pounds(net),
                vat=pounds(gross - net), gross=pounds(gross))
