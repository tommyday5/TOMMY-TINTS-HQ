from datetime import datetime
import os
import tempfile
import unittest
from unittest.mock import patch
from zoneinfo import ZoneInfo

from app import app
from hq_auth import issue_session
from hq_auth_store import auth_db
from hq_payment_plan_review import compare

URL = "/hq/finance/payment-plan-review"


def inputs(**changes):
    return dict(dict(scope="business", cash_date="2026-12-09", reviewed="yes",
                     cash="1400", existing="800", reserve="200", month_1="120",
                     month_2="0", month_3="200", now="350", monthly="100"), **changes)


class PaymentPlanReviewTest(unittest.TestCase):
    def test_ringfences_buffer_and_compares_both_amounts(self):
        result = compare(inputs(), "2026-12-09")
        self.assertEqual((result["first_room"], result["first_due"]), (40000, 45000))
        self.assertEqual((result["first_gap"], result["repeat_gap"]), (5000, 10000))
        repeat = compare(inputs(month_2="150", monthly="50"), "2026-12-09")
        self.assertEqual((repeat["first_gap"], repeat["repeat_gap"]), (0, 0))

    def test_missing_stale_unreviewed_or_combined_evidence_is_not_zero(self):
        for changed in (dict(month_2=""), dict(cash_date="2026-12-08"), dict(reviewed=""),
                        dict(scope="joint_or_guarantee"), dict(cash="-1"), dict(monthly="1.005")):
            with self.subTest(changed=changed), self.assertRaises(ValueError):
                compare(inputs(**changed), "2026-12-09")

    def test_private_and_unsaved(self):
        with tempfile.TemporaryDirectory() as temp, patch.dict(os.environ, {
            "HQ_DATA_DIR": temp,
            "HQ_SESSION_SECRET": "synthetic-payment-preview",
            "GOOGLE_CLIENT_ID": "synthetic",
            "GOOGLE_CLIENT_SECRET": "synthetic",
            "HQ_ALLOWED_GOOGLE_EMAIL": "owner@example.invalid",
        }):
            client = app.test_client()
            self.assertEqual(client.get(URL).status_code, 302)
            self.assertEqual(client.post(URL, data=inputs()).status_code, 302)
            with client.session_transaction() as sess, auth_db() as db:
                sess.update(hq_sid=issue_session(db, "synthetic-owner"), csrf="test-csrf")
            today = datetime.now(ZoneInfo("Europe/London")).date().isoformat()
            self.assertEqual(client.post(URL, data=inputs(cash_date=today)).status_code, 403)
            page = client.post(URL, data=inputs(cash_date=today, csrf="test-csrf"))
            self.assertEqual(page.status_code, 200)
            self.assertEqual(page.headers["Cache-Control"], "no-store")
            self.assertIn(b"exceeds the figures", page.data)
            self.assertNotIn(b"exceeds the figures", client.get(URL).data)
