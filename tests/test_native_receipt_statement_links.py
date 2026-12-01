import json
import sqlite3
import unittest

from hq_statement_evidence import prepare
from hq_statement_native import preview as compare, save as save_comparison
from hq_transaction_accounts import set_account
from hq_receipt_statement_links import schema, preview, save, withdraw, report

ALLOC="a"*32
TX="b"*32
INVOICE="c"*32
CUSTOMER="d"*32
STAMP="2026-11-01"


def fixture(db):
    db.execute("INSERT INTO hq_customers(id,source_request_id,name,email,phone,created_at) VALUES(?,?,?,?,?,?)",
               (CUSTOMER,None,"Synthetic customer","test@example.invalid","","now"))
    db.execute("""INSERT INTO hq_receivables VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)""",
               (INVOICE,CUSTOMER,None,"TEST-1",STAMP,STAMP,5000,"issued","",0,1,"now","now"))
    db.execute("INSERT INTO hq_receivable_allocations VALUES(?,?,?,?,?,?,?,?,?,?,?)",
               (ALLOC,INVOICE,2500,STAMP,"bank_reported","synthetic reference","","reported",1,"now","now"))
    p=prepare("id,amount,currency,date\ntest-tx,2500,GBP,2026-11-01T10:00:00Z\n",
        dict(transaction_id="id",amount_pence="amount",currency="currency",booked_at="date"),
        "synthetic-account",STAMP,STAMP,10000,12500)
    m=p["manifest"]
    db.execute("INSERT INTO finance_statement_evidence VALUES(?,?,?,?,?,?,?,?,?,?)",
               (p["stamp"],m["account"],m["start"],m["end"],m["opening"],m["closing"],
                m["source_digest"],json.dumps(m,sort_keys=True),"now","owner"))
    db.executemany("INSERT INTO finance_statement_events VALUES(?,?,?,?)",
        [(p["stamp"],e["evidence_id"],e["amount_pence"],e["occurred_at"]) for e in p["events"]])
    db.execute("INSERT INTO finance_transactions VALUES(?,?,?,?,?,?,?)",
               (TX,STAMP,"Synthetic receipt",2500,"customer_income",1,1))
    set_account(db,TX,1,0,"synthetic-account","Reviewed","1"*32,"owner")
    source=p["events"][0]["evidence_id"]
    c=compare(db,p["stamp"],source,TX)
    save_comparison(db,p["stamp"],source,TX,c["approval"],"2"*32,"owner")
    return p["stamp"]


class ReceiptStatementTests(unittest.TestCase):
    def setUp(self):
        self.db=sqlite3.connect(":memory:")
        self.db.row_factory=sqlite3.Row
        schema(self.db)
        self.batch=fixture(self.db)

    def tearDown(self):
        self.db.close()

    def test_exact_partial_invoice_link_no_finance_mutation(self):
        tables=("finance_transactions","hq_receivable_allocations","hq_receivables")
        before=[[dict(r) for r in self.db.execute("SELECT * FROM "+t)] for t in tables]
        p=preview(self.db,ALLOC,TX,"Reviewed instalment")
        save(self.db,ALLOC,TX,"Reviewed instalment",p["approval"],"3"*32,"owner")
        save(self.db,ALLOC,TX,"Reviewed instalment",p["approval"],"3"*32,"owner")
        self.assertTrue(report(self.db)[0]["current"])
        self.assertEqual(len(report(self.db)),1)
        self.db.execute("INSERT INTO hq_receivable_allocations VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                       ("e"*32,INVOICE,2500,STAMP,"bank_reported","different","","reported",1,"now","now"))
        with self.assertRaises(ValueError):
            preview(self.db,"e"*32,TX,"Duplicate movement")
        self.db.execute("DELETE FROM hq_receivable_allocations WHERE id=?",("e"*32,))
        withdraw(self.db,report(self.db)[0]["row"]["id"],"Correction","4"*32,"owner")
        withdraw(self.db,1,"Correction","4"*32,"owner")
        self.assertEqual(report(self.db),[])
        with self.assertRaises(ValueError):
            save(self.db,ALLOC,TX,"Reviewed instalment",p["approval"],"5"*32,"owner")
        self.assertEqual([[dict(r) for r in self.db.execute("SELECT * FROM "+t)] for t in tables],before)

    def test_reject_wrong_amount_and_stale_evidence(self):
        self.db.execute("UPDATE hq_receivable_allocations SET amount_pence=1000 WHERE id=?",(ALLOC,))
        with self.assertRaises(ValueError):
            preview(self.db,ALLOC,TX,"Wrong amount")
        self.db.execute("UPDATE hq_receivable_allocations SET amount_pence=2500 WHERE id=?",(ALLOC,))
        p=preview(self.db,ALLOC,TX,"Reviewed")
        self.db.execute("UPDATE hq_receivables SET revision=2 WHERE id=?",(INVOICE,))
        with self.assertRaises(ValueError):
            save(self.db,ALLOC,TX,"Reviewed",p["approval"],"3"*32,"owner")
        p=preview(self.db,ALLOC,TX,"Reviewed")
        save(self.db,ALLOC,TX,"Reviewed",p["approval"],"3"*32,"owner")
        self.db.execute("INSERT INTO finance_statement_withdrawals VALUES(?,?,?,?)",
                        (self.batch,"Correction","owner","now"))
        self.assertFalse(report(self.db)[0]["current"])
        with self.assertRaises(ValueError):
            save(self.db,ALLOC,TX,"Reviewed",p["approval"],"3"*32,"owner")

    def test_reject_existing_provider_or_worksheet_link(self):
        self.db.execute("CREATE TABLE hq_monzo_reported_links(allocation_id TEXT)")
        self.db.execute("INSERT INTO hq_monzo_reported_links VALUES(?)",(ALLOC,))
        with self.assertRaises(ValueError):
            preview(self.db,ALLOC,TX,"Already source-linked")

    def test_owner_http_save_reload_and_csrf(self):
        import os
        import tempfile
        from pathlib import Path
        from unittest.mock import patch
        from app import app
        from hq_auth import issue_session
        from hq_auth_store import auth_db
        from customer_request_store import connect
        with tempfile.TemporaryDirectory(dir=Path(__file__).resolve().parents[1]) as folder, patch.dict(os.environ,{
            "HQ_DATA_DIR":folder,"HQ_SESSION_SECRET":"synthetic-receipt-secret",
            "GOOGLE_CLIENT_ID":"synthetic","GOOGLE_CLIENT_SECRET":"synthetic",
            "HQ_ALLOWED_GOOGLE_EMAIL":"owner@example.invalid"}), app.app_context():
            with connect() as db:
                schema(db)
                fixture(db)
                p=preview(db,ALLOC,TX,"Reviewed")
            client=app.test_client()
            url="/hq/finance/receipt-statement-links"
            self.assertEqual(client.get(url).status_code,302)
            with client.session_transaction() as sess, auth_db() as db:
                sess.update(hq_sid=issue_session(db,"synthetic-owner"),google_sub="synthetic-owner",csrf="receipt-csrf")
            f=dict(allocation=ALLOC,transaction_id=TX,reason="Reviewed",csrf="receipt-csrf")
            self.assertEqual(client.post(url,data=dict(f,action="preview",csrf="bad")).status_code,403)
            self.assertIn(b"Save receipt evidence link",client.post(url,data=dict(f,action="preview")).data)
            f.update(action="save",approval=p["approval"],operation="3"*32,confirm="yes")
            self.assertEqual(client.post(url,data=dict(f,confirm="")).status_code,409)
            self.assertEqual(client.post(url,data=f).status_code,303)
            self.assertEqual(client.post(url,data=f).status_code,303)
            response=client.get(url)
            self.assertIn(b"Current owner-reviewed receipt link",response.data)
            self.assertIn("no-store",response.headers["Cache-Control"])
            with connect() as db:
                self.assertEqual(len(report(db)),1)
                self.assertEqual(db.execute("SELECT COUNT(*) FROM hq_receivable_allocations").fetchone()[0],1)
                self.assertEqual(db.execute("SELECT COUNT(*) FROM finance_transactions").fetchone()[0],1)


SECOND="e"*32
SECOND_INVOICE="f"*32


def grouped_fixture(db):
    fixture(db)
    db.execute("UPDATE hq_receivable_allocations SET amount_pence=1500 WHERE id=?",(ALLOC,))
    db.execute("INSERT INTO hq_receivables VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
               (SECOND_INVOICE,CUSTOMER,None,"TEST-2",STAMP,STAMP,2000,"issued","",0,1,"now","now"))
    db.execute("INSERT INTO hq_receivable_allocations VALUES(?,?,?,?,?,?,?,?,?,?,?)",
               (SECOND,SECOND_INVOICE,1000,STAMP,"bank_reported","synthetic second","",
                "reported",1,"now","now"))


class GroupedReceiptTests(unittest.TestCase):
    def setUp(self):
        from hq_receipt_statement_links import schema
        self.db=sqlite3.connect(":memory:")
        self.db.row_factory=sqlite3.Row
        schema(self.db)
        grouped_fixture(self.db)

    def tearDown(self):
        self.db.close()

    def test_group_exact_full_receipt_replay_and_atomic_withdrawal(self):
        from hq_receipt_statement_links import group_preview, group_save, group_withdraw, group_report, group_conflict
        db=self.db
        tables=("finance_transactions","hq_receivable_allocations","hq_receivables")
        before=[[dict(r) for r in db.execute("SELECT * FROM "+t)] for t in tables]
        ids=[ALLOC,SECOND]
        p=group_preview(db,ids,TX,"Reviewed full receipt")
        group_save(db,ids,TX,"Reviewed full receipt",p["approval"],"3"*32,"owner")
        group_save(db,ids[::-1],TX,"Reviewed full receipt",p["approval"],"3"*32,"owner")
        self.assertTrue(group_report(db)[0]["current"])
        self.assertEqual(len(group_report(db)),1)
        self.assertTrue(group_conflict(db,[ALLOC],"9"*32))
        self.assertTrue(group_conflict(db,["8"*32],TX))
        with self.assertRaises(ValueError):
            group_preview(db,ids,TX,"Duplicate")
        with self.assertRaises(ValueError):
            withdraw(db,1,"Cross-mode token","3"*32,"owner")
        group_withdraw(db,group_report(db)[0]["row"]["id"],"Correction","4"*32,"owner")
        group_withdraw(db,1,"Correction","4"*32,"owner")
        self.assertEqual(group_report(db),[])
        with self.assertRaises(ValueError):
            group_save(db,ids,TX,"Reviewed full receipt",p["approval"],"5"*32,"owner")
        self.assertEqual([[dict(r) for r in db.execute("SELECT * FROM "+t)] for t in tables],before)

    def test_group_rejects_duplicates_incomplete_amount_different_customer_and_changed_evidence(self):
        from hq_receipt_statement_links import group_preview, group_save, group_report
        db=self.db
        ids=[ALLOC,SECOND]
        with self.assertRaises(ValueError):
            group_preview(db,[ALLOC,ALLOC],TX,"Duplicate")
        db.execute("UPDATE hq_receivable_allocations SET amount_pence=900 WHERE id=?",(SECOND,))
        with self.assertRaises(ValueError):
            group_preview(db,ids,TX,"Unallocated cash")
        db.execute("UPDATE hq_receivable_allocations SET amount_pence=1000 WHERE id=?",(SECOND,))
        db.execute("INSERT INTO hq_customers(id,source_request_id,name,email,phone,created_at) VALUES(?,?,?,?,?,?)",
                   ("9"*32,None,"Other synthetic","other@example.invalid","","now"))
        db.execute("UPDATE hq_receivables SET customer_id=? WHERE id=?",("9"*32,SECOND_INVOICE))
        with self.assertRaises(ValueError):
            group_preview(db,ids,TX,"Different customer")
        db.execute("UPDATE hq_receivables SET customer_id=? WHERE id=?",(CUSTOMER,SECOND_INVOICE))
        p=group_preview(db,ids,TX,"Reviewed")
        db.execute("UPDATE hq_receivable_allocations SET revision=2 WHERE id=?",(SECOND,))
        with self.assertRaises(ValueError):
            group_save(db,ids,TX,"Reviewed",p["approval"],"3"*32,"owner")
        p=group_preview(db,ids,TX,"Reviewed")
        group_save(db,ids,TX,"Reviewed",p["approval"],"3"*32,"owner")
        db.execute("UPDATE hq_receivable_allocations SET status='reversed' WHERE id=?",(SECOND,))
        self.assertFalse(group_report(db)[0]["current"])
        with self.assertRaises(ValueError):
            group_save(db,ids,TX,"Reviewed",p["approval"],"3"*32,"owner")

    def test_group_http_confirmation_save_and_reload(self):
        import os
        import tempfile
        from pathlib import Path
        from unittest.mock import patch
        from app import app
        from hq_auth import issue_session
        from hq_auth_store import auth_db
        from customer_request_store import connect
        from hq_receipt_statement_links import group_preview, group_report
        with tempfile.TemporaryDirectory(dir=Path(__file__).resolve().parents[1]) as folder, patch.dict(os.environ,{
            "HQ_DATA_DIR":folder,"HQ_SESSION_SECRET":"synthetic-group-secret",
            "GOOGLE_CLIENT_ID":"synthetic","GOOGLE_CLIENT_SECRET":"synthetic",
            "HQ_ALLOWED_GOOGLE_EMAIL":"owner@example.invalid"}), app.app_context():
            with connect() as db:
                schema(db)
                grouped_fixture(db)
                p=group_preview(db,[ALLOC,SECOND],TX,"Reviewed")
            client=app.test_client()
            url="/hq/finance/receipt-statement-links"
            self.assertEqual(client.get(url).status_code,302)
            with client.session_transaction() as sess, auth_db() as db:
                sess.update(hq_sid=issue_session(db,"synthetic-owner"),google_sub="synthetic-owner",csrf="group-csrf")
            f=dict(allocations=ALLOC+" "+SECOND,transaction_id=TX,reason="Reviewed",csrf="group-csrf")
            self.assertEqual(client.post(url,data=dict(f,action="group_preview",csrf="bad")).status_code,403)
            self.assertIn(b"Save grouped receipt link",client.post(url,data=dict(f,action="group_preview")).data)
            f.update(action="group_save",approval=p["approval"],operation="3"*32,confirm="yes")
            self.assertEqual(client.post(url,data=dict(f,confirm="")).status_code,409)
            self.assertEqual(client.post(url,data=f).status_code,303)
            self.assertEqual(client.post(url,data=f).status_code,303)
            self.assertIn(b"Current owner-reviewed grouped receipt link",client.get(url).data)
            with connect() as db:
                self.assertEqual(len(group_report(db)),1)
                self.assertEqual(db.execute("SELECT COUNT(*) FROM hq_receivable_allocations").fetchone()[0],2)
                self.assertEqual(db.execute("SELECT COUNT(*) FROM finance_transactions").fetchone()[0],1)


REFUND="8"*32
REFUND2="9"*32


def refund_fixture(db, grouped=False):
    from hq_receipt_statement_links import group_preview, group_save
    if grouped:
        grouped_fixture(db)
        p=group_preview(db,[ALLOC,SECOND],TX,"Reviewed receipt")
        group_save(db,[ALLOC,SECOND],TX,"Reviewed receipt",p["approval"],"3"*32,"owner")
    else:
        fixture(db)
        p=preview(db,ALLOC,TX,"Reviewed receipt")
        save(db,ALLOC,TX,"Reviewed receipt",p["approval"],"3"*32,"owner")
    day="2026-11-02"
    p=prepare("id,amount,currency,date\nrefund-one,-1000,GBP,2026-11-02T10:00:00Z\nrefund-two,-1600,GBP,2026-11-02T11:00:00Z\n",
        dict(transaction_id="id",amount_pence="amount",currency="currency",booked_at="date"),
        "synthetic-account",day,day,12500,9900)
    m=p["manifest"]
    db.execute("INSERT INTO finance_statement_evidence VALUES(?,?,?,?,?,?,?,?,?,?)",
               (p["stamp"],m["account"],m["start"],m["end"],m["opening"],m["closing"],
                m["source_digest"],json.dumps(m,sort_keys=True),"now","owner"))
    db.executemany("INSERT INTO finance_statement_events VALUES(?,?,?,?)",
        [(p["stamp"],e["evidence_id"],e["amount_pence"],e["occurred_at"]) for e in p["events"]])
    for ref,amount,op,comp in ((REFUND,-1000,"4"*32,"5"*32),(REFUND2,-1600,"6"*32,"7"*32)):
        db.execute("INSERT INTO finance_transactions VALUES(?,?,?,?,?,?,?)",
                   (ref,day,"Synthetic refund",amount,"customer_refund",1,1))
        set_account(db,ref,1,0,"synthetic-account","Reviewed",op,"owner")
        source=next(e["evidence_id"] for e in p["events"] if e["amount_pence"]==amount)
        c=compare(db,p["stamp"],source,ref)
        save_comparison(db,p["stamp"],source,ref,c["approval"],comp,"owner")


class RefundReceiptTests(unittest.TestCase):
    def test_single_and_group_capacity_stale_and_no_cash_mutation(self):
        import hq_refund_receipt_links as refunds
        for grouped in (False,True):
            with self.subTest(grouped=grouped):
                db=sqlite3.connect(":memory:")
                db.row_factory=sqlite3.Row
                self.addCleanup(db.close)
                schema(db)
                refund_fixture(db,grouped)
                tables=("finance_transactions","hq_receivable_allocations","hq_receivables")
                before=[[dict(r) for r in db.execute("SELECT * FROM "+t)] for t in tables]
                p=refunds.preview(db,TX,REFUND,"Reviewed refund")
                self.assertEqual(p["data"]["receipt_mode"],"group" if grouped else "single")
                refunds.save(db,TX,REFUND,"Reviewed refund",p["approval"],"a"*32,"owner")
                refunds.save(db,TX,REFUND,"Reviewed refund",p["approval"],"a"*32,"owner")
                self.assertTrue(refunds.report(db)[0]["current"])
                with self.assertRaises(ValueError):
                    refunds.preview(db,TX,REFUND,"Duplicate")
                with self.assertRaises(ValueError):
                    refunds.preview(db,TX,REFUND2,"Exceeds receipt")
                self.assertEqual([[dict(r) for r in db.execute("SELECT * FROM "+t)] for t in tables],before)
                db.execute("UPDATE finance_transactions SET revision=2 WHERE id=?",(REFUND,))
                self.assertFalse(refunds.report(db)[0]["current"])
                with self.assertRaises(ValueError):
                    refunds.save(db,TX,REFUND,"Reviewed refund",p["approval"],"a"*32,"owner")
                with self.assertRaises(ValueError):
                    refunds.preview(db,TX,REFUND2,"Stale link still reserves capacity")
                refunds.withdraw(db,1,"Correction","b"*32,"owner")
                refunds.withdraw(db,1,"Correction","b"*32,"owner")
                self.assertEqual(refunds.report(db),[])
                self.assertEqual(refunds.preview(db,TX,REFUND2,"Reviewed")["data"]["refund"]["amount"],-1600)

    def test_owner_http_refund_confirmation_and_reload(self):
        import os
        import tempfile
        from pathlib import Path
        from unittest.mock import patch
        from app import app
        from hq_auth import issue_session
        from hq_auth_store import auth_db
        from customer_request_store import connect
        import hq_refund_receipt_links as refunds
        with tempfile.TemporaryDirectory(dir=Path(__file__).resolve().parents[1]) as folder, patch.dict(os.environ,{
            "HQ_DATA_DIR":folder,"HQ_SESSION_SECRET":"synthetic-refund-secret",
            "GOOGLE_CLIENT_ID":"synthetic","GOOGLE_CLIENT_SECRET":"synthetic",
            "HQ_ALLOWED_GOOGLE_EMAIL":"owner@example.invalid"}), app.app_context():
            with connect() as db:
                schema(db)
                refund_fixture(db)
                p=refunds.preview(db,TX,REFUND,"Reviewed")
            client=app.test_client()
            url="/hq/finance/receipt-statement-links"
            self.assertEqual(client.get(url).status_code,302)
            with client.session_transaction() as sess, auth_db() as db:
                sess.update(hq_sid=issue_session(db,"synthetic-owner"),google_sub="synthetic-owner",csrf="refund-csrf")
            f=dict(receipt_id=TX,refund_id=REFUND,reason="Reviewed",csrf="refund-csrf")
            self.assertEqual(client.post(url,data=dict(f,action="refund_preview",csrf="bad")).status_code,403)
            self.assertIn(b"Save refund evidence link",client.post(url,data=dict(f,action="refund_preview")).data)
            f.update(action="refund_save",approval=p["approval"],operation="a"*32,confirm="yes")
            self.assertEqual(client.post(url,data=dict(f,confirm="")).status_code,409)
            self.assertEqual(client.post(url,data=f).status_code,303)
            self.assertEqual(client.post(url,data=f).status_code,303)
            self.assertIn(b"Current owner-reviewed refund link",client.get(url).data)
            with connect() as db:
                self.assertEqual(len(refunds.report(db)),1)
                self.assertEqual(db.execute("SELECT COUNT(*) FROM hq_receivable_allocations").fetchone()[0],1)
                self.assertEqual(db.execute("SELECT COUNT(*) FROM finance_transactions").fetchone()[0],3)

    def test_original_receipt_withdrawal_invalidates_refund_and_stale_preview(self):
        import hq_refund_receipt_links as refunds
        db=sqlite3.connect(":memory:")
        db.row_factory=sqlite3.Row
        self.addCleanup(db.close)
        schema(db)
        refund_fixture(db)
        p=refunds.preview(db,TX,REFUND,"Reviewed")
        db.execute("UPDATE finance_transactions SET category='expense' WHERE id=?",(REFUND,))
        with self.assertRaises(ValueError):
            refunds.save(db,TX,REFUND,"Reviewed",p["approval"],"a"*32,"owner")
        db.execute("UPDATE finance_transactions SET category='customer_refund' WHERE id=?",(REFUND,))
        p=refunds.preview(db,TX,REFUND,"Reviewed")
        refunds.save(db,TX,REFUND,"Reviewed",p["approval"],"a"*32,"owner")
        withdraw(db,report(db)[0]["row"]["id"],"Original evidence withdrawn","b"*32,"owner")
        self.assertFalse(refunds.report(db)[0]["current"])
        with self.assertRaises(ValueError):
            refunds.save(db,TX,REFUND,"Reviewed",p["approval"],"a"*32,"owner")


class ReceiptServiceAttributionTests(unittest.TestCase):
    def test_grouped_receipt_service_coverage_stale_and_missing_job(self):
        from hq_receipt_service_attribution import service_period
        from hq_receipt_statement_links import group_preview, group_save
        from hq_finance_splits import classification_period
        db=sqlite3.connect(":memory:")
        db.row_factory=sqlite3.Row
        self.addCleanup(db.close)
        schema(db)
        grouped_fixture(db)
        vehicle="7"*32
        db.execute("INSERT INTO hq_vehicles VALUES(?,?,?,?,?,?,?)",
                   (vehicle,CUSTOMER,"Synthetic","Car","","","now"))
        for job, invoice, service in [("1"*32,INVOICE,"Tinting"),("2"*32,SECOND_INVOICE,"Bodywork")]:
            db.execute("""INSERT INTO hq_work_records
                (id,source_request_id,customer_id,vehicle_id,kind,service,notes,
                 preferred_date,preferred_time,status,price_pence,deposit_pence,revision,created_at)
                VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (job,"HQ-"+job,CUSTOMER,vehicle,"job",service,"","","","completed",90000,0,0,"now"))
            db.execute("UPDATE hq_receivables SET work_id=? WHERE id=?",(job,invoice))
        db.execute("INSERT INTO finance_transactions VALUES(?,?,?,?,?,?,?)",
                   ("4"*32,STAMP,"Unmatched",700,"customer_income",1,1))
        db.execute("INSERT INTO finance_transactions VALUES(?,?,?,?,?,?,?)",
                   ("5"*32,STAMP,"Refund",-200,"customer_refund",1,1))
        db.execute("INSERT INTO finance_transactions VALUES(?,?,?,?,?,?,?)",
                   ("6"*32,STAMP,"Settlement",500,"settlement",1,1))
        db.execute("INSERT INTO finance_transactions VALUES(?,?,?,?,?,?,?)",
                   ("7"*32,STAMP,"Unreviewed",800,"customer_income",0,1))
        def summary():
            return service_period(db,classification_period(db,STAMP,STAMP))
        self.assertEqual(summary()["unmatched"],3200)
        p=group_preview(db,[ALLOC,SECOND],TX,"Reviewed")
        group_save(db,[ALLOC,SECOND],TX,"Reviewed",p["approval"],"3"*32,"owner")
        actual=summary()
        self.assertEqual(actual["groups"],[("Tinting",1500),("Bodywork",1000)])
        self.assertEqual((actual["total"],actual["attributed"],actual["without_job"],actual["unmatched"]),
                         (3200,2500,0,700))
        self.assertFalse(actual["bank_verified"])
        db.execute("UPDATE hq_work_records SET service='' WHERE id=?",("2"*32,))
        self.assertEqual(summary()["without_job"],1000)
        self.assertEqual(summary()["attributed"],1500)
        db.execute("UPDATE hq_receivable_allocations SET revision=2 WHERE id=?",(SECOND,))
        changed=summary()
        self.assertEqual(changed["stale"],1)
        self.assertEqual(changed["unmatched"],3200)
        self.assertEqual(changed["groups"],[])
        self.assertEqual(db.execute("SELECT SUM(amount) FROM finance_transactions").fetchone()[0],4300)

    def test_single_receipt_without_job_keeps_amount_unattributed(self):
        from hq_receipt_service_attribution import service_period
        from hq_finance_splits import classification_period
        db=sqlite3.connect(":memory:")
        db.row_factory=sqlite3.Row
        self.addCleanup(db.close)
        schema(db)
        fixture(db)
        p=preview(db,ALLOC,TX,"Reviewed")
        save(db,ALLOC,TX,"Reviewed",p["approval"],"3"*32,"owner")
        result=service_period(db,classification_period(db,STAMP,STAMP))
        self.assertEqual((result["total"],result["without_job"],result["unmatched"]),(2500,2500,0))
        self.assertEqual(result["matched_count"],1)
        self.assertEqual(result["groups"],[])
        empty=service_period(db,classification_period(db,"2026-12-01","2026-12-01"))
        self.assertIsNone(empty["total"])


class RefundServiceAttributionTests(unittest.TestCase):
    def test_refund_period_current_single_group_mixed_and_stale(self):
        from hq_receipt_service_attribution import refund_period
        from hq_finance_splits import classification_period
        from hq_receipt_statement_links import group_report, group_withdraw, group_preview, group_save
        import hq_refund_receipt_links as refunds
        for services in (["Tinting"], ["Tinting", "Tinting"], ["Tinting", "Bodywork"]):
            with self.subTest(services=services):
                db=sqlite3.connect(":memory:")
                db.row_factory=sqlite3.Row
                self.addCleanup(db.close)
                schema(db)
                grouped=len(services)>1
                refund_fixture(db,grouped)
                vehicle="7"*32
                db.execute("INSERT INTO hq_vehicles VALUES(?,?,?,?,?,?,?)",
                           (vehicle,CUSTOMER,"Synthetic","Car","","","now"))
                for i,(invoice,service) in enumerate(zip([INVOICE,SECOND_INVOICE],services),1):
                    job=str(i)*32
                    db.execute("""INSERT INTO hq_work_records
                        (id,source_request_id,customer_id,vehicle_id,kind,service,notes,
                         preferred_date,preferred_time,status,price_pence,deposit_pence,revision,created_at)
                        VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                        (job,"HQ-"+job,CUSTOMER,vehicle,"job",service,"","","","completed",90000,0,0,"now"))
                    db.execute("UPDATE hq_receivables SET work_id=? WHERE id=?",(job,invoice))
                if grouped:
                    group_withdraw(db,group_report(db)[0]["row"]["id"],"Correction","e"*32,"owner")
                    p=group_preview(db,[ALLOC,SECOND],TX,"Reviewed")
                    group_save(db,[ALLOC,SECOND],TX,"Reviewed",p["approval"],"f"*32,"owner")
                else:
                    withdraw(db,report(db)[0]["row"]["id"],"Correction","e"*32,"owner")
                    p=preview(db,ALLOC,TX,"Reviewed")
                    save(db,ALLOC,TX,"Reviewed",p["approval"],"f"*32,"owner")
                p=refunds.preview(db,TX,REFUND,"Reviewed")
                refunds.save(db,TX,REFUND,"Reviewed",p["approval"],"a"*32,"owner")
                day="2026-11-02"
                def summary():
                    return refund_period(db,classification_period(db,day,day))
                actual=summary()
                expected=1000 if len(set(services))==1 else 0
                self.assertEqual((actual["total"],actual["attributed"],actual["ambiguous_service"],actual["unmatched"]),
                                 (2600,expected,1000-expected,1600))
                self.assertEqual(actual["groups"],[("Tinting",1000)] if expected else [])
                self.assertFalse(actual["bank_verified"])
                self.assertIsNone(refund_period(db,classification_period(db,STAMP,STAMP))["total"])
                db.execute("UPDATE hq_work_records SET service='' WHERE id=?",("1"*32,))
                self.assertEqual(summary()["ambiguous_service"],1000)
                db.execute("UPDATE finance_transactions SET revision=2 WHERE id=?",(REFUND,))
                self.assertEqual(summary()["stale"],1)
                self.assertEqual(summary()["unmatched"],2600)
                self.assertEqual(db.execute("SELECT SUM(amount) FROM finance_transactions").fetchone()[0],-100)


class SettlementServiceAttributionTests(unittest.TestCase):
    def test_current_members_gross_conserved_and_stale_overlap_withheld(self):
        import json
        from unittest.mock import patch
        from hq_receipt_service_attribution import settlement_service_period
        db=sqlite3.connect(":memory:")
        self.addCleanup(db.close)
        db.row_factory=sqlite3.Row
        # Minimal isolated schema for the query; retained provider member
        # validation is covered by existing Square evidence tests.
        db.executescript("""
            CREATE TABLE hq_square_settlement_reviews(id INTEGER,state TEXT,manifest TEXT,evidence TEXT);
            CREATE TABLE hq_square_batch_reviews(id INTEGER,state TEXT,manifest TEXT,evidence TEXT);
            CREATE TABLE hq_receivable_allocations(id TEXT,invoice_id TEXT);
            CREATE TABLE hq_receivables(id TEXT,work_id TEXT,customer_id TEXT);
            CREATE TABLE hq_work_records(id TEXT,customer_id TEXT,kind TEXT,service TEXT);
            INSERT INTO hq_receivable_allocations VALUES('a','i'),('b','j');
            INSERT INTO hq_receivables VALUES('i','w','c'),('j','x','c');
            INSERT INTO hq_work_records VALUES('w','c','job','Tinting'),('x','c','job','Bodywork');
        """)
        a=dict(allocation_id="a",payment_id="pa",gross=500,allocation_revision=1)
        b=dict(allocation_id="b",payment_id="pb",gross=300,allocation_revision=1)
        def put(table, ref, data):
            db.execute("INSERT INTO "+table+" VALUES(?,'proposed','manifest',?)",
                       (ref,json.dumps(dict(data,source_date="2026-11-01"))))
        def match(kind,ref,gross):
            return (dict(evidence=dict(proposal_kind=kind,proposal_id=ref,
                         proposal_manifest="manifest",source="source")),
                    dict(gross=gross,fee=10,net=gross-10))
        put("hq_square_batch_reviews",1,dict(members=[a,b]))
        put("hq_square_settlement_reviews",2,a)
        batch=match("Square combined payout",1,800)
        single=match("Square payment",2,500)
        dna=match("DNA payout",3,200)
        with patch("hq_settlement_review.payment_member",side_effect=lambda db,ref,entry: {"a":a,"b":b}[ref]):
            result=settlement_service_period(db,[batch,dna])
            self.assertEqual(result,dict(gross=1000,attributed=800,without_job=0,unmatched=200,
                groups=[("Tinting",500),("Bodywork",300)],bank_verified=False,
                withheld_fees=20,attributed_fees=0,unattributed_fees=20,fee_groups=[]))
            self.assertEqual(settlement_service_period(db,[single])["attributed"],500)
            self.assertEqual(settlement_service_period(db,[single])["fee_groups"],[("Tinting",10)])
            self.assertEqual(settlement_service_period(db,[batch,single])["unattributed_fees"],20)
            exact=dict(known=[dict(allocation_id="a",payment_id="pa",fee_pence=4),
                              dict(allocation_id="b",payment_id="pb",fee_pence=6)],
                       missing=0,total_pence=10)
            db.execute("DELETE FROM hq_square_batch_reviews")
            put("hq_square_batch_reviews",1,dict(members=[a,b],provider_fees=exact))
            with patch("hq_settlement_review.provider_fee_comparison",return_value=exact):
                fees=settlement_service_period(db,[batch,dna])
                self.assertEqual(fees["fee_groups"],[("Bodywork",6),("Tinting",4)])
                self.assertEqual((fees["attributed_fees"],fees["unattributed_fees"]),(10,10))
            with patch("hq_settlement_review.provider_fee_comparison",side_effect=ValueError("stale")):
                self.assertEqual(settlement_service_period(db,[batch])["unattributed_fees"],10)
            with patch("hq_settlement_review.provider_fee_comparison",return_value=dict(known=[],missing=2,total_pence=None)):
                self.assertEqual(settlement_service_period(db,[batch])["unattributed_fees"],10)
            db.execute("UPDATE hq_work_records SET service='Tinting' WHERE id='x'")
            self.assertEqual(settlement_service_period(db,[batch])["fee_groups"],[("Tinting",10)])
            db.execute("UPDATE hq_work_records SET service='Bodywork' WHERE id='x'")

            self.assertEqual(settlement_service_period(db,[batch,single])["unmatched"],1300)
            db.execute("UPDATE hq_work_records SET customer_id='wrong' WHERE id='x'")
            self.assertEqual(settlement_service_period(db,[batch])["without_job"],300)
            self.assertEqual(settlement_service_period(db,[match("Square combined payout",1,801)])["unmatched"],801)
        with patch("hq_settlement_review.payment_member",side_effect=lambda db,ref,entry:
                   dict(a,allocation_revision=2) if ref=="a" else b):
            self.assertEqual(settlement_service_period(db,[batch])["unmatched"],800)
        self.assertIsNone(settlement_service_period(db,[])["gross"])
