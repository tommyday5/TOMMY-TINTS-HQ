"""Read owner-maintained payee hints without changing bank classifications."""
from dataclasses import dataclass
import re

import requests

from hq_sheets_live import SPREADSHEET_ID


RULE_RANGE = "'Category Rules'!A1:J251"
TITLE = "🧠 CATEGORY RULES"
UNCERTAIN = re.compile(
    r"\b(review|mixed|unknown|uncertain|unclassified|disabled|inactive|ignore|"
    r"check|confirm|possible|possibly|maybe|may|if|unless|depending)\b",
    re.IGNORECASE,
)


def _words(text):
    return tuple(re.findall(r"[^\W_]+", text.casefold()))


@dataclass(frozen=True)
class PayeeRule:
    alias: tuple
    label: str
    detail_type: str
    high_confidence: bool


def _text_cells(row):
    if not isinstance(row, list) or any(cell is not None and not isinstance(cell, str) for cell in row):
        raise ValueError("Unexpected spending rule cell")
    cells = [cell or "" for cell in row]
    while cells and not cells[-1]:
        cells.pop()
    return cells


def parse_rules(payload):
    """Read the titled table: alias, label, note, group, detail type, confidence."""
    if not isinstance(payload, dict) or payload.get("range") != RULE_RANGE:
        raise ValueError("Unexpected spending rule range")
    rows = payload.get("values")
    if not isinstance(rows, list) or not rows or _text_cells(rows[0]) != [TITLE] or len(rows) >= 251:
        raise ValueError("Spending rule layout or range needs review")
    rules = []
    for raw_row in rows[1:]:
        row = _text_cells(raw_row)
        if len(row) > 6 or any(len(cell) > 500 for cell in row):
            raise ValueError("Unexpected spending rule layout")
        alias, label, note, group, detail_type, confidence = (row + [""] * 6)[:6]
        alias_words = _words(alias)
        if not alias_words:
            continue
        # An ambiguous matching rule vetoes a guess from another rule for the same payee.
        label = " ".join(label.split())
        if (not label or len(label) > 100 or confidence.strip().casefold() not in ("", "high")
                or UNCERTAIN.search(" ".join((label, note, group, detail_type)))):
            label = ""
        rules.append(PayeeRule(alias_words, label, detail_type.strip(), confidence.strip().casefold() == "high"))
    return rules


def read_spending_rules(token):
    try:
        response = requests.get(
            f"https://sheets.googleapis.com/v4/spreadsheets/{SPREADSHEET_ID}/values/{RULE_RANGE}",
            params={"valueRenderOption": "UNFORMATTED_VALUE", "majorDimension": "ROWS"},
            headers={"Authorization": "Bearer " + token}, timeout=(2, 5),
        )
        response.raise_for_status()
        return parse_rules(response.json())
    except (requests.RequestException, ValueError):
        # The separate cash and job feeds remain usable when this optional tab is unavailable.
        return None


def _matches(alias, name):
    if len(alias) == 1 and len(alias[0]) < 3:
        return name == alias
    return any(name[i:i + len(alias)] == alias for i in range(len(name) - len(alias) + 1))


def _payee_match(name, rules):
    words = _words(name)
    matches = [rule for rule in rules if _matches(rule.alias, words)]
    if not matches:
        return None, None
    if any(not rule.label for rule in matches):
        return None, "uncertain"
    labels = {rule.label.casefold(): rule.label for rule in matches}
    if len(labels) == 1:
        return next(iter(labels.values())), None
    # A narrower high-confidence rule can coexist with a broad rule only when
    # its explicit detail type is a complete alternative in the broader label.
    specific = {rule for rule in matches if rule.high_confidence and rule.detail_type}
    if len(specific) != 1:
        return None, "conflict"
    rule = specific.pop()
    kind = rule.detail_type.casefold()
    for label in labels:
        if label != rule.label.casefold() and not {kind, kind + "s"}.intersection(
                part.strip() for part in label.split("/")):
            return None, "conflict"
    return rule.label, None


def payee_detail(name, rules):
    return _payee_match(name, rules)[0]


def attach_spending_labels(entries, rules):
    if not rules:
        return
    by_name = {}
    for entry in entries:
        if entry["pence"] >= 0 or entry["kind"].casefold() == "pot transfer":
            continue
        name = entry["name"]
        if name not in by_name:
            by_name[name] = _payee_match(name, rules)
        detail, issue = by_name[name]
        if detail:
            entry["bill_detail"] = detail
        if issue:
            entry["rule_issue"] = issue
