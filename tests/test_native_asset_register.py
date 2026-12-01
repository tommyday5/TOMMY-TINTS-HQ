"""Synthetic isolated owner-only asset register lifecycle."""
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
from hq_asset_register import snapshot

URL="/hq/finance/assets"


class AssetRegisterTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory(dir=Path(__file__).resolve().parents[1])
        self.addCleanup(tmp.cleanup)
        env=patch.dict(os.environ,{"HQ_DATA_DIR":tmp.name,"HQ_SESSION_SECRET":"synthetic",
            "GOOGLE_CLIENT_ID":"synthetic","GOOGLE_CLIENT_SECRET":"synthetic",
            "HQ_ALLOWED_GOOGLE_EMAIL":"owner@example.invalid"})
        env.start()
        self.addCleanup(env.stop)
        ctx=app.app_context()
        ctx.push()
        self.addCleanup(ctx.pop)
        self.client=app.test_client()
        self.identifier=uuid.uuid4().hex

    def login(self):
        with self.client.session_transaction() as sess, auth_db() as db:
            sess.update(hq_sid=issue_session(db,"synthetic-owner"),google_sub="synthetic-owner",csrf="test-csrf")

    def fields(self,**changes):
        result=dict(id=self.identifier,operation=uuid.uuid4().hex,revision="0",
                    csrf="test-csrf",confirm="yes",reference="FIXTURE-001",
                    description="Synthetic asset",ownership="unknown",resale="",
                    replacement="0",evidence="Synthetic invoice",checked="2026-12-01")
        result.update(changes)
        return result

    def test_lifecycle(self):
        self.assertEqual(self.client.get(URL).status_code,302)
        self.assertEqual(self.client.post(URL,data=self.fields()).status_code,302)
        self.login()
        self.assertEqual(self.client.get(URL).status_code,200)
        self.assertEqual(self.client.post(URL,data=self.fields(csrf="wrong")).status_code,403)
        self.assertEqual(self.client.post(URL,data=self.fields(confirm="")).status_code,400)
        self.assertEqual(self.client.post(URL,data=self.fields(resale="-1")).status_code,409)
        first=self.fields()
        self.assertEqual(self.client.post(URL,data=first).status_code,303)
        self.assertEqual(self.client.post(URL,data=first).status_code,303)
        self.assertEqual(self.client.post(URL,data={**first,"resale":"1"}).status_code,409)
        _,record,history=snapshot(self.identifier)
        self.assertIsNone(record["resale"])
        self.assertEqual(record["replacement"],0)
        self.assertEqual(len(history),1)
        page=self.client.get(URL+"?asset="+self.identifier)
        self.assertEqual(page.status_code,200)
        self.assertEqual(page.headers["Cache-Control"],"no-store")
        self.assertIn(b"Synthetic asset",page.data)
        self.assertEqual(self.client.post(URL,data=self.fields(id=uuid.uuid4().hex,reference="fixture-001")).status_code,409)
        self.assertEqual(self.client.post(URL,data=self.fields(revision="1",resale="125.50")).status_code,303)
        self.assertEqual(self.client.post(URL,data=self.fields(revision="1")).status_code,409)
        self.assertEqual(self.client.post(URL,data=self.fields(revision="2",resale="125.50",archived="yes")).status_code,303)
        _,record,history=snapshot(self.identifier)
        self.assertTrue(record["archived"])
        self.assertEqual(record["resale"],12550)
        self.assertEqual(len(history),3)
        self.assertIsNone(history[-1]["state"]["resale"])
        self.assertEqual(self.client.post(URL,data=self.fields(revision="3",resale="125.50")).status_code,303)
        self.assertFalse(snapshot(self.identifier)[1]["archived"])
        self.assertEqual(self.client.get(URL+"?asset="+uuid.uuid4().hex).status_code,404)
        with connect() as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM hq_asset_register").fetchone()[0],1)
            self.assertEqual(db.execute("SELECT COUNT(*) FROM hq_asset_register_events").fetchone()[0],4)

if __name__=="__main__":
    unittest.main()
