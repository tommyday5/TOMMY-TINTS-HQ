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
