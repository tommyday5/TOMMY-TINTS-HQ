"""Owner-facing price guidance using confirmed inputs from the linked Quick Quote sheet."""
from decimal import Decimal, InvalidOperation, ROUND_CEILING, ROUND_HALF_UP


SETTING_LABELS = {
    "retail_rate": "Retail Labour Rate",
    "trade_rate": "Trader Labour Rate",
    "maintenance_rate": "Maintenance Labour Rate",
    "consumable_fraction": "Default Consumables %",
    "tint_retail_rate": "Tint Retail Labour Rate £",
    "tint_trade_rate": "Tint Trader Labour Rate £",
    "uplift_strength": "Service Uplift Strength",
    "retail_premium": "Retail Premium Uplift",
    "trade_premium": "Trader Premium Uplift",
}
SERVICE_LABELS = {"hours": "Default Hours", "materials": "Material £", "consumables": "Consumables £",
                  "retail_multiplier": "Retail Mult.", "trade_multiplier": "Trader Mult.",
                  "maintenance_multiplier": "Maintenance Mult."}
PENNY = Decimal("0.01")
FIVE = Decimal(5)
MAX_DISPLAY_PENCE = 9_007_199_254_740_991


def _decimal(raw):
    """Optional numeric pricing evidence. Blank settings or cells never mean zero."""
    if raw is None or isinstance(raw, bool):
        return None
    try:
        number = Decimal(str(raw))
        if number.is_finite() and 0 <= number <= 1_000_000_000:
            return number
    except (ValueError, InvalidOperation):
        pass
    return None


def _display_number(raw):
    number = _decimal(raw)
    return str(number) if number is not None else None


def _pence(number):
    if number is None or number > Decimal(MAX_DISPLAY_PENCE) / 100:
        return None
    return int(number.quantize(PENNY, rounding=ROUND_HALF_UP) * 100)


def _ceil_five(number):
    return (number / FIVE).to_integral_value(rounding=ROUND_CEILING) * FIVE


def classify_price_offer(offer_pence, minimum_pence, recommended_pence=None, premium_pence=None):
    """Compare integer pence to available owner guides; premium is a reference band."""
    values = (offer_pence, minimum_pence, recommended_pence, premium_pence)
    valid = all(v is None or type(v) is int and 0 <= v <= MAX_DISPLAY_PENCE for v in values)
    coherent = (valid and minimum_pence is not None and minimum_pence > 0
                and (recommended_pence is None or recommended_pence >= minimum_pence)
                and (premium_pence is None or recommended_pence is not None and premium_pence >= recommended_pence))
    if not coherent:
        state = "insufficient_basis"
    elif offer_pence is None:
        state = "no_offer"
    elif offer_pence < minimum_pence:
        state = "below_minimum"
    elif recommended_pence is None:
        state = "meets_minimum"
    elif offer_pence < recommended_pence:
        state = "below_recommended"
    elif premium_pence is not None and offer_pence > premium_pence:
        state = "above_premium"
    else:
        state = "on_target"
    offer_known = coherent and offer_pence is not None
    return {
        "state": state, "offer_pence": offer_pence, "minimum_pence": minimum_pence,
        "recommended_pence": recommended_pence, "premium_pence": premium_pence,
        "to_minimum_pence": max(0, minimum_pence - offer_pence) if offer_known else None,
        "to_recommended_pence": max(0, recommended_pence - offer_pence) if offer_known and recommended_pence is not None else None,
        "over_premium_pence": max(0, offer_pence - premium_pence) if offer_known and premium_pence is not None else None,
    }


def price_source_inputs(settings_rows, special_rows, library_rows):
    """Read exact linked labels. Never fill an unknown multiplier with a tariff default."""
    values = {}
    for row in [*settings_rows, *special_rows]:
        if not isinstance(row, list) or len(row) < 2 or not isinstance(row[0], str):
            continue
        key = row[0].strip()
        values[key] = None if key in values else _display_number(row[1])
    settings = {key: values.get(label) for key, label in SETTING_LABELS.items()}
    services = {}
    if library_rows:
        headers = library_rows[0]
        for row in library_rows[1:]:
            if not row or not isinstance(row[0], str) or not row[0].strip():
                continue
            record = dict(zip(headers, row))
            services[row[0].strip()] = {
                key: _display_number(record.get(label)) if headers.count(label) == 1 else None
                for key, label in SERVICE_LABELS.items()
            }
    return settings, services


def _bands(minimum, multiplier, strength, loyalty, uplift):
    recommended = premium = None
    if (minimum is not None and multiplier is not None and multiplier > 0 and strength is not None
            and strength <= 1 and loyalty is not None and loyalty <= 1):
        recommended = max(minimum, _ceil_five(minimum * (1 + max(0, multiplier - 1) * strength) * (1 - loyalty)))
        if uplift is not None and uplift <= 1:
            premium = _ceil_five(recommended * (1 + uplift))
    return _pence(minimum), _pence(recommended), _pence(premium)


def job_service_guidance(data, workbook):
    """Jobs!S:AB for one selected service with reviewed travel and optional job overrides."""
    service, tier = data.get("service"), data.get("tier")
    if not isinstance(service, str) or service not in workbook["services"]:
        raise ValueError("Choose a current Cost Library service.")
    if tier not in ("retail", "trade", "maintenance"):
        raise ValueError("Choose the job’s pricing tier.")
    inputs = workbook["services"][service]["guidance_inputs"]
    settings = workbook["price_settings"]
    tint = tier in ("trade", "retail") and service.casefold().startswith("window tint")
    rate = _decimal(settings.get(("tint_" if tint else "") + tier + "_rate"))
    defaults = {key: _decimal(inputs.get(key)) for key in ("hours", "materials", "consumables")}
    overrides = {key: data[key] for key in defaults if data.get(key) not in ("", None)}
    figures = {**defaults, **{key: _decimal(value) for key, value in overrides.items()}}
    travel = _decimal(data.get("travel"))
    if travel is None or any(figures[k] is None for k in overrides):
        raise ValueError("Enter a travel charge, including zero for workshop work, and valid job figures.")
    hours, materials, consumables = (figures[k] for k in ("hours", "materials", "consumables"))
    labour = hours * rate if hours is not None and rate else None
    if data.get("minutes") not in (None, ""):
        minutes = _decimal(data["minutes"])
        if minutes is None or minutes != minutes.to_integral_value() or "hours" not in overrides:
            raise ValueError("Enter valid total job hours.")
        # The form displays decimal hours. A saved whole-minute allowance
        # must not jump a £5 boundary because the displayed hours rounded up.
        labour = minutes * rate / 60 if rate else None
    if "consumables" not in overrides:
        fraction = _decimal(settings.get("consumable_fraction"))
        consumables = (max(consumables, labour * fraction)
                       if None not in (consumables, labour, fraction) and fraction <= 1 else None)
    minimum = None
    if None not in (labour, materials, consumables):
        minimum = _ceil_five(labour + materials + consumables + travel)
    loyalty = _decimal(workbook.get("customer_loyalty")) if tier == "trade" else Decimal(0)
    notes = [f"Includes £{travel:.2f} travel." + (f" Labour £{rate:.2f}/hr." if rate else "")]
    if overrides:
        notes.append("Job overrides: " + ", ".join(overrides) + ".")
    if tier == "trade":
        if data.get("loyalty_percent") not in (None, ""):
            percent = _decimal(data["loyalty_percent"])
            if percent is None or percent > 100:
                raise ValueError("Use a customer loyalty percentage between 0 and 100.")
            loyalty = percent / 100
            notes.append(f"Owner-entered customer loyalty {percent:f}%.")
        elif loyalty is not None:
            notes.append(f"Customer loyalty {loyalty * 100:f}% from the matching Customers worksheet entry.")
        else:
            notes.append("Enter the agreed customer loyalty percentage, including zero if applicable, to see the recommended and premium prices.")
    multiplier = _decimal(inputs.get(tier + "_multiplier"))
    strength = _decimal(settings.get("uplift_strength"))
    uplift = _decimal(settings.get(("trade" if tier == "trade" else "retail") + "_premium"))
    values = _bands(minimum, multiplier, strength, loyalty, uplift)
    def percent(fraction):
        return None if fraction is None else format((fraction * 100).quantize(Decimal(".01")).normalize(), "f")
    recommended_uplift = max(0, multiplier - 1) * strength if multiplier is not None and strength is not None else None
    if any(value is None for value in values) and loyalty is not None:
        notes.append("Some rate or service inputs are unavailable in the workbook.")
    return dict(classify_price_offer(None, *values), source="job_service_sheet",
                basis=f"{service} · {tier.title()} · Jobs worksheet, single-service scope.", assumptions=notes,
                calculation={"hours": str(hours) if hours is not None else None, "rate_pence": _pence(rate),
                             "labour_pence": _pence(labour), "materials_pence": _pence(materials),
                             "consumables_pence": _pence(consumables), "travel_pence": _pence(travel),
                             "recommended_uplift_percent": percent(recommended_uplift) if values[1] is not None else None,
                             "loyalty_percent": percent(loyalty) if values[1] is not None else None,
                             "premium_uplift_percent": percent(uplift) if values[2] is not None else None})


def combined_job_service_guidance(data, workbook):
    """Price each distinct service using the current worksheet, then add shared travel once."""
    names = data.get("services")
    if not isinstance(names, list) or not 2 <= len(names) <= 8 or any(
            not isinstance(name, str) or name not in workbook["services"] for name in names
    ) or len(set(names)) != len(names):
        raise ValueError("Choose 2 to 8 different current Cost Library services.")
    if any(data.get(key) not in (None, "") for key in ("service", "hours", "minutes", "materials", "consumables")):
        raise ValueError("Whole-job hours and costs cannot be applied to every service.")
    travel = _decimal(data.get("travel"))
    if travel is None or travel != travel.quantize(PENNY):
        raise ValueError("Enter a travel charge to the nearest penny, including zero for workshop work.")
    travel_pence = _pence(travel)
    lines = []
    for name in names:
        line = job_service_guidance(dict(service=name, tier=data.get("tier"), travel="0",
                                         loyalty_percent=data.get("loyalty_percent")), workbook)
        lines.append({"service": name, **line})
    amounts = []
    for key in ("minimum_pence", "recommended_pence", "premium_pence"):
        values = [line[key] for line in lines]
        total = travel_pence + sum(values) if all(v is not None for v in values) else None
        amounts.append(total if total is None or total <= MAX_DISPLAY_PENCE else None)
    assumptions = ["Uses each service’s standard Cost Library allowance and pricing rules. Travel is added once after the service prices.",
                   "Check for overlapping work before quoting. Missing line prices are not treated as zero."]
    return dict(classify_price_offer(None, *amounts), source="combined_job_service_sheet",
                basis=f"{len(lines)} services · {data['tier'].title()} · one job",
                lines=lines, travel_pence=travel_pence, assumptions=assumptions)


def quick_quote_guidance(data, result, workbook=None):
    """Worksheet one-service pricing or the separate owner-entered manual scenario."""
    offer = _pence(_decimal(data.get("quoted_price")))
    if workbook is None:
        complete = all(_decimal(data.get(k)) is not None for k in ("hours", "materials", "consumables", "overhead"))
        minimum = _pence(_decimal(result.get("cost_based_target"))) if complete else None
        return dict(classify_price_offer(offer, minimum), source="manual_estimate", service_confirmed=False,
                    assumptions=["Based on your entered hours, rate and costs. A selected Cost Library service supplies the workbook bands."])

    service = data.get("service", "")
    item = workbook.get("services", {}).get(service, {})
    raw = item.get("guidance_inputs", {})
    settings = workbook.get("price_settings") or {}
    tier = data.get("tier", "retail")
    tint = service.casefold().startswith("window tint")
    charge_rate = _decimal(settings.get(("tint_" if tint else "") + tier + "_rate"))
    retail_rate = _decimal(settings.get("retail_rate"))
    allowance = _decimal(settings.get("consumable_fraction"))
    hours, materials, consumables = (_decimal(raw.get(key)) for key in ("hours", "materials", "consumables"))
    multiplier = _decimal(raw.get(tier + "_multiplier"))
    strength = _decimal(settings.get("uplift_strength"))
    uplift = _decimal(settings.get(tier + "_premium"))
    adjusted = data.get("use_job_figures") is True
    overhead = Decimal(0)
    if adjusted:
        hours, materials, consumables, overhead = (_decimal(data.get(k)) for k in ("hours", "materials", "consumables", "overhead"))
    minimum = None
    cost_inputs = (charge_rate, hours, materials, consumables, overhead)
    has_consumables = adjusted or (retail_rate is not None and retail_rate > 0 and allowance is not None and allowance <= 1)
    if tier in ("trade", "retail") and all(v is not None for v in cost_inputs) and charge_rate > 0 and has_consumables:
        # Quick Quote Intake!S uses retail labour for its consumables allowance.
        # Jobs!N lets the owner enter an exact consumable amount for custom scope.
        if not adjusted:
            consumables = max(consumables, hours * retail_rate * allowance)
        minimum = _ceil_five(hours * charge_rate + materials + consumables + overhead)

    if adjusted:
        assumptions = ["Your entered hours, materials, consumables and overhead use this service’s live rate and price bands."]
    else:
        assumptions = ["One selected Cost Library service, standard scope, with no separate travel charge."]
    if tier == "trade":
        assumptions.append("Standard trade pricing before any customer-specific loyalty discount.")
    if not adjusted and (_decimal(data.get("overhead")) or 0) > 0:
        assumptions.append("The separate overhead entered in the calculator is outside these worksheet bands.")
    values = _bands(minimum, multiplier, strength, Decimal(0), uplift)
    if any(value is None for value in values):
        assumptions.append("Some worksheet inputs are unavailable for this service or tier.")
    return dict(classify_price_offer(offer, *values),
                source="adjusted_service_estimate" if adjusted else "quick_quote_sheet",
                service_confirmed=bool(item), assumptions=assumptions,
                hourly_rate_pence=_pence(charge_rate),
                hourly_rate=str(charge_rate) if charge_rate and charge_rate > 0 else None)


def private_bodywork_price_range(*, workbook, service, tier, scope, complete,
                                 hours_bounds, replacement_material_pence,
                                 consumables, overhead):
    """Price two reviewed planning scenarios against one loaded worksheet snapshot.

    Internal calculation only. Callers must validate stage coverage, same repair
    scope and the saved kit revision before supplying the replacement material
    bounds. No VAT basis is available from this worksheet pricing engine; do not
    compare against a proposed customer price or treat this as an approved quote.
    """
    if complete is not True or scope not in ("panel", "blend"):
        raise ValueError("Complete the included stages and confirm paint scope first.")
    if not isinstance(service, str) or not service or service not in workbook.get("services", {}):
        raise ValueError("Choose a current Cost Library service.")
    if tier not in ("trade", "retail"):
        raise ValueError("Choose the reviewed pricing tier.")
    if not isinstance(hours_bounds, (tuple, list)) or len(hours_bounds) != 2:
        raise ValueError("Enter both active labour bounds.")
    hours = tuple(_decimal(value) for value in hours_bounds)
    if (any(value is None or value > 500 or value != value.quantize(PENNY) for value in hours)
            or hours[0] > hours[1] or hours[1] == 0):
        raise ValueError("Enter ordered active hours, up to 500 and two decimal places.")
    if (not isinstance(replacement_material_pence, (tuple, list)) or len(replacement_material_pence) != 2
            or any(type(value) is not int or not 0 <= value <= 100_000_000
                   for value in replacement_material_pence)
            or replacement_material_pence[0] > replacement_material_pence[1]):
        raise ValueError("Review the complete replacement materials range.")
    extras = tuple(_decimal(value) for value in (consumables, overhead))
    if any(value is None or value > 1_000_000 or value != value.quantize(PENNY) for value in extras):
        raise ValueError("Review consumables and overhead, including explicit zero if none.")

    # The full replacement amount is passed as the custom material figure, never
    # added to the standard service allowance. No offer is passed into either end.
    bands = [
        quick_quote_guidance(dict(service=service, tier=tier, use_job_figures=True,
                                  hours=hour, materials=Decimal(pence) / 100,
                                  consumables=extras[0], overhead=extras[1]), {}, workbook=workbook)
        for hour, pence in zip(hours, replacement_material_pence)
    ]
    minimum = tuple(band["minimum_pence"] for band in bands)
    rate = bands[0]["hourly_rate_pence"]
    if (not rate or rate != bands[1]["hourly_rate_pence"]
            or any(value is None for value in minimum) or minimum[0] > minimum[1]):
        raise ValueError("The current Cost Library rate or minimum is unavailable.")

    def optional_range(key):
        values = tuple(band[key] for band in bands)
        return list(values) if all(value is not None for value in values) and values[0] <= values[1] else None

    return dict(service=service, tier=tier, scope=scope, source="adjusted_service_estimate",
                hourly_rate_pence=rate, hours=[str(value) for value in hours],
                replacement_material_pence=list(replacement_material_pence),
                consumables_pence=_pence(extras[0]), overhead_pence=_pence(extras[1]),
                minimum_pence=list(minimum), recommended_pence=optional_range("recommended_pence"),
                premium_pence=optional_range("premium_pence"),
                vat_basis="unverified", offer_comparison_available=False,
                requires_owner_approval=True, estimate_subject_to_inspection=True)
