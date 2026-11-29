import os
import tempfile
import unittest
from unittest.mock import patch

from app import app
from hq_auth import issue_session
from hq_auth_store import auth_db
from hq_smart_pots import calculate, fields
from hq_director_pay_planning import fields as director_fields
from customer_request_store import connect

BASELINE = dict(trading=300000, opex=100000, growth=20000, observed_debt=40000,
                registered_debt=50000, director_funding=0, director_allowance=30000,
                reserve_target=60000, cash=300000, reserve_min=10000, reserve_rate=2000,
                safe_rate=5000, max_rate=8000, mode="conservative")


def director_inputs():
    return dict(bills="200", materials="100", other="100", annual="5200",
                gross90="1200", returned90="300", buffer="100", extra="100")


def inputs():
    return dict(rent_target="1000", fuel_target="300", tax_target="200",
                emergency_goal="1000", emergency_monthly="100",
                rent_balance="200", fuel_balance="50", tax_balance="50",
                emergency_balance="100", other_pots="0",
                rent_days="5", fuel_days="10", tax_days="30")


class SmartPotsTests(unittest.TestCase):
    def test_formula_and_conservative_caps(self):
        d = fields(inputs())
        director = director_fields(director_inputs())
        r = calculate(d, BASELINE, director)
        self.assertEqual(r["pots"], 40000)
        self.assertEqual(r["main"], 260000)
        self.assertEqual(r["headroom"], 160000)
        self.assertEqual((r["rent_gap"], r["fuel_gap"], r["tax_gap"], r["emergency_gap"]),
                         (80000, 5000, 15000, 90000))
        self.assertEqual(r["allocations"], dict(rent=26666, fuel=1666, tax=5000, emergency=3333))
        self.assertEqual(r["unallocated"], 63335)
        self.assertFalse(r["bank_verified"])
        self.assertEqual(r["verified_transfer"], 0)
        self.assertEqual(r["verified_director"], 0)
        unknown = calculate(fields(dict(inputs(), tax_target="")), BASELINE, director)
        self.assertIsNone(unknown["tax_gap"])
        self.assertEqual(sum(unknown["allocations"].values()), 0)
        known_zero = calculate(fields(dict(inputs(), tax_target="0")), BASELINE, director)
        self.assertEqual(known_zero["tax_gap"], 0)
        low_cash = calculate(d, dict(BASELINE, cash=150000), director)
        self.assertLessEqual(sum(low_cash["allocations"].values()), low_cash["headroom"])
        self.assertEqual(sum(calculate(d, dict(BASELINE, cash=100000), director)["allocations"].values()), 0)
        self.assertEqual(sum(calculate(d, dict(BASELINE, trading=0), director)["allocations"].values()), 0)
        with self.assertRaises(ValueError):
            calculate(d, dict(BASELINE, cash=39999), director)
        for change in (dict(rent_balance=""), dict(fuel_days="367"), dict(other_pots="-1")):
            with self.assertRaises(ValueError):
                fields(dict(inputs(), **change))

    def test_owner_lifecycle_and_both_source_revisions(self):
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, {
            "HQ_DATA_DIR":tmp, "HQ_SESSION_SECRET":"synthetic", "GOOGLE_CLIENT_ID":"test",
            "GOOGLE_CLIENT_SECRET":"test", "HQ_ALLOWED_GOOGLE_EMAIL":"owner@example.invalid",
        }), patch("hq_smart_pots.storage_ready", return_value=True), patch("hq_director_pay_planning.storage_ready", return_value=True), patch("hq_creditor_capacity.storage_ready", return_value=True):
            c = app.test_client()
            url = "/hq/finance/smart-pots"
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
            director = dict(director_inputs(), csrf="test", confirm="yes", operation="b"*32,
                            revision="0", baseline_revision="1")
            self.assertEqual(c.post("/hq/finance/director-pay", data=director).status_code, 303)
            form = dict(inputs(), csrf="test", confirm="yes", operation="c"*32,
                        revision="0", baseline_revision="1", director_revision="1")
            self.assertEqual(c.post(url, data=dict(form, csrf="wrong")).status_code, 403)
            self.assertEqual(c.post(url, data=dict(form, confirm="no")).status_code, 400)
            self.assertEqual(c.post(url, data=form).status_code, 303)
            self.assertEqual(c.post(url, data=form).status_code, 303)
            self.assertEqual(c.post(url, data=dict(form, rent_target="800")).status_code, 409)
            page = c.get(url)
            self.assertEqual(page.headers["Cache-Control"], "no-store")
            self.assertIn("£266.66".encode(), page.data)
            self.assertIn(b"Bank evidence not independently verified", page.data)
            self.assertEqual(c.post("/hq/finance/director-pay", data=dict(director,
                revision="1", operation="d"*32)).status_code, 303)
            self.assertIn(b"Source changed", c.get(url).data)
            self.assertEqual(c.post(url, data=dict(form, revision="1", operation="e"*32)).status_code, 409)
            self.assertEqual(c.post(url, data=dict(form, revision="1", operation="e"*32,
                director_revision="2", tax_target="")).status_code, 303)
            self.assertIn(b"tax provision unknown", c.get(url).data)
            self.assertEqual(c.post("/hq/finance/creditor-capacity", data=dict(baseline,
                revision="1", operation="f"*32)).status_code, 303)
            self.assertIn(b"First save a reviewed native affordability baseline", c.get(url).data)
            self.assertEqual(c.post(url, data=dict(form, revision="2", operation="1"*32,
                baseline_revision="2", director_revision="2")).status_code, 409)
            with connect() as db:
                rows = db.execute("SELECT revision,baseline_revision,director_revision FROM hq_smart_pots_scenarios ORDER BY revision").fetchall()
                self.assertEqual([tuple(row) for row in rows], [(1,1,1),(2,1,2)])
            self.assertEqual(app.test_client().get(url).status_code, 302)
