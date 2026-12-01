"""Synthetic owner-only follow-up lifecycle; no actual collections."""
import os
import tempfile
import unittest
import uuid
from unittest.mock import patch

from app import app
from customer_request_store import connect
from hq_auth import issue_session
from hq_auth_store import auth_db
from hq_receivable_followups import tables


class ReceivableFollowupTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        env = patch.dict(os.environ, {
            "HQ_DATA_DIR": tmp.name, "HQ_SESSION_SECRET": "synthetic",
            "GOOGLE_CLIENT_ID": "test", "GOOGLE_CLIENT_SECRET": "test",
            "HQ_ALLOWED_GOOGLE_EMAIL": "owner@example.invalid",
        })
        env.start()
        self.addCleanup(env.stop)
        storage = patch("hq_receivable_followups.storage_ready", return_value=True)
        storage.start()
        self.addCleanup(storage.stop)
        self.client = app.test_client()
        self.invoice = uuid.uuid4().hex
        self.url = "/hq/finance/receivable-followups"
        self.edit = self.url + "/" + self.invoice
        with connect() as db:
            tables(db)
            customer = uuid.uuid4().hex
            db.execute("INSERT INTO hq_customers(id,source_request_id,name,email,phone,created_at) VALUES(?,?,?,?,?,?)",
                       (customer,None,"Synthetic private customer","","","now"))
            db.execute("INSERT INTO hq_receivables VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
                       (self.invoice,customer,None,"TEST-FOLLOWUP","2026-11-01","2026-11-20",
                        12500,"issued","",0,1,"now","now"))

    def login(self):
        with self.client.session_transaction() as sess, auth_db() as db:
            sess["hq_sid"] = issue_session(db,"synthetic-owner")
            sess["csrf"] = "test"

    def payload(self, **overrides):
        fields = dict(csrf="test",operation_id=uuid.uuid4().hex,revision="0",
                      invoice_revision="1",next_on="2026-12-02",action="Review original evidence",
                      note="Synthetic plan",confirm="yes")
        fields.update(overrides)
        return fields

    def test_lifecycle_private_history_and_no_invoice_changes(self):
        self.assertEqual(self.client.get(self.url).status_code,302)
        self.assertEqual(self.client.post(self.edit,data=self.payload()).status_code,302)
        self.login()
        self.assertEqual(self.client.get(self.url).headers["Cache-Control"],"no-store")
        self.assertIn(b"TEST-FOLLOWUP",self.client.get(self.url).data)
        self.assertIn(b"private customer",self.client.get(self.edit).data)
        self.assertIn(b"receivable-followups",self.client.get("/hq/finance/receivables").data)
        self.assertEqual(self.client.post(self.edit,data=self.payload(csrf="wrong")).status_code,403)
        self.assertEqual(self.client.post(self.edit,data=self.payload(confirm="")).status_code,400)
        self.assertEqual(self.client.post(self.edit,data=self.payload(next_on="2026-02-30")).status_code,400)
        self.assertEqual(self.client.post(self.edit,data=self.payload(note="")).status_code,400)
        first=self.payload()
        with patch("requests.post") as send, patch("requests.get") as read:
            self.assertEqual(self.client.post(self.edit,data=first).status_code,303)
            self.assertEqual(self.client.post(self.edit,data=first).status_code,303)
            self.assertEqual(self.client.post(self.edit,data={**first,"note":"different"}).status_code,400)
            self.assertEqual(self.client.post(self.edit,data=self.payload()).status_code,409)
            self.assertIn(b"Review original evidence",self.client.get(self.url).data)
            self.assertEqual(self.client.post(self.edit,data=self.payload(revision="1",
                next_on="2026-12-05",action="Review reply",note="Synthetic review completed")).status_code,303)
            send.assert_not_called()
            read.assert_not_called()
        self.assertEqual(self.client.post(self.edit,data=self.payload(revision="2",next_on="",
            action="",note="Plan closed only")).status_code,303)
        self.assertIn(b"Plan cleared",self.client.get(self.edit).data)
        self.assertIn(b"Synthetic plan",self.client.get(self.edit).data)
        with connect() as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM hq_receivable_followup_events").fetchone()[0],3)
            row=db.execute("SELECT amount_pence,status,revision FROM hq_receivables").fetchone()
            self.assertEqual(tuple(row),(12500,"issued",1))

    def test_invoice_revision_and_void_protection(self):
        self.login()
        first=self.payload()
        self.assertEqual(self.client.post(self.edit,data=first).status_code,303)
        with connect() as db:
            db.execute("UPDATE hq_receivables SET status='void',revision=2,archived=1 WHERE id=?",(self.invoice,))
        self.assertEqual(self.client.post(self.edit,data=self.payload(revision="1")).status_code,409)
        self.assertEqual(self.client.post(self.edit,data=self.payload(revision="1",invoice_revision="2")).status_code,400)
        self.assertIn(b"Archived",self.client.get(self.url).data)
        self.assertEqual(self.client.post(self.edit,data=self.payload(revision="1",invoice_revision="2",
            next_on="",action="",note="Void invoice reviewed")).status_code,303)
        self.assertEqual(self.client.get(self.url+"/"+uuid.uuid4().hex).status_code,404)


if __name__ == "__main__":
    unittest.main()
