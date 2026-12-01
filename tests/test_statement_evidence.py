"""Synthetic statement staging, explicit approval, conflict and history tests."""
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from app import app
from customer_request_store import connect
from hq_auth import issue_session
from hq_auth_store import auth_db
from hq_statement_evidence import prepare, save, withdraw, listing

MAPPING=dict(transaction_id="id",amount_pence="pence",currency="ccy",booked_at="date")
CSV="id,pence,ccy,date\nsynthetic-a,500,GBP,2026-11-01T12:00:00Z\nsynthetic-b,-100,GBP,2026-11-02T12:00:00Z\n"

class StatementEvidenceTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory(dir=Path(__file__).resolve().parents[1])
        self.addCleanup(tmp.cleanup)
        env=patch.dict(os.environ,{"HQ_DATA_DIR":tmp.name,
            "HQ_SESSION_SECRET":"synthetic-statement-test-secret",
            "GOOGLE_CLIENT_ID":"synthetic","GOOGLE_CLIENT_SECRET":"synthetic",
            "HQ_ALLOWED_GOOGLE_EMAIL":"owner@example.invalid"})
        env.start()
        self.addCleanup(env.stop)
        ctx=app.app_context()
        ctx.push()
        self.addCleanup(ctx.pop)
        self.client=app.test_client()

    def preview(self, csv=CSV, closing=1400, start="2026-11-01", end="2026-11-30"):
        return prepare(csv,MAPPING,"synthetic-account",start,end,1000,closing)

    def test_save_replay_overlap_withdraw_and_conflict(self):
        p=self.preview()
        self.assertTrue(p["manifest"]["rollforward"]["arithmetically_consistent"])
        self.assertFalse(p["manifest"]["rollforward"]["bank_balance_verified"])
        self.assertEqual(listing(),[])
        with self.assertRaises(ValueError): save(p,"wrong","owner")
        bad=self.preview(closing=1401)
        with self.assertRaises(ValueError): save(bad,bad["stamp"],"owner")
        ref=save(p,p["stamp"],"owner")
        self.assertEqual(save(p,p["stamp"],"owner"),ref)
        q=self.preview(end="2026-11-29")
        with self.assertRaises(ValueError): save(q,q["stamp"],"owner")
        withdraw(ref,"Synthetic review","owner")
        withdraw(ref,"Synthetic review","owner")
        with self.assertRaises(ValueError): save(p,p["stamp"],"owner")
        changed=self.preview(csv=CSV.replace(",500,",",501,"),closing=1401)
        with self.assertRaises(ValueError): save(changed,changed["stamp"],"owner")
        self.assertEqual(len(listing()),1)
        self.assertEqual(listing()[0]["withdrawal_reason"],"Synthetic review")
        with connect() as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM finance_statement_events").fetchone()[0],2)

    def test_reject_duplicates_and_outside_period(self):
        with self.assertRaises(ValueError):
            self.preview(csv=CSV+CSV.splitlines()[1]+"\n")
        with self.assertRaises(ValueError): self.preview(start="2026-11-02")

    def test_owner_http_exact_approval_and_private_history(self):
        url="/hq/finance/statement-evidence"
        self.assertEqual(self.client.get(url).status_code,302)
        with self.client.session_transaction() as sess, auth_db() as db:
            sess.update(hq_sid=issue_session(db,"synthetic-owner"),google_sub="synthetic-owner",csrf="statement-csrf")
        form=dict(csrf="statement-csrf",action="preview",account="synthetic-account",
            start="2026-11-01",end="2026-11-30",opening="1000",closing="1400",
            csv_text=CSV,mapping=json.dumps(MAPPING))
        self.assertEqual(self.client.post(url,data=dict(form,csrf="bad")).status_code,403)
        response=self.client.post(url,data=form)
        self.assertEqual(response.status_code,200)
        self.assertIn(self.preview()["stamp"].encode(),response.data)
        self.assertEqual(listing(),[])
        form.update(action="save",stamp=self.preview()["stamp"])
        self.assertEqual(self.client.post(url,data=form).status_code,400)
        self.assertEqual(self.client.post(url,data=dict(form,confirm="yes",closing="1401")).status_code,400)
        self.assertEqual(self.client.post(url,data=dict(form,confirm="yes")).status_code,200)
        fresh=self.client.get(url)
        self.assertEqual(fresh.status_code,200)
        self.assertIn("no-store",fresh.headers["Cache-Control"])
        self.assertIn(b"synthetic-account",fresh.data)
        self.assertIn(b"not bank verified",fresh.data)
        self.assertIn(b"/hq/finance/statement-evidence",self.client.get("/hq/finance/command").data)
        self.assertEqual(len(listing()),1)
        self.assertEqual(self.client.post(url,data=dict(csrf="statement-csrf",action="withdraw",
            batch=self.preview()["stamp"],reason="Synthetic correction",confirm="yes")).status_code,200)
        self.assertIn(b"Synthetic correction",self.client.get(url).data)


    def test_saved_statement_detail_continuity_gaps_withdrawal_and_integrity(self):
        from hq_statement_evidence import statement_review
        first=self.preview(end="2026-11-02")
        ref=save(first,first["stamp"],"owner")
        def extra(id, day, opening):
            text=f"id,pence,ccy,date\n{id},100,GBP,{day}T12:00:00Z\n"
            p=prepare(text,MAPPING,"synthetic-account",day,day,opening,opening+100)
            return save(p,p["stamp"],"owner")
        second=extra("synthetic-c","2026-11-03",1400)
        third=extra("synthetic-d","2026-11-04",1510)
        fourth=extra("synthetic-e","2026-11-07",1610)
        review=statement_review(second)
        self.assertEqual([n["status"] for n in review["neighbours"]],
                         ["Adjacent balances agree","Balance mismatch"])
        self.assertEqual(review["neighbours"][1]["difference"],10)
        self.assertFalse(review["roll"]["bank_balance_verified"])
        self.assertEqual(statement_review(third)["neighbours"][1]["days"],2)
        self.assertIsNone(statement_review(third)["neighbours"][1]["difference"])
        url="/hq/finance/statement-evidence/"+second
        self.assertEqual(self.client.get(url).status_code,302)
        with self.client.session_transaction() as sess, auth_db() as db:
            sess.update(hq_sid=issue_session(db,"synthetic-owner"),google_sub="synthetic-owner",csrf="statement-csrf")
        response=self.client.get(url)
        self.assertEqual(response.status_code,200)
        self.assertIn("no-store",response.headers["Cache-Control"])
        self.assertIn(b"synthetic-c",response.data)
        self.assertIn(b"Balance mismatch",response.data)
        self.assertIn(b"Adjacent balances agree",response.data)
        self.assertEqual(self.client.get("/hq/finance/statement-evidence/"+"0"*64).status_code,404)
        withdraw(third,"Synthetic withdrawal","owner")
        self.assertEqual(statement_review(second)["neighbours"][1]["id"],fourth)
        self.assertEqual(statement_review(second)["neighbours"][1]["days"],3)
        self.assertEqual(statement_review(third)["neighbours"],[])
        with connect() as db:
            db.execute("UPDATE finance_statement_events SET amount=101 WHERE batch_id=?", (second,))
        response=self.client.get(url)
        self.assertEqual(response.status_code,409)
        self.assertNotIn(b"synthetic-c",response.data)
        self.assertIn(b"No totals or continuity claims",response.data)


    def test_owner_can_save_and_withdraw_exact_statement_payout_link(self):
        from hq_statement_evidence import link_preview, link_schema
        from hq_settlement_review import dna_tables, dna_evidence
        from hq_square_invoice_evidence import digest as payout_digest
        # Retained worksheet-based payout proposal, explicitly not bank verified.
        # Use the existing table schema and exact evidence digest; no provider calls.
        from unittest.mock import patch
        entry = {"ref":"synthetic-a","day":"2026-11-01","pence":500,
                 "evidence":"synthetic-source","legacy_evidence":"synthetic-legacy"}
        with patch("hq_settlement_review.source_digest",return_value="synthetic-source-digest"):
            evidence=dna_evidence(entry,"synthetic-payout",550,50,"Synthetic payout statement")
        manifest=payout_digest(evidence)
        p=self.preview()
        batch=save(p,p["stamp"],"owner")
        with connect() as db:
            dna_tables(db)
            db.execute("""INSERT INTO hq_dna_payout_reviews
                (source_id,payout_id,manifest,state,evidence,actor,created,operation)
                VALUES(?,?,?,'proposed',?,?,?,?)""",
                ("synthetic-a","synthetic-payout",manifest,json.dumps(evidence),
                 "owner","2026-11-28T12:00:00Z","synthetic-op"))
        url="/hq/finance/statement-evidence/"+batch
        self.assertEqual(self.client.post(url,data={"action":"preview_link"}).status_code,302)
        with self.client.session_transaction() as sess, auth_db() as db:
            sess.update(hq_sid=issue_session(db,"synthetic-owner"),google_sub="synthetic-owner",csrf="statement-csrf")
        form=dict(csrf="statement-csrf",source="synthetic-a",action="preview_link")
        self.assertEqual(self.client.post(url,data=dict(form,csrf="bad")).status_code,403)
        preview_response=self.client.post(url,data=form)
        self.assertEqual(preview_response.status_code,200)
        self.assertIn(b"Exact evidence agreement",preview_response.data)
        self.assertIn(b"Documented gross receipts",preview_response.data)
        self.assertIn(b"550p",preview_response.data)
        self.assertIn(b"50p",preview_response.data)
        self.assertEqual(self.client.post(url,data=dict(form,source="synthetic-b")).status_code,409)
        with connect() as db:
            link_schema(db)
            stamp=link_preview(db,batch,"synthetic-a")["approval"]
            self.assertEqual(db.execute("SELECT COUNT(*) FROM finance_statement_settlement_links").fetchone()[0],0)
        form.update(action="save_link",stamp=stamp,operation="a"*32)
        self.assertEqual(self.client.post(url,data=form).status_code,409)
        self.assertEqual(self.client.post(url,data=dict(form,confirm="yes",stamp="0"*64)).status_code,409)
        good=dict(form,confirm="yes")
        self.assertEqual(self.client.post(url,data=good).status_code,200)
        self.assertEqual(self.client.post(url,data=good).status_code,200)
        self.assertEqual(self.client.post(url,data=dict(good,operation="b"*32)).status_code,409)
        fresh=self.client.get(url)
        self.assertIn(b"Retained evidence still agrees",fresh.data)
        self.assertIn(b"Not bank verified",fresh.data)
        self.assertIn(b"Native deposit comparison required",fresh.data)
        from hq_statement_native import preview as native_preview, save as native_save
        from hq_transaction_accounts import set_account
        ref="f"*32
        with connect() as db:
            db.execute("INSERT INTO finance_transactions VALUES(?,?,?,?,?,?,?)",
                       (ref,"2026-11-01","Synthetic net payout",500,"settlement",1,1))
            set_account(db,ref,1,0,"synthetic-account","Reviewed","1"*32,"owner")
            source=p["events"][0]["evidence_id"]
            comparison=native_preview(db,batch,source,ref)
            native_save(db,batch,source,ref,comparison["approval"],"2"*32,"owner")
        fresh=self.client.get(url)
        self.assertIn(b"Current owner-reviewed net deposit agreement",fresh.data)
        self.assertIn(b"Documented withheld processing fee",fresh.data)
        from datetime import date
        from hq_monthly_target import current_month_report
        report=current_month_report(date(2026,11,28))
        self.assertEqual(report["settlements"],dict(count=1,matched=1,unresolved=[],
            gross=550,withheld=50,net=500,separately_debited=None))
        self.assertEqual(report["settlement_services"],dict(gross=550,attributed=0,without_job=0,
            unmatched=550,groups=[],bank_verified=False,withheld_fees=50,
            attributed_fees=0,unattributed_fees=50,fee_groups=[]))
        self.assertEqual(report["cash_movement"],dict(incoming=500,outgoing=0,net=500))
        self.assertIsNone(report["net"])
        self.assertIsNone(report["gap"])
        self.assertFalse(report["bank_verified"])
        with connect() as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM finance_transactions").fetchone()[0],1)
            self.assertEqual(db.execute("SELECT SUM(amount) FROM finance_transactions").fetchone()[0],500)
            db.execute("UPDATE finance_transactions SET revision=2 WHERE id=?",(ref,))
        self.assertIn(b"Native comparison changed; review again",self.client.get(url).data)
        changed=current_month_report(date(2026,11,28))
        self.assertEqual(changed["settlements"]["unresolved"],[ref])
        self.assertIsNone(changed["settlements"]["gross"])
        self.assertIsNone(changed["settlement_services"]["gross"])
        self.assertIsNone(changed["settlement_services"]["withheld_fees"])
        self.assertIsNone(changed["settlement_services"]["attributed_fees"])
        self.assertIsNone(changed["settlement_services"]["unattributed_fees"])
        self.assertEqual(changed["cash_movement"]["net"],500)
        self.assertIn("no-store",fresh.headers["Cache-Control"])
        with connect() as db:
            link=db.execute("SELECT * FROM finance_statement_settlement_links").fetchone()
            target=link["id"]
            self.assertEqual(db.execute("SELECT COUNT(*) FROM finance_statement_settlement_links").fetchone()[0],1)
            db.execute("UPDATE hq_dna_payout_reviews SET state='withdrawn' WHERE operation='synthetic-op'")
        self.assertIn(b"Evidence changed or withdrawn; review required",self.client.get(url).data)
        self.assertEqual(self.client.post(url,data=good).status_code,409)
        undo=dict(form,action="withdraw_link",target=str(target),reason="Synthetic correction",
                  confirm="yes",operation="c"*32)
        self.assertEqual(self.client.post(url,data=undo).status_code,200)
        self.assertEqual(self.client.post(url,data=undo).status_code,200)
        self.assertIn(b"Synthetic correction",self.client.get(url).data)
        with connect() as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM finance_statement_settlement_links").fetchone()[0],2)
            self.assertEqual(db.execute("SELECT COUNT(*) FROM finance_statement_events").fetchone()[0],2)
            self.assertEqual(db.execute("SELECT COUNT(*) FROM hq_dna_payout_reviews").fetchone()[0],1)
            db.execute("UPDATE hq_dna_payout_reviews SET state='proposed' WHERE operation='synthetic-op'")
        self.assertEqual(self.client.post(url,data=dict(good,operation="d"*32)).status_code,409)
        with connect() as db:
            fresh_stamp=link_preview(db,batch,"synthetic-a")["approval"]
        self.assertNotEqual(fresh_stamp,stamp)
        self.assertEqual(self.client.post(url,data=dict(good,operation="e"*32,stamp=fresh_stamp)).status_code,200)

    def test_settlement_economics_and_signed_classification(self):
        from hq_statement_evidence import settlement_amounts
        from hq_native_finance import CATEGORIES, validate_explicit_direction
        self.assertEqual(settlement_amounts(dict(gross=550,fee=50,net=500)),
                         dict(gross=550,fee=50,net=500))
        for bad in (dict(gross=550,fee=None,net=500),dict(gross=550,fee=49,net=500),
                    dict(gross=500,fee=-1,net=501),dict(gross=500,fee=500,net=0)):
            with self.assertRaises(ValueError):
                settlement_amounts(bad)
        for category, amount in (("settlement",500),("processor_fee",-50)):
            self.assertIn(category,CATEGORIES)
            validate_explicit_direction(category,amount)
            with self.assertRaises(ValueError):
                validate_explicit_direction(category,-amount)
