"""Private, unsaved comparisons of owner-reviewed cash and creditor proposals."""
from datetime import datetime
from zoneinfo import ZoneInfo
import secrets

from flask import abort, render_template, request, session

from hq_auth import required
from hq_creditor_cases import _amount

FIELDS = {
    "cash": "Cleared cash in this budget today",
    "existing": "All essential costs and existing payments due in the next 30 days",
    "reserve": "Cash buffer to keep untouched",
    "month_1": "Additional room left in the most recent completed month",
    "month_2": "Additional room left one month earlier",
    "month_3": "Additional room left two months earlier",
    "now": "One-off amount you are considering",
    "monthly": "New total monthly amount you are considering",
}
SCOPES = {"business": "Tommy Tints Ltd", "personal": "Personal"}


def compare(form, today):
    if form.get("scope") not in SCOPES:
        raise ValueError("Choose one budget. Do not combine company and personal money.")
    if form.get("cash_date") != today:
        raise ValueError("Check today's cleared cash before comparing a payment.")
    if form.get("reviewed") != "yes":
        raise ValueError("Confirm the figures were checked against statements and known commitments.")
    values = {key: _amount(form.get(key, "").strip()) for key in FIELDS}
    if any(value is None for value in values.values()):
        raise ValueError("An amount is missing. Use zero only if you checked it is zero.")
    first_room = max(0, values["cash"] - values["existing"] - values["reserve"])
    repeat_room = min(values[key] for key in ("month_1", "month_2", "month_3"))
    first_due = values["now"] + values["monthly"]
    return dict(first_due=first_due, first_room=first_room, repeat_room=repeat_room,
                first_gap=max(0, first_due-first_room), repeat_gap=max(0, values["monthly"]-repeat_room),
                monthly=values["monthly"])


def register(bp):
    @bp.route("/hq/finance/payment-plan-review", methods=["GET", "POST"])
    @required
    def payment_plan_review():
        today = datetime.now(ZoneInfo("Europe/London")).date().isoformat()
        result, error, form = None, None, {}
        if request.method == "POST":
            if request.content_length is None or request.content_length > 8192:
                abort(413)
            token = session.get("csrf")
            if not token or not secrets.compare_digest(request.form.get("csrf", ""), token):
                abort(403)
            form = request.form
            try:
                result = compare(form, today)
            except ValueError as exc:
                error = str(exc)
        return render_template("hq_payment_plan_review.html", fields=FIELDS, scopes=SCOPES,
                               today=today, form=form, result=result, error=error,
                               csrf=session.get("csrf", "")), (400 if error else 200), {"Cache-Control": "no-store"}
