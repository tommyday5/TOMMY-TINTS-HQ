import os
import tempfile
import unittest
from unittest.mock import patch

from app import app
from assistant_memory import history, record_chat
from hq_assistant_local import answer
from hq_auth import issue_session
from hq_auth_store import auth_db


BRIEF = ("Plan quote: trade; scope: rear door body-line repair; prep: 1 h; "
         "repair: 2 h; colour matching: 0.5 h; refinish: 2 h; materials: £25; consumables: £10")


class AssistantQuotePlanningTests(unittest.TestCase):
    def test_owner_inputs_only_and_no_persistent_storage_or_action(self):
        with patch("hq_assistant_local.storage_ready", side_effect=AssertionError("should not read database")):
            result = answer(BRIEF + "; offer: £350; blending: 1.5 h; blend materials: £12; blend consumables: £3")
        reply = result["reply"]
        self.assertEqual(result["mode"], "hq_quote_planning_local")
        self.assertEqual(result["actions_executed"], 0)
        self.assertTrue(result["approval_required"])
        for expected in ("5.5 h", "£420.00", "£70.00 below", "£540.00", "£120.00 extra", "Nothing saved"):
            self.assertIn(expected, reply)

    def test_missing_explicit_costs_do_not_assume_zero(self):
        result = answer("Compare bodywork quote: retail; repair: 3h; blending: 2h")
        self.assertIn("blend materials, blend consumables", result["reply"])
        self.assertNotIn("cost-based target £", result["reply"])

    def test_malformed_or_duplicate_fields_never_price(self):
        for suffix in ("; prep: 2 h", "; offer: NaN", "; offer: -50", "; blend materials: £5"):
            with self.subTest(suffix=suffix):
                self.assertNotIn("cost-based target £", answer(BRIEF + suffix)["reply"])

    def test_multiline_and_zero_classification(self):
        result = answer("Quote brief\nretail\nprep: 0\nrepair: 1\ncolour matching: 0\n"
                        "refinish: 0\nmaterials: 0\nconsumables: 0")
        self.assertIn("£85.00", result["reply"])

    def test_detailed_stages_match_aggregate_and_preserve_optional_blending(self):
        detailed = BRIEF.replace("refinish: 2 h", "priming: 0.5 h; paint: 0.75 h; finishing: 0.5 h; reassembly: 0.25 h")
        reply = answer(detailed + "; offer: £350; blending: 1.5 h; blend materials: £12; blend consumables: £3")
        for expected in ("5.5 h", "£420.00", "£70.00 below", "£540.00", "£120.00 extra",
                         "Priming and primer preparation 0.5 h", "Reassembly and final checks 0.25 h",
                         "Nothing saved"):
            self.assertIn(expected, reply["reply"])
        self.assertEqual(reply["actions_executed"], 0)
        self.assertTrue(reply["approval_required"])

    def test_detailed_stages_require_complete_explicit_non_overlapping_inputs(self):
        partial = BRIEF.replace("refinish: 2 h", "priming: 0.5 h")
        reply = answer(partial)["reply"]
        self.assertIn("paint application, finishing, reassembly", reply)
        self.assertNotIn("cost-based target £", reply)
        for suffix in ("; paint: 1", "; priming: 0", "; reassembly: 0"):
            reply = answer(BRIEF + suffix)["reply"]
            self.assertIn("Do not combine aggregate refinish", reply)
            self.assertNotIn("cost-based target £", reply)
        detailed = BRIEF.replace("refinish: 2 h", "priming: 0; paint: 2; finishing: 0; reassembly: 0")
        self.assertIn("£420.00", answer(detailed)["reply"])
        self.assertNotIn("cost-based target £", answer(detailed + "; polishing: 1")["reply"])

    def test_open_ended_quote_discussion_preserves_model_path(self):
        self.assertIsNone(answer("Can you help me price a replacement door and explain where to start?"))


    def test_authenticated_chat_keeps_quote_amounts_local_and_allows_follow_up(self):
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, {
            "HQ_DATA_DIR": tmp, "HQ_SESSION_SECRET": "test", "GOOGLE_CLIENT_ID": "test",
            "GOOGLE_CLIENT_SECRET": "test", "HQ_ALLOWED_GOOGLE_EMAIL": "owner@example.invalid",
        }), patch("app.openai_chat") as provider:
            client = app.test_client()
            url = "/api/hq/assistant/chat"
            self.assertEqual(client.post(url, json={"message": BRIEF}).status_code, 302)
            with client.session_transaction() as session, auth_db() as db:
                session.update(hq_sid=issue_session(db, "owner"), csrf="csrf", google_sub="owner")
            self.assertEqual(client.post(url, json={"message": BRIEF}).status_code, 403)
            def send(text):
                response = client.post(url, json={"message": text}, headers={"X-HQ-CSRF": "csrf"})
                self.assertEqual(response.status_code, 200)
                return response.json["reply"]
            self.assertIn("Still needed: consumables", send(BRIEF.rsplit(";", 1)[0]))
            self.assertIn("£420.00", send("Continue quote: consumables: £10"))
            self.assertIn("£20.00 below", send("Continue quote: offer: £400"))
            self.assertIn("£55.00 below", send("Continue quote: colour matching: 1 h"))
            # The reply above changes the target to £455, so test the precise recompute.
            self.assertEqual(history(provider_visible_only=True), [])
            self.assertIn("£455.00", history()[-1]["content"])
            record_chat("HQ work summary", "A different private task", provider_visible=False)
            self.assertIn("No recent quote brief", send("Continue quote: offer: £440"))
            provider.assert_not_called()


if __name__ == "__main__":
    unittest.main()
