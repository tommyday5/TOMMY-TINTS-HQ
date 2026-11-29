import os
import tempfile
import unittest
from unittest.mock import patch

from app import app
from hq_auth import issue_session
from hq_auth_store import auth_db
from hq_staff_affordability import calculate, fields
from customer_request_store import connect


BASELINE = dict(trading=300000, opex=100000, growth=20000, observed_debt=40000,
                registered_debt=50000, director_funding=0, director_allowance=30000,
                reserve_target=60000, cash=0, reserve_min=10000, reserve_rate=2000,
                safe_rate=5000, max_rate=8000, mode="conservative")


def hire():
    return dict(pay="15",hours="20",weeks="52",allowance="0",pension="3",
                other="50",contingency="10",extra_hours="10",revenue="70",
                margin="50",surplus="100",band="adult")


class StaffAffordabilityTests(unittest.TestCase):
    def test_workbook_formula_subset_and_conservative_rounding(self):
        result=calculate(fields(hire()),BASELINE)
        self.assertEqual(result,dict(gross=1560000,ni=159000,ni_net=159000,pension=28080,
            loaded_year=1987788,monthly=165649,budget=90000,gap=75649,
            sales=304150,contribution=152075,projected=76426,required_sales=171298,
            required_hours=564,below_band=False,critical=False))
        young=calculate(fields(dict(hire(),band="young")),BASELINE)
        self.assertEqual(young["ni"],0)
        self.assertTrue(calculate(fields(dict(hire(),pay="10")),BASELINE)["below_band"])
        self.assertIsNone(calculate(fields(dict(hire(),margin="0")),BASELINE)["required_sales"])
        self.assertIsNone(calculate(fields(dict(hire(),revenue="0")),BASELINE)["required_hours"])
        self.assertEqual(calculate(fields(hire()),dict(BASELINE,trading=120000,director_funding=10000))["budget"],0)
        for change in (dict(pay=""),dict(hours="169"),dict(weeks="53"),dict(margin="101"),dict(band="other")):
            with self.assertRaises(ValueError):
                fields(dict(hire(),**change))

    def test_owner_save_reload_replay_revision_and_baseline_guard(self):
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ,{
            "HQ_DATA_DIR":tmp,"HQ_SESSION_SECRET":"synthetic","GOOGLE_CLIENT_ID":"test",
            "GOOGLE_CLIENT_SECRET":"test","HQ_ALLOWED_GOOGLE_EMAIL":"owner@example.invalid",
        }), patch("hq_staff_affordability.storage_ready",return_value=True), patch("hq_creditor_capacity.storage_ready",return_value=True):
            c=app.test_client()
            url="/hq/finance/staff-affordability"
            self.assertEqual(c.get(url).status_code,302)
            with c.session_transaction() as sess, auth_db() as db:
                sess["hq_sid"]=issue_session(db,"synthetic-owner")
                sess["google_sub"]="synthetic-owner"
                sess["csrf"]="test"
            self.assertIn(b"First save a reviewed native affordability baseline",c.get(url).data)
            baseline={k:str(v/100) for k,v in BASELINE.items() if k!="mode"}
            baseline.update(mode="conservative",as_of="2026-11-01",csrf="test",
                            revision="0",operation="a"*32,confirm="yes")
            self.assertEqual(c.post("/hq/finance/creditor-capacity",data=baseline).status_code,303)
            form=dict(hire(),csrf="test",confirm="yes",operation="b"*32,revision="0",baseline_revision="1")
            self.assertEqual(c.post(url,data=dict(form,csrf="wrong")).status_code,403)
            self.assertEqual(c.post(url,data=dict(form,baseline_revision="0")).status_code,409)
            self.assertEqual(c.post(url,data=form).status_code,303)
            self.assertEqual(c.post(url,data=form).status_code,303)
            self.assertEqual(c.post(url,data=dict(form,pay="16")).status_code,409)
            page=c.get(url)
            self.assertEqual(page.headers["Cache-Control"],"no-store")
            self.assertIn("£1656.49".encode(),page.data)
            self.assertEqual(c.post("/hq/finance/creditor-capacity",data=dict(baseline,
                revision="1",operation="c"*32,trading="4000")).status_code,303)
            self.assertIn(b"Baseline has changed",c.get(url).data)
            self.assertEqual(c.post(url,data=dict(form,revision="1",operation="d"*32)).status_code,409)
            self.assertEqual(c.post(url,data=dict(form,revision="1",operation="d"*32,baseline_revision="2")).status_code,303)
            with connect() as db:
                rows=db.execute("SELECT revision,baseline_revision FROM hq_staff_cost_scenarios ORDER BY revision").fetchall()
                self.assertEqual([tuple(row) for row in rows],[(1,1),(2,2)])
            self.assertEqual(app.test_client().get(url).status_code,302)
