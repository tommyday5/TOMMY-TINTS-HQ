import json
import sqlite3
import unittest

from hq_statement_evidence import prepare, save as save_statement
from hq_statement_native import preview as compare, save as save_comparison
from hq_transaction_accounts import set_account
from hq_transfer_pairs import schema, preview, save, withdraw, report


def fixture(db):
    refs=["a"*32,"b"*32]
    batches=[]
    for i,(ref,account,amount) in enumerate(zip(refs,["first","second"],[-2500,2500])):
        p=prepare(f"id,amount,currency,date\ntx-{i},{amount},GBP,2026-11-01T10:00:00Z\n",
            dict(transaction_id="id",amount_pence="amount",currency="currency",booked_at="date"),
            account,"2026-11-01","2026-11-01",10000,10000+amount)
        m=p["manifest"]
        db.execute("INSERT INTO finance_statement_evidence VALUES(?,?,?,?,?,?,?,?,?,?)",
                   (p["stamp"],m["account"],m["start"],m["end"],m["opening"],m["closing"],
                    m["source_digest"],json.dumps(m,sort_keys=True),"now","owner"))
        db.executemany("INSERT INTO finance_statement_events VALUES(?,?,?,?)",
            [(p["stamp"],e["evidence_id"],e["amount_pence"],e["occurred_at"]) for e in p["events"]])
        db.execute("INSERT INTO finance_transactions VALUES(?,?,?,?,?,?,?)",
                   (ref,"2026-11-01","Synthetic internal transfer",amount,"internal_transfer",1,1))
        set_account(db,ref,1,0,account,"Synthetic statement",str(i+1)*32,"owner")
        source=p["events"][0]["evidence_id"]
        c=compare(db,p["stamp"],source,ref)
        save_comparison(db,p["stamp"],source,ref,c["approval"],str(i+3)*32,"owner")
        batches.append(p["stamp"])
    return refs,batches


class TransferPairTests(unittest.TestCase):
    def setUp(self):
        self.db=sqlite3.connect(":memory:")
        self.db.row_factory=sqlite3.Row
        schema(self.db)
        (self.out,self.inc),self.batches=fixture(self.db)

    def tearDown(self):
        self.db.close()

    def test_pair_replay_withdraw_and_no_cash_mutation(self):
        before=[dict(r) for r in self.db.execute("SELECT * FROM finance_transactions ORDER BY id")]
        p=preview(self.db,self.out,self.inc,"Reviewed both")
        save(self.db,self.out,self.inc,"Reviewed both",p["approval"],"5"*32,"owner")
        save(self.db,self.out,self.inc,"Reviewed both",p["approval"],"5"*32,"owner")
        rows=report(self.db)
        self.assertEqual(len(rows),1)
        self.assertTrue(rows[0]["current"])
        with self.assertRaises(ValueError):
            preview(self.db,self.out,self.inc,"Duplicate")
        with self.assertRaises(ValueError):
            save(self.db,self.out,self.inc,"Different reason",p["approval"],"5"*32,"owner")
        withdraw(self.db,rows[0]["row"]["id"],"Correction","6"*32,"owner")
        withdraw(self.db,rows[0]["row"]["id"],"Correction","6"*32,"owner")
        self.assertEqual(report(self.db),[])
        with self.assertRaises(ValueError):
            save(self.db,self.out,self.inc,"Reviewed both",p["approval"],"7"*32,"owner")
        self.assertEqual([dict(r) for r in self.db.execute("SELECT * FROM finance_transactions ORDER BY id")],before)

    def test_wrong_sign_and_stale_evidence(self):
        with self.assertRaises(ValueError):
            preview(self.db,self.inc,self.out,"Wrong direction")
        with self.assertRaises(ValueError):
            preview(self.db,self.out,self.out,"Same leg")
        p=preview(self.db,self.out,self.inc,"Reviewed both")
        self.db.execute("UPDATE finance_transactions SET revision=2 WHERE id=?",(self.inc,))
        with self.assertRaises(ValueError):
            save(self.db,self.out,self.inc,"Reviewed both",p["approval"],"5"*32,"owner")
        self.db.execute("UPDATE finance_transactions SET revision=1 WHERE id=?",(self.inc,))
        save(self.db,self.out,self.inc,"Reviewed both",p["approval"],"5"*32,"owner")
        self.db.execute("INSERT INTO finance_statement_withdrawals VALUES(?,?,?,?)",
                        (self.batches[1],"Correction","owner","now"))
        self.assertFalse(report(self.db)[0]["current"])
        with self.assertRaises(ValueError):
            save(self.db,self.out,self.inc,"Reviewed both",p["approval"],"5"*32,"owner")
        withdraw(self.db,report(self.db)[0]["row"]["id"],"Changed statement","6"*32,"owner")
        self.assertEqual(report(self.db),[])

    def test_owner_http_save_and_reload(self):
        import os
        import tempfile
        from pathlib import Path
        from unittest.mock import patch
        from app import app
        from hq_auth import issue_session
        from hq_auth_store import auth_db
        from customer_request_store import connect
        with tempfile.TemporaryDirectory(dir=Path(__file__).resolve().parents[1]) as folder, patch.dict(os.environ,{
            "HQ_DATA_DIR":folder,"HQ_SESSION_SECRET":"synthetic-pair-secret",
            "GOOGLE_CLIENT_ID":"synthetic","GOOGLE_CLIENT_SECRET":"synthetic",
            "HQ_ALLOWED_GOOGLE_EMAIL":"owner@example.invalid"}), app.app_context():
            with connect() as db:
                schema(db)
                (out,inc),_=fixture(db)
                p=preview(db,out,inc,"Reviewed both")
            client=app.test_client()
            url="/hq/finance/transfer-pairs"
            self.assertEqual(client.get(url).status_code,302)
            with client.session_transaction() as sess, auth_db() as db:
                sess.update(hq_sid=issue_session(db,"synthetic-owner"),google_sub="synthetic-owner",csrf="pair-csrf")
            f=dict(outgoing=out,incoming=inc,reason="Reviewed both",csrf="pair-csrf")
            self.assertEqual(client.post(url,data=dict(f,action="preview",csrf="bad")).status_code,403)
            self.assertIn(b"Save transfer pair",client.post(url,data=dict(f,action="preview")).data)
            f.update(action="save",approval=p["approval"],operation="5"*32,confirm="yes")
            self.assertEqual(client.post(url,data=dict(f,confirm="")).status_code,409)
            self.assertEqual(client.post(url,data=f).status_code,303)
            self.assertEqual(client.post(url,data=f).status_code,303)
            response=client.get(url)
            self.assertIn(b"Current owner-reviewed pair",response.data)
            self.assertIn("no-store",response.headers["Cache-Control"])
            with connect() as db:
                self.assertEqual(len(report(db)),1)
                self.assertEqual(db.execute("SELECT COUNT(*) FROM finance_transactions").fetchone()[0],2)
