import os
import tempfile
import unittest
from unittest.mock import patch

from app import app
from hq_auth import issue_session
from hq_auth_store import auth_db
from hq_director_pay_planning import calculate, fields
from customer_request_store import connect

BASELINE = dict(trading=300000, opex=100000, growth=20000, observed_debt=40000,
                registered_debt=50000, director_funding=0, director_allowance=30000,
                reserve_target=60000, cash=300000, reserve_min=10000, reserve_rate=2000,
                safe_rate=5000, max_rate=8000, mode="conservative")


def inputs():
    return dict(bills="200", materials="100", other="100", annual="5200",
                gross90="1200", returned90="300", buffer="100", extra="100")


class DirectorPayTests(unittest.TestCase):
    def test_cash_protection_and_recycling(self):
        d = fields(inputs())
        r = calculate(d, BASELINE)
        self.assertEqual(r["protected"], 100000)
        self.assertEqual(r["headroom"], 200000)
        self.assertEqual(r["weekly_target"], 10000)
        self.assertEqual(r["retained90"], 90000)
        self.assertEqual(r["monthly_retained"], 30000)
        self.assertEqual(r["monthly_gap"], 13333)
        self.assertEqual(r["forecast"], 79333)
        self.assertEqual(r["sustainable"], 30000)
        self.assertEqual(r["modelled_weekly"], 10000)
        self.assertEqual(r["verified_weekly"], 0)
        self.assertFalse(r["bank_verified"])
        self.assertEqual(calculate(d, dict(BASELINE, cash=0))["modelled_weekly"], 0)
        self.assertEqual(calculate(d, dict(BASELINE, trading=0))["modelled_weekly"], 0)
        self.assertEqual(calculate(fields(dict(inputs(), returned90="1500")), BASELINE)["retained90"], -30000)
        self.assertEqual(calculate(fields(dict(inputs(), annual="5199")), BASELINE)["modelled_weekly"], 9900)
        for change in (dict(bills=""), dict(annual="-1"), dict(extra="10000001")):
            with self.assertRaises(ValueError):
                fields(dict(inputs(), **change))

    def test_owner_save_replay_revision_and_baseline_guard(self):
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, {
            "HQ_DATA_DIR":tmp, "HQ_SESSION_SECRET":"synthetic", "GOOGLE_CLIENT_ID":"test",
            "GOOGLE_CLIENT_SECRET":"test", "HQ_ALLOWED_GOOGLE_EMAIL":"owner@example.invalid",
        }), patch("hq_director_pay_planning.storage_ready", return_value=True), patch("hq_creditor_capacity.storage_ready", return_value=True):
            c = app.test_client()
            url = "/hq/finance/director-pay"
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
            form = dict(inputs(), csrf="test", confirm="yes", operation="b"*32, revision="0", baseline_revision="1")
            self.assertEqual(c.post(url, data=dict(form, csrf="wrong")).status_code, 403)
            self.assertEqual(c.post(url, data=dict(form, bills="")).status_code, 409)
            self.assertEqual(c.post(url, data=form).status_code, 303)
            self.assertEqual(c.post(url, data=form).status_code, 303)
            self.assertEqual(c.post(url, data=dict(form, bills="800")).status_code, 409)
            page = c.get(url)
            self.assertEqual(page.headers["Cache-Control"], "no-store")
            self.assertIn("£100.00".encode(), page.data)
            self.assertIn(b"Bank evidence not independently verified", page.data)
            self.assertIn(b"Baseline 1", page.data)
            self.assertEqual(c.post("/hq/finance/creditor-capacity", data=dict(baseline,
                revision="1", operation="c"*32, trading="4000")).status_code, 303)
            self.assertIn(b"Baseline has changed", c.get(url).data)
            self.assertEqual(c.post(url, data=dict(form, revision="1", operation="d"*32)).status_code, 409)
            self.assertEqual(c.post(url, data=dict(form, revision="1", operation="d"*32, baseline_revision="2")).status_code, 303)
            with connect() as db:
                rows = db.execute("SELECT revision,baseline_revision FROM hq_director_pay_scenarios ORDER BY revision").fetchall()
                self.assertEqual([tuple(row) for row in rows], [(1,1),(2,2)])
            self.assertEqual(app.test_client().get(url).status_code, 302)
