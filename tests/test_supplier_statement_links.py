"""Synthetic supplier evidence lifecycle; no real payments or bank records."""
import json
import os
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from hq_supplier_statement_links import schema,preview,save,withdraw,report,reserved,review_candidates
from hq_statement_evidence import prepare
from hq_statement_native import preview as compare,save as save_comparison,withdraw as withdraw_comparison
from hq_transaction_accounts import set_account

BILL="a"*32
ALLOC="b"*32
TX="c"*32
DAY="2025-11-01"
URL="/hq/finance/bills/"+BILL+"/statement-links"

def fixture(db):
    db.execute("""INSERT INTO finance_bills(id,name,amount,due,revision,status,archived)
        VALUES(?,?,?,?,?,?,?)""",(BILL,"Synthetic supplier",5000,DAY,2,"planned",0))
    db.execute("INSERT INTO hq_bill_allocations VALUES(?,?,?,?,?,?,NULL,NULL)",
               (ALLOC,BILL,2500,DAY,"Synthetic invoice","now"))
    p=prepare("id,amount,currency,date\ntest-supplier,-2500,GBP,2025-11-01T10:00:00Z\n",
        dict(transaction_id="id",amount_pence="amount",currency="currency",booked_at="date"),
        "synthetic-account",DAY,DAY,10000,7500)
    m=p["manifest"]
    db.execute("INSERT INTO finance_statement_evidence VALUES(?,?,?,?,?,?,?,?,?,?)",
               (p["stamp"],m["account"],m["start"],m["end"],m["opening"],m["closing"],
                m["source_digest"],json.dumps(m,sort_keys=True),"now","owner"))
    db.executemany("INSERT INTO finance_statement_events VALUES(?,?,?,?)",
        [(p["stamp"],e["evidence_id"],e["amount_pence"],e["occurred_at"]) for e in p["events"]])
    db.execute("INSERT INTO finance_transactions VALUES(?,?,?,?,?,?,?)",
               (TX,DAY,"Synthetic materials",-2500,"materials",1,1))
    set_account(db,TX,1,0,"synthetic-account","Reviewed","1"*32,"owner")
    source=p["events"][0]["evidence_id"]
    c=compare(db,p["stamp"],source,TX)
    save_comparison(db,p["stamp"],source,TX,c["approval"],"2"*32,"owner")
    return p["stamp"],source

class SupplierStatementTests(unittest.TestCase):
    def setUp(self):
        self.db=sqlite3.connect(":memory:")
        self.db.row_factory=sqlite3.Row
        schema(self.db)
        self.batch,self.source=fixture(self.db)

    def tearDown(self):
        self.db.close()

    def test_exact_replay_duplicate_stale_and_reversal(self):
        db=self.db
        tables=("finance_bills","hq_bill_allocations","finance_transactions")
        before=[[dict(r) for r in db.execute("SELECT * FROM "+t)] for t in tables]
        p=preview(db,BILL,ALLOC,TX,"Reviewed")
        save(db,BILL,ALLOC,TX,"Reviewed",p["approval"],"3"*32,"owner")
        save(db,BILL,ALLOC,TX,"Reviewed",p["approval"],"3"*32,"owner")
        self.assertTrue(report(db,BILL)[0]["current"])
        self.assertTrue(reserved(db,source=self.source))
        self.assertTrue(reserved(db,ref=TX))
        with self.assertRaises(ValueError):
            preview(db,BILL,ALLOC,TX,"Duplicate")
        self.assertEqual([[dict(r) for r in db.execute("SELECT * FROM "+t)] for t in tables],before)
        withdraw_comparison(db,self.batch,self.source,1,"Correction","4"*32,"owner")
        self.assertFalse(report(db,BILL)[0]["current"])
        with self.assertRaises(ValueError):
            compare(db,self.batch,self.source,TX)
        with self.assertRaises(ValueError):
            save(db,BILL,ALLOC,TX,"Reviewed",p["approval"],"3"*32,"owner")
        with self.assertRaises(ValueError):
            withdraw(db,"f"*32,1,"Wrong bill","5"*32,"owner")
        withdraw(db,BILL,1,"Correction","5"*32,"owner")
        withdraw(db,BILL,1,"Correction","5"*32,"owner")
        self.assertFalse(reserved(db,ref=TX))
        self.assertEqual(report(db,BILL),[])
        self.assertEqual(db.execute("SELECT COUNT(*) FROM hq_supplier_statement_links").fetchone()[0],2)
        self.assertEqual([[dict(r) for r in db.execute("SELECT * FROM "+t)] for t in tables],before)

    def test_invalid_amount_and_cross_ledger_reservations(self):
        db=self.db
        db.execute("UPDATE hq_bill_allocations SET amount=2499 WHERE id=?",(ALLOC,))
        with self.assertRaises(ValueError):
            preview(db,BILL,ALLOC,TX,"Wrong amount")
        db.execute("UPDATE hq_bill_allocations SET amount=2500 WHERE id=?",(ALLOC,))
        p=preview(db,BILL,ALLOC,TX,"Reviewed")
        db.execute("UPDATE finance_bills SET revision=3 WHERE id=?",(BILL,))
        with self.assertRaises(ValueError):
            save(db,BILL,ALLOC,TX,"Reviewed",p["approval"],"3"*32,"owner")
        # Even stale transfer evidence holds the movement reservation.
        db.execute("""INSERT INTO finance_transfer_pairs(outgoing,incoming,state,payload,operation,actor,created_at)
            VALUES(?,?,'paired',?,?,?,?)""",(TX,"d"*32,"{}", "9"*32,"owner","now"))
        with self.assertRaises(ValueError):
            preview(db,BILL,ALLOC,TX,"Already paired")


    def test_candidates_require_current_evidence_and_do_not_save(self):
        db=self.db
        allocations=db.execute("SELECT * FROM hq_bill_allocations WHERE bill_id=?",(BILL,)).fetchall()
        # Same amount/date alone is insufficient, even when classified.
        db.execute("INSERT INTO finance_transactions VALUES(?,?,?,?,?,?,?)",
                   ("d"*32,DAY,"Unlinked expense",-2500,"materials",1,1))
        matches=review_candidates(db,BILL,allocations)
        self.assertEqual([m["id"] for m in matches[ALLOC]],[TX])
        self.assertEqual(db.execute("SELECT COUNT(*) FROM hq_supplier_statement_links").fetchone()[0],0)
        p=preview(db,BILL,ALLOC,TX,"Reviewed")
        save(db,BILL,ALLOC,TX,"Reviewed",p["approval"],"3"*32,"owner")
        self.assertEqual(review_candidates(db,BILL,allocations)[ALLOC],[])
        withdraw(db,BILL,1,"Correction","4"*32,"owner")
        self.assertEqual([m["id"] for m in review_candidates(db,BILL,allocations)[ALLOC]],[TX])
        db.execute("UPDATE finance_transactions SET revision=2 WHERE id=?",(TX,))
        self.assertEqual(review_candidates(db,BILL,allocations)[ALLOC],[])


    def test_equal_amount_candidates_are_all_returned_without_selection(self):
        db=self.db
        other="d"*32
        p=prepare("id,amount,currency,date\nother-supplier,-2500,GBP,2025-11-01T11:00:00Z\n",
            dict(transaction_id="id",amount_pence="amount",currency="currency",booked_at="date"),
            "other-account",DAY,DAY,10000,7500)
        m=p["manifest"]
        db.execute("INSERT INTO finance_statement_evidence VALUES(?,?,?,?,?,?,?,?,?,?)",
                   (p["stamp"],m["account"],m["start"],m["end"],m["opening"],m["closing"],
                    m["source_digest"],json.dumps(m,sort_keys=True),"now","owner"))
        db.executemany("INSERT INTO finance_statement_events VALUES(?,?,?,?)",
            [(p["stamp"],e["evidence_id"],e["amount_pence"],e["occurred_at"]) for e in p["events"]])
        db.execute("INSERT INTO finance_transactions VALUES(?,?,?,?,?,?,?)",
                   (other,DAY,"Other expense",-2500,"equipment",1,1))
        set_account(db,other,1,0,"other-account","Reviewed","5"*32,"owner")
        source=p["events"][0]["evidence_id"]
        c=compare(db,p["stamp"],source,other)
        save_comparison(db,p["stamp"],source,other,c["approval"],"6"*32,"owner")
        allocations=db.execute("SELECT * FROM hq_bill_allocations WHERE bill_id=?",(BILL,)).fetchall()
        self.assertEqual([m["id"] for m in review_candidates(db,BILL,allocations)[ALLOC]],[TX,other])
        self.assertEqual(db.execute("SELECT COUNT(*) FROM hq_supplier_statement_links").fetchone()[0],0)

    def test_owner_http_preview_save_and_reload(self):
        from app import app
        from hq_auth import issue_session
        from hq_auth_store import auth_db
        from customer_request_store import connect
        with tempfile.TemporaryDirectory(dir=Path(__file__).resolve().parents[1]) as folder, patch.dict(os.environ,{
            "HQ_DATA_DIR":folder,"HQ_SESSION_SECRET":"synthetic-supplier-secret",
            "GOOGLE_CLIENT_ID":"synthetic","GOOGLE_CLIENT_SECRET":"synthetic",
            "HQ_ALLOWED_GOOGLE_EMAIL":"owner@example.invalid"}), app.app_context():
            with connect() as db:
                schema(db)
                fixture(db)
                p=preview(db,BILL,ALLOC,TX,"Reviewed")
            client=app.test_client()
            self.assertEqual(client.get(URL).status_code,302)
            with client.session_transaction() as sess, auth_db() as db:
                sess.update(hq_sid=issue_session(db,"synthetic-owner"),google_sub="synthetic-owner",csrf="supplier-csrf")
            listing=client.get(URL)
            self.assertIn(b"1 eligible candidate(s)",listing.data)
            self.assertIn(b"Select exact movement",listing.data)
            self.assertIn(b"Synthetic materials",listing.data)
            f=dict(allocation=ALLOC,transaction_id=TX,reason="Reviewed",csrf="supplier-csrf")
            self.assertEqual(client.post(URL,data=dict(f,action="preview",csrf="bad")).status_code,403)
            self.assertIn(b"Save supplier evidence link",client.post(URL,data=dict(f,action="preview")).data)
            f.update(action="save",approval=p["approval"],operation="3"*32,confirm="yes")
            self.assertEqual(client.post(URL,data=dict(f,confirm="")).status_code,409)
            self.assertEqual(client.post(URL,data=f).status_code,303)
            self.assertEqual(client.post(URL,data=f).status_code,303)
            response=client.get(URL)
            self.assertIn(b"Current owner-reviewed supplier link",response.data)
            self.assertIn(b"No eligible unreserved movement",response.data)
            self.assertIn("no-store",response.headers["Cache-Control"])
            self.assertNotIn(b"Synthetic supplier",app.test_client().get("/book").data)
            with connect() as db:
                self.assertEqual(len(report(db,BILL)),1)
                self.assertEqual(db.execute("SELECT COUNT(*) FROM finance_transactions").fetchone()[0],1)
                self.assertEqual(db.execute("SELECT COUNT(*) FROM hq_bill_allocations").fetchone()[0],1)
