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

    def test_bounded_batch_exact_review_and_atomic_replay(self):
        from hq_statement_native import batch_preview, batch_save
        from hq_transaction_accounts import set_account
        from unittest.mock import patch
        # The original fixture has duplicate source amounts and cannot be grouped.
        set_account(self.db,self.ref,1,0,"account","fixture","1"*32,"owner")
        with self.assertRaises(ValueError):
            batch_preview(self.db,self.batch)
        p = prepare("id,amount,currency,date\ntx-c,-1000,GBP,2026-11-02T10:00:00Z\ntx-d,2000,GBP,2026-11-02T11:00:00Z\ntx-e,3000,GBP,2026-11-02T12:00:00Z\n",
                    dict(transaction_id="id",amount_pence="amount",currency="currency",booked_at="date"),
                    "account","2026-11-02","2026-11-02",5000,9000)
        batch=p["stamp"]
        m=p["manifest"]
        self.db.execute("INSERT INTO finance_statement_evidence VALUES(?,?,?,?,?,?,?,?,?,?)",
                        (batch,m["account"],m["start"],m["end"],m["opening"],m["closing"],
                         m["source_digest"],json.dumps(m,sort_keys=True),"now","owner"))
        self.db.executemany("INSERT INTO finance_statement_events VALUES(?,?,?,?)",
            [(batch,e["evidence_id"],e["amount_pence"],e["occurred_at"]) for e in p["events"]])
        for ref,amount,category in (("b"*32,-1000,"fuel"),("c"*32,2000,"customer_income"),("d"*32,3000,"customer_income")):
            self.db.execute("INSERT INTO finance_transactions VALUES(?,?,?,?,?,?,?)",
                            (ref,"2026-11-02","Fixture",amount,category,1,1))
        set_account(self.db,"b"*32,1,0,"account","fixture","2"*32,"owner")
        set_account(self.db,"c"*32,1,0,"account","fixture","3"*32,"owner")
        plan=batch_preview(self.db,batch)
        self.assertEqual(len(plan["proposals"]),2) # unassigned third row excluded
        self.assertEqual(self.db.execute("SELECT count(*) FROM finance_statement_native_links").fetchone()[0],0)
        self.db.execute("UPDATE finance_transactions SET revision=2 WHERE id=?",("c"*32,))
        with self.assertRaises(ValueError):
            batch_save(self.db,batch,plan["approval"],"4"*32,"owner")
        self.db.execute("UPDATE finance_transactions SET revision=1 WHERE id=?",("c"*32,))
        original_save=save
        def fail_second(*args):
            if args[3]=="c"*32:
                raise ValueError("synthetic failure")
            return original_save(*args)
        with patch("hq_statement_native.save",side_effect=fail_second):
            with self.assertRaises(ValueError):
                batch_save(self.db,batch,plan["approval"],"4"*32,"owner")
        self.assertEqual(self.db.execute("SELECT count(*) FROM finance_statement_native_links").fetchone()[0],0)
        self.assertEqual(self.db.execute("SELECT count(*) FROM finance_statement_native_batches").fetchone()[0],0)
        before=[tuple(row) for row in self.db.execute("SELECT * FROM finance_transactions ORDER BY id")]
        self.assertEqual(batch_save(self.db,batch,plan["approval"],"4"*32,"owner"),2)
        self.assertEqual(batch_save(self.db,batch,plan["approval"],"4"*32,"owner"),2)
        self.assertEqual(self.db.execute("SELECT count(*) FROM finance_statement_native_links").fetchone()[0],2)
        self.assertEqual(before,[tuple(row) for row in self.db.execute("SELECT * FROM finance_transactions ORDER BY id")])
        first=plan["proposals"][0]["data"]["source"]
        from hq_statement_native import latest
        withdraw(self.db,batch,first,latest(self.db,first)["id"],"Correction","5"*32,"owner")
        with self.assertRaises(ValueError):
            batch_save(self.db,batch,plan["approval"],"4"*32,"owner")

    def test_bounded_batch_http_requires_owner_confirmation(self):
        import os
        import tempfile
        from pathlib import Path
        from unittest.mock import patch
        from app import app
        from hq_auth import issue_session
        from hq_auth_store import auth_db
        from customer_request_store import connect
        from hq_statement_evidence import save as save_statement
        from hq_statement_native import batch_preview
        from hq_transaction_accounts import set_account
        with tempfile.TemporaryDirectory(dir=Path(__file__).resolve().parents[1]) as folder, patch.dict(os.environ,{
            "HQ_DATA_DIR":folder,"HQ_SESSION_SECRET":"synthetic-native-batch-secret",
            "GOOGLE_CLIENT_ID":"synthetic","GOOGLE_CLIENT_SECRET":"synthetic",
            "HQ_ALLOWED_GOOGLE_EMAIL":"owner@example.invalid"}), app.app_context():
            p=prepare("id,amount,currency,date\ntx-a,-2500,GBP,2026-11-01T10:00:00Z\n",
                dict(transaction_id="id",amount_pence="amount",currency="currency",booked_at="date"),
                "account","2026-11-01","2026-11-01",10000,7500)
            batch=save_statement(p,p["stamp"],"owner")
            with connect() as db:
                schema(db)
                db.execute("INSERT INTO finance_transactions VALUES(?,?,?,?,?,?,?)",
                           (self.ref,"2026-11-01","Fixture fuel",-2500,"fuel",1,1))
                set_account(db,self.ref,1,0,"account","Fixture","8"*32,"owner")
                approval=batch_preview(db,batch)["approval"]
            client=app.test_client()
            url="/hq/finance/statement-evidence/"+batch+"/native"
            self.assertEqual(client.post(url,data={"action":"preview_batch"}).status_code,302)
            with client.session_transaction() as sess, auth_db() as db:
                sess.update(hq_sid=issue_session(db,"synthetic-owner"),google_sub="synthetic-owner",csrf="batch-csrf")
            form=dict(csrf="batch-csrf",action="preview_batch")
            self.assertEqual(client.post(url,data=dict(form,csrf="wrong")).status_code,403)
            response=client.post(url,data=form)
            self.assertEqual(response.status_code,200)
            self.assertIn(b"Approve these 1 comparisons only",response.data)
            self.assertIn(b"Fixture fuel",response.data)
            form.update(action="save_batch",approval=approval,operation="9"*32)
            self.assertEqual(client.post(url,data=form).status_code,409)
            self.assertEqual(client.post(url,data=dict(form,confirm="yes")).status_code,303)
            self.assertEqual(client.post(url,data=dict(form,confirm="yes")).status_code,303)
            with connect() as db:
                self.assertEqual(db.execute("SELECT count(*) FROM finance_transactions").fetchone()[0],1)
                self.assertEqual(db.execute("SELECT count(*) FROM finance_statement_native_links").fetchone()[0],1)
            self.assertIn("no-store",client.get(url).headers["Cache-Control"])

    def tearDown(self):
        self.db.close()

    def test_create_missing_native_is_atomic_and_bound_to_source(self):
        from hq_statement_native import creation_preview, create_native
        from hq_transaction_accounts import current
        from unittest.mock import patch
        # Existing same-date/amount record is a possible duplicate even if archived.
        with self.assertRaises(ValueError):
            creation_preview(self.db,self.batch,self.source,"Synthetic")
        self.db.execute("DELETE FROM finance_transactions WHERE id=?",(self.ref,))
        p=creation_preview(self.db,self.batch,self.source,"Synthetic fuel")
        self.assertEqual(p["data"]["amount"],-2500)
        with self.assertRaises(ValueError):
            create_native(self.db,self.batch,self.source,"Changed",p["approval"],"1"*32,"owner")
        with patch("hq_statement_native.save",side_effect=ValueError("Synthetic failure")):
            with self.assertRaises(ValueError):
                create_native(self.db,self.batch,self.source,"Synthetic fuel",p["approval"],"1"*32,"owner")
        for table in ("finance_transactions","finance_transaction_accounts","finance_edit_audit",
                      "finance_transaction_history","finance_statement_native_origins","finance_statement_native_links"):
            self.assertEqual(self.db.execute("SELECT count(*) FROM "+table).fetchone()[0],0)
        ref=create_native(self.db,self.batch,self.source,"Synthetic fuel",p["approval"],"1"*32,"owner")
        self.assertEqual(ref,create_native(self.db,self.batch,self.source,"Synthetic fuel",p["approval"],"1"*32,"owner"))
        row=self.db.execute("SELECT * FROM finance_transactions WHERE id=?",(ref,)).fetchone()
        self.assertEqual((row["category"],row["reviewed"],row["revision"],row["amount"]),("unclassified",0,1,-2500))
        self.assertEqual(current(self.db,ref)["account_ref"],"account")
        rows,history=report(self.db,_statement_review(self.db,self.batch))
        self.assertEqual(rows[0]["origin"],ref)
        self.assertEqual(rows[0]["status"],"Owner-reviewed agreement")
        self.assertTrue(rows[1]["can_create"])
        distinct = creation_preview(self.db,self.batch,self.other,"Distinct equal movement")
        self.assertEqual(distinct["data"]["distinct_movements"][0]["native_id"],ref)
        withdraw(self.db,self.batch,self.source,history[0]["id"],"Review again","2"*32,"owner")
        with self.assertRaises(ValueError):
            creation_preview(self.db,self.batch,self.source,"Duplicate")
        with self.assertRaises(ValueError):
            preview(self.db,self.batch,self.other,ref)
        with self.assertRaises(ValueError):
            create_native(self.db,self.batch,self.source,"Synthetic fuel",p["approval"],"1"*32,"owner")
        self.assertEqual(self.db.execute("SELECT count(*) FROM finance_transactions").fetchone()[0],1)
        self.assertEqual(self.db.execute("SELECT count(*) FROM finance_statement_native_origins").fetchone()[0],1)

    def test_distinct_equal_amount_movements_require_current_separate_evidence(self):
        from hq_statement_native import creation_preview, create_native
        self.db.execute("DELETE FROM finance_transactions WHERE id=?", (self.ref,))
        first = creation_preview(self.db, self.batch, self.source, "Synthetic first")
        ref = create_native(self.db, self.batch, self.source, "Synthetic first",
                            first["approval"], "4"*32, "owner")
        second = creation_preview(self.db, self.batch, self.other, "Synthetic second")
        self.assertEqual(len(second["data"]["distinct_movements"]), 1)
        # An extra unlinked equal amount remains ambiguous even with a valid first link.
        self.db.execute("INSERT INTO finance_transactions VALUES(?,?,?,?,?,?,?)",
                        (self.ref,"2026-11-01","Unlinked",-2500,"fuel",1,1))
        with self.assertRaises(ValueError):
            create_native(self.db, self.batch, self.other, "Synthetic second",
                          second["approval"], "5"*32, "owner")
        self.db.execute("DELETE FROM finance_transactions WHERE id=?", (self.ref,))
        # Stale or withdrawn comparisons must not unlock a duplicate.
        self.db.execute("UPDATE finance_transactions SET revision=2 WHERE id=?", (ref,))
        with self.assertRaises(ValueError):
            creation_preview(self.db, self.batch, self.other, "Synthetic second")
        self.db.execute("UPDATE finance_transactions SET revision=1 WHERE id=?", (ref,))
        rows, history = report(self.db, _statement_review(self.db,self.batch))
        withdraw(self.db,self.batch,self.source,history[0]["id"],"Re-review","6"*32,"owner")
        with self.assertRaises(ValueError):
            creation_preview(self.db, self.batch, self.other, "Synthetic second")
        renewed = preview(self.db,self.batch,self.source,ref)
        save(self.db,self.batch,self.source,ref,renewed["approval"],"7"*32,"owner")
        with self.assertRaises(ValueError):
            create_native(self.db,self.batch,self.other,"Synthetic second",
                          second["approval"],"5"*32,"owner")
        second = creation_preview(self.db,self.batch,self.other,"Synthetic second")
        other_ref = create_native(self.db,self.batch,self.other,"Synthetic second",
                                  second["approval"],"5"*32,"owner")
        self.assertNotEqual(ref,other_ref)
        self.assertEqual(other_ref,create_native(self.db,self.batch,self.other,"Synthetic second",
                                                 second["approval"],"5"*32,"owner"))
        rows,_ = report(self.db,_statement_review(self.db,self.batch))
        self.assertEqual([row["status"] for row in rows],["Owner-reviewed agreement"]*2)
        self.assertEqual(self.db.execute("SELECT count(*) FROM finance_transactions").fetchone()[0],2)

    def test_classification_is_explicit_and_bound_to_original_approval(self):
        from hq_statement_native import creation_preview, create_native
        from hq_transaction_accounts import current
        self.db.execute("DELETE FROM finance_transactions WHERE id=?", (self.ref,))
        for invalid in ("customer_income", "director_funding", "unknown"):
            with self.assertRaises(ValueError):
                creation_preview(self.db, self.batch, self.source, "Synthetic fuel", invalid)
        p = creation_preview(self.db, self.batch, self.source, "Synthetic fuel", "fuel")
        self.assertEqual((p["data"]["category"], p["data"]["reviewed"]), ("fuel", 1))
        with self.assertRaises(ValueError):
            create_native(self.db, self.batch, self.source, "Synthetic fuel",
                          p["approval"], "9"*32, "owner", "materials")
        self.assertEqual(self.db.execute("SELECT count(*) FROM finance_transactions").fetchone()[0], 0)
        ref = create_native(self.db, self.batch, self.source, "Synthetic fuel",
                            p["approval"], "9"*32, "owner", "fuel")
        self.assertEqual(ref, create_native(self.db, self.batch, self.source, "Synthetic fuel",
                            p["approval"], "9"*32, "owner", "fuel"))
        with self.assertRaises(ValueError):
            create_native(self.db, self.batch, self.source, "Synthetic fuel",
                          p["approval"], "9"*32, "owner", "unclassified")
        row = self.db.execute("SELECT * FROM finance_transactions WHERE id=?", (ref,)).fetchone()
        self.assertEqual((row["category"], row["reviewed"], row["revision"], row["amount"]), ("fuel", 1, 1, -2500))
        self.assertEqual(current(self.db, ref)["transaction_revision"], 1)
        rows, _ = report(self.db, _statement_review(self.db, self.batch))
        self.assertEqual(rows[0]["status"], "Owner-reviewed agreement")
        origin = self.db.execute("SELECT payload FROM finance_statement_native_origins WHERE native_id=?", (ref,)).fetchone()
        self.assertEqual(json.loads(origin["payload"])["category"], "fuel")

    def test_archived_duplicate_and_original_source_reservation(self):
        from hq_statement_native import creation_preview, create_native
        from hq_native_finance import transaction_archived
        self.db.execute("INSERT INTO finance_transaction_archive VALUES(?,?,?,?,?)",
                        (self.ref, 2, 1, "Synthetic archive", "now"))
        self.assertTrue(transaction_archived(self.db, self.ref))
        rows, _ = report(self.db, _statement_review(self.db, self.batch))
        self.assertFalse(rows[0]["can_create"])
        with self.assertRaises(ValueError):
            creation_preview(self.db, self.batch, self.source, "Archived duplicate")
        self.db.execute("DELETE FROM finance_transaction_archive WHERE transaction_id=?", (self.ref,))
        self.db.execute("DELETE FROM finance_transactions WHERE id=?", (self.ref,))
        p = creation_preview(self.db, self.batch, self.source, "Synthetic movement")
        ref = create_native(self.db, self.batch, self.source, "Synthetic movement",
                            p["approval"], "8"*32, "owner")
        self.db.execute("INSERT INTO finance_transaction_archive VALUES(?,?,?,?,?)",
                        (ref, 2, 1, "Synthetic archive", "now"))
        self.assertTrue(transaction_archived(self.db, ref))
        with self.assertRaises(ValueError):
            creation_preview(self.db, self.batch, self.source, "Do not recreate")
        with self.assertRaises(ValueError):
            creation_preview(self.db, self.batch, self.other, "Possible duplicate")
        self.assertEqual(self.db.execute("SELECT count(*) FROM finance_statement_native_origins").fetchone()[0], 1)
        self.assertEqual(self.db.execute("SELECT count(*) FROM finance_transactions").fetchone()[0], 1)

    def test_http_create_missing_native_requires_explicit_confirmation(self):
        import os
        import tempfile
        from pathlib import Path
        from unittest.mock import patch
        from app import app
        from hq_auth import issue_session
        from hq_auth_store import auth_db
        from customer_request_store import connect
        from hq_statement_evidence import save as save_statement
        from hq_statement_native import creation_preview
        with tempfile.TemporaryDirectory(dir=Path(__file__).resolve().parents[1]) as folder, patch.dict(os.environ,{
            "HQ_DATA_DIR":folder,"HQ_SESSION_SECRET":"synthetic-native-create-secret",
            "GOOGLE_CLIENT_ID":"synthetic","GOOGLE_CLIENT_SECRET":"synthetic",
            "HQ_ALLOWED_GOOGLE_EMAIL":"owner@example.invalid"}), app.app_context():
            p=prepare("id,amount,currency,date\ntx-a,-2500,GBP,2026-11-01T10:00:00Z\n",
                dict(transaction_id="id",amount_pence="amount",currency="currency",booked_at="date"),
                "account","2026-11-01","2026-11-01",10000,7500)
            batch=save_statement(p,p["stamp"],"owner")
            client=app.test_client()
            url="/hq/finance/statement-evidence/"+batch+"/native"
            self.assertEqual(client.get(url).status_code,302)
            with client.session_transaction() as sess, auth_db() as db:
                sess.update(hq_sid=issue_session(db,"synthetic-owner"),google_sub="synthetic-owner",csrf="create-csrf")
            self.assertIn(b"Review missing native transaction",client.get(url).data)
            form=dict(csrf="create-csrf",action="preview_create",source=self.source,description="Synthetic fuel",category="fuel")
            self.assertEqual(client.post(url,data=dict(form,csrf="bad")).status_code,403)
            response=client.post(url,data=form)
            self.assertEqual(response.status_code,200)
            self.assertIn(b"Review one missing native transaction",response.data)
            self.assertIn(b"owner-reviewed classification",response.data)
            with connect() as db:
                approval=creation_preview(db,batch,self.source,"Synthetic fuel","fuel")["approval"]
                self.assertEqual(db.execute("SELECT count(*) FROM finance_transactions").fetchone()[0],0)
            form.update(action="create",approval=approval,operation="a"*32)
            self.assertEqual(client.post(url,data=form).status_code,409)
            self.assertEqual(client.post(url,data=dict(form,confirm="yes",category="materials")).status_code,409)
            self.assertEqual(client.post(url,data=dict(form,confirm="yes")).status_code,303)
            self.assertEqual(client.post(url,data=dict(form,confirm="yes")).status_code,303)
            response=client.get(url)
            self.assertIn(b"Originally created native record",response.data)
            self.assertIn("no-store",response.headers["Cache-Control"])
            with connect() as db:
                self.assertEqual(db.execute("SELECT count(*) FROM finance_transactions").fetchone()[0],1)
                self.assertEqual(db.execute("SELECT count(*) FROM finance_statement_native_origins").fetchone()[0],1)
                self.assertEqual(db.execute("SELECT count(*) FROM finance_statement_native_links").fetchone()[0],1)
                row=db.execute("SELECT category,reviewed FROM finance_transactions").fetchone()
                self.assertEqual(tuple(row),("fuel",1))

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
        with self.assertRaises(ValueError):
            save(self.db,self.batch,self.source,self.ref,p["approval"],"1"*32,"owner")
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


    def test_http_owner_approval_and_persistence(self):
        import os
        import tempfile
        from pathlib import Path
        from unittest.mock import patch
        from app import app
        from hq_auth import issue_session
        from hq_auth_store import auth_db
        from customer_request_store import connect
        from hq_statement_evidence import save as save_statement
        with tempfile.TemporaryDirectory(dir=Path(__file__).resolve().parents[1]) as folder, patch.dict(os.environ,{
            "HQ_DATA_DIR":folder,"HQ_SESSION_SECRET":"synthetic-native-statement-secret",
            "GOOGLE_CLIENT_ID":"synthetic","GOOGLE_CLIENT_SECRET":"synthetic",
            "HQ_ALLOWED_GOOGLE_EMAIL":"owner@example.invalid"}), app.app_context():
            p=prepare("id,amount,currency,date\ntx-a,-2500,GBP,2026-11-01T10:00:00Z\n",
                dict(transaction_id="id",amount_pence="amount",currency="currency",booked_at="date"),
                "account","2026-11-01","2026-11-01",10000,7500)
            batch=save_statement(p,p["stamp"],"owner")
            with connect() as db:
                schema(db)
                db.execute("INSERT INTO finance_transactions VALUES(?,?,?,?,?,?,?)",
                           (self.ref,"2026-11-01","Synthetic fuel",-2500,"fuel",1,1))
            client=app.test_client()
            url="/hq/finance/statement-evidence/"+batch+"/native"
            self.assertEqual(client.get(url).status_code,302)
            with client.session_transaction() as sess, auth_db() as db:
                sess.update(hq_sid=issue_session(db,"synthetic-owner"),google_sub="synthetic-owner",csrf="native-csrf")
            form=dict(csrf="native-csrf",action="preview",source=self.source,native_id=self.ref)
            self.assertEqual(client.post(url,data=dict(form,csrf="bad")).status_code,403)
            response=client.post(url,data=form)
            self.assertEqual(response.status_code,200)
            self.assertIn(b"Review exact comparison",response.data)
            with connect() as db:
                approval=preview(db,batch,self.source,self.ref)["approval"]
            form.update(action="save",approval=approval,operation="a"*32)
            self.assertEqual(client.post(url,data=form).status_code,409)
            self.assertEqual(client.post(url,data=dict(form,confirm="yes")).status_code,303)
            response=client.get(url)
            self.assertEqual(response.status_code,200)
            self.assertIn(b"Owner-reviewed agreement",response.data)
            self.assertIn("no-store",response.headers["Cache-Control"])
            with connect() as db:
                self.assertEqual(db.execute("SELECT COUNT(*) FROM finance_transactions").fetchone()[0],1)
                self.assertEqual(db.execute("SELECT COUNT(*) FROM finance_statement_native_links").fetchone()[0],1)
                db.execute("UPDATE finance_transactions SET revision=2 WHERE id=?",(self.ref,))
            self.assertEqual(client.post(url,data=dict(form,confirm="yes")).status_code,409)
            self.assertIn(b"Changed or withdrawn evidence",client.get(url).data)


    def test_account_scope_blocks_wrong_account_and_stale_native_revision(self):
        from hq_transaction_accounts import set_account, current
        mapping = dict(transaction_id="id", amount_pence="amount", currency="currency", booked_at="date")
        p = prepare("id,amount,currency,date\ntx-c,-2500,GBP,2026-11-01T10:00:00Z\n",
                    mapping,"other-account","2026-11-01","2026-11-01",10000,7500)
        m = p["manifest"]
        self.db.execute("INSERT INTO finance_statement_evidence VALUES(?,?,?,?,?,?,?,?,?,?)",
                        (p["stamp"],m["account"],m["start"],m["end"],m["opening"],m["closing"],
                         m["source_digest"],json.dumps(m,sort_keys=True),"now","owner"))
        self.db.executemany("INSERT INTO finance_statement_events VALUES(?,?,?,?)",
            [(p["stamp"],e["evidence_id"],e["amount_pence"],e["occurred_at"]) for e in p["events"]])
        original = preview(self.db,self.batch,self.source,self.ref)
        set_account(self.db,self.ref,1,0,"other-account","Owner-reviewed evidence","1"*32,"owner")
        set_account(self.db,self.ref,1,0,"other-account","Owner-reviewed evidence","1"*32,"owner")
        self.assertEqual(current(self.db,self.ref)["revision"],1)
        with self.assertRaises(ValueError):
            preview(self.db,self.batch,self.source,self.ref)
        rows,_ = report(self.db,_statement_review(self.db,self.batch))
        self.assertEqual(rows[0]["candidates"],[])
        candidate = preview(self.db,p["stamp"],"monzo:other-account:tx-c",self.ref)
        self.assertEqual(candidate["data"]["native"]["account_assignment"]["account_ref"],"other-account")
        with self.assertRaises(ValueError):
            set_account(self.db,self.ref,1,0,"account","Old page","2"*32,"owner")
        set_account(self.db,self.ref,1,1,"account","Corrected evidence","3"*32,"owner")
        with self.assertRaises(ValueError):
            save(self.db,self.batch,self.source,self.ref,original["approval"],"4"*32,"owner")
        candidate = preview(self.db,self.batch,self.source,self.ref)
        save(self.db,self.batch,self.source,self.ref,candidate["approval"],"5"*32,"owner")
        self.db.execute("UPDATE finance_transactions SET revision=2 WHERE id=?",(self.ref,))
        with self.assertRaises(ValueError):
            set_account(self.db,self.ref,1,1,"account","Corrected evidence","3"*32,"owner")
        rows,_ = report(self.db,_statement_review(self.db,self.batch))
        self.assertEqual(rows[0]["status"],"Changed or withdrawn evidence")
        with self.assertRaises(ValueError):
            preview(self.db,p["stamp"],"monzo:other-account:tx-c",self.ref)
        set_account(self.db,self.ref,2,2,None,"Remove attribution","6"*32,"owner")
        self.assertIsNone(current(self.db,self.ref)["account_ref"])
        self.assertEqual(self.db.execute("SELECT COUNT(*) FROM finance_transaction_accounts").fetchone()[0],3)
        self.assertEqual(self.db.execute("SELECT COUNT(*) FROM finance_transactions").fetchone()[0],1)

    def test_account_assignment_http_and_reconciliation_isolation(self):
        import os
        import tempfile
        from pathlib import Path
        from unittest.mock import patch
        from app import app
        from hq_auth import issue_session
        from hq_auth_store import auth_db
        from customer_request_store import connect
        from hq_statement_evidence import save as save_statement
        from hq_transaction_accounts import current
        with tempfile.TemporaryDirectory(dir=Path(__file__).resolve().parents[1]) as folder, patch.dict(os.environ,{
            "HQ_DATA_DIR":folder,"HQ_SESSION_SECRET":"synthetic-account-secret",
            "GOOGLE_CLIENT_ID":"synthetic","GOOGLE_CLIENT_SECRET":"synthetic",
            "HQ_ALLOWED_GOOGLE_EMAIL":"owner@example.invalid"}), app.app_context():
            p=prepare("id,amount,currency,date\ntx-a,-2500,GBP,2026-11-01T10:00:00Z\n",
                dict(transaction_id="id",amount_pence="amount",currency="currency",booked_at="date"),
                "account","2026-11-01","2026-11-01",10000,7500)
            batch=save_statement(p,p["stamp"],"owner")
            with connect() as db:
                schema(db)
                db.execute("INSERT INTO finance_transactions VALUES(?,?,?,?,?,?,?)",
                           (self.ref,"2026-11-01","Synthetic fuel",-2500,"fuel",1,1))
            client=app.test_client()
            url="/hq/finance/transaction-accounts"
            self.assertEqual(client.get(url).status_code,302)
            with client.session_transaction() as sess, auth_db() as db:
                sess.update(hq_sid=issue_session(db,"synthetic-owner"),google_sub="synthetic-owner",csrf="account-csrf")
            self.assertIn(b"Synthetic fuel",client.get(url+"?transaction="+self.ref).data)
            form=dict(csrf="account-csrf",transaction=self.ref,transaction_revision="1",revision="0",
                      account="account",reason="Reviewed statement",operation="a"*32,action="assign",confirm="yes")
            self.assertEqual(client.post(url,data=dict(form,csrf="bad")).status_code,403)
            self.assertEqual(client.post(url,data=dict(form,confirm="")).status_code,409)
            self.assertEqual(client.post(url,data=dict(form,account="invented")).status_code,409)
            self.assertEqual(client.post(url,data=form).status_code,303)
            self.assertEqual(client.post(url,data=form).status_code,303)
            response=client.get(url+"?transaction="+self.ref)
            self.assertEqual(response.status_code,200)
            self.assertIn(b"Reported account: account",response.data)
            self.assertIn("no-store",response.headers["Cache-Control"])
            with connect() as db:
                self.assertEqual(current(db,self.ref)["revision"],1)
                self.assertEqual(db.execute("SELECT COUNT(*) FROM finance_transactions").fetchone()[0],1)
                self.assertEqual(db.execute("SELECT COUNT(*) FROM finance_statement_native_links").fetchone()[0],0)
            compare=client.post("/hq/finance/statement-evidence/"+batch+"/native",data=dict(
                csrf="account-csrf",action="preview",source=self.source,native_id=self.ref))
            self.assertEqual(compare.status_code,200)
            self.assertIn(b"reported account account",compare.data)
