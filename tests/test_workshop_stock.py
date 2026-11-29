"""Synthetic owner stock receipt, usage and correction flow."""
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
from hq_core_records import read_work_record
from hq_work_materials import material_ledger_snapshot, correct_work_material_cost, void_work_material


class WorkshopStockTests(unittest.TestCase):
    def test_stock_lifecycle(self):
        with tempfile.TemporaryDirectory(dir=Path(__file__).resolve().parents[1]) as tmp, patch.dict(os.environ, {
            "HQ_DATA_DIR":tmp,"HQ_SESSION_SECRET":"synthetic-stock-test",
            "GOOGLE_CLIENT_ID":"synthetic","GOOGLE_CLIENT_SECRET":"synthetic",
            "HQ_ALLOWED_GOOGLE_EMAIL":"owner@example.invalid"}), app.app_context():
            client=app.test_client()
            path="/hq/workshop-stock"
            self.assertEqual(client.get(path).status_code,302)
            with client.session_transaction() as sess, auth_db() as db:
                sess.update(hq_sid=issue_session(db,"test-owner"),csrf="test-csrf",google_sub="test-owner")
            def post(url,action,revision,op=None,**extra):
                return client.post(url,data=dict(csrf="test-csrf",confirm="yes",
                    action=action,revision=str(revision),operation=op or uuid.uuid4().hex,**extra))
            item=uuid.uuid4().hex
            url=path+"/"+item
            opening=dict(label="Synthetic clear",unit="ml",quantity="500",reference="Initial count")
            self.assertEqual(client.post(path,data={"action":"create"}).status_code,403)
            self.assertEqual(post(path,"create",0,item,**opening).status_code,303)
            self.assertEqual(post(path,"create",0,item,**opening).status_code,303)
            self.assertEqual(post(path,"create",0,**opening).status_code,409)
            self.assertIn(path.encode(),client.get("/hq/cost-library").data)
            self.assertEqual(app.test_client().get(url).status_code,302)
            purchase=uuid.uuid4().hex
            self.assertEqual(post(url,"purchase",1,purchase,quantity="1000",purchase_cost="20.50",reference="Invoice A line 1").status_code,303)
            self.assertEqual(post(url,"purchase",2,quantity="1000",reference="Invoice A line 1").status_code,409)
            self.assertEqual(post(url,"purchase",1,quantity="10",reference="Stale").status_code,409)
            work=create_native_work(dict(operation_id=uuid.uuid4().hex,customer_name="Synthetic",
                email="fixture@example.invalid",phone="",make="Ford",model="Focus",model_year="",
                registration="AB22 AAA",kind="job",service="Bodywork & Paint",customer_tier="trade"))
            use=uuid.uuid4().hex
            self.assertEqual(post(url,"usage",2,use,quantity="250.125",reference="Synthetic usage",work_id=work).status_code,303)
            self.assertEqual(post(url,"usage",3,quantity="2000",reference="Too much").status_code,409)
            self.assertEqual(post(url,"usage",3,quantity="1",reference="Unknown job",work_id=uuid.uuid4().hex).status_code,409)
            self.assertEqual(post(url,"reverse",3,target=purchase,reference="Not latest").status_code,409)
            self.assertEqual(post(url,"reverse",3,target=use,reference="Wrong usage").status_code,303)
            self.assertEqual(post(url,"reverse",4,target=use,reference="Repeat").status_code,409)
            self.assertEqual(post(url,"purchase",4,quantity="1",reference="Invoice B",purchase_cost="").status_code,303)
            page=client.get(url)
            self.assertEqual(page.status_code,200)
            self.assertIn("no-store",page.headers["Cache-Control"])
            self.assertIn(b"1501.000",page.data)
            self.assertIn(b"Unknown",page.data)
            self.assertIn(b"20.50",page.data)
            self.assertEqual(post(url,"archive",5).status_code,409)
            self.assertEqual(post(url,"count",5,quantity="0",reference="Physical recount").status_code,303)
            self.assertEqual(post(url,"archive",6).status_code,303)
            self.assertEqual(post(url,"purchase",7,quantity="1",reference="Archived").status_code,409)
            self.assertEqual(post(url,"restore",7).status_code,303)
            self.assertEqual(post(url,"rename",8,label="Synthetic clear renamed").status_code,303)
            self.assertIn(b"Synthetic clear renamed",client.get(path).data)
            with connect() as db:
                row=db.execute("SELECT * FROM hq_workshop_stock WHERE id=?",(item,)).fetchone()
                self.assertEqual((row["quantity"],row["revision"],row["archived"]),(0,9,0))
                self.assertEqual(db.execute("SELECT COUNT(*) FROM hq_workshop_stock_events WHERE item_id=?",(item,)).fetchone()[0],9)
                self.assertEqual(db.execute("SELECT purchase_pence FROM hq_workshop_stock_events WHERE operation=?",(purchase,)).fetchone()[0],2050)
            row=read_work_record(work)
            self.assertEqual((row["revision"],row["status"],row["price_pence"]),(0,"draft",None))


    def test_combined_stock_cost_and_reversal(self):
        with tempfile.TemporaryDirectory(dir=Path(__file__).resolve().parents[1]) as tmp, patch.dict(os.environ, {
            "HQ_DATA_DIR":tmp,"HQ_SESSION_SECRET":"synthetic-stock-test",
            "GOOGLE_CLIENT_ID":"synthetic","GOOGLE_CLIENT_SECRET":"synthetic",
            "HQ_ALLOWED_GOOGLE_EMAIL":"owner@example.invalid"}), app.app_context():
            client=app.test_client()
            path="/hq/workshop-stock"
            with client.session_transaction() as sess, auth_db() as db:
                sess.update(hq_sid=issue_session(db,"test-owner"),csrf="test-csrf",google_sub="test-owner")
            def post(url,action,revision,op=None,**extra):
                return client.post(url,data=dict(csrf="test-csrf",confirm="yes",
                    action=action,revision=str(revision),operation=op or uuid.uuid4().hex,**extra))
            item=uuid.uuid4().hex
            url=path+"/"+item
            self.assertEqual(post(path,"create",0,item,label="Synthetic primer",unit="ml",
                quantity="1000",reference="Count").status_code,303)
            work=create_native_work(dict(operation_id=uuid.uuid4().hex,customer_name="Synthetic",
                email="fixture@example.invalid",phone="",make="Ford",model="Focus",model_year="",
                registration="AB22 AAA",kind="job",service="Bodywork & Paint",customer_tier="trade"))
            # Explicitly seed an approved synthetic job, never a live record.
            with connect() as db:
                db.execute("UPDATE hq_work_records SET status='approved',price_pence=50000 WHERE id=?",(work,))
            op=uuid.uuid4().hex
            values=dict(quantity="100.125",reference="Measured use",cost_job=work+":0",confirm_cost="yes",actual_cost="4.25")
            self.assertEqual(post(url,"usage",1,op,**values).status_code,303)
            self.assertEqual(post(url,"usage",1,op,**values).status_code,303)
            snap=material_ledger_snapshot(work)
            self.assertEqual((snap["revision"],snap["entry_count"],snap["actual_material_cost_pence"]),(1,1,425))
            self.assertEqual(post(url,"usage",2,**values).status_code,409)
            entry=snap["entries"][0]["entry_id"]
            with self.assertRaises(ValueError):
                void_work_material(work,entry,1,"test-owner")
            replacement=correct_work_material_cost(work,entry,dict(operation_id=uuid.uuid4().hex,
                reason="Correct invoice allocation",actual_cost_pounds="5.10"),1,"test-owner")
            self.assertEqual(material_ledger_snapshot(work)["actual_material_cost_pence"],510)
            self.assertEqual(post(url,"reverse",2,target=op,reference="Stale job",job_revision="1").status_code,409)
            self.assertEqual(post(url,"reverse",2,target=op,reference="Wrong quantity",job_revision="2").status_code,303)
            snap=material_ledger_snapshot(work)
            self.assertEqual((snap["revision"],snap["entry_count"],snap["actual_material_cost_pence"]),(3,0,None))
            self.assertEqual(post(url,"usage",3,quantity="1",reference="Unknown cost",
                cost_job=work+":3",confirm_cost="yes",actual_cost="").status_code,303)
            snap=material_ledger_snapshot(work)
            self.assertEqual((snap["entry_count"],snap["unknown_cost_count"],snap["actual_material_cost_pence"]),(1,1,None))
            with connect() as db:
                self.assertEqual(db.execute("SELECT quantity FROM hq_workshop_stock WHERE id=?",(item,)).fetchone()[0],999000)
                self.assertIsNotNone(db.execute("SELECT voided_at FROM hq_work_material_entries WHERE entry_id=?",(replacement,)).fetchone()[0])
            self.assertEqual(read_work_record(work)["price_pence"],50000)
