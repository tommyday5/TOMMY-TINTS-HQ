"""Owner-requested prioritisation of anonymous spending patterns."""
import json
import re

import requests
import hq_openai


# The model selects evidence and review questions. The amounts, payee names
# and words shown on the dashboard always come from HQ.
QUESTIONS = {
    "usage": "Which paid features did you use for customer work this period?",
    "plan": "Would a lower-priced plan cover the features you actually use? Check the provider's terms first.",
    "fee_type": "Which of these charges are fixed fees, and which depend on how you paid or received money?",
    "fee_options": "Does the provider offer a cheaper way to make the same transaction? Compare its fee and timing.",
    "job_need": "Which purchases supported a specific job, and which could you skip next time?",
    "combine": "Could you combine any of these purchases on your next workshop or mobile day?",
    "trend": "What changed since the previous period: more purchases, a higher price or a one-off cost?",
    "baseline": "Which charges explain why this payee is above its usual level over several comparable months?",
    "repeat": "Does the same need come up each month, and is there a lower-cost way to meet it?",
}
KIND_QUESTIONS = {
    "software": ("usage", "plan"),
    "fees": ("fee_type", "fee_options"),
    "flexible": ("job_need",),
}

CHOICE_SCHEMA = {
    "type": "object",
    "properties": {
        "picks": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "id": {"type": "string", "enum": [f"R{i}" for i in range(1, 9)]},
                    "question": {"type": "string", "enum": list(QUESTIONS)},
                },
                "required": ["id", "question"],
                "additionalProperties": False,
            },
        },
    },
    "required": ["picks"],
    "additionalProperties": False,
}


def _structured_post(url, *, headers, json, timeout):
    payload = dict(json, text={"format": {"type": "json_schema", "name": "spending_review",
                                          "strict": True, "schema": CHOICE_SCHEMA}},
                   max_output_tokens=480)
    return requests.post(url, headers=headers, json=payload, timeout=(2, 8))


def _amount_band(pence):
    for threshold, label in ((2500, "under 25"), (10000, "25-99"), (25000, "100-249"),
                             (50000, "250-499"), (100000, "500-999")):
        if pence < threshold:
            return label
    return "1000 or more"


def _candidate(fact):
    """Allowlist every field that may cross the provider boundary."""
    if not isinstance(fact, dict):
        return None
    ref, kind = fact.get("id"), fact.get("kind")
    if not isinstance(ref, str) or not re.fullmatch(r"R[1-8]", ref):
        return None
    if not isinstance(kind, str) or kind not in KIND_QUESTIONS:
        return None
    pence, count, months = (fact.get(key) for key in ("pence", "count", "months_seen"))
    if any(type(n) is not int or n < 0 or n > 2**53 for n in (pence, count, months)):
        return None
    if not pence or not count:
        return None

    allowed = list(KIND_QUESTIONS[kind])
    if kind == "flexible" and count >= 2:
        allowed.append("combine")
    if months >= 2:
        allowed.append("repeat")
    previous = fact.get("previous_pence")
    trend = "unknown"
    if type(previous) is int and 0 <= previous <= 2**53:
        if pence > previous:
            trend = "higher"
            allowed.append("trend")
        else:
            trend = "steady" if pence == previous else "lower"
    pattern = dict(id=ref, kind=kind, gbp_band=_amount_band(pence), payments=min(count, 100),
                   months_seen=min(months, 12), trend=trend, allowed=allowed)
    baseline_months, unusual = fact.get("baseline_months"), fact.get("unusual_increase")
    if type(baseline_months) is int and 3 <= baseline_months <= 6 and type(unusual) is bool:
        pattern.update(baseline_months=baseline_months, unusual_increase=unusual)
        if unusual:
            allowed.append("baseline")
    return pattern


def _selections(reply, candidates, local_items):
    response = json.loads(reply)
    if not isinstance(response, dict) or set(response) != {"picks"}:
        raise ValueError("Invalid evidence selection")
    decoded = response["picks"]
    if not isinstance(decoded, list) or not 1 <= len(decoded) <= 3:
        raise ValueError("Invalid evidence selection")
    items = []
    selected = set()
    for choice in decoded:
        if not isinstance(choice, dict) or set(choice) != {"id", "question"}:
            raise ValueError("Invalid evidence selection")
        ref, question = choice["id"], choice["question"]
        if not isinstance(ref, str) or ref not in candidates or ref in selected:
            raise ValueError("Unexpected evidence reference")
        if not isinstance(question, str) or question not in candidates[ref]["allowed"]:
            raise ValueError("Unsupported question for evidence")
        selected.add(ref)
        items.append(dict(local_items[ref], question=QUESTIONS[question]))
    return items


def review_spending(report):
    """Call only on an explicit owner request. Return a local fallback state on failure."""
    local_items = {item["id"]: item for item in report["review_items"]}
    candidates = {}
    for fact in report["ai_facts"][:8]:
        candidate = _candidate(fact)
        if candidate and candidate["id"] in local_items:
            candidates[candidate["id"]] = candidate
    if not candidates:
        return {"status": "no_evidence", "items": []}
    if not hq_openai.configured():
        return {"status": "unconfigured", "items": []}
    prompt = (
        "Help the owner of a UK vehicle workshop choose what spending to review. "
        "Rank up to three useful candidates by size, frequency and change. Give weight to evidence "
        "of unusual spend versus several comparable months. Select one allowed "
        "question code per candidate. Prefer a specific fee or plan check over a generic one "
        "when supported. 'repeat' asks about repeated need; 'trend' compares only with the immediately "
        "previous period; 'baseline' asks about an unusual increase against a multi-month baseline. "
        "A repeated payment need not be avoidable. Return a JSON object with a picks array, "
        'each pick shaped {"id":"R1","question":"usage"}. Use only IDs and allowed codes in these facts. '
        "Payments and months_seen are capped at 100 and 12 respectively. Amount bands are in GBP. "
        + json.dumps(list(candidates.values()), separators=(",", ":"))
    )
    try:
        response = hq_openai.chat(prompt, post=_structured_post)
        items = _selections(response["reply"], candidates, local_items)
    except (hq_openai.AssistantConfigurationError, hq_openai.AssistantUpstreamError,
            ValueError, RecursionError):
        return {"status": "unavailable", "items": []}
    return {"status": "ready", "items": items}
