"""Private spending evidence from the validated, read-only Monzo worksheet snapshot."""

import calendar
from collections import Counter, defaultdict
from datetime import date, timedelta
from statistics import median


TRANSACTION_PREVIEW = 12
MAX_REVIEW_ITEMS = 8
UNKNOWN_PAYEE = "Payee not supplied"

# Only these explicit source categories qualify for a spending review. Payee names
# and transaction descriptions never classify a bill or make a payment optional.
REVIEW_CATEGORIES = {
    "software": "software",
    "subscriptions": "software",
    "bank fees": "fees",
    "processing fees": "fees",
    "fees": "fees",
    "meals": "flexible",
    "eating out": "flexible",
    "entertainment": "flexible",
}
REVIEW_METHODS = {"card payment", "direct debit", "subscription", "fee", "bank fee"}


def _label(raw, fallback=""):
    return " ".join((raw or "").split()) or fallback


def _category(row):
    return (_label(row.get("reader_category")) or _label(row.get("legacy_category"))
            or _label(row.get("category"), "Unclassified"))


def _previous_month(first):
    if first == date.min:
        return first
    return (first - timedelta(days=1)).replace(day=1)


def _comparison_period(start, end, calendar_aligned):
    # A selected month (or month to date) should align with the prior calendar
    # month. All other selections compare with the immediately preceding N days.
    if start == date.min:
        return None, None
    if calendar_aligned:
        previous = _previous_month(start)
        previous_last = calendar.monthrange(previous.year, previous.month)[1]
        complete_month = end.day == calendar.monthrange(end.year, end.month)[1]
        last_day = previous_last if complete_month else min(end.day, previous_last)
        return previous.isoformat(), previous.replace(day=last_day).isoformat()
    days = (end - start).days + 1
    if start.toordinal() <= days:
        return None, None
    return (start - timedelta(days=days)).isoformat(), (start - timedelta(days=1)).isoformat()


def _historical_windows(start, end, calendar_aligned):
    """The preceding six calendar months, newest first, compared at like cutoffs."""
    if not calendar_aligned:
        return {}
    full_month = end.day == calendar.monthrange(end.year, end.month)[1]
    windows = {}
    month = start
    for _ in range(6):
        if month == date.min:
            break
        month = _previous_month(month)
        last = calendar.monthrange(month.year, month.month)[1]
        through_day = last if full_month else min(last, end.day)
        windows[month.isoformat()[:7]] = (month.isoformat(), month.replace(day=through_day).isoformat())
    return windows


def _baseline(months, monthly_amounts, monthly_counts, gross):
    if len(months) < 3:
        return None
    amounts = [monthly_amounts[month] for month in months]
    active = sum(amount > 0 for amount in amounts)
    # An occasional merchant doesn't establish a usual monthly spending level.
    if active < 3 or 3 * active < 2 * len(months):
        return None
    typical = median(amounts)
    deviation = median([abs(amount - typical) for amount in amounts])
    # A flag needs all three: £10 material movement, 25% relative increase,
    # and at least three median absolute deviations above the normal level.
    increase = gross - typical
    return dict(months=len(months), first_month=months[-1], last_month=months[0],
                median_pence=int(typical + 0.5), median_count=median([monthly_counts[m] for m in months]),
                delta_pence=gross - int(typical + 0.5),
                unusual_increase=increase >= max(1000, typical / 4, 3 * deviation))


def _pattern(recent):
    months = len({row["day"][:7] for row in recent})
    if months < 2:
        return months, None
    # Multiple purchases, or changing amounts, cannot establish a fixed bill.
    if (len(recent) == months == 3
            and len({row["pence"] for row in recent}) == 1
            and len({_label(row.get("kind")).casefold() for row in recent}) == 1):
        days = sorted(date.fromisoformat(row["day"]) for row in recent)
        if all(24 <= (later - earlier).days <= 38 for earlier, later in zip(days, days[1:])):
            return months, "One equal debit to this payee in each of the last three calendar months."
    return months, f"Debits to this payee appear in {months} of the last three calendar months."


def _review(category, payee, previously_seen):
    kind = REVIEW_CATEGORIES.get(category.casefold())
    if not kind or payee["name"] == UNKNOWN_PAYEE:
        return None
    methods = {method.casefold() for method in payee["payment_types"]}
    if not methods.issubset(REVIEW_METHODS):
        return None
    # Exclude simple transfers, debt and statutory payments even if an inherited
    # tag looks flexible. Do not interpret a finance provider as a subscription.
    tokens = set(payee["name"].casefold().replace("-", " ").replace(".", " ").split())
    if tokens & {"finance", "leasing", "repayment", "repayments", "loans", "loan",
                 "hmrc", "hmcts", "dvla", "insurance", "council", "clearpay",
                 "klarna", "zilch", "court", "tax", "taxes", "payroll", "pension"}:
        return None
    repeated = payee["first_day"] != payee["last_day"] or previously_seen
    if kind != "fees" and not repeated:
        return None
    if kind == "software":
        reason = "Repeated payments under a software or subscription category."
        action = "Match the charges to invoices, then check which licences and plan features the business uses before the next renewal."
    elif kind == "fees":
        reason = "The feed labels the outflow as a fee."
        action = "Check the fee breakdown and compare the provider’s available pricing or payout options."
    else:
        reason = "Repeated payments in this spending category."
        action = "Look at the receipts and decide which purchases could fit a smaller budget next period."
    baseline = payee["baseline"]
    if baseline and baseline["unusual_increase"]:
        amount = baseline["delta_pence"]
        reason += f" Gross debits are £{amount / 100:,.2f} above this payee’s median within this category over {baseline['months']} comparable months."
    if payee["related_credit_count"]:
        reason += " This payee name also has credits in the period. Check those separately."
    return dict(kind=kind, category=category, payee=payee["name"], pence=payee["pence"],
                count=payee["count"], months_seen=payee["months_seen"],
                previous_pence=payee["previous_pence"], baseline=baseline, reason=reason, action=action)


def source_bill_payments(entries, start, end):
    """Keep originally labelled bills discoverable after categorisation, outside the spending totals."""
    payments = {}
    total = count = 0
    reclassified = False
    for row in entries:
        if not (start <= row["day"] <= end and row["pence"] < 0):
            continue
        if _label(row.get("kind")).casefold() == "pot transfer":
            continue
        if not any(_label(row.get(key)).casefold() == "bills" for key in ("category", "legacy_category")):
            continue
        current = _category(row)
        classified = current.casefold() != "bills"
        reclassified |= classified
        purpose = current if classified else _label(row.get("bill_detail"))
        basis = ("HQ category" if row.get("reader_category") else "workbook override") if classified else "workbook label"
        payee = _label(row.get("name"), UNKNOWN_PAYEE)
        key = (payee.casefold(), purpose.casefold(), basis)
        item = payments.setdefault(key, dict(name=payee, purpose=purpose, basis=basis, pence=0, count=0, last_day=row["day"]))
        item["count"] += 1
        item["pence"] -= row["pence"]
        item["last_day"] = max(item["last_day"], row["day"])
        total -= row["pence"]
        count += 1
    return dict(count=count, pence=total, reclassified=reclassified,
                payees=sorted(payments.values(), key=lambda x: (-x["pence"], x["name"].casefold(), x["purpose"].casefold())))


def build_spending_report(entries, start, end, *, mode=None, allow_reviews=True):
    """Group gross debits for an inclusive period. Input is get_source()['entries'].

    First/last observed source dates are a comparison guard, not a continuous
    statement-coverage claim. Incoming payments cannot net against purchases
    without allocation evidence, including when the payee name matches.
    """
    start_day, end_day = date.fromisoformat(start), date.fromisoformat(end)
    calendar_aligned = (mode not in ("30", "90", "180") and start_day.day == 1
                        and (start_day.year, start_day.month) == (end_day.year, end_day.month))
    previous_start, previous_end = _comparison_period(start_day, end_day, calendar_aligned)
    history_start = _previous_month(_previous_month(end_day.replace(day=1))).isoformat()
    windows = _historical_windows(start_day, end_day, calendar_aligned)
    observed_windows = set()
    monthly_amounts = defaultdict(Counter)
    monthly_counts = defaultdict(Counter)
    total_by_payee = Counter()
    payee_monthly_amounts = defaultdict(Counter)
    payee_monthly_counts = defaultdict(Counter)
    selected = defaultdict(list)
    previous_totals = Counter()
    recent = defaultdict(list)
    credits = defaultdict(Counter)
    seen_before = set()
    descriptions = {}
    excluded = dict(pot_count=0, credit_count=0, credit_pence=0)
    first = last = None
    observed_current = observed_previous = False
    observed_in_period = 0

    for row in entries:
        day = row["day"]
        first = day if first is None else min(first, day)
        last = day if last is None else max(last, day)
        in_period = start <= day <= end
        if in_period:
            observed_in_period += 1
        method = _label(row.get("kind"))
        if method.casefold() == "pot transfer":
            if in_period:
                excluded["pot_count"] += 1
            continue
        in_previous = bool(previous_start and previous_start <= day <= previous_end)
        if row["pence"]:
            observed_current |= in_period
            observed_previous |= in_previous
        month = day[:7]
        in_window = month in windows and day <= windows[month][1]
        if in_window and row["pence"] != 0:
            observed_windows.add(month)
        payee = _label(row.get("name"), UNKNOWN_PAYEE)
        payee_key = payee.casefold()
        if row["pence"] >= 0:
            if in_period and row["pence"] > 0:
                excluded["credit_count"] += 1
                excluded["credit_pence"] += row["pence"]
                if payee != UNKNOWN_PAYEE:
                    credit = credits[(payee_key, _category(row).casefold())]
                    credit["count"] += 1
                    credit["pence"] += row["pence"]
            continue
        category = _category(row)
        key = (category.casefold(), payee_key)
        if in_window:
            monthly_amounts[key][month] -= row["pence"]
            monthly_counts[key][month] += 1
            payee_monthly_amounts[payee_key][month] -= row["pence"]
            payee_monthly_counts[payee_key][month] += 1
        if in_period:
            total_by_payee[payee_key] -= row["pence"]
            selected[key].append(row)
            # Most recent spelling, with deterministic tie-breaking for rows
            # dated on the same day irrespective of source ordering.
            descriptions[key] = max(descriptions.get(key, ("", "", "")), (day, category, payee))
        if in_previous:
            previous_totals[key] -= row["pence"]
        if history_start <= day <= end and payee != UNKNOWN_PAYEE:
            recent[payee_key].append(row)
            if day < start and not row.get("hold_review") and method.casefold() in REVIEW_METHODS:
                seen_before.add(key)

    available = bool(observed_current and observed_previous and first <= previous_start and last >= end)
    previous_categories = Counter()
    for (category_key, _), amount in previous_totals.items():
        previous_categories[category_key] += amount

    # Dates throughout the snapshot establish only the observed source span.
    # A gap in an intervening month's external activity breaks the baseline.
    comparable_months = []
    if last and last >= end:
        for month, (month_start, _) in windows.items():
            if first > month_start or month not in observed_windows:
                break
            comparable_months.append(month)
    patterns = {key: _pattern(rows) for key, rows in recent.items()}
    # Report each credit at most once: where there's a single spending category
    # for the payee or the credit itself specifies one of the observed categories.
    # The relationship is by payee name only and never nets against a purchase.
    payee_categories = defaultdict(set)
    for category_key, payee_key in selected:
        payee_categories[payee_key].add(category_key)
    related_credits = defaultdict(Counter)
    for (payee_key, category_key), credit in credits.items():
        observed = payee_categories.get(payee_key, set())
        if len(observed) == 1:
            category_key = next(iter(observed))
        if category_key in observed:
            related_credits[(category_key, payee_key)].update(credit)

    categories = {}
    candidates = []
    for key, rows in selected.items():
        category_key, payee_key = key
        _, category, name = descriptions[key]
        rows.sort(key=lambda row: (row["day"], row.get("ref") or "", row["pence"],
                                   _label(row.get("kind"))), reverse=True)
        gross = sum(-row["pence"] for row in rows)
        previous_amount = previous_totals[key] if available else None
        months, pattern = patterns.get(payee_key, (0, None))
        labels = {_label(row.get("bill_detail")) for row in rows}
        bill_detail = labels.pop() if len(labels) == 1 else None
        credit = related_credits[key]
        baseline = _baseline(comparable_months, monthly_amounts[key], monthly_counts[key], gross) if name != UNKNOWN_PAYEE else None
        if baseline and baseline["unusual_increase"]:
            # A different worksheet category can make the subtotal spike while
            # total payments to this merchant stay flat. A review flag needs
            # the same material increase in the payee’s overall activity.
            combined = _baseline(comparable_months, payee_monthly_amounts[payee_key],
                                 payee_monthly_counts[payee_key], total_by_payee[payee_key])
            baseline["unusual_increase"] = bool(combined and combined["unusual_increase"])
        payee = dict(
            name=name, pence=gross, count=len(rows), first_day=rows[-1]["day"], last_day=rows[0]["day"],
            previous_pence=previous_amount, delta_pence=gross - previous_amount if available else None,
            payment_types=sorted({_label(row.get("kind"), "Method not supplied") for row in rows}),
            months_seen=months, pattern=pattern, bill_detail=bill_detail or None, baseline=baseline,
            transactions=[dict(day=row["day"], pence=-row["pence"],
                               kind=_label(row.get("kind"), "Method not supplied"),
                               **({"ref": row["ref"]} if row.get("ref") else {}))
                          for row in rows[:TRANSACTION_PREVIEW]],
            omitted_count=max(0, len(rows) - TRANSACTION_PREVIEW),
            related_credit_count=credit["count"], related_credit_pence=credit["pence"],
        )
        # A software/meal tag on one purchase shouldn't turn an unrelated
        # purchase at the same merchant into evidence of repeated use.
        review = None
        if allow_reviews and not any(row.get("hold_review") for row in rows):
            review = _review(category, payee, key in seen_before)
        payee["review"] = review["action"] if review else None
        if review:
            candidates.append(review)

        group = categories.setdefault(category_key, dict(
            name=category, count=0, pence=0, payees=[],
            previous_pence=previous_categories[category_key] if available else None,
        ))
        group["name"] = min(group["name"], category)
        group["count"] += len(rows)
        group["pence"] += gross
        group["payees"].append(payee)

    groups = sorted(categories.values(), key=lambda group: (-group["pence"], group["name"].casefold()))
    for group in groups:
        group["payees"].sort(key=lambda payee: (-payee["pence"], payee["name"].casefold()))
        group["delta_pence"] = group["pence"] - group["previous_pence"] if available else None

    def review_order(item):
        baseline = item["baseline"]
        above_usual = baseline["delta_pence"] if baseline and baseline["unusual_increase"] else 0
        return -above_usual, -item["pence"], -item["count"], item["category"].casefold(), item["payee"].casefold()

    candidates.sort(key=review_order)
    review_items = candidates[:MAX_REVIEW_ITEMS]
    for position, item in enumerate(review_items, 1):
        item["id"] = f"R{position}"
    ai_fields = ("id", "kind", "pence", "count", "months_seen", "previous_pence")
    ai_facts = []
    for item in review_items:
        baseline = item["baseline"]
        facts = {field: item[field] for field in ai_fields}
        facts.update(unusual_increase=bool(baseline and baseline["unusual_increase"]),
                     baseline_months=baseline["months"] if baseline else 0)
        ai_facts.append(facts)
    return dict(
        total_pence=sum(group["pence"] for group in groups), count=sum(group["count"] for group in groups),
        previous_pence=sum(previous_totals.values()) if available else None,
        categories=groups, source_bills=source_bill_payments(entries, start, end), review_items=review_items,
        ai_facts=ai_facts,
        comparison=dict(start=previous_start, end=previous_end, available=available),
        coverage=dict(first_day=first, last_day=last, observed_in_period=observed_in_period,
                      partial=bool(observed_in_period and (start < first or end > last))),
        excluded=excluded,
    )
