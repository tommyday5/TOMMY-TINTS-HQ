import json
import os
import sqlite3
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from unittest.mock import patch

from app import app
from assistant_memory import history
from hq_assistant_local import answer
from hq_auth import issue_session
from hq_auth_store import auth_db


class FebruaryClock(datetime):
    @classmethod
    def now(cls, tz):
        return cls(2024, 2, 5, 12, tzinfo=tz)


class AssistantSpendingTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.path = Path(self.dir.name) / "customer_requests.sqlite3"
        for context in [
            patch.dict(os.environ, HQ_DATA_DIR=self.dir.name, HQ_SESSION_SECRET="test",
                       GOOGLE_CLIENT_ID="test", GOOGLE_CLIENT_SECRET="test",
                       HQ_ALLOWED_GOOGLE_EMAIL="owner@example.invalid"),
            patch("hq_assistant_local.storage_ready", return_value=True),
            patch("hq_assistant_local.datetime", FebruaryClock),
        ]:
            context.start()
            self.addCleanup(context.stop)

    def save_snapshot(self):
        source = {
            "refreshed": "2024-02-05T15:36:00+00:00",
            "entries": [
                dict(day="2024-02-05", name="Workshop Utilities", kind="Direct Debit",
                     pence=-7031, category="Bills", bill_detail="Workshop water"),
                dict(day="2024-02-04", name="Rent pot", kind="Pot transfer", pence=-40000, category="Bills"),
                dict(day="2024-02-01", name="Synthetic app", kind="Card payment", pence=-2500, category="Software"),
                dict(day="2024-02-04", name="Synthetic app", kind="Card payment", pence=-2500, category="Software"),
                dict(day="2024-01-02", name="January only", kind="Direct Debit", pence=-4195, category="Bills"),
            ],
        }
        with sqlite3.connect(self.path) as db:
            db.execute("CREATE TABLE finance_live_source_snapshot (id INTEGER, data TEXT)")
            db.execute("INSERT INTO finance_live_source_snapshot VALUES(1,?)", (json.dumps(source),))

    def test_periods_actions_and_absent_data(self):
        self.assertIn("refresh", answer("What bills did I pay?")["reply"])
        self.assertFalse(self.path.exists())
        self.save_snapshot()
        last_month = answer("Please show me my bills last month.")["reply"]
        self.assertIn("January only", last_month)
        self.assertIn("£41.95", last_month)
        self.assertNotIn("Workshop Utilities", last_month)
        reviews = answer("What can I cut back on this month?")["reply"]
        self.assertIn("Synthetic app — £50.00 across 2 payments", reviews)
        self.assertIn("licences", reviews)
        self.assertNotIn("Workshop Utilities", reviews)
        for prompt in ("Pay my bills", "What bills did I pay and can you cancel them?", "Show me my bills for 2020"):
            self.assertIsNone(answer(prompt))
        self.assertIn("recorded commitments", answer("What bills are due next week?")["reply"])
        with patch("hq_assistant_local._saved_finance_source", return_value={"error": "failed", "entries": []}):
            self.assertIn("unavailable", answer("Which bills did we pay?")["reply"])

    def test_monthly_summary_remains_private_through_real_chat_dispatch(self):
        self.save_snapshot()
        client = app.test_client()
        url = "/api/hq/assistant/chat"
        message = dict(message="What bills did I pay this month?")
        with (patch("app.openai_chat") as provider, patch("hq_finance_live_source.get_source") as refresh):
            self.assertEqual(client.post(url, json=message).status_code, 302)
            with client.session_transaction() as session, auth_db() as db:
                session.update(hq_sid=issue_session(db, "owner"), csrf="csrf", google_sub="owner")
            self.assertEqual(client.post(url, json=message).status_code, 403)
            response = client.post(url, json=message, headers={"X-HQ-CSRF": "csrf"})
            self.assertEqual(response.status_code, 200)
            result = response.get_json()
            self.assertEqual(result["mode"], "hq_spending_local")
            self.assertIn("Workshop Utilities (Workshop water, workbook label) — £70.31", result["reply"])
            self.assertNotIn("Rent pot", result["reply"])
            self.assertEqual(result["actions_executed"], 0)
            self.assertEqual(history(provider_visible_only=True), [])
            self.assertIn("Workshop Utilities", history()[-1]["content"])
            provider.assert_not_called()
            refresh.assert_not_called()

    def test_unread_workbook_overrides_hold_cutback_advice(self):
        self.save_snapshot()
        with sqlite3.connect(self.path) as db:
            snapshot = json.loads(db.execute("SELECT data FROM finance_live_source_snapshot").fetchone()[0])
            snapshot['legacy_labels_available'] = False
            db.execute("UPDATE finance_live_source_snapshot SET data=?", (json.dumps(snapshot),))
        reply = answer("What can I cut back on?")["reply"]
        self.assertIn("refresh the workbook category overrides", reply)
        self.assertNotIn("Synthetic app", reply)
