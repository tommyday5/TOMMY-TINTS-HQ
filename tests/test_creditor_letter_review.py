import os
import re
import tempfile
import unittest
from unittest.mock import patch

from app import app
from hq_auth import issue_session
from hq_auth_store import auth_db
from hq_creditor_cases import save_case, evidence_snapshot, snapshot
from hq_creditor_letter_review import match_letter

URL = "/hq/finance/creditor-letter-review"


class LetterReviewTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(dir=os.getcwd())
        self.addCleanup(folder.cleanup)
        env = patch.dict(os.environ, {"HQ_DATA_DIR":folder.name,
            "HQ_SESSION_SECRET":"synthetic-letter", "GOOGLE_CLIENT_ID":"synthetic",
            "GOOGLE_CLIENT_SECRET":"synthetic", "HQ_ALLOWED_GOOGLE_EMAIL":"owner@example.invalid"})
        env.start()
        self.addCleanup(env.stop)
        context = app.app_context()
        context.push()
        self.addCleanup(context.pop)
        self.client = app.test_client()
        self.case_id = "a"*32
        self.case = dict(creditor="Synthetic Finch", reference="CASE123456",
                         scope="business", status="disputed", inclusion="unknown",
                         claimed_balance="500", review_date="2099-01-01",
                         deadline_date="2099-02-01", deadline_action="Review original",
                         deadline_reference="Synthetic earlier letter")
        save_case(self.case_id, "b"*32, 0, self.case, "synthetic-owner")
        self.form = dict(csrf="test-csrf", action="preview", creditor="Synthetic Finch",
                         account="CASE123456", scope="business", occurred_on="2026-01-01",
                         document="Synthetic letter A", amount_kind="arrears", amount="25",
                         hold="requested", external_date="2026-01-10",
                         review_date="2026-01-05", summary="Synthetic wording only")

    def login(self):
        with self.client.session_transaction() as sess, auth_db() as db:
            sess.update(hq_sid=issue_session(db,"synthetic-owner"), google_sub="synthetic-owner", csrf="test-csrf")

    def preview(self):
        response = self.client.post(URL, data=self.form)
        self.assertEqual(response.status_code, 200)
        self.assertIn(b"Confirm and save letter evidence", response.data)
        self.assertIn(b"no-store", response.headers["Cache-Control"].encode())
        self.assertEqual(evidence_snapshot(self.case_id)[2], 0)
        return dict(self.form, action="confirm", confirm="yes", **{
            k: re.search(rb'name="' + k.encode() + rb'" value="([^"]+)"',response.data).group(1).decode()
            for k in ("case_id","revision","operation","signature")})

    def test_review_then_append_only_and_replay(self):
        self.assertEqual(self.client.get(URL).status_code,302)
        self.assertEqual(self.client.post(URL,data=self.form).status_code,302)
        self.assertNotIn(b"Review a creditor letter",self.client.get("/book").data)
        self.login()
        self.assertIn(b"Review a creditor letter",self.client.get("/hq/finance/creditors").data)
        self.assertEqual(self.client.post(URL,data=dict(self.form,csrf="wrong")).status_code,403)
        form = self.preview()
        self.assertEqual(self.client.post(URL,data=dict(form,amount="50")).status_code,409)
        self.assertEqual(self.client.post(URL,data=dict(form,confirm="")).status_code,409)
        self.assertEqual(self.client.post(URL,data=form).status_code,303)
        self.assertEqual(self.client.post(URL,data=form).status_code,303)
        case, events, count = evidence_snapshot(self.case_id)
        self.assertEqual(count,1)
        self.assertEqual(case["claimed_balance"],50000)
        self.assertEqual(case["status"],"disputed")
        self.assertEqual(case["review_date"],"2099-01-01")
        self.assertEqual(case["deadline_date"],"2099-02-01")
        self.assertEqual(case["revision"],1)
        self.assertIn("£25.00 (arrears)",events[0]["summary"])
        self.assertIn("requested only",events[0]["summary"])
        self.assertIn("2026-01-10",events[0]["summary"])
        self.assertIn("2026-01-05",events[0]["summary"])
        self.assertEqual(snapshot()[1],1)
        second = self.client.post(URL,data=self.form)
        self.assertEqual(second.status_code,200)
        fresh = dict(form, **{k: re.search(rb'name="' + k.encode() + rb'" value="([^"]+)"',second.data).group(1).decode()
            for k in ("case_id","revision","operation","signature")})
        self.assertEqual(self.client.post(URL,data=fresh).status_code,409)
        self.assertEqual(evidence_snapshot(self.case_id)[2],1)

    def test_stale_or_new_overlap_blocks_confirmation(self):
        self.login()
        form = self.preview()
        save_case("c"*32,"d"*32,0,dict(self.case,creditor="Synthetic Other",reference="CASE-123456"),"synthetic-owner")
        self.assertEqual(self.client.post(URL,data=form).status_code,409)
        self.assertEqual(evidence_snapshot(self.case_id)[2],0)
        self.assertNotIn(b"Confirm and save letter evidence",self.client.post(URL,data=self.form).data)

    def test_case_revision_and_validation(self):
        self.login()
        form = self.preview()
        save_case(self.case_id,"e"*32,1,dict(self.case,notes="Updated"),"synthetic-owner")
        self.assertEqual(self.client.post(URL,data=form).status_code,409)
        for changes in ({"amount":"-10"},{"amount_kind":"not_stated"},{"external_date":"2026-02-30"}):
            self.assertEqual(self.client.post(URL,data=dict(self.form,**changes)).status_code,409)
        for changes in ({"scope":"unknown"},{"scope":"personal"},{"account":"CASE-123456"}):
            self.assertNotIn(b"Confirm and save letter evidence",self.client.post(URL,data=dict(self.form,**changes)).data)
        self.assertEqual(evidence_snapshot(self.case_id)[2],0)

    def test_distinct_same_name_accounts_and_incomplete_coverage(self):
        base = dict(id="a", creditor="Synthetic Finch", reference="CASE123456",
                    scope="business", archived=False,status="disputed",revision=1)
        other = dict(base,id="b",reference="OTHER123456",scope="personal")
        identity = ("Synthetic Finch","CASE123456","business")
        self.assertEqual(match_letter(identity,[base,other],2)[0],base)
        self.assertIsNone(match_letter(identity,[base,other],3)[0])
        self.assertIsNone(match_letter(identity,[dict(base,status="closed_reported")],1)[0])
        self.assertIsNone(match_letter(identity,[base,dict(other,reference="")],2)[0])
