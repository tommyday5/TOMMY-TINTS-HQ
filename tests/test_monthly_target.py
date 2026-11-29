"""Synthetic native monthly target planning with no live provider or Sheets data."""
import os
import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest.mock import patch
from app import app
from customer_request_store import connect
from hq_auth import issue_session
from hq_auth_store import auth_db
from hq_native_finance import schema
from hq_finance_splits import save
from hq_monthly_target import current_month_report


class MonthlyTargetTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(dir=Path(__file__).resolve().parents[1])
        self.addCleanup(tmp.cleanup)
        env = patch.dict(os.environ, {"HQ_DATA_DIR":tmp.name,
            "HQ_SESSION_SECRET":"synthetic-target-test-secret",
            "GOOGLE_CLIENT_ID":"synthetic","GOOGLE_CLIENT_SECRET":"synthetic",
            "HQ_ALLOWED_GOOGLE_EMAIL":"owner@example.invalid"})
        env.start()
        self.addCleanup(env.stop)
        ctx = app.app_context()
        ctx.push()
        self.addCleanup(ctx.pop)
        self.client = app.test_client()
        self.today = date(2026,11,28)

    def add(self, ref, amount, category, reviewed=1, day="2026-11-01"):
        with connect() as db:
            schema(db)
            db.execute("INSERT INTO finance_transactions VALUES(?,?,?,?,?,?,?)",
                       (ref*32,day,"Synthetic only",amount,category,reviewed,1))

    def test_target_uses_only_reviewed_customer_flow_and_preserves_unknowns(self):
        empty = current_month_report(self.today)
        self.assertIsNone(empty["target"])
        self.assertIsNone(empty["net"])
        self.assertIsNone(empty["planned_month"])
        with connect() as db:
            schema(db)
            db.execute("INSERT INTO finance_plan VALUES(1,NULL,NULL,610000,1)")
            for ref, due, amount, status, archived in [
                ("a","2026-11-30",8000,"planned",0),
                ("b","2026-10-31",1000,"planned",0),
                ("c","2026-11-10",2000,"reported_paid",0),
                ("d","2026-11-20",9900,"cancelled",0),
                ("e","2026-11-20",9000,"planned",1)]:
                db.execute("INSERT INTO finance_bills VALUES(?,?,?,?,1,?,NULL,?)",
                           (ref*32,"Synthetic bill",amount,due,status,archived))
        self.add("a",100000,"customer_income")
        self.add("b",-1000,"customer_refund")
        self.add("c",70000,"internal_transfer")
        self.add("d",100000,"director_funding")
        self.add("e",10000,"customer_income",day="2026-11-29")
        self.add("f",10000,"unclassified",0)
        save("f"*32,1,"save",[dict(category="customer_income",pence=4000),
                              dict(category="director_funding",pence=6000)],"synthetic-owner")
        report = current_month_report(self.today)
        self.assertEqual((report["incoming"],report["refunds"],report["net"]),(104000,1000,103000))
        self.assertEqual((report["gap"],report["days"],report["daily"]),(507000,3,169000))
        self.assertEqual((report["planned_month"],report["overdue"],report["reported_paid"]),(8000,1000,2000))
        self.assertFalse(report["bank_verified"])
        self.add("1",1000,"customer_income",0)
        self.assertIsNone(current_month_report(self.today)["gap"])
        self.add("2",1000,"unclassified",1)
        self.assertEqual(current_month_report(self.today)["ambiguous"],1)

    def test_cash_movement_separates_unmatched_settlements_and_debited_fees(self):
        self.assertIsNone(current_month_report(self.today)["cash_movement"]["net"])
        self.add("a",10000,"customer_income")
        self.add("b",5000,"settlement")
        self.add("c",-250,"processor_fee")
        self.add("d",2000,"director_funding")
        self.add("e",-2000,"internal_transfer")
        report=current_month_report(self.today)
        self.assertEqual(report["cash_movement"],dict(incoming=17000,outgoing=2250,net=14750))
        self.assertEqual(report["settlements"],dict(count=1,matched=0,unresolved=["b"*32],
            gross=None,withheld=None,net=None,separately_debited=250))
        self.assertEqual(report["net"],10000)
        self.assertIsNone(report["gap"])
        with self.client.session_transaction() as sess, auth_db() as db:
            sess.update(hq_sid=issue_session(db,"synthetic-owner"),google_sub="synthetic-owner",csrf="target-csrf")
        page=self.client.get("/hq/finance/monthly-target")
        self.assertEqual(page.status_code,200)
        self.assertIn(b"Recorded cash movement and processor evidence",page.data)
        self.assertIn(b"Current native customer receivables",page.data)
        self.assertIsNone(report["receivables"]["ordinary"])
        self.assertIn(b"/hq/finance/receipt-allocations",page.data)
        self.assertIn("no-store",page.headers["Cache-Control"])

    def test_creditor_case_save_report_and_no_cash_or_commitment_double_count(self):
        from hq_creditor_cases import save_case
        case_id="c"*32
        details=dict(creditor="Synthetic liability",scope="business",status="disputed",
            inclusion="unknown",claimed_balance="125.00",committed_monthly="",
            proposed_monthly="10.00",review_date="2026-11-28")
        save_case(case_id,"a"*32,0,details,"synthetic-owner")
        self.add("d",-1000,"creditor_payment")
        report=current_month_report(self.today)
        self.assertEqual(report["cash_movement"]["outgoing"],1000)
        self.assertIsNone(report["planned_month"])
        self.assertEqual(report["creditors"]["groups"][0]["claimed_balance"]["known"],12500)
        self.assertIsNone(report["creditors"]["groups"][0]["committed_monthly"]["known"])
        self.assertEqual(self.client.get("/hq/finance/monthly-target").status_code,302)
        with self.client.session_transaction() as sess, auth_db() as db:
            sess.update(hq_sid=issue_session(db,"synthetic-owner"),google_sub="synthetic-owner",csrf="target-csrf")
        page=self.client.get("/hq/finance/monthly-target")
        self.assertEqual(page.status_code,200)
        self.assertIn(b"Current creditor claims and monthly arrangements",page.data)
        self.assertIn(b"125.00",page.data)
        self.assertIn(("/hq/finance/creditors?case="+case_id).encode(),page.data)
        self.assertEqual(page.headers["Cache-Control"],"no-store")
        self.assertNotIn(b"Synthetic liability",app.test_client().get("/book").data)
        save_case(case_id,"b"*32,1,{**details,"archived":"yes"},"synthetic-owner")
        updated=current_month_report(self.today)
        self.assertEqual(updated["creditors"]["groups"][0]["state"],"Archived — review")
        self.assertEqual(updated["cash_movement"],report["cash_movement"])

    def test_completed_job_contribution_uses_current_costs_not_cash(self):
        # Initialise the same canonical schemas used by the report.
        self.assertEqual(current_month_report(self.today)["jobs"]["count"],0)
        with connect() as db:
            db.execute("INSERT INTO hq_customers VALUES(?,?,?,?,?,?)",
                       ("c",None,"Synthetic customer","","","2026-11-01"))
            db.execute("INSERT INTO hq_vehicles VALUES(?,?,?,?,?,?,?)",
                       ("v","c","Synthetic","Car","","","2026-11-01"))
            for n,status,kind,price in [(1,"completed","job",50000),
                (2,"completed","job",10000),(3,"in_progress","job",90000),
                (4,"completed","quote",100000),(5,"completed","job",10000)]:
                job=f"{n:032x}"
                db.execute("""INSERT INTO hq_work_records
                    (id,source_request_id,customer_id,vehicle_id,kind,service,notes,
                     preferred_date,preferred_time,status,price_pence,deposit_pence,revision,created_at)
                    VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                    (job,"HQ-"+job,"c","v",kind,"Synthetic job","","","",status,price,0,0,"2026-11-01"))
                if n in (1,5):
                    db.execute("INSERT INTO hq_work_time_entries VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
                        ("t"+job,job,"to"+job,"f",60,"prep","",20000,"a","now",None,None))
                    db.execute("INSERT INTO hq_work_material_entries VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
                        ("m"+job,job,"mo"+job,"f","Paint",1000,"ml",5000,"","a","now",None,None))
                    db.execute("INSERT INTO hq_work_expense_entries VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
                        ("e"+job,job,"eo"+job,"f","overhead","Synthetic allocation",0,"","a","now",None,None))
            db.execute("INSERT INTO hq_work_archive_state VALUES(?,?,?,?)",
                       (f"{5:032x}",1,"now",None))
        report=current_month_report(self.today)
        jobs=report["jobs"]
        self.assertEqual(jobs["count"],3)
        self.assertEqual(jobs["groups"]["Active"],dict(count=2,comparable=1,missing=1,
            price=50000,costs=25000,difference=25000))
        self.assertEqual(jobs["groups"]["Archived"]["difference"],-15000)
        self.assertIsNone(jobs["final_profit"])
        self.assertFalse(jobs["reconciled"])
        self.assertIsNone(report["cash_movement"]["net"])
        self.assertEqual(self.client.get("/hq/finance/monthly-target").status_code,302)
        with self.client.session_transaction() as sess, auth_db() as db:
            sess.update(hq_sid=issue_session(db,"synthetic-owner"),google_sub="synthetic-owner",csrf="target-csrf")
        page=self.client.get("/hq/finance/monthly-target")
        self.assertEqual(page.status_code,200)
        self.assertIn(b"Current completed-job contribution review",page.data)
        self.assertIn(("/hq/work/"+f"{1:032x}"+"/costs").encode(),page.data)
        self.assertNotIn(b"Current completed-job contribution review",app.test_client().get("/book").data)
        with connect() as db:
            db.execute("UPDATE hq_work_material_entries SET actual_cost_pence=NULL WHERE work_id=?",
                       (f"{1:032x}",))
        changed=current_month_report(self.today)["jobs"]["groups"]["Active"]
        self.assertEqual(changed["comparable"],0)
        self.assertEqual(changed["missing"],2)
        self.assertIsNone(changed["difference"])

    def test_owner_http_and_native_saved_target(self):
        url = "/hq/finance/monthly-target"
        self.assertEqual(self.client.get(url).status_code,302)
        with self.client.session_transaction() as sess, auth_db() as db:
            sess.update(hq_sid=issue_session(db,"synthetic-owner"),google_sub="synthetic-owner",csrf="target-csrf")
        response=self.client.post("/api/hq/finance/native",json=dict(kind="plan",revision=0,
            balance=None,target=610000),headers={"X-HQ-CSRF":"target-csrf"})
        self.assertEqual(response.status_code,200)
        page=self.client.get(url)
        self.assertEqual(page.status_code,200)
        self.assertIn("no-store",page.headers["Cache-Control"])
        self.assertIn(b"6,100.00",page.data)
        self.assertIn(b"Unavailable",page.data)
        self.assertIn(b"Native monthly target progress",page.data)
        self.assertIn(b"/hq/finance/monthly-target",self.client.get("/hq/finance/command").data)
