"""Private, deterministic comparison for an explicitly requested owner quote brief."""

from decimal import Decimal
import re

from quote_engine import calculate_quote


_COMMAND = re.compile(r"^\s*(?:hq\s+)?(?:(?:compare|plan|review)\s+(?:a\s+|this\s+|my\s+)?(?:bodywork\s+)?quote|quote\s+(?:brief|comparison))(?=\s*[:;\n]|\s*$)\s*[:;]?", re.I)
_CONTINUE = re.compile(r"^\s*(?:hq\s+)?continue\s+(?:this\s+|my\s+)?quote(?=\s*[:;\n]|\s*$)\s*[:;]?", re.I)
_COMMON_LABELS = {
    "prep": "Prep and strip-down",
    "body-line repair": "Body-line repair",
    "colour matching": "Colour matching and spray-out",
}
_DETAIL_LABELS = {
    "priming": "Priming and primer preparation",
    "paint application": "Paint and clearcoat application",
    "finishing": "Refinishing and polishing",
    "reassembly": "Reassembly and final checks",
}
_LABELS = {**_COMMON_LABELS, "refinish": "Panel refinishing and finishing",
           **_DETAIL_LABELS, "blending": "Adjacent-panel blending"}
_ALIASES = {
    "prep": "prep", "preparation": "prep",
    "body line repair": "body-line repair", "body-line repair": "body-line repair", "repair": "body-line repair",
    "colour matching": "colour matching", "color matching": "colour matching", "spray-out": "colour matching",
    "repaint": "refinish", "refinish": "refinish", "panel refinishing": "refinish",
    "prime": "priming", "priming": "priming",
    "paint": "paint application", "paint application": "paint application",
    "finish": "finishing", "finishing": "finishing", "polishing": "finishing",
    "reassembly": "reassembly", "reassemble": "reassembly",
    "blend": "blending", "blending": "blending", "adjacent-panel blending": "blending",
    "materials": "materials", "consumables": "consumables",
    "blend materials": "blend materials", "blend consumables": "blend consumables",
    "offer": "offer", "proposed price": "offer", "scope": "scope", "tier": "tier",
}
_NUM = r"(?:0|[1-9][0-9]{0,5})(?:\.[0-9]{1,2})?"
_HOURS = re.compile(r"(" + _NUM + r")\s*(?:h|hr|hrs|hour|hours)?", re.I)
_CASH = re.compile(r"£?\s*(" + _NUM + r")")


def _reply(text):
    return {"reply": text, "mode": "hq_quote_planning_local", "data_source": "owner_entered_quote_inputs",
            "actions_executed": 0, "approval_required": True}


def _sections(text):
    return [section.strip() for section in re.split(r"[;\n]+", text) if section.strip()]


def _section_key(section):
    label, separator, _ = section.partition(":")
    if not separator and label.casefold() in {"retail", "trade"}:
        return "tier"
    return _ALIASES.get(label.strip().casefold()) if separator else None


def _continue_brief(message, command, read_history):
    # Use only consecutive, explicitly labelled owner inputs. Model text is
    # not a source of amounts; an unrelated turn ends the previous brief.
    if read_history is None:
        return None
    prior = read_history(limit=12)
    if len(prior) < 2 or len(prior) % 2:
        return None
    turns = []
    for user, assistant in reversed(list(zip(prior[::2], prior[1::2]))):
        if user.get("role") != "user" or assistant.get("role") != "assistant":
            return None
        content = user.get("content")
        if not isinstance(content, str) or len(content) > 3000:
            return None
        starter = _COMMAND.match(content)
        continuation = _CONTINUE.match(content)
        if starter:
            turns.append(_sections(content[starter.end():]))
            break
        if not continuation:
            return None
        turns.append(_sections(content[continuation.end():]))
    else:
        return None
    merged = []
    for sections in [*reversed(turns), _sections(message[command.end():])]:
        keys = {_section_key(section) for section in sections} - {None}
        merged = [section for section in merged if _section_key(section) not in keys]
        merged.extend(sections)
    return merged


def quote_reply(message, read_history=None):
    """Only a delimited, explicit brief is treated as trusted calculator input."""
    if not isinstance(message, str) or len(message) > 3000:
        return None
    command = _COMMAND.match(message)
    if command:
        parts = _sections(message[command.end():])
    elif continuation := _CONTINUE.match(message):
        parts = _continue_brief(message, continuation, read_history)
        if parts is None:
            return _reply("No recent quote brief to continue. Start with “Plan quote:” and list the job's figures. Nothing saved or sent.")
        if len(parts) > 32 or sum(map(len, parts)) > 3000:
            return _reply("This quote brief is too long to check reliably. Start a new “Plan quote:” with just the job fields. Nothing saved or sent.")
    else:
        return None
    fields, invalid = {}, []
    for raw in parts:
        section = raw.strip()
        if not section:
            continue
        label, separator, raw_value = section.partition(":")
        if not separator and label.casefold() in {"retail", "trade"}:
            label, separator, raw_value = "tier", ":", label
        key = _ALIASES.get(label.strip().casefold())
        if not separator or not key or key in fields:
            invalid.append(label.strip()[:70])
            continue
        if key == "tier":
            value = raw_value.strip().casefold()
            if value not in {"retail", "trade"}:
                invalid.append("tier (use trade or retail)")
                continue
        elif key == "scope":
            value = " ".join(raw_value.split())
            if not value or len(value) > 200:
                invalid.append("scope (up to 200 characters)")
                continue
        else:
            is_hours = key in _LABELS
            match = (_HOURS if is_hours else _CASH).fullmatch(raw_value.strip())
            if not match:
                invalid.append(key)
                continue
            value = Decimal(match.group(1))
            if value > (200 if is_hours else 100000):
                invalid.append(key)
                continue
        fields[key] = value

    detailed = any(key in fields for key in _DETAIL_LABELS)
    if detailed and "refinish" in fields:
        return _reply("Do not combine aggregate refinish time with detailed stages; this could double-count labour. "
                      "Start a fresh Plan quote: with either refinish or all four detailed stages "
                      "(priming, paint application, finishing, reassembly). Nothing saved or sent.")
    base_keys = [*_COMMON_LABELS, *(_DETAIL_LABELS if detailed else ("refinish",))]
    missing = [key for key in ("tier", *base_keys, "materials", "consumables") if key not in fields]
    if fields.get("blending", 0) > 0:
        missing += [key for key in ("blend materials", "blend consumables") if key not in fields]
    elif any(fields.get(key, 0) > 0 for key in ("blend materials", "blend consumables")):
        missing.append("blending labour hours (or remove the blend costs)")
    if invalid or missing:
        lines = ["I can compare a panel-only job and an optional blend without guessing numbers."]
        if invalid:
            lines.append("Check these fields: " + ", ".join(invalid[:8]) + ".")
        if missing:
            lines.append("Still needed: " + ", ".join(missing) + ".")
        lines.append("Use one labelled item per line or semicolons. Enter 0 only if that cost or stage is genuinely not needed. "
                     "Example format: Plan quote: trade; prep: … h; repair: … h; colour matching: … h; refinish: … h; materials: £…; consumables: £…")
        if detailed:
            lines.append("Detailed stages replace aggregate refinish: priming, paint application, finishing and reassembly. "
                         "Enter each separately, without overlapping prep, repair or colour matching.")
        if fields.get("blending", 0) > 0 or "blending" in message.casefold():
            lines.append("For a blend option add: blending: … h; blend materials: £…; blend consumables: £…")
        lines.append("Reply “Continue quote:” with just the missing or corrected fields. Nothing saved, approved or sent.")
        return _reply("\n".join(lines))

    base_hours = sum(fields[key] for key in base_keys)
    if base_hours <= 0:
        return _reply("Enter positive time for at least one panel repair or refinishing stage. Nothing saved or sent.")
    base = calculate_quote({"tier": fields["tier"], "hours": base_hours, "materials": fields["materials"],
                            "consumables": fields["consumables"], "quoted_price": fields.get("offer")})
    def money(value):
        return f"£{Decimal(value):,.2f}"
    def hours(value):
        return f"{value.normalize():f} h"
    lines = ["Draft pricing comparison • owner-entered job inputs only",
             f"Scope: {fields['scope']}." if fields.get("scope") else "Confirm the panel and repair extent before pricing.",
             f"Using the HQ {fields['tier']} guideline of {money(base['labour_rate'])}/hour. Check your current Cost Library rate.",
             "Panel only: " + ", ".join(f"{_LABELS[key]} {hours(fields[key])}" for key in base_keys) + ".",
             f"Panel-only labour {hours(base_hours)}; materials and consumables {money(fields['materials'] + fields['consumables'])}; "
             f"internal cost-based target {money(base['cost_based_target'])}."]
    if detailed:
        lines.append("Detailed stages replace aggregate refinish; confirm all stage times are non-overlapping estimates, not measured labour.")
    if fields.get("offer") is not None:
        difference = Decimal(base["difference_to_target"])
        relation = "matches" if not difference else f"is {money(abs(difference))} {'below' if difference < 0 else 'above'}"
        lines.append(f"Proposed {money(fields['offer'])} {relation} the panel-only target.")
    if fields.get("blending", 0) > 0:
        total_hours = base_hours + fields["blending"]
        blend_costs = fields["blend materials"] + fields["blend consumables"]
        blended = calculate_quote({"tier": fields["tier"], "hours": total_hours,
                                   "materials": fields["materials"] + fields["blend materials"],
                                   "consumables": fields["consumables"] + fields["blend consumables"]})
        increment = Decimal(blended["cost_based_target"]) - Decimal(base["cost_based_target"])
        lines.append(f"Optional adjacent-panel blend: add {hours(fields['blending'])} and {money(blend_costs)} in costs. "
                     f"Blended target {money(blended['cost_based_target'])} ({money(increment)} extra).")
    lines += ["Match approval: confirm the panel-only scope against the spray-out. If it shows a visible mismatch, pause and obtain approval for the revised blending scope before proceeding.",
              "Targets exclude any unentered overhead, tax or contingencies; they are not final prices. Reply “Continue quote:” to try another offer or adjust the scope. Nothing saved, approved or sent."]
    return _reply("\n".join(lines))
