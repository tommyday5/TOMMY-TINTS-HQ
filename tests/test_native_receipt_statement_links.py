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
