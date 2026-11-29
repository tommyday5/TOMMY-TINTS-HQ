import json
import sqlite3
import unittest

from hq_statement_evidence import prepare
from hq_statement_native import schema, preview, save, withdraw, report
from hq_statement_evidence import _statement_review


class StatementNativeTests(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(":memory:")
        self.db.row_factory = sqlite3.Row
        schema(self.db)
        mapping = dict(transaction_id="id", amount_pence="amount", currency="currency", booked_at="date")
        p = prepare("id,amount,currency,date\ntx-a,-2500,GBP,2026-11-01T10:00:00Z\ntx-b,-2500,GBP,2026-11-01T11:00:00Z\n",
                    mapping,"account","2026-11-01","2026-11-01",10000,5000)
        self.batch = p["stamp"]
        m = p["manifest"]
        self.db.execute("INSERT INTO finance_statement_evidence VALUES(?,?,?,?,?,?,?,?,?,?)",
                        (self.batch,m["account"],m["start"],m["end"],m["opening"],m["closing"],
                         m["source_digest"],json.dumps(m,sort_keys=True),"now","owner"))
        self.db.executemany("INSERT INTO finance_statement_events VALUES(?,?,?,?)",
            [(self.batch,e["evidence_id"],e["amount_pence"],e["occurred_at"]) for e in p["events"]])
        self.source = "monzo:account:tx-a"
        self.other = "monzo:account:tx-b"
        self.ref = "a"*32
        self.db.execute("INSERT INTO finance_transactions VALUES(?,?,?,?,?,?,?)",
                        (self.ref,"2026-11-01","Synthetic fuel",-2500,"fuel",1,1))

    def tearDown(self):
        self.db.close()

    def test_save_replay_stale_revision_and_reversal(self):
        original = dict(self.db.execute("SELECT * FROM finance_transactions").fetchone())
        p = preview(self.db,self.batch,self.source,self.ref)
        save(self.db,self.batch,self.source,self.ref,p["approval"],"1"*32,"owner")
        save(self.db,self.batch,self.source,self.ref,p["approval"],"1"*32,"owner")
        rows, history = report(self.db,_statement_review(self.db,self.batch))
        self.assertEqual(rows[0]["status"],"Owner-reviewed agreement")
        self.assertEqual(len(history),1)
        self.assertEqual(dict(self.db.execute("SELECT * FROM finance_transactions").fetchone()),original)
        with self.assertRaises(ValueError):
            preview(self.db,self.batch,self.other,self.ref)
        self.db.execute("UPDATE finance_transactions SET revision=2,category='other' WHERE id=?",(self.ref,))
        rows,_=report(self.db,_statement_review(self.db,self.batch))
        self.assertEqual(rows[0]["status"],"Changed or withdrawn evidence")
        withdraw(self.db,self.batch,self.source,history[0]["id"],"Correction","2"*32,"owner")
        withdraw(self.db,self.batch,self.source,history[0]["id"],"Correction","2"*32,"owner")
        with self.assertRaises(ValueError):
            save(self.db,self.batch,self.source,self.ref,p["approval"],"1"*32,"owner")
        p2=preview(self.db,self.batch,self.other,self.ref)
        save(self.db,self.batch,self.other,self.ref,p2["approval"],"3"*32,"owner")
        self.assertEqual(self.db.execute("SELECT count(*) FROM finance_transactions").fetchone()[0],1)

    def test_wrong_sign_date_and_stale_approval(self):
        p=preview(self.db,self.batch,self.source,self.ref)
        self.db.execute("UPDATE finance_transactions SET revision=2 WHERE id=?",(self.ref,))
        with self.assertRaises(ValueError):
            save(self.db,self.batch,self.source,self.ref,p["approval"],"1"*32,"owner")
        self.db.execute("UPDATE finance_transactions SET amount=2500 WHERE id=?",(self.ref,))
        with self.assertRaises(ValueError):
            preview(self.db,self.batch,self.source,self.ref)
        self.db.execute("UPDATE finance_transactions SET amount=-2500, day='2026-11-02' WHERE id=?",(self.ref,))
        with self.assertRaises(ValueError):
            preview(self.db,self.batch,self.source,self.ref)
        self.db.execute("UPDATE finance_transactions SET day='2026-11-01' WHERE id=?",(self.ref,))
        self.db.execute("INSERT INTO finance_statement_withdrawals VALUES(?,?,?,?)",
                        (self.batch,"Withdrawn","owner","now"))
        with self.assertRaises(ValueError):
            preview(self.db,self.batch,self.source,self.ref)
        self.assertEqual(self.db.execute("SELECT count(*) FROM finance_statement_native_links").fetchone()[0],0)
