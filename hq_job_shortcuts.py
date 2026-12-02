"""Private chat shortcuts into the normal validated HQ job forms."""
import re
import secrets
import uuid

from flask import abort, render_template, request, session
from hq_auth import required
from hq_property_jobs import property_jobs
from hq_assistant_jobs import _REF, job_query
from hq_complete_jobs import native_history, sheet_results
from hq_native_work import native_work, native_work_record, _choices, SERVICES, TIERS

_START = r"^(?:please\s+)?(?:(?:can|could|would) you\s+)?(?:please\s+)?"
_CREATE = re.compile(_START + r"(?:create|make|add|start|set up|raise)\b.{0,80}?\b(job|quote)\b", re.I)
_EDIT = re.compile(_START + r"(?:edit|amend|update|change|add (?:a )?note to)\s+", re.I)
_SERVICE = [(r"\btint(?:s|ed|ing)?\b", "Window Tinting"), (r"\bwrap(?:s|ping)?\b", "Vehicle Wrapping"),
            (r"\b(?:paint|respray|bodywork)\b", "Bodywork & Paint"),
            (r"\bwheels?\b", "Wheel Refurbishment"), (r"\b(?:valet\w*|detail\w*)\b", "Valeting & Detailing")]


def action_intent(message):
    if not isinstance(message, str):
        return None
    match = _CREATE.search(message)
    if match:
        return "create", match[1].lower()
    if _EDIT.search(message) and (re.search(r"\b(?:job|quote|card|draft)\b", message, re.I) or _REF.search(message.lower())):
        return "edit", "quote" if re.search(r"\bquote\b", message, re.I) else "job"
    return None


def shortcut_reply(message):
    intent = action_intent(message)
    if not intent:
        return None
    action, kind = intent
    label = f"Review new {kind}" if action == "create" else f"Review {kind} edit"
    return dict(mode="hq_work_shortcut", reply=f"Tap “{label}” to check the details and save in HQ.",
                shortcut=label, actions_executed=0)


def service_for(message):
    exact = [s for s in SERVICES if s.casefold() in message.casefold()]
    candidates = exact or [s for pattern, s in _SERVICE if re.search(pattern, message, re.I)]
    return candidates[0] if len(candidates) == 1 else ""


@native_work.post("/hq/work/assistant-review")
@required
def assistant_review():
    if request.content_length is None or request.content_length > 18000:
        abort(413)
    if not session.get("csrf") or not secrets.compare_digest(request.form.get("csrf", ""), session["csrf"]):
        abort(403)
    message = request.form.get("message", "").strip()
    intent = action_intent(message)
    if len(message) > 3000 or not intent:
        abort(400)
    action, kind = intent
    ctx = dict(csrf=session["csrf"], jobs_return="/hq/jobs", services=sorted(SERVICES), tiers=TIERS, error=None, from_assistant=True)
    if action == "create":
        name_match = re.search(r"\bfor\s+(.+?)(?=\s+(?:on|for|with|vehicle|reg|to do)\s|[,;:\n]|$)", message, re.I)
        name = name_match[1].strip(" .")[:80] if name_match else ""
        customers, vehicles = _choices(name)
        values = dict(kind=kind, customer_name=name, notes=message[:1500], service=service_for(message))
        exact = [c for c in customers if c["name"].casefold() == name.casefold()]
        if len(exact) == 1:
            values.update(customer_id=exact[0]["id"], customer_name="")
            words = re.sub(r"\W", "", message.casefold())
            matches = [v for v in vehicles if v["customer_id"] == exact[0]["id"] and any(
                re.sub(r"\W", "", label.casefold()) in words for label in
                [v["registration"], " ".join(filter(None, (v["make"], v["model"])))] if label.strip())]
            if len(matches) == 1:
                values["vehicle_id"] = matches[0]["id"]
        if not values.get("vehicle_id"):
            vehicle = re.search(r"\bon (?:a |an |the )?([a-zA-Z][\w-]*)\s+([\w-]+)(?=[,.;]|$|\s+(?:reg|with|for|at|trade|retail))", message, re.I)
            if vehicle:
                values.update(make=vehicle[1], model=vehicle[2])
        tier = re.search(r"\b(retail|trade|maintenance)\b", message, re.I)
        if tier:
            values["customer_tier"] = tier[1].lower()
        if re.search(r"\b(residential|house|home|property)\b", message, re.I) and re.search(r"\btint\w*", message, re.I):
            from hq_residential import residential_entry
            values["customer_id"] = values.get("customer_id") or "new"
            return residential_entry(values)
        return render_template("native_work.html", new=True, values=values, search=name, customers=customers,
                               vehicles=vehicles, operation_id=uuid.uuid4().hex, **ctx)
    ref = _REF.search(message.lower())
    target = re.split(r"\s+(?:to|with|by setting)\s+|[:,]", _EDIT.sub("", message), maxsplit=1, flags=re.I)[0]
    query = job_query("show " + target.lower())
    term = ref.group() if ref else (query[0] if query else "")
    changes = re.search(r"\bnotes?\s+(?:to|as)\s+(.+)$", message, re.I)
    if not changes:
        changes = re.search(r"\bnotes?\s+on\s+.+?\s+to\s+(.+)$", message, re.I)
    from hq_core_records import search_work_records
    rows = search_work_records(term[:80], kind, match_all_terms=True, limit=50)["records"]
    if ref:
        rows = [r for r in rows if term in ((r["job_ref"] or "").lower(), r["id"], "hq-" + r["id"])]
    chosen = request.form.get("choice")
    if chosen:
        rows = [r for r in rows if r["id"] == chosen]
    if len(rows) != 1:
        return render_template("assistant_select_job.html", rows=rows, message=message, **ctx)
    try:
        record = native_work_record(rows[0]["id"])
    except LookupError:
        return render_template("assistant_select_job.html", rows=[], message=message, **ctx)
    values = {}
    if changes:
        values["notes"] = changes[1].strip()
    if re.search(r"\bservice\b", message, re.I) and service_for(message):
        values["service"] = service_for(message)
    return render_template("native_work.html", new=False, record=record, values=values, **ctx)


@native_work.get("/hq/jobs/history")
@required
def full_job_history():
    term = request.args.get("q", "").strip()
    if len(term) > 80:
        abort(400)
    active = native_history(term, False)
    archived = native_history(term, True)
    sheet, notice = sheet_results(term)
    return render_template("full_job_history.html", active=active, archived=archived, sheet=sheet, property_cards=property_jobs(term),
                           notice=notice, term=term)
