"""Synthetic native monthly target planning with no live provider or Sheets data."""
import os
import json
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
        self.assertIsNone(empty["expense_overlap"]["cash_total"])
        self.assertIsNone(empty["expense_overlap"]["cohort"]["known"])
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

    def test_previous_month_review_is_bounded_and_not_current_plan(self):
        with connect() as db:
            schema(db)
            db.execute("INSERT INTO finance_plan VALUES(1,NULL,NULL,610000,1)")
        self.add("a",10000,"customer_income",day="2026-10-01")
        self.add("b",-3000,"materials",day="2026-10-31")
        self.add("c",6000,"customer_income",day="2026-11-01")
        self.add("d",1000,"customer_income",day="2026-09-30")
        self.add("e",2000,"customer_income",day="2026-11-29")
        report=current_month_report(self.today,"2026-10")
        self.assertTrue(report["historical"])
        self.assertEqual((report["start"],report["through"],report["end"]),
                         ("2026-10-01","2026-10-31","2026-10-31"))
        self.assertEqual(report["cash_movement"],dict(incoming=10000,outgoing=3000,net=7000))
        self.assertEqual(report["expense_overlap"]["cash_unmatched"],3000)
        self.assertEqual(report["net"],10000)
        for key in ("target","gap","daily"):
            self.assertIsNone(report[key])
        self.assertFalse(report["bank_verified"])
        current=current_month_report(self.today,"2026-11")
        self.assertFalse(current["historical"])
        self.assertEqual(current["net"],6000)
        self.assertEqual(current["gap"],604000)
        self.assertEqual(current["through"],"2026-11-28")
        empty=current_month_report(self.today,"2024-02")
        self.assertEqual(empty["through"],"2024-02-29")
        self.assertIsNone(empty["net"])
        for bad in ("2026-12","0000-01","2026-13","2026-1","", "2026-10-01"):
            with self.assertRaises(ValueError):
                current_month_report(self.today,bad)
        route="/hq/finance/monthly-target"
        self.assertNotEqual(app.test_client().get(route+"?month=2020-02").status_code,200)
        with self.client.session_transaction() as sess, auth_db() as db:
            sess.update(hq_sid=issue_session(db,"synthetic-owner"),google_sub="synthetic-owner",csrf="target-csrf")
        page=self.client.get(route+"?month=2020-02")
        self.assertEqual(page.status_code,200)
        self.assertIn(b"Historical month",page.data)
        self.assertIn(b"2020-02-29",page.data)
        self.assertNotIn(b"Saved monthly income target</h2>",page.data)
        self.assertNotIn(b"Current native customer receivables</h2>",page.data)
        self.assertNotIn(b"Remaining commitments through month-end</h2>",page.data)
        self.assertIn("no-store",page.headers["Cache-Control"])
        self.assertEqual(self.client.get(route+"?month=9999-01").status_code,400)
        self.assertEqual(self.client.get(route+"?month=invalid").status_code,400)
        with connect() as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM finance_transactions").fetchone()[0],5)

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
        self.assertIn(b"Processor payout gross by current job service",page.data)
        self.assertIsNone(report["settlement_services"]["gross"])
        self.assertIsNone(report["settlement_services"]["withheld_fees"])
        self.assertIn(b"Documented withheld fees by current job service",page.data)
        self.assertNotIn(b"Documented withheld fees by current job service",app.test_client().get("/book").data)
        self.assertNotIn(b"Processor payout gross by current job service",app.test_client().get("/book").data)
        self.assertIn(b"Direct customer receipts by current job service",page.data)
        self.assertEqual(report["receipt_services"]["total"],10000)
        self.assertEqual(report["receipt_services"]["unmatched"],10000)
        self.assertEqual(report["receipt_services"]["matched_count"],0)
        self.assertNotIn(b"Direct customer receipts by current job service",app.test_client().get("/book").data)
        self.assertIn(b"Customer refunds by current job service",page.data)
        self.assertIsNone(report["refund_services"]["total"])
        self.assertNotIn(b"Customer refunds by current job service",app.test_client().get("/book").data)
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
        self.assertEqual(current_month_report(self.today)["jobs"]["services"],[])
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
                    (job,"HQ-"+job,"c","v",kind,"Synthetic tint" if n == 2 else "Synthetic bodywork","","","",status,price,0,0,"2026-11-01"))
                if n in (1,5):
                    db.execute("INSERT INTO hq_work_time_entries VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
                        ("t"+job,job,"to"+job,"f",60,"prep","",20000,"a","now",None,None))
                    db.execute("INSERT INTO hq_work_material_entries VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
                        ("m"+job,job,"mo"+job,"f","Paint",1000,"ml",5000,"","a","now",None,None))
                    db.execute("INSERT INTO hq_work_expense_entries VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
                        ("e"+job,job,"eo"+job,"f","overhead","Synthetic allocation",0,"","a","now",None,None))
            db.execute("INSERT INTO hq_work_archive_state VALUES(?,?,?,?)",
                       (f"{5:032x}",1,"now",None))
            for n, stamp in [(1,"2026-11-27T20:00:00+00:00"),(5,"2026-10-30T20:00:00+00:00")]:
                job=f"{n:032x}"
                db.execute("UPDATE hq_work_records SET revision=1 WHERE id=?", (job,))
                db.execute("INSERT INTO hq_work_audit VALUES(?,?,?,?,?,?,?)",
                           ("audit"+job,job,1,"status",json.dumps({"kind":"job","status":"in_progress"}),
                            json.dumps({"kind":"job","status":"completed"}),stamp))
        report=current_month_report(self.today)
        jobs=report["jobs"]
        self.assertEqual(jobs["period"],dict(count=1,comparable=1,missing=0,undated=1,outside=1,
                                            price=50000,costs=25000,difference=25000))
        self.assertEqual(jobs["count"],3)
        self.assertEqual(jobs["groups"]["Active"],dict(count=2,comparable=1,missing=1,
            price=50000,costs=25000,difference=25000))
        self.assertEqual(jobs["groups"]["Archived"]["difference"],-15000)
        self.assertEqual(jobs["services"],[
            dict(service="Synthetic bodywork", archived=False, count=1, comparable=1, missing=0,
                 price=50000, costs=25000, difference=25000, labour=20000, materials=5000, expenses=0),
            dict(service="Synthetic tint", archived=False, count=1, comparable=0, missing=1,
                 price=None, costs=None, difference=None, labour=None, materials=None, expenses=None),
            dict(service="Synthetic bodywork", archived=True, count=1, comparable=1, missing=0,
                 price=10000, costs=25000, difference=-15000, labour=20000, materials=5000, expenses=0)])
        self.assertEqual(jobs["period_services"],[jobs["services"][0]])
        self.assertEqual(jobs["period_review"],[])
        past=current_month_report(date(2026,12,2),"2026-10")["jobs"]
        self.assertEqual(past["period_services"],[jobs["services"][2]])
        self.assertEqual(past["period"]["difference"],-15000)
        self.assertEqual(current_month_report(self.today,"2026-09")["jobs"]["period_services"],[])
        self.assertEqual(sum(g["count"] for g in jobs["services"]),jobs["count"])
        self.assertIsNone(jobs["final_profit"])
        self.assertFalse(jobs["reconciled"])
        self.assertIsNone(report["cash_movement"]["net"])
        self.assertEqual(self.client.get("/hq/finance/monthly-target").status_code,302)
        with self.client.session_transaction() as sess, auth_db() as db:
            sess.update(hq_sid=issue_session(db,"synthetic-owner"),google_sub="synthetic-owner",csrf="target-csrf")
        page=self.client.get("/hq/finance/monthly-target")
        self.assertEqual(page.status_code,200)
        self.assertIn(b"Current completed-job contribution review",page.data)
        self.assertIn(b"Completed-job contribution by current service",page.data)
        self.assertIn(b"Selected month",page.data)
        past_page=self.client.get("/hq/finance/monthly-target?month=2026-10")
        self.assertEqual(past_page.status_code,200)
        section=past_page.data.split(b"contribution by service</h3>",1)[1].split(
            b"Completed-job contribution by current service",1)[0]
        self.assertIn(b"Synthetic bodywork",section)
        self.assertIn(b"Archived",section)
        self.assertNotIn(b"Synthetic tint",section)
        self.assertNotIn(b"Synthetic bodywork",app.test_client().get("/book").data)
        self.assertIn(b"Jobs marked completed in HQ this month",page.data)
        self.assertIn(b"Synthetic bodywork",page.data)
        self.assertNotIn(b"Synthetic bodywork",app.test_client().get("/book").data)
        self.assertIn(("/hq/work/"+f"{1:032x}"+"/costs").encode(),page.data)
        self.assertNotIn(b"Current completed-job contribution review",app.test_client().get("/book").data)
        with connect() as db:
            db.execute("UPDATE hq_work_material_entries SET actual_cost_pence=NULL WHERE work_id=?",
                       (f"{1:032x}",))
            db.execute("UPDATE hq_work_records SET service='' WHERE id=?", (f"{2:032x}",))
        updated=current_month_report(self.today)["jobs"]
        self.assertEqual(updated["period"]["missing"],1)
        self.assertIsNone(updated["period"]["difference"])
        self.assertEqual(updated["period_services"][0]["missing"],1)
        self.assertIsNone(updated["period_services"][0]["costs"])
        self.assertEqual(updated["period_review"][0]["id"],f"{1:032x}")
        self.assertIn("Materials cost missing",updated["period_review"][0]["reasons"])
        with connect() as db:
            db.execute("UPDATE hq_work_records SET revision=1 WHERE id=?", (f"{2:032x}",))
            db.execute("INSERT INTO hq_work_audit VALUES(?,?,?,?,?,?,?)",
                       ("audit2",f"{2:032x}",1,"status",json.dumps({"kind":"job","status":"in_progress"}),
                        json.dumps({"kind":"job","status":"completed"}),"2026-11-26T20:00:00+00:00"))
        reviewed=current_month_report(self.today)["jobs"]
        self.assertEqual(reviewed["period"]["count"],2)
        self.assertEqual(reviewed["period"]["missing"],2)
        self.assertIsNone(reviewed["period_services"][1]["service"])
        self.assertEqual({row["id"] for row in reviewed["period_review"]},{f"{1:032x}",f"{2:032x}"})
        self.assertEqual(updated["services"][0]["missing"],1)
        self.assertIsNone(updated["services"][0]["costs"])
        self.assertIsNone(updated["services"][1]["service"])
        self.assertIsNone(updated["services"][1]["difference"])
        self.assertEqual(updated["services"][2]["difference"],-15000)
        changed=updated["groups"]["Active"]
        self.assertEqual(changed["comparable"],0)
        self.assertEqual(changed["missing"],2)
        self.assertIsNone(changed["difference"])


    def test_dated_labour_review_excludes_posting_dates_and_ambiguous_periods(self):
        from datetime import datetime
        from hq_work_timer import tables as timer_tables
        def ts(value):
            return int(datetime.fromisoformat(value+"+00:00").timestamp())
        current_month_report(self.today)
        job="1"*32
        with connect() as db:
            db.execute("INSERT INTO hq_customers VALUES(?,?,?,?,?,?)",
                       ("c",None,"Synthetic customer","","","2026-11-01"))
            db.execute("INSERT INTO hq_vehicles VALUES(?,?,?,?,?,?,?)",
                       ("v","c","Synthetic","Car","","","2026-11-01"))
            db.execute("""INSERT INTO hq_work_records
                (id,source_request_id,customer_id,vehicle_id,kind,service,notes,
                 preferred_date,preferred_time,status,price_pence,deposit_pence,revision,created_at)
                VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (job,"HQ-"+job,"c","v","job","Synthetic tint","","","","in_progress",10000,0,0,"2026-11-01"))
            timer_tables(db)
            for ref,minutes,rate,void in [
                ("manual",60,6000,None),("old",60,1000,"2026-11-28"),
                ("corrected",60,5000,None),("boundary",120,3000,None),
                ("unknown",30,None,None),("undated",30,2000,None),
                ("outside",30,2000,None),("invalid",30,2000,None)]:
                db.execute("INSERT INTO hq_work_time_entries VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
                    (ref,job,"op-"+ref,"f",minutes,"prep","",rate,"a","2026-12-02",void,None))
            for ref,a,b in [
                ("manual","2026-11-05T10:00:00","2026-11-05T11:00:00"),
                ("boundary","2026-10-31T23:00:00","2026-11-01T01:00:00"),
                ("unknown","2026-11-07T10:00:00","2026-11-07T10:30:00"),
                ("outside","2026-10-20T10:00:00","2026-10-20T10:30:00")]:
                db.execute("INSERT INTO hq_work_time_intervals VALUES(?,?,?)",(ref,ts(a),ts(b)))
            db.execute("INSERT INTO hq_work_time_rate_corrections VALUES(?,?,?,?)",
                       ("corrected","old","Synthetic rate correction","2026-12-02"))
            for sid,ref,seconds in [("timer","old",3600),("bad","invalid",999)]:
                db.execute("INSERT INTO hq_timer_sessions VALUES(?,?,?,?,?,?,?,?,?)",
                    (sid,job,"saved",seconds,1800,ts("2026-11-08T11:30:00"),4,ref,None))
                for rev,action,stamp in [(-1,"start","2026-11-08T10:00:00"),
                    (0,"pause","2026-11-08T10:30:00"),(1,"resume","2026-11-08T11:00:00"),
                    (2,"finish","2026-11-08T11:30:00")]:
                    db.execute("INSERT INTO hq_timer_events VALUES(?,?,?,?,?,?,?)",
                        (sid+action,sid,job,action,rev,ts(stamp),""))
        report=current_month_report(self.today)["labour_period"]
        self.assertEqual((report["dated"],report["minutes"],report["known"],report["unknown"]),
                         (3,150,11000,1))
        self.assertEqual((report["undated"],report["boundary"],report["outside"]),(2,1,1))
        self.assertIsNone(report["final_cost"])
        self.assertEqual({r["entry"] for r in report["rows"]},{"manual","corrected","unknown"})
        self.assertEqual(current_month_report(self.today,"2026-10")["labour_period"]["known"],1000)
        self.assertIsNone(current_month_report(self.today,"2026-09")["labour_period"]["known"])
        with self.client.session_transaction() as sess, auth_db() as db:
            sess.update(hq_sid=issue_session(db,"synthetic-owner"),google_sub="synthetic-owner",csrf="target-csrf")
        page=self.client.get("/hq/finance/monthly-target?month=2026-11")
        self.assertEqual(page.status_code,200)
        self.assertIn(b"Saved labour by actual work period",page.data)
        self.assertIn(b"110.00",page.data)
        self.assertNotIn(b"Saved labour by actual work period",app.test_client().get("/book").data)
        with connect() as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM hq_work_time_entries").fetchone()[0],8)


    def test_material_usage_date_owner_evidence_lifecycle(self):
        current_month_report(self.today)
        job, entry, corrected = "1"*32, "2"*32, "3"*32
        with connect() as db:
            db.execute("INSERT INTO hq_customers VALUES(?,?,?,?,?,?)",
                       ("c",None,"Synthetic customer","","","2026-11-01"))
            db.execute("INSERT INTO hq_vehicles VALUES(?,?,?,?,?,?,?)",
                       ("v","c","Synthetic","Car","","","2026-11-01"))
            db.execute("""INSERT INTO hq_work_records
                (id,source_request_id,customer_id,vehicle_id,kind,service,notes,
                 preferred_date,preferred_time,status,price_pence,deposit_pence,revision,created_at)
                VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (job,"HQ-"+job,"c","v","job","Synthetic paint","","","","in_progress",10000,0,0,"2026-11-01"))
            db.execute("INSERT INTO hq_work_material_entries VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
                       (entry,job,"4"*32,"f","Clearcoat",150000,"ml",750,"","a","2026-12-02",None,None))
        empty=current_month_report(self.today)["material_period"]
        self.assertIsNone(empty["known"])
        self.assertEqual(len(empty["undated"]),1)
        url="/hq/finance/monthly-target/material-date"
        data=dict(entry=entry,operation="5"*32,revision="0",used_on="2026-11-03",
                  reason="Synthetic usage evidence",csrf="target-csrf",confirm="yes",month="2026-11")
        self.assertNotEqual(app.test_client().post(url,data=data).status_code,303)
        with self.client.session_transaction() as sess, auth_db() as db:
            sess.update(hq_sid=issue_session(db,"synthetic-owner"),google_sub="synthetic-owner",csrf="target-csrf")
        self.assertEqual(self.client.post(url,data=dict(data,csrf="wrong")).status_code,403)
        self.assertEqual(self.client.post(url,data=dict(data,confirm="no")).status_code,400)
        self.assertEqual(self.client.post(url,data=dict(data,used_on="9999-12-01")).status_code,409)
        self.assertEqual(self.client.post(url,data=data).status_code,303)
        self.assertEqual(self.client.post(url,data=data).status_code,303)
        self.assertEqual(self.client.post(url,data=dict(data,operation="6"*32)).status_code,409)
        self.assertEqual(current_month_report(self.today)["material_period"]["known"],750)
        self.assertIsNone(current_month_report(self.today,"2026-10")["material_period"]["known"])
        page=self.client.get("/hq/finance/monthly-target?month=2026-11")
        self.assertEqual(page.status_code,200)
        self.assertIn(b"Material allocations by actual usage date",page.data)
        self.assertNotIn(b"Material allocations by actual usage date",app.test_client().get("/book").data)
        # A cost-only correction preserves the date; it does not count the old cost.
        with connect() as db:
            db.execute("UPDATE hq_work_material_entries SET voided_at='2026-12-02' WHERE entry_id=?",(entry,))
            db.execute("INSERT INTO hq_work_material_entries VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
                       (corrected,job,"7"*32,"f","Clearcoat",150000,"ml",None,"","a","2026-12-02",None,None))
            db.execute("INSERT INTO hq_work_material_cost_corrections VALUES(?,?,?,?,?,?)",
                       ("7"*32,job,entry,corrected,"f","Synthetic correction"))
            db.execute("UPDATE hq_work_records SET revision=2 WHERE id=?",(job,))
        report=current_month_report(self.today)["material_period"]
        self.assertEqual((report["count"],report["missing"]),(1,1))
        self.assertIsNone(report["known"])
        self.assertEqual(self.client.post(url,data=data).status_code,409)
        withdrawal=dict(data,entry=corrected,operation="8"*32,revision="2",used_on="",reason="Date not supported")
        self.assertEqual(self.client.post(url,data=withdrawal).status_code,303)
        self.assertEqual(len(current_month_report(self.today)["material_period"]["undated"]),1)
        with connect() as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM hq_material_usage_dates").fetchone()[0],2)
            self.assertEqual(db.execute("SELECT COUNT(*) FROM hq_work_material_entries").fetchone()[0],2)
            self.assertEqual(db.execute("SELECT quantity_milli FROM hq_work_material_entries WHERE entry_id=?",(corrected,)).fetchone()[0],150000)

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

    def test_expense_and_payable_review_uses_current_status_and_cash_once(self):
        url = "/hq/finance/monthly-target"
        self.assertIsNone(current_month_report(self.today)["expenses"]["total"])
        self.assertEqual(self.client.get(url).status_code,302)
        with self.client.session_transaction() as sess, auth_db() as db:
            sess.update(hq_sid=issue_session(db,"synthetic-owner"),google_sub="synthetic-owner",csrf="target-csrf")
        headers={"X-HQ-CSRF":"target-csrf"}
        api="/api/hq/finance/native"
        for ref,due,amount,status,archived,paid in [
            ("a","2026-11-27",1000,"planned",False,None),
            ("b","2026-11-28",2000,"planned",False,None),
            ("c","2026-12-02",3000,"planned",False,None),
            ("d","2026-10-01",4000,"planned",True,None),
            ("e","2026-10-01",5000,"reported_paid",False,"2026-11-02"),
            ("f","2026-11-01",6000,"reported_paid",True,"2026-10-30"),
            ("1","2026-11-20",7000,"reported_paid",False,"2026-12-01"),
            ("2","2026-11-22",8000,"cancelled",False,None)]:
            payload=dict(kind="bill",id=ref*32,revision=0,name="Synthetic payable "+ref,
                         due=due,amount=amount,status=status,archived=archived,status_date=paid)
            self.assertEqual(self.client.post(api,json=payload,headers=headers).status_code,200)
        self.add("a",-10000,"materials")
        self.add("b",-3000,"fuel",0)
        self.add("c",-2000,"internal_transfer")
        self.add("d",-5000,"unclassified",0)
        save("d"*32,1,"save",[dict(category="insurance",pence=-4000),
                              dict(category="loan_repayment",pence=-1000)],"synthetic-owner")
        self.add("e",1500,"materials")
        self.add("f",-800,"processor_fee")
        self.add("1",-999,"fuel",day="2026-11-29")
        report=current_month_report(self.today)
        self.assertEqual(report["expenses"],dict(categories=[("insurance",4000),("materials",10000),
            ("processor_fee",800)],total=14800,unresolved=3000,other=3000,count=3))
        self.assertEqual(report["cash_movement"]["outgoing"],20800)
        groups=report["payables"]["groups"]
        self.assertEqual({key:group["amount"] for key,group in groups.items()},
            dict(overdue=1000,due_today=2000,future=3000,archived_unpaid=4000,
                 paid_this_month=5000,paid_earlier=6000,paid_date_review=7000,cancelled=8000))
        self.assertEqual(report["payables"]["count"],8)
        # Edit an existing canonical bill, preserving history and not creating a transaction.
        payload=dict(kind="bill",id="a"*32,revision=1,name="Synthetic payable a",
                     due="2026-11-27",amount=1000,status="reported_paid",
                     archived=False,status_date="2026-11-28")
        self.assertEqual(self.client.post(api,json=payload,headers=headers).status_code,200)
        self.assertEqual(self.client.post(api,json=payload,headers=headers).status_code,409)
        updated=current_month_report(self.today)
        self.assertNotIn("overdue",updated["payables"]["groups"])
        self.assertEqual(updated["payables"]["groups"]["paid_this_month"]["amount"],6000)
        self.assertEqual(updated["cash_movement"],report["cash_movement"])
        self.assertEqual(updated["expenses"],report["expenses"])
        page=self.client.get(url)
        self.assertEqual(page.status_code,200)
        self.assertIn(b"Recorded expense cash and other outflows",page.data)
        self.assertIn(b"Current payable and commitment review",page.data)
        self.assertIn(("/hq/finance/command?bill="+"a"*32).encode(),page.data)
        self.assertNotIn(b"Synthetic payable",app.test_client().get("/book").data)
        self.assertFalse(updated["bank_verified"])

    def test_job_expense_debit_link_owner_lifecycle_and_no_double_count(self):
        from hq_job_expense_evidence import preview, active_links
        url = "/hq/finance/job-expense-evidence"
        self.assertEqual(self.client.get(url).status_code,302)
        self.assertIsNone(current_month_report(self.today)["expense_links"]["linked"])
        self.add("a",-2500,"fuel")
        self.add("b",-2500,"fuel")
        self.add("c",-3000,"fuel")
        work, entry = "1"*32, "2"*32
        with connect() as db:
            db.execute("INSERT INTO hq_customers VALUES(?,?,?,?,?,?)",
                       ("c",None,"Synthetic customer","","","2026-11-01"))
            db.execute("INSERT INTO hq_vehicles VALUES(?,?,?,?,?,?,?)",
                       ("v","c","Synthetic","Car","","","2026-11-01"))
            db.execute("""INSERT INTO hq_work_records
                (id,source_request_id,customer_id,vehicle_id,kind,service,notes,
                 preferred_date,preferred_time,status,price_pence,deposit_pence,revision,created_at)
                VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (work,"HQ-"+work,"c","v","job","Synthetic job","","","","completed",50000,0,1,"2026-11-01"))
            db.execute("INSERT INTO hq_work_expense_entries VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
                (entry,work,"operation","fingerprint","transport","Synthetic travel",2500,
                 "Synthetic invoice","actor","2026-11-01",None,None))
            with self.assertRaises(ValueError):
                preview(db,entry,"c"*32,"wrong amount")
            for invalid in ("a"*31, "a"*33, "g"*32, "a"*32+"\n", "a"*32+r"\Z"):
                with self.assertRaises(ValueError):
                    preview(db,entry,invalid,"Invalid identifier")
            proposed=preview(db,entry,"a"*32,"Synthetic invoice matched")
        before=current_month_report(self.today)
        with self.client.session_transaction() as sess, auth_db() as db:
            sess.update(hq_sid=issue_session(db,"synthetic-owner"),google_sub="synthetic-owner",csrf="target-csrf")
        page=self.client.get(url)
        self.assertEqual(page.status_code,200)
        self.assertEqual(page.headers["Cache-Control"],"no-store")
        self.assertIn(b"Synthetic travel",page.data)
        self.assertNotIn(b"Synthetic travel",app.test_client().get("/book").data)
        form=dict(csrf="target-csrf",expense=entry,transaction="a"*32,reason="Synthetic invoice matched")
        self.assertEqual(self.client.post(url,data={**form,"csrf":"wrong","action":"preview"}).status_code,403)
        self.assertIn(b"Review exact evidence",self.client.post(url,data={**form,"action":"preview"}).data)
        save_form={**form,"action":"save","operation":"3"*32,"approval":proposed["approval"]}
        self.assertEqual(self.client.post(url,data=save_form).status_code,409)
        save_form["confirm"]="yes"
        self.assertEqual(self.client.post(url,data=save_form).status_code,200)
        self.assertEqual(self.client.post(url,data=save_form).status_code,200)
        self.assertIn(b"Current evidence",self.client.get(url).data)
        after=current_month_report(self.today)
        self.assertEqual(after["expense_links"],dict(matched=1,stale=0,linked=2500))
        self.assertEqual(after["expenses"],before["expenses"])
        self.assertEqual(after["cash_movement"],before["cash_movement"])
        self.assertEqual(after["jobs"],before["jobs"])
        self.assertFalse(after["bank_verified"])
        self.assertIn(b"Review, save or withdraw job expense evidence links",
                      self.client.get("/hq/finance/monthly-target").data)
        with connect() as db:
            self.assertEqual(len(active_links(db)),1)
            link_id=active_links(db)[0]["id"]
            with self.assertRaises(ValueError):
                preview(db,entry,"b"*32,"Duplicate expense")
            db.execute("UPDATE finance_transactions SET revision=revision+1 WHERE id=?",("a"*32,))
        self.assertEqual(current_month_report(self.today)["expense_links"],dict(matched=0,stale=1,linked=None))
        self.assertEqual(self.client.post(url,data=save_form).status_code,409)
        withdrawal=dict(csrf="target-csrf",action="withdraw",target=str(link_id),
                        reason="Source changed",operation="4"*32,confirm="yes")
        self.assertEqual(self.client.post(url,data=withdrawal).status_code,200)
        self.assertEqual(self.client.post(url,data=withdrawal).status_code,200)
        self.assertEqual(current_month_report(self.today)["expense_links"],dict(matched=0,stale=0,linked=None))
        with connect() as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM finance_job_expense_links").fetchone()[0],2)
            self.assertEqual(db.execute("SELECT COUNT(*) FROM hq_work_expense_entries").fetchone()[0],1)
            self.assertEqual(db.execute("SELECT COUNT(*) FROM finance_transactions").fetchone()[0],3)
            new=preview(db,entry,"b"*32,"Another source")
            db.execute("UPDATE hq_work_expense_entries SET voided_at='changed' WHERE entry_id=?",(entry,))
        stale_form={**save_form,"transaction":"b"*32,"reason":"Another source",
                    "operation":"5"*32,"approval":new["approval"]}
        self.assertEqual(self.client.post(url,data=stale_form).status_code,409)

    def test_split_job_expenses_are_disjoint_and_revision_bound(self):
        from hq_job_expense_evidence import preview, active_links
        url = "/hq/finance/job-expense-evidence"
        self.add("a",-7500,"unclassified",0)
        ref = "a"*32
        lines = [dict(category="fuel",pence=-2500), dict(category="materials",pence=-2500),
                 dict(category="other",pence=-2500)]
        save(ref,1,"save",lines,"synthetic-owner")
        before = current_month_report(self.today)
        work = "1"*32
        entries = ["2"*32,"3"*32,"4"*32]
        with connect() as db:
            db.execute("INSERT INTO hq_customers VALUES(?,?,?,?,?,?)",
                       ("c",None,"Synthetic split customer","","","2026-11-01"))
            db.execute("INSERT INTO hq_vehicles VALUES(?,?,?,?,?,?,?)",
                       ("v","c","Synthetic","Car","","","2026-11-01"))
            db.execute("""INSERT INTO hq_work_records
                (id,source_request_id,customer_id,vehicle_id,kind,service,notes,
                 preferred_date,preferred_time,status,price_pence,deposit_pence,revision,created_at)
                VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (work,"HQ-"+work,"c","v","job","Synthetic job","","","","completed",50000,0,1,"2026-11-01"))
            for i,entry in enumerate(entries):
                db.execute("INSERT INTO hq_work_expense_entries VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
                           (entry,work,"operation-"+str(i),"fingerprint","transport","Synthetic expense "+str(i),
                            2500,"Synthetic invoice","actor","2026-11-01",None,None))
            for invalid in (None,0,3,4,True):
                with self.assertRaises(ValueError):
                    preview(db,entries[0],ref,"Synthetic split source",invalid)
            first = preview(db,entries[0],ref,"Synthetic split source",1)
            second_stale = preview(db,entries[1],ref,"Synthetic split source",2)
        with self.client.session_transaction() as sess, auth_db() as db:
            sess.update(hq_sid=issue_session(db,"synthetic-owner"),google_sub="synthetic-owner",csrf="target-csrf")
        page = self.client.get(url)
        self.assertEqual(page.status_code,200)
        self.assertIn(b"Line 2",page.data)
        form = dict(csrf="target-csrf",expense=entries[0],transaction=ref,reason="Synthetic split source",
                    split_line="1")
        self.assertIn(b"Exact split line 1",self.client.post(url,data={**form,"action":"preview"}).data)
        first_form = {**form,"action":"save","operation":"5"*32,"approval":first["approval"],"confirm":"yes"}
        self.assertEqual(self.client.post(url,data=first_form).status_code,200)
        self.assertEqual(self.client.post(url,data=first_form).status_code,200)
        self.assertEqual(self.client.post(url,data={**first_form,"split_line":"2"}).status_code,409)
        self.assertEqual(current_month_report(self.today)["expense_links"],dict(matched=1,stale=0,linked=2500))
        second_form = {**first_form,"expense":entries[1],"split_line":"2",
                       "operation":"6"*32,"approval":second_stale["approval"]}
        self.assertEqual(self.client.post(url,data=second_form).status_code,409)
        with connect() as db:
            with self.assertRaises(ValueError):
                preview(db,entries[1],ref,"Duplicate line",1)
            second = preview(db,entries[1],ref,"Synthetic split source",2)
        second_form["approval"] = second["approval"]
        self.assertEqual(self.client.post(url,data=second_form).status_code,200)
        after = current_month_report(self.today)
        self.assertEqual(after["expense_links"],dict(matched=2,stale=0,linked=5000))
        self.assertEqual(after["cash_movement"],before["cash_movement"])
        self.assertEqual(after["expenses"],before["expenses"])
        self.assertFalse(after["bank_verified"])
        overlap=after["expense_overlap"]
        self.assertEqual((overlap["cash_total"],overlap["cash_linked"],overlap["cash_unmatched"]),(5000,5000,0))
        self.assertEqual(overlap["cash_basis"]["undated"],5000)
        self.assertIsNone(overlap["cohort"]["known"])
        # Completion timing is derived only from the canonical status audit.
        with connect() as db:
            db.execute("INSERT INTO hq_work_audit VALUES(?,?,?,?,?,?,?)",
                ("audit",work,1,"status",json.dumps(dict(status="in_progress",kind="job")),
                 json.dumps(dict(status="completed",kind="job")),"2026-11-02T10:00:00+00:00"))
        self.add("b",-2500,"fuel",day="2026-10-31")
        from hq_job_expense_evidence import save as save_link
        with connect() as db:
            prior=preview(db,entries[2],"b"*32,"Prior period evidence")
            save_link(db,entries[2],"b"*32,"Prior period evidence",prior["approval"],"9"*32,"synthetic")
        overlap=current_month_report(self.today)["expense_overlap"]
        self.assertEqual(overlap["cash_basis"]["cohort"],5000)
        self.assertEqual(overlap["cohort"]["known"],7500)
        self.assertEqual(overlap["cohort"]["linked_in_period"],5000)
        self.assertEqual(overlap["cohort"]["linked_outside"],2500)
        self.assertEqual(overlap["cohort"]["unmatched"],0)
        self.assertIsNone(overlap["final_profit"])
        prior_month=current_month_report(date(2026,12,2),"2026-11")
        self.assertEqual(prior_month["expense_overlap"],overlap)
        self.assertEqual(prior_month["jobs"]["period"]["count"],1)
        # Withdraw prior-month evidence to keep existing lifecycle assertions intact.
        from hq_job_expense_evidence import withdraw
        with connect() as db:
            prior_link=next(l for l in active_links(db) if l["expense_id"]==entries[2])
            withdraw(db,prior_link["id"],"Synthetic withdrawal","a"*32,"synthetic")
            db.execute("DELETE FROM finance_transactions WHERE id=?",("b"*32,))
        self.assertEqual(current_month_report(self.today)["expense_overlap"]["cohort"]["unmatched"],2500)
        page=self.client.get("/hq/finance/monthly-target")
        self.assertEqual(page.status_code,200)
        self.assertIn(b"Monthly expense overlap and remaining review",page.data)
        self.assertNotIn(b"Monthly expense overlap and remaining review",app.test_client().get("/book").data)
        # Replacing even identical classifications creates new evidence identity.
        save(ref,2,"save",lines,"synthetic-owner")
        self.assertEqual(current_month_report(self.today)["expense_links"],dict(matched=0,stale=2,linked=None))
        with connect() as db:
            with self.assertRaises(ValueError):
                preview(db,entries[2],ref,"Stale split blocks reuse",1)
            links = [row["id"] for row in active_links(db)]
        for i,link in enumerate(links):
            withdrawal = dict(csrf="target-csrf",action="withdraw",target=str(link),
                reason="Split changed",operation=str(7+i)*32,confirm="yes")
            self.assertEqual(self.client.post(url,data=withdrawal).status_code,200)
        with connect() as db:
            self.assertEqual(len(active_links(db)),0)
            self.assertEqual(db.execute("SELECT COUNT(*) FROM finance_transactions").fetchone()[0],1)
            self.assertEqual(db.execute("SELECT COUNT(*) FROM hq_work_expense_entries").fetchone()[0],3)
            preview(db,entries[2],ref,"New split evidence",1)
        self.assertEqual(current_month_report(self.today)["expense_links"],dict(matched=0,stale=0,linked=None))
