"""Owner-only creditor register, using isolated synthetic SQLite data."""
import os
import tempfile
import unittest
import uuid
from pathlib import Path
from unittest.mock import patch

from app import app
from customer_request_store import connect
from hq_auth import issue_session
from hq_auth_store import auth_db
from hq_creditor_cases import snapshot

ROOT = Path(__file__).resolve().parents[1]
URL = "/hq/finance/creditors"


class CreditorCaseTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(dir=ROOT)
        self.addCleanup(tmp.cleanup)
        env = patch.dict(os.environ, {
            "HQ_DATA_DIR": tmp.name,
            "HQ_SESSION_SECRET": "synthetic-creditor-secret",
            "GOOGLE_CLIENT_ID": "synthetic",
            "GOOGLE_CLIENT_SECRET": "synthetic",
            "HQ_ALLOWED_GOOGLE_EMAIL": "owner@example.invalid",
        })
        env.start()
        self.addCleanup(env.stop)
        ctx = app.app_context()
        ctx.push()
        self.addCleanup(ctx.pop)
        self.client = app.test_client()
        self.identifier = uuid.uuid4().hex

    def login(self):
        with self.client.session_transaction() as sess, auth_db() as db:
            sess.update(hq_sid=issue_session(db, "synthetic-owner"),
                        google_sub="synthetic-owner", csrf="test-csrf")

    def fields(self, **overrides):
        data = dict(id=self.identifier, operation=uuid.uuid4().hex, revision="0",
                    csrf="test-csrf", confirm="yes", creditor="Synthetic Creditor",
                    reference="CASE-001", scope="business", status="disputed",
                    inclusion="unknown", claimed_balance="125.50", current_monthly="",
                    proposed_monthly="0", committed_monthly="", review_date="2026-12-01",
                    last_confirmed="", evidence="Fixture-1", notes="Synthetic only")
        data.update(overrides)
        return data

    def test_private_ui_save_reload_and_versioned_archive(self):
        self.assertEqual(self.client.get(URL).status_code, 302)
        self.assertEqual(self.client.post(URL, data=self.fields()).status_code, 302)
        self.login()
        first = self.fields()
        self.assertEqual(self.client.post(URL, data=first).status_code, 303)
        self.assertEqual(self.client.post(URL, data=first).status_code, 303)
        # Separate connection and browser client reload persisted record.
        records, count, case, history, rev = snapshot(self.identifier)
        self.assertEqual((count,rev,len(history)), (1,1,1))
        self.assertEqual(case["claimed_balance"],12550)
        self.assertIsNone(case["current_monthly"])
        self.assertEqual(case["proposed_monthly"],0)
        page = self.client.get(URL+"?case="+self.identifier)
        self.assertEqual(page.status_code,200)
        self.assertEqual(page.headers["Cache-Control"],"no-store")
        self.assertIn(b"125.50",page.data)
        self.assertIn(b"Synthetic Creditor",page.data)
        self.assertIn(b"Revision 1",page.data)
        edit = self.fields(revision="1",claimed_balance="100",status="hold_requested")
        self.assertEqual(self.client.post(URL,data=edit).status_code,303)
        self.assertEqual(self.client.post(URL,data=self.fields(revision="1")).status_code,409)
        archive = self.fields(revision="2",claimed_balance="100",archived="yes")
        self.assertEqual(self.client.post(URL,data=archive).status_code,303)
        _,_,case,history,rev = snapshot(self.identifier)
        self.assertTrue(case["archived"])
        self.assertEqual(rev,3)
        self.assertEqual(history[-1]["state"]["claimed_balance"],12550)
        self.assertEqual(self.client.post(URL,data=self.fields(revision="3",claimed_balance="100")).status_code,303)
        self.assertFalse(snapshot(self.identifier)[2]["archived"])
        # Case observations do not create any manual bank transactions or bills.
        with connect() as db:
            for table in ("finance_transactions","finance_bills","finance_plan"):
                if db.execute("SELECT 1 FROM sqlite_master WHERE name=?",(table,)).fetchone():
                    self.assertEqual(db.execute("SELECT COUNT(*) FROM "+table).fetchone()[0],0)

    def test_debt_desk_groups_liability_and_separates_reviews_from_external_dates(self):
        self.login()
        def add(name, scope, **overrides):
            identifier = uuid.uuid4().hex
            self.assertEqual(self.client.post(URL, data=self.fields(
                id=identifier, creditor=name, reference=identifier, scope=scope, **overrides)).status_code, 303)
            return identifier
        personal = add("Synthetic Personal", "personal", review_date="2000-01-02", claimed_balance="")
        add("Synthetic Company", "business", review_date="2099-01-02", claimed_balance="0")
        add("Synthetic Guarantor", "joint_or_guarantee", review_date="")
        add("Synthetic Unclassified", "unknown", review_date="")
        add("Synthetic Closed", "personal", status="closed_reported", review_date="2000-01-01",
            deadline_date="2099-01-20", deadline_action="Check closure", deadline_reference="Synthetic notice")
        page = self.client.get(URL)
        self.assertEqual(page.status_code, 200)
        self.assertEqual(page.headers["Cache-Control"], "no-store")
        content = page.get_data(as_text=True)
        groups = content.split('data-case-scope=')[1:]
        self.assertEqual(len(groups), 4)
        for group, name in zip(groups, ("Company", "Personal", "Guarantor", "Unclassified")):
            self.assertIn("Synthetic " + name, group.split("</div>")[0])
        self.assertIn("Reported balance Unknown", groups[1])
        self.assertIn("Reported balance £0.00", groups[0])
        legal = content.split('id="planned-reviews"')[0]
        planned = content.split('id="planned-reviews"')[1].split('id="saved-cases"')[0]
        self.assertIn("Check closure", legal)
        self.assertNotIn("Synthetic Closed", planned)
        self.assertLess(planned.index("Synthetic Personal"), planned.index("Synthetic Company"))
        self.assertIn("Review overdue", planned)
        self.assertIn("Review upcoming", planned)
        detail = self.client.get(URL + "?case=" + personal).get_data(as_text=True)
        self.assertLess(detail.index('id="edit-case"'), detail.index('id="saved-cases"'))
        self.assertNotIn(b"Synthetic Personal", app.test_client().get(URL).data)

    def test_validation_duplicate_csrf_and_replay_conflict(self):
        self.login()
        self.assertEqual(self.client.post(URL,data=self.fields(csrf="wrong")).status_code,403)
        self.assertEqual(self.client.post(URL,data=self.fields(confirm="")).status_code,400)
        for invalid in ("1.001","-1","1e3","NaN"):
            self.assertEqual(self.client.post(URL,data=self.fields(claimed_balance=invalid)).status_code,409)
        self.assertEqual(self.client.post(URL,data=self.fields(review_date="2026-02-30")).status_code,409)
        first=self.fields()
        self.assertEqual(self.client.post(URL,data=first).status_code,303)
        self.assertEqual(self.client.post(URL,data=dict(first,claimed_balance="999")).status_code,409)
        self.assertEqual(self.client.post(URL,data=self.fields(id=uuid.uuid4().hex,scope="personal")).status_code,409)
        self.assertEqual(self.client.post(URL,data=self.fields(id=uuid.uuid4().hex,reference="")).status_code,409)
        self.assertEqual(snapshot(self.identifier)[1],1)
        self.assertNotIn(b"Synthetic Creditor",app.test_client().get(URL).data)
        self.assertNotIn(b"Synthetic Creditor",app.test_client().get("/book").data)


    def test_evidence_timeline_save_reload_correction_and_case_isolation(self):
        self.login()
        self.assertEqual(self.client.post(URL, data=self.fields()).status_code, 303)
        evidence_url = URL + "/" + self.identifier + "/evidence"
        self.assertIn(b"Evidence timeline", self.client.get(URL+"?case="+self.identifier).data)
        self.assertEqual(app.test_client().get(evidence_url).status_code, 302)
        operation = uuid.uuid4().hex
        entry = dict(operation=operation, revision="1", csrf="test-csrf", confirm="yes",
                     kind="correspondence_received", occurred_on="2026-01-01",
                     reference="Synthetic email A", summary="Example evidence received", corrects_id="")
        self.assertEqual(self.client.post(evidence_url, data=dict(entry, csrf="wrong")).status_code, 403)
        self.assertEqual(self.client.post(evidence_url, data=dict(entry, confirm="")).status_code, 400)
        self.assertEqual(self.client.post(evidence_url, data=entry).status_code, 303)
        self.assertEqual(self.client.post(evidence_url, data=entry).status_code, 303)
        self.assertEqual(self.client.post(evidence_url, data=dict(entry, summary="Changed")).status_code, 409)
        other_id = uuid.uuid4().hex
        self.assertEqual(self.client.post(URL,data=self.fields(id=other_id, reference="CASE-002")).status_code,303)
        other_url = URL + "/" + other_id + "/evidence"
        correction = dict(entry, operation=uuid.uuid4().hex, kind="correction",
                          corrects_id=operation, summary="Correction to the original summary")
        self.assertEqual(self.client.post(other_url,data=correction).status_code,409)
        self.assertNotIn(b"Synthetic email A",self.client.get(other_url).data)
        self.assertEqual(self.client.post(evidence_url,data=correction).status_code,303)
        self.assertEqual(self.client.post(evidence_url,data=dict(correction,operation=uuid.uuid4().hex)).status_code,409)
        for _ in range(2):
            page = self.client.get(evidence_url)
            self.assertEqual(page.status_code,200)
            self.assertEqual(page.headers["Cache-Control"],"no-store")
            self.assertIn(b"Example evidence received",page.data)
            self.assertIn(b"Correction to the original summary",page.data)
            self.assertIn(b"Corrected by a later entry",page.data)
        self.assertEqual(self.client.post(URL,data=self.fields(revision="1",archived="yes")).status_code,303)
        self.assertEqual(self.client.post(evidence_url,data=dict(entry,operation=uuid.uuid4().hex,revision="2")).status_code,409)
        self.assertIn(b"Example evidence received",self.client.get(evidence_url).data)
        self.assertEqual(snapshot(self.identifier)[2]["claimed_balance"],12550)
        with connect() as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM hq_creditor_evidence_log").fetchone()[0],2)
            for table in ("finance_transactions","finance_bills"):
                if db.execute("SELECT 1 FROM sqlite_master WHERE name=?",(table,)).fetchone():
                    self.assertEqual(db.execute("SELECT COUNT(*) FROM "+table).fetchone()[0],0)
        self.assertNotIn(b"Synthetic email A",app.test_client().get("/book").data)


    def test_reported_deadline_queue_correction_archive_and_privacy(self):
        self.login()
        deadline = dict(deadline_date="2020-01-01", deadline_action="Synthetic response",
                        deadline_reference="Synthetic notice A")
        self.assertEqual(self.client.post(URL, data=self.fields(deadline_date="2020-01-01")).status_code,409)
        self.assertEqual(self.client.post(URL, data=self.fields(**dict(deadline,deadline_date="2026-02-30"))).status_code,409)
        first = self.fields(**deadline)
        self.assertEqual(self.client.post(URL,data=first).status_code,303)
        self.assertEqual(self.client.post(URL,data=first).status_code,303)
        self.assertEqual(self.client.post(URL,data=self.fields(revision="1")).status_code,409)
        other = self.fields(id=uuid.uuid4().hex,reference="CASE-002",
                            deadline_date="2099-01-01",deadline_action="Synthetic future response",
                            deadline_reference="Synthetic notice B")
        self.assertEqual(self.client.post(URL,data=other).status_code,303)
        page=self.client.get(URL)
        self.assertEqual(page.headers["Cache-Control"],"no-store")
        self.assertIn(b"Date passed",page.data)
        self.assertIn(b"Upcoming",page.data)
        self.assertLess(page.data.index(b"Synthetic notice A"),page.data.index(b"Synthetic notice B"))
        archive=self.fields(revision="1",archived="yes",**deadline)
        self.assertEqual(self.client.post(URL,data=archive).status_code,303)
        self.assertIn(b"Synthetic notice A",self.client.get(URL).data)
        self.assertEqual(self.client.post(URL,data=self.fields(revision="1",**deadline)).status_code,409)
        cleared=self.fields(revision="2",archived="yes",deadline_date="",deadline_action="",deadline_reference="")
        self.assertEqual(self.client.post(URL,data=cleared).status_code,303)
        self.assertEqual(self.client.post(URL,data=cleared).status_code,303)
        self.assertNotIn(b"Synthetic notice A",self.client.get(URL).data)
        _,_,case,history,rev=snapshot(self.identifier)
        self.assertEqual(rev,3)
        self.assertEqual(case["claimed_balance"],12550)
        self.assertNotIn("deadline_date",case)
        self.assertEqual(history[-1]["state"]["deadline_reference"],"Synthetic notice A")
        self.assertIn(b"Synthetic notice A",self.client.get(URL+"?case="+self.identifier).data)
        self.assertNotIn(b"Synthetic notice B",app.test_client().get(URL).data)
        self.assertNotIn(b"Synthetic notice B",app.test_client().get("/book").data)
