import json
import os
import unittest
from unittest.mock import Mock, patch

import requests

import hq_spending_ai as ai


def report():
    return {
        "ai_facts": [
            dict(id="R1", kind="fees", pence=5712, count=3, months_seen=1,
                 previous_pence=None, name="PRIVATE PAYEE", date="2025-04-03"),
            dict(id="R2", kind="software", pence=12003, count=2, months_seen=3,
                 previous_pence=8019),
        ],
        "review_items": [
            dict(id="R1", payee="PRIVATE PAYEE", category="PRIVATE DESCRIPTION", pence=5712),
            dict(id="R2", payee="PRIVATE VENDOR", pence=12003),
        ],
        "entries": ["PRIVATE TRANSACTION REFERENCE"],
    }


class SpendingAITests(unittest.TestCase):
    def setUp(self):
        config = patch.dict(os.environ, OPENAI_API_KEY="test-key", OPENAI_MODEL="test-model")
        config.start()
        self.addCleanup(config.stop)

    def test_provider_only_gets_anonymous_banded_evidence(self):
        provider = Mock()
        provider.json.return_value = {
            "status": "completed",
            "output": [{"type": "message", "content": [
                {"type": "output_text", "text": '{"picks":[{"id":"R2","question":"trend"}]}'}
            ]}],
        }
        with patch.object(ai.requests, "post", return_value=provider) as post:
            result = ai.review_spending(report())
        self.assertEqual(result["status"], "ready")
        self.assertEqual(result["items"], [dict(report()["review_items"][1], question=ai.QUESTIONS["trend"])])
        sent = post.call_args.kwargs
        self.assertEqual(post.call_args.args, ("https://api.openai.com/v1/responses",))
        self.assertEqual(sent["timeout"], (2, 8))
        self.assertFalse(sent["json"]["store"])
        self.assertTrue(sent["json"]["text"]["format"]["strict"])
        self.assertNotIn("tools", sent["json"])
        self.assertEqual(len(sent["json"]["input"]), 1)
        provider_prompt = sent["json"]["input"][0]["content"]
        self.assertIn('"gbp_band":"25-99"', provider_prompt)
        self.assertIn('"trend":"higher"', provider_prompt)
        for sensitive in ("PRIVATE", "5712", "12003", "8019", "2025-04-03"):
            self.assertNotIn(sensitive, json.dumps(sent["json"]))

    def test_invented_refs_prose_totals_or_ineligible_questions_are_discarded(self):
        for picks in (
                [], [{"id": "R3", "question": "fee_type"}],
                [{"id": "R1", "question": "trend"}], [{"id": "R1", "question": "cancel_debt"}],
                [{"id": "R2", "question": "usage", "savings": 12003}],
                [{"id": "R1", "question": "fee_options"}] * 2):
            with self.subTest(picks=picks), patch.object(
                    ai.hq_openai, "chat", return_value={"reply": json.dumps({"picks": picks})}):
                self.assertEqual(ai.review_spending(report()), {"status": "unavailable", "items": []})
        with patch.object(ai.hq_openai, "chat", return_value={"reply": "Cancel the finance payment"}):
            self.assertEqual(ai.review_spending(report())["status"], "unavailable")

    def test_malformed_evidence_and_unconfigured_ai_make_no_request(self):
        for key, invalid in (("id", "R1PRIVATE"), ("kind", "PRIVATE"), ("pence", "5712"),
                             ("count", False), ("months_seen", -1)):
            with self.subTest(field=key), patch.object(ai.requests, "post") as post:
                source = report()
                source["ai_facts"] = [dict(source["ai_facts"][0], **{key: invalid})]
                self.assertEqual(ai.review_spending(source)["status"], "no_evidence")
                post.assert_not_called()
        with patch.dict(os.environ, OPENAI_API_KEY=""), patch.object(ai.requests, "post") as post:
            self.assertEqual(ai.review_spending(report())["status"], "unconfigured")
            post.assert_not_called()

    def test_timeout_falls_back_without_another_request(self):
        with patch.object(ai.requests, "post", side_effect=requests.Timeout) as post:
            self.assertEqual(ai.review_spending(report()), {"status": "unavailable", "items": []})
            self.assertEqual(post.call_count, 1)

    def test_multi_month_flag_is_distinct_from_previous_period_increase(self):
        source = report()
        fact = source["ai_facts"][1]
        fact.update(previous_pence=14000, baseline_months=4, unusual_increase=True)
        safe = ai._candidate(fact)
        self.assertEqual(safe["trend"], "lower")
        self.assertIn("baseline", safe["allowed"])
        self.assertNotIn("trend", safe["allowed"])
        for fields in ({"baseline_months": 2}, {"baseline_months": 8}, {"unusual_increase": "secret"}):
            self.assertNotIn("baseline", ai._candidate(dict(fact, **fields))["allowed"])
