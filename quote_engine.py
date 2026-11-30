"""Deterministic internal quote estimates; AI must never invent monetary inputs."""
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP

RATES = {"retail": Decimal("85"), "trade": Decimal("70")}
def amount(value, field):
    try:
        n = Decimal(str(value))
    except (InvalidOperation, ValueError, TypeError):
        raise ValueError(field + " must be numeric")
    if not n.is_finite() or n < 0:
        raise ValueError(field + " must be a finite non-negative number")
    return n
def calculate_quote(data, rates=None, *, allow_missing=False):
    """Price entered work, preserving unknown amounts for partial worksheet estimates."""
    tier = data.get("tier", "retail")
    if tier not in RATES:
        raise ValueError("Unknown pricing tier")

    def figure(value, name):
        if allow_missing and value is None:
            return None
        return amount(value, name)

    hours = figure(data.get("hours", 0), "hours")
    materials = figure(data.get("materials", 0), "materials")
    consumables = figure(data.get("consumables", 0), "consumables")
    overhead = figure(data.get("overhead", 0), "overhead")
    rate = figure((RATES if rates is None else rates)[tier], tier + " rate")
    labour = hours * rate if hours is not None and rate is not None else None
    total = None
    if None not in (labour, materials, consumables, overhead):
        total = (labour + materials + consumables + overhead).quantize(Decimal(".01"), rounding=ROUND_HALF_UP)
    figures = {"labour_rate": rate, "labour_hours": hours, "materials": materials, "consumables": consumables,
               "overhead": overhead, "cost_based_target": total,
               "labour_allowance": labour.quantize(Decimal(".01")) if labour is not None else None}
    if data.get("quoted_price") is not None:
        quoted = amount(data["quoted_price"], "quoted_price")
        figures["difference_to_target"] = (quoted-total).quantize(Decimal(".01")) if total is not None else None
    return {**{key: str(value) if value is not None else None for key, value in figures.items()},
            "tier": tier, "currency": "GBP", "requires_owner_approval": True,
            "note": "Internal estimate only. Confirm scope, cost library and margin before quoting."}
