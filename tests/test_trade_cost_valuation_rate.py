"""Canonical booked tier powers valuation, never an automatic customer price."""
import os
import tempfile
import unittest
import uuid
from pathlib import Path
from unittest.mock import patch

from app import app
from customer_request_store import connect
from hq_auth import issue_session
from hq_auth_store import auth_db
from hq_core_records import change_work_status, set_draft_financials
from hq_native_work import create_native_work
from hq_work_cost_overview import cost_overview_snapshot
from hq_work_time import append_work_time

ROOT = Path(__file__).resolve().parents[1]


class TradeRateCostValuationTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory(dir=ROOT)
        self.addCleanup(self.temp_dir.cleanup)
        env = patch.dict(os.environ, HQ_DATA_DIR=self.temp_dir.name,
                         HQ_SESSION_SECRET="test", GOOGLE_CLIENT_ID="test",
                         GOOGLE_CLIENT_SECRET="test", HQ_ALLOWED_GOOGLE_EMAIL="owner@example.invalid")
        env.start()
        self.addCleanup(env.stop)
        self.client = app.test_client()

    def job(self, tier="trade", rate=None, kind="job"):
        with app.app_context():
            ident = create_native_work({
                "operation_id": uuid.uuid4().hex, "customer_name": "Synthetic Trade Customer",
                "email": uuid.uuid4().hex + "@example.invalid", "make": "Toyota", "model": "Corolla",
                "registration": "TT00 HQX", "kind": kind, "service": "Bodywork & Paint",
                "customer_tier": tier,
            })
            if rate is not None:
                with connect() as db:
                    db.execute("INSERT INTO hq_native_workshop_plans(work_id,planned_sale_rate_pence) VALUES(?,?)",
                               (ident, rate))
            set_draft_financials(ident, 35000, 0, expected_revision=0)
            change_work_status(ident, "ready_for_review", expected_revision=1)
            change_work_status(ident, "approved", expected_revision=2)
            if kind == "job":
                append_work_time(ident, {
                    "operation_id": uuid.uuid4().hex, "minutes": "120", "stage": "repair",
                    "hourly_cost_pence": "", "note": "Synthetic actual time",
                }, 3, "test-owner")
            return ident

    def test_trade_default_uses_saved_time_without_marking_rate_saved_or_editing_price(self):
        ident = self.job()
        page_url = f"/hq/work/{ident}/costs"
        self.assertEqual(self.client.get(page_url).status_code, 302)
        with self.client.session_transaction() as session, auth_db() as db:
            session.update(hq_sid=issue_session(db, "test-owner"), csrf="test", google_sub="test-owner")
        result = self.client.get(page_url)
        self.assertEqual(result.status_code, 200)
        html = result.get_data(as_text=True)
        self.assertIn("Standard Trade rate per hour", html)
        self.assertIn("£70.00", html)
        self.assertIn("£140.00", html)
        self.assertIn("£350.00", html)
        self.assertNotIn("No customer hourly rate saved", html)
        data = cost_overview_snapshot(ident)
        actual = data["actual_time_costs"]
        explanation = data["customer_cost_explanation"]
        self.assertEqual((explanation["sale_rate_source"], explanation["sale_rate_pence"],
                          explanation["labour_value_pence"]), ("trade_default", 7000, 14000))
        self.assertEqual(actual["sale_rate_source"], "trade_default")
        self.assertIsNone(actual["internal_rate_pence"])
        self.assertIsNone(actual["labour_cost_pence"])
        self.assertEqual(data["approved_sale_price"], 35000)
        self.assertEqual(data["revision"], 4)
        self.assertIsNone(data["workshop_plan_comparison"])
        with connect() as db:
            self.assertIsNone(db.execute("SELECT 1 FROM hq_native_workshop_plans WHERE work_id=?", (ident,)).fetchone())

    def test_saved_job_override_wins_including_explicit_zero(self):
        for rate in (0, 7500):
            with self.subTest(rate=rate):
                explanation = cost_overview_snapshot(self.job(rate=rate))["customer_cost_explanation"]
                self.assertEqual((explanation["sale_rate_source"], explanation["sale_rate_pence"],
                                  explanation["labour_value_pence"]), ("saved_job", rate, rate * 2))

    def test_never_guesses_trade_from_customer_name_or_untiered_legacy_work(self):
        for tier in ("retail", "maintenance", "trade"):
            with self.subTest(tier=tier):
                ident = self.job(tier=tier)
                if tier == "trade":
                    with connect() as db:
                        db.execute("DELETE FROM hq_native_work_details WHERE work_id=?", (ident,))
                detail = cost_overview_snapshot(ident)["customer_cost_explanation"]
                self.assertIsNone(detail["sale_rate_source"])
                self.assertIsNone(detail["labour_value_pence"])
