"""Read job and quote cards for the private owner assistant."""
import re

from flask import has_request_context, session

from hq_complete_jobs import historical_reply, native_history
from customer_request_store import connect
from hq_core_records import _schema, work_search_source
from hq_work_cost_overview import cost_overview_snapshot

_REF = re.compile(r"\b(?:j\d{4,8}|(?:hq-)?[0-9a-f]{32})\b")
_CARD = re.compile(r"\b(jobs?|cards?|quotes?|registrations?)\b")
_READ = re.compile(r"^(?:please )?(?:(?:can|could|would) you )?(?:show|pull|find|get|search|open|look|list|read|access|see|check|tell|bring|what|which|how|do you have)\b")
_WORDS = set("""a an the all any my our your their his this that for of with to at on in about by and
please can could would you me i we did do have has had are is was were been get give tell show find pull
up search look list read access see open check bring what which how many much long hours time spent
worked logged saved materials costs cost price priced pricing details information status notes customer
customers vehicle vehicles car cars job jobs card cards quote quotes registration registrations latest
recent system whole showme back historical saved previously earliest hq from called named done work completed archived charge charged take it total balance owed owe does they he she amount paid payments
older oldest newest full complete entire exists exist available app alright then way should be really here they everything really if whether in okay that ensure check confirm loaded present please currently database
outstanding them those last history past previous costed ive there out spend one again""".split())


def job_query(command):
    previous = session.pop("assistant_selected_card", None) if has_request_context() else None
    if previous and re.fullmatch(
        r"(?:and )?(?:what|how|show|tell|which)\b.{0,75}\b(?:hours|materials|price|cost|notes|time|charge|charged|status)\b"
        r"(?: (?:did|i|we|it|was|that|the|job|take|spend|on|this|one|for|were|there|again|please|me))*", command
    ) and not any(w not in _WORDS for w in re.findall(r"[\w-]+", command) if w != "and"):
        return previous["id"], previous["kind"], "", previous["archived"]
    ref = _REF.search(command)
    card = _CARD.search(command)
    if not ref and not card and not (_READ.search(command) and re.search(
            r"\b(hours|materials|worked|logged|spent on the|jobs for)\b", command)):
        return None
    if not ref and not (_READ.search(command) or card and len(command.split()) <= 5):
        return None
    if re.search(r"\b(write|draft|compose|delete|edit|cancel|update|create|book|send)\b", command):
        return None
    kind = "quote" if re.search(r"\bquotes?\b", command) else "job"
    if ref:
        term = ref.group()
    else:
        term = " ".join(w for w in re.findall(r"[\w-]+", command.replace("’s", "").replace("'s", "")) if w not in _WORDS)
    status = "completed" if "completed" in command.split() else ""
    return term, kind, status, "archived" in command.split()


def _money(value):
    return "not recorded" if value is None else f"£{value / 100:,.2f}"


def job_lookup(term, kind, status, archived):
    if len(term) > 80:
        return "Try a shorter search using the customer, vehicle, registration or job reference."
    native_id = term.removeprefix("hq-")
    exact_id = bool(re.fullmatch("[0-9a-f]{32}", native_id))
    with connect() as db:
        _schema(db)
        db.execute("BEGIN")
        source, args, ref = work_search_source(
            db, query="" if exact_id else term, kind=kind, archived=archived, status=status,
            record_id=native_id if exact_id else None, match_all_terms=True, exact_job_refs=True)
        source += " AND v.customer_id=w.customer_id"
        count = db.execute("SELECT count(*)" + source, args).fetchone()[0]
        rows = db.execute(f"""SELECT w.id,w.service,w.status,w.notes,w.price_pence,c.name,
            v.make,v.model,v.registration,{ref} AS job_ref""" + source
            + " ORDER BY w.created_at DESC,w.id DESC LIMIT 12", args).fetchall()
    history = ""
    if kind == "job" and not archived and not exact_id:
        history = historical_reply(term, status)
        older = native_history(term, True)
        if status:
            older = [r for r in older if r["status"] == status]
        if older:
            history += f"\nArchived HQ cards: {len(older)}.\n" + "\n".join(
                " · ".join(filter(None, (r["job_ref"] or "HQ-" + r["id"], r["name"], r["make"], r["model"],
                                         r["registration"], r["service"]))) for r in older[:12])
    if kind == "job" and not archived and not status:
        from hq_property_jobs import property_jobs
        properties = property_jobs(term)
        if properties:
            history += "\nResidential draft job cards:\n" + "\n".join(
                f"HQ-{card['id']} · {card['name']} · {card['address']}" for card in properties[:12])
            if not rows:
                return history.strip()
    if not rows:
        if history:
            return "No matching current HQ job cards." + history
        return f"No matching {'archived ' if archived else ''}HQ {kind} cards found. Try the registration, customer name or job reference."
    lines = [f"{count} matching HQ {kind} card{'s' if count != 1 else ''}" + (" (latest 12 shown)" if count > 12 else "")]
    for row in rows:
        vehicle = " ".join(filter(None, (row["make"], row["model"], row["registration"])))
        lines.append(" · ".join(filter(None, (row["job_ref"] or "HQ-" + row["id"], row["name"], vehicle,
                                              row["service"], row["status"].replace("_", " "),
                                              "Recorded price " + _money(row["price_pence"])))))
    if count != 1:
        lines.append("Ask for a reference above to see its card details.")
    else:
        row = rows[0]
        if has_request_context():
            session["assistant_selected_card"] = {"id": row["id"], "kind": kind, "archived": archived}
        if row["notes"]:
            lines.append("Job notes: " + row["notes"])
        if kind == "job":
            cost = cost_overview_snapshot(row["id"])
            minutes = cost["actual_time_costs"]["saved_minutes"]
            hours = "not recorded" if minutes is None else f"{minutes // 60}h {minutes % 60}m"
            lines.extend(("Saved labour time: " + hours,
                          "Recorded materials cost: " + _money(cost["material_recorded_total_pence"])))
    lines.append("Card prices are saved charges. Payment and outstanding balances require the payment ledger.")
    return "\n".join(lines) + history
