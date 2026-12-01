"""Isolated canonical quote follow-up lifecycle and owner-only HTTP regression."""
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
from hq_core_records import _schema
from hq_quote_followups import detail

URL = "/hq/quotes/followups"

class QuoteFollowupTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(dir=Path(__file__).resolve().parents[1])
        self.addCleanup(tmp.cleanup)
        env = patch.dict(os.environ, {"HQ_DATA_DIR":tmp.name,"HQ_SESSION_SECRET":"synthetic",
            "GOOGLE_CLIENT_ID":"synthetic","GOOGLE_CLIENT_SECRET":"synthetic",
            "HQ_ALLOWED_GOOGLE_EMAIL":"owner@example.invalid"})
        env.start()
        self.addCleanup(env.stop)
        ctx = app.app_context()
        ctx.push()
        self.addCleanup(ctx.pop)
        self.client = app.test_client()
        self.work = uuid.uuid4().hex
        customer, vehicle = uuid.uuid4().hex, uuid.uuid4().hex
        with connect() as db:
            _schema(db)
            db.execute("INSERT INTO hq_customers(id,name,email,phone,created_at) VALUES(?,?,?,?,?)",
                       (customer,"Synthetic quote customer","fixture@example.invalid","","2026-12-01"))
            db.execute("INSERT INTO hq_vehicles VALUES(?,?,?,?,?,?,?)",
                       (vehicle,customer,"Fixture","Car","","","2026-12-01"))
            db.execute("""INSERT INTO hq_work_records
                (id,source_request_id,customer_id,vehicle_id,kind,service,notes,preferred_date,preferred_time,status,created_at)
                VALUES(?,?,?,?,?,?,?,?,?,?,?)""",(self.work,"HQ-"+self.work,customer,vehicle,"quote","Window Tinting","","","","draft","2026-12-01"))
        self.url = URL+"/"+self.work

    def login(self):
        with self.client.session_transaction() as sess, auth_db() as db:
            sess.update(hq_sid=issue_session(db,"synthetic-owner"),google_sub="synthetic-owner",csrf="test-csrf")

    def form(self, **changes):
        out = dict(csrf="test-csrf",confirm="yes",operation_id=uuid.uuid4().hex,
                   revision="0",work_revision="0",next_on="2026-12-03",action="Review quote",note="Synthetic plan")
        out.update(changes)
        return out

    def test_lifecycle(self):
        self.assertEqual(self.client.get(URL).status_code,302)
        self.assertEqual(self.client.post(self.url,data=self.form()).status_code,302)
        self.login()
        self.assertEqual(self.client.get(URL).status_code,200)
        self.assertEqual(self.client.get(self.url).headers["Cache-Control"],"no-store")
        self.assertEqual(self.client.post(self.url,data=self.form(csrf="wrong")).status_code,403)
        self.assertEqual(self.client.post(self.url,data=self.form(confirm="")).status_code,400)
        self.assertEqual(self.client.post(self.url,data=self.form(next_on="2026-02-30")).status_code,400)
        first=self.form()
        self.assertEqual(self.client.post(self.url,data=first).status_code,303)
        self.assertEqual(self.client.post(self.url,data=first).status_code,303)
        self.assertEqual(self.client.post(self.url,data={**first,"note":"Changed"}).status_code,400)
        self.assertEqual(self.client.post(self.url,data=self.form()).status_code,409)
        self.assertEqual(self.client.post(self.url,data=self.form(revision="1",note="Reviewed")).status_code,303)
        work,history=detail(self.work)
        self.assertEqual(work["revision"],0)
        self.assertEqual(len(history),2)
        with connect() as db:
            db.execute("UPDATE hq_work_records SET kind='job',status='approved',revision=1 WHERE id=?",(self.work,))
        self.assertIn(b"History only",self.client.get(URL).data)
        self.assertEqual(self.client.post(self.url,data=self.form(revision="2")).status_code,409)
        self.assertEqual(self.client.post(self.url,data=self.form(revision="2",work_revision="1")).status_code,400)
        self.assertEqual(self.client.post(self.url,data=self.form(revision="2",work_revision="1",next_on="",action="",note="Converted")).status_code,303)
        work,history=detail(self.work)
        self.assertEqual((work["kind"],work["revision"],len(history)),("job",1,3))
        self.assertEqual(history[0]["next_on"],"")
        self.assertEqual(self.client.get(URL+"/"+uuid.uuid4().hex).status_code,404)

if __name__=="__main__":
    unittest.main()
