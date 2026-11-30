"""Synthetic full customer maintenance detail review and owner feedback."""
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from customer_request_store import connect
from hq_core_records import _schema
from hq_maintenance_packages import save_plan, archive_plan, _shared_plan, _shared_details
from hq_customer_portal import issue_customer_invite

C="a"*32
OTHER="b"*32
V="c"*32

class MaintenancePlanResponseTest(unittest.TestCase):
    def test_customer_owner_review_and_revision(self):
        from app import app
        from hq_auth import issue_session
        from hq_auth_store import auth_db
        with tempfile.TemporaryDirectory(dir=Path(__file__).resolve().parents[1]) as folder, patch.dict(os.environ,{
            "HQ_DATA_DIR":folder,"HQ_SESSION_SECRET":"synthetic-plan-secret",
            "GOOGLE_CLIENT_ID":"synthetic","GOOGLE_CLIENT_SECRET":"synthetic",
            "HQ_ALLOWED_GOOGLE_EMAIL":"owner@example.invalid"}), app.app_context():
            with connect() as db:
                _schema(db)
                for ident in (C,OTHER):
                    db.execute("""INSERT INTO hq_customers(id,name,email,phone,created_at)
                        VALUES(?,?,?,?,?)""",(ident,"Synthetic customer","","","now"))
                db.execute("""INSERT INTO hq_vehicles(id,customer_id,make,model,model_year,registration,created_at)
                    VALUES(?,?,?,?,?,?,?)""",(V,C,"Synthetic","Car","","TEST","now"))
            form=dict(customer_id=C,vehicle_id=V,plan_name="Synthetic package",
                      service="Maintenance valet",frequency="monthly",next_due="",
                      status="active",visit_price="123.45",visits_included="6",
                      internal_notes="PRIVATE-NOTES-ONLY",portal_visible="1",operation_id="d"*32)
            ident=save_plan(form)
            path="/customer/maintenance/plans"
            url=path+"/"+ident+"/respond"
            def login(customer,operation):
                client=app.test_client()
                code=issue_customer_invite(customer,operation)
                self.assertEqual(client.get("/customer/login").status_code,200)
                with client.session_transaction() as sess:
                    csrf=sess["customer_portal_login_csrf"]
                self.assertEqual(client.post("/customer/login",data=dict(csrf=csrf,code=code)).status_code,303)
                with client.session_transaction() as sess:
                    return client,sess["customer_portal_csrf"]
            client,csrf=login(C,"1"*32)
            other,other_csrf=login(OTHER,"2"*32)
            with connect() as db:
                _,stamp=_shared_details(_shared_plan(db,ident,C))
            f=dict(csrf=csrf,revision="0",stamp=stamp,decision="review")
            self.assertEqual(app.test_client().post(url,data=f).status_code,302)
            self.assertEqual(other.post(url,data=dict(f,csrf=other_csrf)).status_code,404)
            self.assertNotIn(b"Synthetic package",other.get(path).data)
            page=client.get(path)
            self.assertIn(b"Confirm details",page.data)
            self.assertNotIn(b"PRIVATE-NOTES-ONLY",page.data)
            self.assertNotIn(b"123.45",page.data)
            self.assertEqual(client.post(url,data=dict(f,csrf="bad")).status_code,403)
            self.assertEqual(client.post(url,data=f).status_code,303)
            self.assertEqual(client.post(url,data=f).status_code,303)
            self.assertEqual(client.post(url,data=dict(f,decision="correct")).status_code,409)
            self.assertIn(b"Review requested",client.get(path).data)
            owner=app.test_client()
            with owner.session_transaction() as sess, auth_db() as db:
                sess.update(hq_sid=issue_session(db,"synthetic-owner"),google_sub="synthetic-owner",csrf="owner-csrf")
            owner_path="/hq/maintenance/plans/"+ident
            self.assertIn(b"Review requested",owner.get(owner_path).data)
            form["frequency"]="fortnightly"
            save_plan(form,plan_id=ident,expected_revision=0)
            self.assertEqual(client.post(url,data=f).status_code,409)
            self.assertIn(b"Confirm details",client.get(path).data)
            with connect() as db:
                _,new_stamp=_shared_details(_shared_plan(db,ident,C))
            self.assertEqual(client.post(url,data=dict(f,revision="1",stamp=new_stamp,decision="correct")).status_code,303)
            self.assertIn(b"Details confirmed",client.get(path).data)
            with connect() as db:
                rows=db.execute("SELECT * FROM hq_maintenance_plan_responses ORDER BY revision").fetchall()
                self.assertEqual([r["decision"] for r in rows],["review","correct"])
                self.assertNotIn("PRIVATE-NOTES-ONLY",rows[0]["details_json"])
                self.assertNotIn("visit_price",rows[0]["details_json"])
                self.assertEqual(db.execute("SELECT revision FROM hq_maintenance_plans WHERE id=?",(ident,)).fetchone()[0],1)
            archive_plan(ident,1,archive=True)
            self.assertEqual(client.post(url,data=dict(f,revision="1",stamp=new_stamp,decision="correct")).status_code,404)
            self.assertNotIn(b"Synthetic package",client.get(path).data)
