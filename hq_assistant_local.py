"""Owner-only local HQ lookups, with no AI provider call."""
from contextlib import closing
from datetime import datetime, timedelta
import json
import os
from pathlib import Path
import re
import sqlite3
from zoneinfo import ZoneInfo

from assistant_memory import history as assistant_history
from customer_request_store import storage_ready
from hq_core_records import work_summary, recent_work_records, read_work_record
from hq_assistant_jobs import job_lookup, job_query
from hq_assistant_quote import quote_reply
from hq_spending_reader import build_spending_report


class LocalRecordsUnavailable(Exception):
    pass


_COMMANDS = frozenset({
    "hq work summary",
    "show hq work summary",
    "show my hq work summary",
    "give me my hq work summary",
    "what is my hq work summary",
    "how many internal work records do i have",
})
_RECENT_COMMANDS = {
    "hq recent jobs": "job",
    "show my hq jobs": "job",
    "hq recent quotes": "quote",
    "show my hq quotes": "quote",
}
_RECORD_PATTERN = re.compile(r"(?:show )?hq (?:work )?record ([0-9a-f]{32})")

_SPENDING_QUERIES = {
    "upcoming": re.compile(
        r"(?:(?:what|which) bills (?:are (?:due|outstanding)|do (?:i|we) (?:owe|need to pay)|"
        r"are coming (?:up|out))(?: (?:next|today|tomorrow|this week|next week|next month))?"
        r"|(?:show|list)(?: me)? (?:my |our )?(?:upcoming|overdue|outstanding) bills)"
    ),
    "bills": re.compile(
        r"(?:(?:what|which) bills (?:did (?:i|we) pay|have (?:i|we) paid|am i paying|are we paying)"
        r"|(?:show|list)(?: me)? (?:my |our |the )?bills(?: (?:i|we) paid)?"
        r"|what (?:are|were) (?:my|our) bills|how much did (?:i|we) spend on bills|what bills)"
    ),
    "cutbacks": re.compile(
        r"(?:(?:what|where) (?:can|could|should) (?:i|we) (?:cut back(?: on)?|cut costs|save money)"
        r"|what (?:can|could|should) (?:i|we) spend less on"
        r"|(?:show(?: me)?|review) (?:my|our) spending habits|what are (?:my|our) spending habits)"
    ),
}
_UK = ZoneInfo("Europe/London")


def _spending_period(command):
    command = command.removeprefix("please ").removesuffix(" please").removesuffix(",")
    command = command.removeprefix("can you ").removeprefix("please ")
    previous = command.endswith(" last month")
    command = command.removesuffix(" last month") if previous else command.removesuffix(" this month")
    for intent, pattern in _SPENDING_QUERIES.items():
        if pattern.fullmatch(command):
            end = datetime.now(_UK).date()
            if previous:
                end = end.replace(day=1) - timedelta(days=1)
            return intent, end.replace(day=1), end
    return None


def _saved_finance_source(start, end):
    # get_source() can refresh Google. Chat only reads the last successful
    # snapshot, and opening the database read-only avoids initialising it here.
    root = os.environ.get("HQ_DATA_DIR", "")
    if not storage_ready() or not root:
        return None
    path = (Path(root) / "customer_requests.sqlite3").resolve()
    try:
        with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True, timeout=2)) as db:
            db.row_factory = sqlite3.Row
            db.execute("BEGIN")
            row = db.execute("SELECT data FROM finance_live_source_snapshot WHERE id=1").fetchone()
            source = json.loads(row[0]) if row else None
            if isinstance(source, dict) and isinstance(source.get("entries"), list):
                from hq_expense_calibration import expense_report
                source["entries"], _ = expense_report(db, source["entries"], start, end)
            return source
    except (sqlite3.Error, ValueError, OSError, KeyError, TypeError, AttributeError):
        return None


def _source_text(value):
    # Values are worksheet labels. Keep the assistant transcript readable even
    # for a malformed source label containing line breaks or a long reference.
    return " ".join(value.split())[:120]


def _spending_reply(intent, start, end):
    if intent == "upcoming":
        return ("For upcoming or overdue payments, open Finance → Money overview → "
                "Reported balance & upcoming pressure to review recorded commitments. "
                "Ask “What bills did I pay this month?” for the payees already in the Monzo worksheet.")
    source = _saved_finance_source(start.isoformat(), end.isoformat())
    from hq_finance_live_source import source_statuses
    if not isinstance(source, dict) or not isinstance(source.get("entries"), list):
        return "Open Finance → Money overview and refresh the connected transactions. A usable spending snapshot is unavailable."
    statuses = source_statuses(source)
    feed = statuses["monzo"]
    if feed["state"] != "current":
        return "Open Finance → Money overview and refresh the connected transactions. A usable spending snapshot is unavailable."
    if intent == "cutbacks" and statuses["overrides"]["state"] != "current":
        return "Open Finance → Money overview and refresh the workbook category overrides before reviewing possible cutbacks."
    try:
        refreshed = datetime.fromisoformat(feed["refreshed"]).astimezone(_UK)
        report = build_spending_report(source["entries"], start.isoformat(), end.isoformat())
    except (ValueError, TypeError, KeyError, AttributeError):
        return "The saved spending data needs a refresh. Open Finance → Money overview and refresh the connected transactions."
    coverage = report["coverage"]
    footer = f"Workbook snapshot refreshed {refreshed:%d %b %Y at %H:%M} UK time."
    if coverage["last_day"]:
        footer += f" Latest recorded movement: {coverage['last_day']}."
    period = f"{start:%d %b}–{end:%d %b %Y}"
    if not coverage["observed_in_period"]:
        return f"The saved feed contains no entries for {period}.\n{footer} Refresh it in Money overview."
    if coverage["partial"]:
        footer += " The feed spans only part of this period."
    if intent == "bills":
        bills = report["source_bills"]
        if not bills["count"]:
            return f"No outgoing payments are labelled Bills for {period} in this snapshot.\n{footer}"
        lines = [f"For {period}, the feed originally labelled {_money(bills['pence'])} across "
                 f"{bills['count']} outgoing payment{'s' if bills['count'] != 1 else ''} as Bills."]
        for payee in bills["payees"][:8]:
            name = _source_text(payee["name"])
            hint = f" ({_source_text(payee['purpose'])}, {payee['basis']})" if payee["purpose"] else ""
            lines.append(f"• {name}{hint} — {_money(payee['pence'])}, {payee['count']} "
                         f"payment{'s' if payee['count'] != 1 else ''}, latest {payee['last_day']}.")
        if len(bills["payees"]) > 8:
            lines.append(f"Showing 8 of {len(bills['payees'])} payee and purpose groups. Open See your bills in the spending reader for all of them.")
    else:
        reviews = report["review_items"][:3]
        if not reviews:
            return (f"I found no eligible repeated software or flexible purchases, or identified fees to review "
                    f"for {period}. Check the payee breakdown for other costs.\n{footer}")
        lines = [f"For {period}, these spending patterns are worth reviewing:"]
        for item in reviews:
            lines.append(f"• {_source_text(item['payee'])} — {_money(item['pence'])} across {item['count']} "
                         f"payment{'s' if item['count'] != 1 else ''}. {item['reason']} {item['action']}")
        lines.append("Amounts are gross debits. Any saving depends on which charges you can change.")
    return "\n".join([*lines, footer])


def _money(pence):
    return "Not priced" if pence is None else f"£{pence / 100:,.2f}"


def _result(reply):
    return {
        "reply": reply,
        "mode": "hq_records_local",
        "data_source": "internal_work_records_only",
        "payment_verified": False,
        "actions_executed": 0,
    }


def answer(message):
    """Handle explicit local commands only, without exporting stored records."""
    if not isinstance(message, str) or not message.strip() or len(message) > 3000:
        raise ValueError("Message must contain 1 to 3000 characters")
    quote = quote_reply(message, read_history=assistant_history)
    if quote is not None:
        return quote
    command = " ".join(message.casefold().split()).rstrip("?.!")
    spending = _spending_period(command)
    if spending:
        return {"reply": _spending_reply(*spending), "mode": "hq_spending_local",
                "data_source": "saved_monzo_worksheet", "payment_verified": False, "actions_executed": 0}
    record = _RECORD_PATTERN.fullmatch(command)
    if (command not in _COMMANDS and command not in _RECENT_COMMANDS
            and not record):
        # Do not forward malformed record lookups to the external AI provider.
        if command.startswith(("hq record ", "show hq record ",
                               "hq work record ", "show hq work record ")):
            raise ValueError("Use 'HQ record' followed by its 32-character HQ reference")
        query = job_query(command)
        if query is None:
            return None
        if not storage_ready():
            raise LocalRecordsUnavailable("HQ job storage is unavailable.")
        try:
            return dict(_result(job_lookup(*query)[:11990]), history_query=query[0], data_source="hq_job_history")
        except sqlite3.Error as exc:
            raise LocalRecordsUnavailable("HQ could not read the job cards. Please try again.") from exc
    if not storage_ready():
        raise LocalRecordsUnavailable("Persistent HQ records storage is unavailable; no records were read.")

    if command in _COMMANDS:
        snapshot = work_summary()
        count = snapshot["record_count"]
        statuses = snapshot["by_status"]
        breakdown = ", ".join(
            f"{state.replace('_', ' ')}: {number}"
            for state, number in statuses.items() if number
        ) or "no records"
        return _result(
            f"HQ internal work records: {count} (including synthetic TEST records). "
            f"Statuses — {breakdown}.\n"
            f"Approved priced jobs counted: {snapshot['approved_priced_record_count']}. "
            f"Approved job prices (NOT collected): {_money(snapshot['approved_price_total_pence'])}.\n"
            f"Planned deposits (NOT confirmed received): {_money(snapshot['planned_deposit_total_pence'])}. "
            f"Conditional remainder after planned deposits (NOT verified outstanding): "
            f"{_money(snapshot['conditional_remainder_pence'])}.\n"
            f"Approved records with missing or inconsistent amounts: "
            f"{snapshot['approved_amounts_incomplete_count']}. "
            f"Synthetic approved TEST records excluded from these financial totals: "
            f"{snapshot['excluded_synthetic_approved_record_count']}.\n"
            "Verified cash received and actual unpaid balances: unavailable; "
            "payment reconciliation is not connected. These are owner-entered plans, "
            "not verified invoices, revenue, bank balances or customer payments. "
            "External Square, Sheets and bank data are excluded. "
            "No changes, messages or bookings were made."
        )

    if command in _RECENT_COMMANDS:
        kind = _RECENT_COMMANDS[command]
        rows = recent_work_records(kind, limit=5)
        if not rows:
            return _result(f"No internal HQ {kind} records found. This is not an external bookings or invoices search.")
        lines = [f"Latest {len(rows)} internal HQ {kind} records (up to 5):"]
        for item in rows:
            prefix = "TEST · " if item["source_request_id"].startswith("TEST-") else ""
            lines.append(
                f"- {prefix}{item['service']} · {item['status'].replace('_', ' ')} "
                f"· {_money(item['price_pence'])} · HQ record {item['id']}"
            )
        lines.append(
            "To inspect a record privately, type HQ record followed by its reference. "
            "Prices are owner-entered, not verified income or payments. "
            "No contacts, bookings or payments were changed."
        )
        return _result("\n".join(lines))

    item = read_work_record(record.group(1))
    test = "SYNTHETIC TEST RECORD — " if item["source_request_id"].startswith("TEST-") else ""
    price = item["price_pence"]
    deposit = item["deposit_pence"]
    valid_price = type(price) is int and 0 <= price <= 100000000
    valid_deposit = type(deposit) is int and 0 <= deposit <= 100000000
    consistent = valid_price and valid_deposit and deposit <= price
    if item["status"] == "cancelled":
        remainder = "Not applicable (cancelled)"
    elif consistent:
        remainder = _money(price - deposit)
    else:
        remainder = "Unavailable (missing or inconsistent amounts)"
    price_label = _money(price) if valid_price else "Unavailable (missing or invalid)"
    deposit_label = _money(deposit) if valid_deposit else "Unavailable (missing or invalid)"
    return _result(
        f"{test}HQ {item['kind']} record {item['id']}\n"
        f"Customer: {item['name']}\n"
        f"Vehicle: {item['make']} {item['model']} {item['model_year']} · {item['registration'] or 'Registration not supplied'}\n"
        f"Service: {item['service']}\n"
        f"Status: {item['status'].replace('_', ' ')}\n"
        f"Preferred date/time (unconfirmed): {item['preferred_date'] or 'Not supplied'} "
        f"{item['preferred_time'] or ''}\n"
        f"Notes: {item['notes'] or 'None'}\n"
        f"Owner-entered price (not payment): {price_label}; "
        f"planned deposit (NOT confirmed received): {deposit_label}; "
        f"conditional remainder after planned deposit (NOT verified outstanding): {remainder}.\n"
        "Private local HQ lookup only. This result is not included in external AI chat context. "
        "No customer contacted, booking made or payment processed."
    )
