import json
import os
import tempfile
import time
import unittest
from unittest.mock import patch

import requests
from flask import Flask

from hq_finance_live_source import get_source
from hq_spending_labels import RULE_RANGE, TITLE, attach_spending_labels, parse_rules, payee_detail


def table(*rows):
    return {"range": RULE_RANGE, "values": [[TITLE], *rows]}


class SpendingLabelTests(unittest.TestCase):
    def test_null_optional_cells_and_empty_trailing_columns(self):
        payload = table(["rinse co", "Wash fluid", None, "Workshop", "Consumable", "High", None, ""])
        payload["values"][0].extend([None, ""])
        payload["values"].append([None, None])
        self.assertEqual(payee_detail("Rinse Co Ltd", parse_rules(payload)), "Wash fluid")

    def test_detailed_label_requires_explicit_compatible_type(self):
        detailed = ["test rinse", "Wash fluid", "Detailing use", "Operating", "Consumable", "High"]
        broad = ["TEST RINSE", "Supplies/Consumables", "Recorded in workshop"]
        for rows in ((detailed, broad), (broad, detailed)):
            self.assertEqual(payee_detail("TEST RINSE LTD", parse_rules(table(*rows))), "Wash fluid")
        conflict = ["test rinse", "Equipment", "Recorded in workshop"]
        self.assertIsNone(payee_detail("Test Rinse", parse_rules(table(detailed, conflict))))

    def test_uncertain_rules_veto_other_matches_and_partial_tokens_do_not_match(self):
        rules = parse_rules(table(["demo", "Supplies"], ["DEMO SHOP", "Purchase Review"],
                                  ["sample", "Services", "Only if for business"],
                                  ["demo rentals", "Building", "", "", "", "Disabled"],
                                  ["TT", "Communications"]))
        for name in ("Demo Shop Ltd", "Demo Rentals", "Demonstration", "SAMPLE", "Kitten", "TT Freight"):
            self.assertIsNone(payee_detail(name, rules))
        self.assertEqual(payee_detail("Super/Demo", rules), "Supplies")
        self.assertEqual(payee_detail("TT", rules), "Communications")

    def test_only_matched_debits_have_a_hint_and_source_money_and_category_survive(self):
        rules = parse_rules(table(["Test firm", "Workshop supplies", "Private work note"]))
        entry = dict(name="Test Firm", kind="Card payment", pence=-100, category="Bills")
        rows = [entry.copy(), dict(entry, pence=100), dict(entry, kind="Pot transfer"), dict(entry, name="Unknown")]
        attach_spending_labels(rows, rules)
        self.assertEqual(rows[0], dict(entry, bill_detail="Workshop supplies"))
        self.assertTrue(all("bill_detail" not in row for row in rows[1:]))
        self.assertNotIn("Private work note", json.dumps(rows))

    def test_unrecognised_or_truncated_layout_withholds_all_rule_labels(self):
        for payload in ({"range": "Elsewhere", "values": [[TITLE]]}, table(["Test firm", 2]),
                        table(["", "", "", "", "", "", "Changed schema"]),
                        table(*([["merchant", "label"]] * 250))):
            with self.assertRaises(ValueError):
                parse_rules(payload)

    def test_optional_sheet_outage_preserves_new_cash_snapshot(self):
        from customer_request_store import connect
        app = Flask(__name__)
        app.extensions["hq_sheets_connection"] = lambda: ("synthetic", time.time() + 60)
        entry = dict(ref="a", day="2025-01-03", kind="Card payment", name="Test Firm",
                     category="Bills", pence=-100, legacy_category=None)
        with tempfile.TemporaryDirectory() as directory, patch.dict(os.environ, HQ_DATA_DIR=directory), \
             app.app_context(), patch("hq_finance_live_source.read_feed", return_value={"a": entry}), \
             patch("hq_finance_live_source.read_finance", return_value={"metrics": []}), \
             patch("hq_finance_live_source.jobs", return_value=[]), \
             patch("hq_spending_labels.requests.get", side_effect=requests.Timeout):
            snapshot = get_source(force=True)
            self.assertEqual(snapshot["statuses"]["monzo"]["state"], "current")
            self.assertEqual(snapshot["statuses"]["labels"]["state"], "unavailable")
            self.assertFalse(snapshot["spending_labels_available"])
            self.assertEqual(snapshot["entries"], [entry])
            with connect() as db:
                saved = json.loads(db.execute("SELECT data FROM finance_live_source_snapshot").fetchone()["data"])
            self.assertEqual(saved["entries"], [entry])
