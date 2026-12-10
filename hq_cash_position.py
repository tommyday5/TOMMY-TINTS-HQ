"""Pure 14-day cash evidence arithmetic; not a bank adapter or a second ledger.

Callers must independently establish account scope, booked/cleared balance,
commitment identity and exact settlement allocation. Never construct these
inputs from invoice reminders, generic transaction descriptions or owner
planning balances. No network, database or payment side effects.
"""
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

LONDON = ZoneInfo("Europe/London")


def _stamp(value):
    if not isinstance(value, str):
        raise ValueError("Missing evidence timestamp")
    parsed = datetime.fromisoformat(value)
    if parsed.tzinfo is None:
        raise ValueError("Missing timestamp offset")
    return parsed


def _day(value):
    if not isinstance(value, str):
        raise ValueError("Missing evidence date")
    parsed = date.fromisoformat(value)
    if parsed.isoformat() != value:
        raise ValueError("Invalid evidence date")
    return parsed


def _pence(value, signed=False):
    if type(value) is not int or (not signed and value < 0):
        raise ValueError("Exact integer pence required")
    return value


def _identity(value):
    if not isinstance(value, str) or not value.strip() or value != value.strip():
        raise ValueError("Exact source identity required")
    return value


def _unique(rows):
    unique = {}
    for row in rows:
        key = _identity(row["id"])
        if key in unique and unique[key] != row:
            raise ValueError("Conflicting source identity")
        unique[key] = row
    return list(unique.values())


def position(now, opening, commitments, allocations, *, coverage_complete=False):
    """Compute a checked-only scenario, starting today and ending day 14 inclusive.

    opening: independently verified cleared GBP business account snapshot.
    commitments: canonical original still-relevant obligations (not a mix of
    original and remaining values). confirmed items must belong to this cash
    scope. Include explicit disputed/uncertain items only as excluded context.
    allocations: exact matched cleared debits included in the opening balance,
    one full debit per evidence ID for this initial slice; split debits need
    upstream reconciliation and are withheld here. Never pass pending payouts.
    """
    if not isinstance(now, datetime) or now.tzinfo is None:
        raise ValueError("Offset-aware clock required")
    today = now.astimezone(LONDON).date()
    through = today + timedelta(days=13)
    result = dict(as_of=today.isoformat(), through=through.isoformat(),
                  opening_pence=None, opening_at=None, opening_source=None,
                  checked_unpaid_pence=None, no_new_income_pence=None,
                  first_shortfall_day=None, complete=False, rows=[],
                  excluded=[], reason=None)
    try:
        if not opening:
            raise ValueError("Cleared bank evidence unavailable")
        cutoff = _stamp(opening["at"])
        if cutoff > now:
            raise ValueError("Opening evidence is in the future")
        account = _identity(opening["account"])
        source = _identity(opening["id"])
        if (opening.get("scope") != "business" or opening.get("currency") != "GBP"
                or opening.get("cleared_verified") is not True):
            raise ValueError("Verified cleared GBP business cash required")
        cash = _pence(opening["pence"], signed=True)
        result.update(opening_pence=cash, opening_at=cutoff.isoformat(),
                      opening_source=source)
        if cutoff.astimezone(LONDON).date() != today:
            raise ValueError("Historical cleared snapshot; current cash scenario withheld")
        obligations = {}
        excluded = []
        for row in _unique(commitments):
            state = row["state"]
            if row.get("scope") != "business" or row.get("currency") != "GBP":
                raise ValueError("Commitment scope or currency not established")
            if state in ("disputed", "uncertain"):
                excluded.append(dict(id=row["id"], state=state))
                continue
            if state != "confirmed" or row.get("account") != account:
                raise ValueError("Commitment identity or cash scope not established")
            obligations[row["id"]] = dict(id=row["id"], due=_day(row["due"]),
                                            remaining=_pence(row["pence"]))
        for row in _unique(allocations):
            target = row["commitment_id"]
            if (target not in obligations or row.get("account") != account
                    or row.get("currency") != "GBP"
                    or row.get("state") != "cleared_exact_match"
                    or row.get("included_in_opening") is not True
                    or _stamp(row["posted_at"]) > cutoff):
                raise ValueError("Settlement identity or opening cutoff not established")
            amount = _pence(row["pence"])
            if amount == 0 or amount > obligations[target]["remaining"]:
                raise ValueError("Invalid settlement allocation")
            obligations[target]["remaining"] -= amount
        active = sorted((r for r in obligations.values()
                         if r["due"] <= through and r["remaining"]),
                        key=lambda r: (r["due"], r["id"]))
        remaining_cash = cash
        shortfall = today if cash < 0 else None
        rows = []
        for row in active:
            remaining_cash -= row["remaining"]
            effective_day = max(today, row["due"])
            if remaining_cash < 0 and shortfall is None:
                shortfall = effective_day
            rows.append(dict(id=row["id"], due=row["due"].isoformat(),
                             unpaid_pence=row["remaining"],
                             scenario_after_pence=remaining_cash))
        result.update(checked_unpaid_pence=cash-remaining_cash,
                      no_new_income_pence=remaining_cash,
                      first_shortfall_day=shortfall.isoformat() if shortfall else None,
                      rows=rows, excluded=excluded,
                      complete=coverage_complete is True and not excluded)
        if not result["complete"]:
            result["reason"] = "Incomplete evidence; checked commitments only"
    except (KeyError, TypeError, ValueError, OverflowError):
        # Preserve an independently valid opening snapshot, but never a partial
        # calculation after an ambiguous identity, payment or cutoff.
        result["reason"] = "Cash scenario withheld: missing, stale or ambiguous evidence"
    return result
