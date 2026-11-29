import os
import tempfile
import unittest
from unittest.mock import patch

from app import app
from hq_auth import issue_session
from hq_auth_store import auth_db
from hq_premises_affordability import calculate, fields
from customer_request_store import connect

BASELINE = dict(trading=300000, opex=100000, growth=20000, observed_debt=40000,
                registered_debt=50000, director_funding=0, director_allowance=30000,
                reserve_target=60000, cash=0, reserve_min=10000, reserve_rate=2000,
                safe_rate=5000, max_rate=8000, mode="conservative")


def premises():
    return dict(rent="700", rates="20", energy="80", water="10", internet="20",
                waste="20", insurance="30", other="20", current="400",
                profit_rate="10", stress_rate="20")


class PremisesAffordabilityTests(unittest.TestCase):
    def test_replacement_ceiling_and_stress(self):
        result = calculate(fields(premises()), BASELINE)
        self.assertEqual(result, dict(all_in=90000, utilities=20000, non_premises=60000,
            survival=160000, sustainable=130000, healthy=100000, max_rent=110000,
            healthy_rent=80000, stress_trading=240000, stressed=70000,
            stress_pass=False, status="healthy", critical=False))
        self.assertEqual(calculate(fields(dict(premises(), rent="1000")), BASELINE)["status"], "sustainable")
        self.assertEqual(calculate(fields(dict(premises(), rent="1300")), BASELINE)["status"], "survival_only")
        self.assertEqual(calculate(fields(dict(premises(), rent="1500")), BASELINE)["status"], "unaffordable")
        self.assertTrue(calculate(fields(dict(premises(), rent="500")), BASELINE)["stress_pass"])
        self.assertEqual(calculate(fields(premises()), dict(BASELINE, mode="exclude_growth"))["survival"], 180000)
        with self.assertRaises(ValueError):
            calculate(fields(dict(premises(), current="1001")), BASELINE)
        for change in (dict(rent=""), dict(stress_rate="101"), dict(energy="-1")):
            with self.assertRaises(ValueError):
                fields(dict(premises(), **change))
        zero = {k: "0" for k in premises()}
        result = calculate(fields(zero), dict(BASELINE, trading=0))
        self.assertEqual(result["status"], "unaffordable")
        self.assertFalse(result["stress_pass"])

    def test_owner_save_replay_revision_and_baseline_guard(self):
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, {
            "HQ_DATA_DIR":tmp, "HQ_SESSION_SECRET":"synthetic", "GOOGLE_CLIENT_ID":"test",
            "GOOGLE_CLIENT_SECRET":"test", "HQ_ALLOWED_GOOGLE_EMAIL":"owner@example.invalid",
        }), patch("hq_premises_affordability.storage_ready", return_value=True), patch("hq_creditor_capacity.storage_ready", return_value=True):
            c = app.test_client()
            url = "/hq/finance/premises-affordability"
            self.assertEqual(c.get(url).status_code, 302)
            with c.session_transaction() as sess, auth_db() as db:
                sess["hq_sid"] = issue_session(db, "synthetic-owner")
                sess["google_sub"] = "synthetic-owner"
                sess["csrf"] = "test"
            self.assertIn(b"First save a reviewed native affordability baseline", c.get(url).data)
            baseline = {k:str(v/100) for k,v in BASELINE.items() if k!="mode"}
            baseline.update(mode="conservative", as_of="2026-11-01", csrf="test",
                            revision="0", operation="a"*32, confirm="yes")
            self.assertEqual(c.post("/hq/finance/creditor-capacity", data=baseline).status_code, 303)
            form = dict(premises(), csrf="test", confirm="yes", operation="b"*32, revision="0", baseline_revision="1")
            self.assertEqual(c.post(url, data=dict(form, csrf="wrong")).status_code, 403)
            self.assertEqual(c.post(url, data=dict(form, current="1001")).status_code, 409)
            self.assertEqual(c.post(url, data=form).status_code, 303)
            self.assertEqual(c.post(url, data=form).status_code, 303)
            self.assertEqual(c.post(url, data=dict(form, rent="800")).status_code, 409)
            page = c.get(url)
            self.assertEqual(page.headers["Cache-Control"], "no-store")
            self.assertIn("£900.00".encode(), page.data)
            self.assertEqual(c.post("/hq/finance/creditor-capacity", data=dict(baseline,
                revision="1", operation="c"*32, trading="4000")).status_code, 303)
            self.assertIn(b"Baseline has changed", c.get(url).data)
            self.assertEqual(c.post(url, data=dict(form, revision="1", operation="d"*32)).status_code, 409)
            self.assertEqual(c.post(url, data=dict(form, revision="1", operation="d"*32, baseline_revision="2")).status_code, 303)
            with connect() as db:
                rows = db.execute("SELECT revision,baseline_revision FROM hq_premises_cost_scenarios ORDER BY revision").fetchall()
                self.assertEqual([tuple(row) for row in rows], [(1,1),(2,2)])
            self.assertEqual(app.test_client().get(url).status_code, 302)
