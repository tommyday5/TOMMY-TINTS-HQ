"""PDF renderer for a private HQ job-cost snapshot, never a customer document."""

from reportlab.platypus import Spacer

from hq_pdf_brand import amounts, build_pdf, metadata, p


def _money(pence):
    return "Not recorded" if pence is None else f"£{pence / 100:,.2f}"


def _time(minutes):
    return "Not recorded" if minutes is None else f"{minutes // 60}h {minutes % 60}m"


def _ledger_amount(work, key):
    total = work[f"{key}_recorded_total_pence"]
    if total is not None:
        return _money(total)
    known = work[f"{key}_known_pence"]
    if known is not None:
        return f"{_money(known)} known only"
    return "Unknown" if work[f"{key}_entry_count"] else "Not recorded"


def _entry_label(name, count):
    return f"{name} ({count} {'entry' if count == 1 else 'entries'})"


def render(work):
    """Build from the exact recorded-cost calculation used by the HTML view."""
    actual = work["actual_time_costs"]
    vehicle = " · ".join(filter(None, (
        " ".join(filter(None, (work["make"], work["model"]))), work["registration"],
    )))
    story = [
        p("PRIVATE • INTERNAL USE ONLY", "heading"),
        p("Not a customer statement, invoice, proof of payment or final profit report.", "muted"),
        Spacer(1, 10),
        metadata((("Vehicle", vehicle or "Not recorded"), ("Customer", work["customer_name"]),
                  ("Service", work["service"]))),
        Spacer(1, 9),
        p(f"HQ ref: {work['id']} · Revision {work['revision']} · {work['status'].replace('_', ' ')}", "muted"),
        Spacer(1, 9),
        p("Time and price", "subheading"),
        amounts([
            (actual["expected_source"] or "Expected time", _time(actual["expected_minutes"])),
            ("Saved active working time", _time(actual["saved_minutes"])),
            ("Approved customer price", _money(actual["approved_price_pence"])),
        ]),
    ]
    if actual["approved_price_pence"] is None and work["price_pence"] is not None:
        story.append(p(f"Proposed (not approved): {_money(work['price_pence'])}.", "muted"))
    if actual["open_timer_state"]:
        story.append(p("Unsaved timer time is excluded from this review.", "muted"))
    if actual["variance_minutes"] is not None:
        variance = actual["variance_minutes"]
        detail = f"{_time(abs(variance))} {'over' if variance > 0 else 'under'} estimate" if variance else "At estimate"
        story.append(p(detail + ".", "muted"))
    story.extend([Spacer(1, 9), p("Recorded cost allocations", "subheading")])
    total = work["recorded_three_ledger_total_pence"]
    known = work["partial_known_three_ledger_pence"]
    total_row = (
        ("Recorded three-ledger total", _money(total)) if total is not None else
        ("Known portion only · incomplete", _money(known)) if known is not None else
        ("Three-ledger total", "Not determinable")
    )
    story.append(amounts([
        (_entry_label("Workshop labour", work["labour_entry_count"]), _ledger_amount(work, "labour")),
        (_entry_label("Materials consumed", work["material_entry_count"]), _ledger_amount(work, "material")),
        (_entry_label("Other expenses / overhead", work["expense_entry_count"]), _ledger_amount(work, "expense")),
        total_row,
    ], highlight_last=True))
    story.append(p("Coverage is limited to saved active allocations. Missing costs are not zero; this does not include historical aggregate costs.", "muted"))
    if actual["recorded_contribution_pence"] is not None:
        story.append(p("Approved price less recorded costs only: " +
                       _money(actual["recorded_contribution_pence"]) + ". This is not final profit.", "body"))
    elif actual.get("known_cost_shortfall_pence") is not None:
        story.append(p("Recorded costs already exceed the approved price by " +
                       _money(actual["known_cost_shortfall_pence"]) + ". This is not a final loss calculation.", "body"))
    if work["kind"] == "job":
        customer = work["customer_cost_explanation"]
        trade_default = customer.get("sale_rate_source") == "trade_default"
        rate_label = "Standard Trade rate per hour" if trade_default else "Saved customer hourly rate"
        story.extend([Spacer(1, 9), p("Charge-out comparison · private review", "subheading"),
                      amounts([
                          (rate_label, _money(customer["sale_rate_pence"])),
                          ("Labour charge-out value", _money(customer["labour_value_pence"])),
                          ("Calculated recorded work value", _money(customer["calculated_value_pence"])),
                          ("Calculated value minus recorded price", _money(customer["difference_pence"])),
                      ]),
                      p("The customer sale rate is separate from internal labour cost. This calculation is not a customer quote.", "muted")])
        if trade_default:
            story.append(p("Standard Trade valuation only. No job-specific rate or agreed price was changed.", "muted"))
    if work.get("historical_cost_baseline"):
        story.append(p("Separate historical aggregate evidence is available on the HQ review. It is not added to this PDF's detailed allocations.", "muted"))
    return build_pdf("Private cost review", story)
