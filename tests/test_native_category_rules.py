"""Synthetic owner-only category rule persistence and non-mutating hints."""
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
from hq_native_finance import schema
from hq_category_rules import read_hints, hint

URL="/hq/finance/category-rules"

class CategoryRuleTests(unittest.TestCase):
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
        self.ref=uuid.uuid4().hex
        with connect() as db:
            schema(db)
            db.execute("INSERT INTO finance_transactions VALUES(?,?,?,?,?,?,?)",
                       (self.ref,"2026-12-01","Fixture supplier",-1250,"unclassified",0,0))
    def login(self):
        with self.client.session_transaction() as sess, auth_db() as db:
            sess.update(hq_sid=issue_session(db,"synthetic-owner"),google_sub="synthetic-owner",csrf="test-csrf")
    def form(self,**changes):
        result=dict(id=uuid.uuid4().hex,operation=uuid.uuid4().hex,revision="0",
                    csrf="test-csrf",confirm="yes",description="Fixture supplier",category="materials",
                    guidance="Inspect item receipt")
        result.update(changes)
        return result
    def test_rule_lifecycle_and_no_transaction_mutation(self):
        self.assertEqual(self.client.get(URL).status_code,302)
        self.assertEqual(self.client.post(URL,data=self.form()).status_code,302)
        self.login()
        self.assertEqual(self.client.get(URL).status_code,200)
        self.assertEqual(self.client.post(URL,data=self.form(csrf="wrong")).status_code,403)
        self.assertEqual(self.client.post(URL,data=self.form(confirm="")).status_code,400)
        self.assertEqual(self.client.post(URL,data=self.form(category="customer_income")).status_code,400)
        first=self.form()
        self.assertEqual(self.client.post(URL,data=first).status_code,303)
        self.assertEqual(self.client.post(URL,data=first).status_code,303)
        self.assertEqual(self.client.post(URL,data={**first,"guidance":"Different"}).status_code,409)
        self.assertEqual(self.client.post(URL,data=self.form(description=" fixture  SUPPLIER ")).status_code,409)
        self.assertEqual(hint(read_hints()," FIXTURE supplier ",-1250)["category"],"materials")
        self.assertIsNone(hint(read_hints(),"Fixture supplier extra",-1250))
        self.assertIsNone(hint(read_hints(),"Fixture supplier",1250))
        page=self.client.get("/hq/finance/transactions/"+self.ref+"/classify")
        self.assertEqual(page.status_code,200)
        self.assertIn(b"Owner review hint",page.data)
        self.assertIn(b"Inspect item receipt",page.data)
        with connect() as db:
            row=db.execute("SELECT * FROM finance_transactions WHERE id=?",(self.ref,)).fetchone()
            self.assertEqual((row["amount"],row["category"],row["reviewed"],row["revision"]),(-1250,"unclassified",0,0))
        self.assertEqual(self.client.post(URL,data=self.form(id=first["id"],revision="0")).status_code,409)
        self.assertEqual(self.client.post(URL,data=self.form(id=first["id"],revision="1",archived="yes")).status_code,303)
        self.assertIsNone(hint(read_hints(),"Fixture supplier",-1250))
        self.assertEqual(self.client.post(URL,data=self.form(id=first["id"],revision="2",category="review_only")).status_code,303)
        self.assertEqual(hint(read_hints(),"Fixture supplier",-1250)["category"],"review_only")
        page=self.client.get(URL+"?id="+first["id"])
        self.assertIn(b"Revision 1",page.data)
        self.assertIn(b"Revision 3",page.data)
        self.assertIn("no-store",page.headers["Cache-Control"])
if __name__=="__main__":
    unittest.main()
