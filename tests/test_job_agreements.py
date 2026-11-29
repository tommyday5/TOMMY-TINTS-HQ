"""Synthetic HTTP regression for the private job agreement lifecycle."""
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
from hq_native_work import create_native_work


class JobAgreementTests(unittest.TestCase):
    def test_agreement_lifecycle(self):
        with tempfile.TemporaryDirectory(dir=Path(__file__).resolve().parents[1]) as tmp, patch.dict(os.environ,{
            "HQ_DATA_DIR":tmp,"HQ_SESSION_SECRET":"synthetic-agreement-test",
            "GOOGLE_CLIENT_ID":"synthetic","GOOGLE_CLIENT_SECRET":"synthetic",
            "HQ_ALLOWED_GOOGLE_EMAIL":"owner@example.invalid"}), app.app_context():
            client=app.test_client()
            def job(n):
                return create_native_work(dict(operation_id=uuid.uuid4().hex,customer_name="Fixture "+str(n),
                    email=f"fixture{n}@example.invalid",phone="",make="Ford",model="Focus",model_year="",
                    registration=f"AB22 AA{'A' if n==1 else 'B'}",kind="job",service="Bodywork & Paint",customer_tier="trade"))
            work,other=job(1),job(2)
            path="/hq/work/"+work+"/agreements"
            self.assertEqual(client.get(path).status_code,302)
            with client.session_transaction() as sess, auth_db() as db:
                sess.update(hq_sid=issue_session(db,"test-owner"),csrf="test-csrf",google_sub="test-owner")
            self.assertIn(path.encode(),client.get("/hq/work/"+work+"/customer-document").data)
            self.assertEqual(client.get(path).status_code,200)
            self.assertEqual(client.get("/hq/work/not-a-canonical-id/agreements").status_code,404)
            self.assertEqual(client.get("/hq/work/"+uuid.uuid4().hex+"/agreements").status_code,404)
            agreement=uuid.uuid4().hex
            op=uuid.uuid4().hex
            def post(revision, action="save", operation=None, url=path, **extra):
                return client.post(url,data=dict(csrf="test-csrf",confirm="yes",agreement=agreement,
                    operation=operation or uuid.uuid4().hex,revision=str(revision),action=action,**extra))
            draft=dict(title="Paint agreement",terms="Synthetic risk note",status="draft")
            signed=dict(title=draft["title"],terms=draft["terms"],status="owner_reported_signoff",
                reported_date="2026-01-01",evidence_ref="Synthetic signed original")
            self.assertEqual(client.post(path,data={"action":"save"}).status_code,403)
            self.assertEqual(post(0,**signed).status_code,409)
            self.assertEqual(post(0,operation=op,**draft).status_code,303)
            self.assertEqual(post(0,operation=op,**draft).status_code,303)
            self.assertEqual(post(0,**draft).status_code,409)
            self.assertEqual(post(1,url="/hq/work/"+other+"/agreements",**draft).status_code,409)
            self.assertNotIn(b"Synthetic risk note",client.get("/hq/work/"+other+"/agreements").data)
            with connect() as db:
                db.execute("UPDATE hq_work_records SET status='approved',price_pence=50000 WHERE id=?",(work,))
            self.assertEqual(post(1,**signed).status_code,303)
            self.assertEqual(post(2,**dict(signed,terms="Different terms")).status_code,409)
            self.assertEqual(post(2,**dict(draft,terms="Revised risk")).status_code,303)
            self.assertEqual(post(3,action="archive").status_code,303)
            self.assertEqual(post(4,**draft).status_code,409)
            self.assertEqual(post(4,action="restore").status_code,303)
            page=client.get(path)
            self.assertEqual(page.status_code,200)
            self.assertIn("no-store",page.headers["Cache-Control"])
            self.assertIn(b"Revised risk",page.data)
            self.assertIn(b"Synthetic signed original",page.data)
            with connect() as db:
                row=db.execute("SELECT * FROM hq_job_agreements WHERE id=?",(agreement,)).fetchone()
                self.assertEqual((row["revision"],row["archived"],row["status"]),(5,0,"draft"))
                self.assertEqual(db.execute("SELECT count(*) FROM hq_job_agreement_events WHERE agreement_id=?",(agreement,)).fetchone()[0],5)
                jobrow=db.execute("SELECT revision,status,price_pence FROM hq_work_records WHERE id=?",(work,)).fetchone()
                self.assertEqual(tuple(jobrow),(0,"approved",50000))
            self.assertEqual(app.test_client().get(path).status_code,302)
