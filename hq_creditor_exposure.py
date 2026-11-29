"""Current owner-reported creditor claims; never verified liability or cash outflow."""
from datetime import date
from hq_creditor_cases import _record, SCOPES, STATUSES, INCLUSION

FIELDS = ("claimed_balance", "committed_monthly", "proposed_monthly")
SCOPE_LABELS = {"business":"Business", "personal":"Personal",
                "joint_or_guarantee":"Joint / guarantee", "unknown":"Unknown scope"}
STATE_LABELS = {"open":"Open / other status", "disputed":"Disputed",
                "closed":"Reported closed", "archived":"Archived — review"}


def exposure(db, today):
    """Caller owns a consistent SQLite read snapshot and has installed the schema.

    All current cases contribute to exactly one scope/state group. Report known
    subsets and missing counts; archiving, disputes, or a reported closure do
    not establish that a claim is extinguished. Never aggregate with bills,
    payments or transactions: overlapping liabilities have not been reconciled.
    """
    groups = {}
    rows = []
    review_count = 0
    count = 0
    for raw in db.execute("SELECT * FROM hq_creditor_cases ORDER BY updated_at DESC,id"):
        case = _record(raw)
        scope, status = case["scope"], case["status"]
        if (scope not in SCOPES or status not in STATUSES
                or case["inclusion"] not in INCLUSION
                or type(case["archived"]) is not bool
                or int(case["archived"]) != raw["archived"]):
            raise ValueError("Invalid creditor case state.")
        for field in FIELDS:
            amount = case[field]
            if amount is not None and (type(amount) is not int or not 0 <= amount <= 999999999):
                raise ValueError("Invalid creditor case amount.")
        review = date.fromisoformat(case["review_date"]) if case["review_date"] else None
        confirmed = date.fromisoformat(case["last_confirmed"]) if case["last_confirmed"] else None
        state = ("archived" if case["archived"] else "closed" if status=="closed_reported"
                 else "disputed" if status=="disputed" else "open")
        bucket = groups.setdefault((scope,state), {
            "scope":SCOPE_LABELS[scope], "state":STATE_LABELS[state], "count":0,
            **{field:{"known":None,"missing":0} for field in FIELDS}})
        bucket["count"] += 1
        count += 1
        for field in FIELDS:
            amount = case[field]
            totals = bucket[field]
            if amount is None:
                totals["missing"] += 1
            else:
                totals["known"] = (totals["known"] or 0) + amount
        reasons = []
        if state in ("open","disputed"):
            if review is None:
                reasons.append("Review date missing")
            elif review <= today:
                reasons.append("Review due")
            if confirmed is None:
                reasons.append("Evidence date missing")
            elif confirmed > today:
                reasons.append("Future evidence date")
            if scope == "unknown" or scope == "joint_or_guarantee":
                reasons.append("Scope requires review")
            if any(case[field] is None for field in FIELDS):
                reasons.append("Amounts incomplete")
        if reasons:
            review_count += 1
        # The complete group totals are independent of the bounded review list.
        if len(rows) < 100:
            rows.append(dict(id=case["id"], creditor=case["creditor"],
                scope=SCOPE_LABELS[scope], status=status, state=STATE_LABELS[state],
                claimed=case["claimed_balance"], committed=case["committed_monthly"],
                proposed=case["proposed_monthly"], review=case["review_date"],
                confirmed=case["last_confirmed"], inclusion=case["inclusion"], reasons=reasons))
    ordered = [groups[key] for key in sorted(groups,
        key=lambda key:(SCOPES.index(key[0]), tuple(STATE_LABELS).index(key[1])))]
    return dict(count=count, groups=ordered, rows=rows, review_count=review_count,
                bank_verified=False, liabilities_verified=False)
