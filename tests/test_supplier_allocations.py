"""Synthetic owner-only supplier allocation workflow, no live payments."""
import os
import tempfile
import unittest
from unittest.mock import patch
from datetime import date
from app import app
from hq_auth import issue_session
from hq_auth_store import auth_db
from customer_request_store import connect
from hq_monthly_target import current_month_report


class SupplierAllocationTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        env=patch.dict(os.environ,HQ_DATA_DIR=tmp.name,HQ_SESSION_SECRET="test",
            GOOGLE_CLIENT_ID="test",GOOGLE_CLIENT_SECRET="test",HQ_ALLOWED_GOOGLE_EMAIL="owner@example.invalid")
        env.start()
        self.addCleanup(env.stop)
        # Exercise the actual route with isolated storage; /tmp is intentionally
        # rejected by the production persistence gate.
        ready=patch('hq_bill_allocations.storage_ready',return_value=True)
        ready.start()
        self.addCleanup(ready.stop)
        self.client=app.test_client()
        self.bill=dict(kind="bill",id="b"*32,revision=0,name="Synthetic supplier",
            amount=12000,due="2025-02-01",status="planned",archived=False)
        self.api="/api/hq/finance/native"
        self.url="/hq/finance/bills/"+self.bill["id"]+"/allocations"
        self.headers={"X-HQ-CSRF":"test"}

    def test_partial_full_reversal_and_forecast(self):
        self.assertEqual(self.client.get(self.url).status_code,302)
        with self.client.session_transaction() as s,auth_db() as db:
            s["hq_sid"]=issue_session(db,"owner")
            s["csrf"]="test"
        self.assertEqual(self.client.post(self.api,json=self.bill,headers=self.headers).status_code,200)
        plan=dict(kind="plan",revision=0,balance=50000,balance_date="2025-02-01",target=60000)
        self.assertEqual(self.client.post(self.api,json=plan,headers=self.headers).status_code,200)
        first=dict(action="add",operation="1"*32,revision="1",amount="40.00",
                   paid_on="2025-01-01",evidence="Synthetic evidence A",confirm="yes",csrf="test")
        with patch('hq_bill_allocations.storage_ready',return_value=False):
            self.assertEqual(self.client.post(self.url,data=first).status_code,503)
        self.assertEqual(self.client.post(self.url,data={**first,"csrf":"bad"}).status_code,403)
        self.assertEqual(self.client.post(self.url,data=first).status_code,303)
        self.assertEqual(self.client.post(self.url,data=first).status_code,303)
        self.assertEqual(self.client.post(self.url,data={**first,"amount":"41"}).status_code,409)
        saved=self.client.get(self.api).json
        self.assertEqual((saved["bills"][0]["allocated"],saved["bills"][0]["remaining"]), (4000,8000))
        self.assertEqual(saved["forecast"]["estimate_pence"],42000)
        self.assertEqual(saved["transactions"],[])
        self.assertFalse(saved["bank_verified"])
        self.assertEqual(self.client.post(self.api,json={**self.bill,"revision":2,
            "amount":3000},headers=self.headers).status_code,409)
        self.assertEqual(self.client.post(self.api,json={**self.bill,"revision":2,
            "status":"reported_paid","status_date":"2025-01-01"},headers=self.headers).status_code,409)
        second={**first,"operation":"2"*32,"revision":"2","amount":"80","evidence":"Synthetic evidence B"}
        self.assertEqual(self.client.post(self.url,data={**second,"revision":"1"}).status_code,409)
        self.assertEqual(self.client.post(self.url,data={**second,"amount":"80.01"}).status_code,400)
        self.assertEqual(self.client.post(self.url,data={**second,"evidence":first["evidence"]}).status_code,409)
        self.assertEqual(self.client.post(self.url,data=second).status_code,303)
        report=current_month_report(date(2026,11,30))
        self.assertEqual(report["payables"]["groups"]["overdue"]["remaining"],0)
        self.assertIsNone(report["cash_movement"]["outgoing"])
        page=self.client.get(self.url)
        self.assertEqual(page.status_code,200)
        self.assertEqual(page.headers["Cache-Control"],"no-store")
        self.assertIn(b"Synthetic evidence B",page.data)
        self.assertNotIn(b"Synthetic evidence B",app.test_client().get("/book").data)
        reverse=dict(action="reverse",operation="3"*32,revision="3",allocation="2"*32,
                     reason="Synthetic correction",confirm="yes",csrf="test")
        self.assertEqual(self.client.post(self.url,data=reverse).status_code,303)
        self.assertEqual(self.client.post(self.url,data=reverse).status_code,303)
        with connect() as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM hq_bill_allocations").fetchone()[0],2)
            self.assertEqual(db.execute("SELECT COUNT(*) FROM hq_bill_allocations WHERE reversed_at IS NOT NULL").fetchone()[0],1)
        self.assertEqual(self.client.get(self.api).json["bills"][0]["remaining"],8000)
        self.assertIn(b"Synthetic correction",self.client.get(self.url).data)
        # A payment on or after the saved balance date makes the forecast unsafe.
        third={**second,"operation":"4"*32,"revision":"4","amount":"5",
               "paid_on":"2025-02-01","evidence":"Synthetic evidence C"}
        self.assertEqual(self.client.post(self.url,data=third).status_code,303)
        self.assertIsNone(self.client.get(self.api).json["forecast"]["estimate_pence"])

    def test_monthly_commitment_totals_preserve_gross_and_reconcile_remaining(self):
        # Fixed historical dates make the synthetic fixture independent of runtime date.
        with self.client.session_transaction() as sess,auth_db() as db:
            sess.update(hq_sid=issue_session(db,"owner"),google_sub="owner",csrf="test")
        for ref,due,amount in [("a","2025-02-28",12000),("b","2025-01-31",8000),
                               ("c","2025-03-10",10000),("d","2025-02-10",4000)]:
            bill={**self.bill,"id":ref*32,"due":due,"amount":amount}
            self.assertEqual(self.client.post(self.api,json=bill,headers=self.headers).status_code,200)
        for ref,op,amount,day in [("a","1","50","2025-02-01"),("b","2","80","2025-01-01"),
                                   ("c","3","20","2025-02-02"),("d","4","10","2025-02-03")]:
            url="/hq/finance/bills/"+ref*32+"/allocations"
            form=dict(action="add",operation=op*32,revision="1",amount=amount,
                      paid_on=day,evidence="Synthetic evidence "+op,confirm="yes",csrf="test")
            self.assertEqual(self.client.post(url,data=form).status_code,303)
        self.assertEqual(self.client.post(self.api,json={**self.bill,"id":"d"*32,"due":"2025-02-10",
            "amount":4000,"revision":2,"archived":True},headers=self.headers).status_code,200)
        report=current_month_report(date(2025,2,15))
        self.assertEqual((report["planned_month"],report["overdue"]),(12000,8000))
        self.assertEqual(report["supplier_commitments"],dict(month_remaining=7000,
            earlier_remaining=0,archived_remaining=3000,reported_instalments=8000,
            instalment_count=3,bank_verified=False))
        self.assertIsNone(report["cash_movement"]["outgoing"])
        reverse=dict(action="reverse",operation="5"*32,revision="2",allocation="1"*32,
                     reason="Synthetic correction",confirm="yes",csrf="test")
        self.assertEqual(self.client.post("/hq/finance/bills/"+"a"*32+"/allocations",data=reverse).status_code,303)
        corrected=current_month_report(date(2025,2,15))
        self.assertEqual(corrected["supplier_commitments"]["month_remaining"],12000)
        self.assertEqual(corrected["supplier_commitments"]["reported_instalments"],3000)
        self.assertIsNone(corrected["cash_movement"]["outgoing"])
        # No matching bills is unknown; a fully allocated existing bill is explicit zero.
        self.assertIsNone(current_month_report(date(2024,2,15))["supplier_commitments"]["month_remaining"])
        with patch("hq_monthly_target.storage_ready",return_value=True):
            page=self.client.get("/hq/finance/monthly-target")
        self.assertEqual(page.status_code,200)
        self.assertIn(b"Remaining commitments through month-end",page.data)
        self.assertNotIn(b"Remaining commitments through month-end",app.test_client().get("/book").data)

