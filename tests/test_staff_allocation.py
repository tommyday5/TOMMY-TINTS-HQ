"""Synthetic isolated owner HTTP staff and planned lead regression."""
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


class StaffAllocationTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(dir=Path(__file__).resolve().parents[1])
        self.addCleanup(tmp.cleanup)
        env = patch.dict(os.environ, {"HQ_DATA_DIR":tmp.name,
            "HQ_SESSION_SECRET":"synthetic-staff-test",
            "GOOGLE_CLIENT_ID":"synthetic","GOOGLE_CLIENT_SECRET":"synthetic",
            "HQ_ALLOWED_GOOGLE_EMAIL":"owner@example.invalid"})
        env.start()
        self.addCleanup(env.stop)
        ctx = app.app_context()
        ctx.push()
        self.addCleanup(ctx.pop)
        self.client = app.test_client()

    def test_staff_creation_edit_allocation_and_archive(self):
        path = "/hq/staff"
        self.assertEqual(self.client.get(path).status_code,302)
        with self.client.session_transaction() as sess, auth_db() as db:
            sess.update(hq_sid=issue_session(db,"test-owner"),csrf="test-csrf",google_sub="test-owner")
        def submit(url, action, rev, op=None, **extra):
            return self.client.post(url,data=dict(csrf="test-csrf",confirm="yes",
                action=action,revision=str(rev),operation=op or uuid.uuid4().hex,**extra))
        person = uuid.uuid4().hex
        self.assertEqual(self.client.post(path,data={"action":"create"}).status_code,403)
        self.assertEqual(submit(path,"create",0,person,label="Synthetic Lead").status_code,303)
        self.assertEqual(submit(path,"create",0,person,label="Synthetic Lead").status_code,303)
        self.assertEqual(submit(path,"create",0,label="synthetic lead").status_code,409)
        self.assertEqual(submit(path,"rename",1,staff_id=person,label="Synthetic Lead B").status_code,303)
        self.assertEqual(submit(path,"rename",1,staff_id=person,label="Stale").status_code,409)
        work = create_native_work(dict(operation_id=uuid.uuid4().hex, customer_name="Synthetic",
            email="fixture@example.invalid", phone="", make="Ford",model="Focus",model_year="",
            registration="AB22 AAA",kind="job",service="Bodywork & Paint",customer_tier="trade"))
        url = "/hq/work/"+work+"/allocation"
        self.assertEqual(app.test_client().get(url).status_code,302)
        self.assertIn(url.encode(),self.client.get("/hq/work/"+work+"/review").data)
        page = self.client.get(url)
        self.assertEqual(page.status_code,200)
        self.assertIn("no-store",page.headers["Cache-Control"])
        self.assertIn(b"Unassigned",page.data)
        op = uuid.uuid4().hex
        self.assertEqual(submit(url,"allocate",0,op,staff_id=person,work_revision="0").status_code,303)
        self.assertEqual(submit(url,"allocate",0,op,staff_id=person,work_revision="0").status_code,303)
        self.assertEqual(submit(url,"allocate",0,staff_id="",work_revision="0").status_code,409)
        self.assertIn(b"Synthetic Lead B",self.client.get(url).data)
        self.assertIn(b"Synthetic Lead B",self.client.get(path).data)
        self.assertEqual(submit(path,"archive",2,staff_id=person).status_code,409)
        self.assertEqual(submit(url,"allocate",1,staff_id="",work_revision="1").status_code,409)
        self.assertEqual(submit(url,"allocate",1,staff_id="",work_revision="0").status_code,303)
        self.assertEqual(submit(path,"archive",2,staff_id=person).status_code,303)
        self.assertEqual(submit(url,"allocate",2,staff_id=person,work_revision="0").status_code,409)
        self.assertEqual(submit(path,"restore",3,staff_id=person).status_code,303)
        self.assertEqual(submit(url,"allocate",2,staff_id=person,work_revision="0").status_code,303)
        row=read_work_record(work)
        self.assertEqual((row["revision"],row["status"],row["price_pence"]),(0,"draft",None))
        with connect() as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM hq_staff_events").fetchone()[0],7)
            self.assertEqual(db.execute("SELECT COUNT(*) FROM hq_staff_members").fetchone()[0],1)
            db.execute("UPDATE hq_work_records SET status='completed' WHERE id=?",(work,))
        self.assertEqual(submit(url,"allocate",3,staff_id="",work_revision="0").status_code,409)
        self.assertEqual(submit(path,"archive",4,staff_id=person).status_code,303)
        self.assertIn(b"archived",self.client.get(url).data)


    def test_multi_person_team_persistence_and_archive_guard(self):
        with self.client.session_transaction() as sess, auth_db() as db:
            sess.update(hq_sid=issue_session(db,"test-owner"),csrf="test-csrf",google_sub="test-owner")
        def submit(url, action, rev, op=None, **extra):
            return self.client.post(url,data=dict(csrf="test-csrf",confirm="yes",
                action=action,revision=str(rev),operation=op or uuid.uuid4().hex,**extra))
        a,b,c = [uuid.uuid4().hex for _ in range(3)]
        for member,label in ((a,"Fixture Lead"),(b,"Fixture Support B"),(c,"Fixture Support C")):
            self.assertEqual(submit("/hq/staff","create",0,member,label=label).status_code,303)
        work = create_native_work(dict(operation_id=uuid.uuid4().hex,customer_name="Synthetic",
            email="team@example.invalid",phone="",make="Ford",model="Focus",model_year="",
            registration="AB22 AAA",kind="job",service="Bodywork & Paint",customer_tier="trade"))
        url = "/hq/work/"+work+"/allocation"
        params = dict(staff_id=a,work_revision="0",team_present="yes",support_ids=[b,c])
        self.assertEqual(app.test_client().get(url).status_code,302)
        self.assertEqual(submit(url,"allocate",0,**dict(params,support_ids=[a])).status_code,409)
        self.assertEqual(submit(url,"allocate",0,**dict(params,support_ids=[b,b])).status_code,409)
        self.assertEqual(submit(url,"allocate",0,**dict(params,support_ids=[uuid.uuid4().hex])).status_code,409)
        op = uuid.uuid4().hex
        self.assertEqual(submit(url,"allocate",0,op,**params).status_code,303)
        self.assertEqual(submit(url,"allocate",0,op,**dict(params,support_ids=[c,b])).status_code,303)
        self.assertEqual(submit(url,"allocate",0,op,**dict(params,support_ids=[c])).status_code,409)
        self.assertEqual(submit(url,"allocate",0,**params).status_code,409)
        self.assertEqual(submit("/hq/staff","archive",1,staff_id=b).status_code,409)
        for page in (url,"/hq/staff"):
            response = self.client.get(page)
            self.assertEqual(response.status_code,200)
            self.assertIn(b"Fixture Support B",response.data)
            self.assertIn(b"Fixture Support C",response.data)
        # A legacy lead-only form cannot silently remove existing supporting staff.
        self.assertEqual(submit(url,"allocate",1,staff_id="",work_revision="0").status_code,303)
        with connect() as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM hq_staff_job_support WHERE work_id=?",(work,)).fetchone()[0],2)
        self.assertEqual(submit(url,"allocate",2,**dict(params,support_ids=[c])).status_code,303)
        self.assertEqual(submit("/hq/staff","archive",1,staff_id=b).status_code,303)
        self.assertEqual(submit(url,"allocate",3,**params).status_code,409)
        self.assertEqual(submit(url,"allocate",3,**dict(params,support_ids=[])).status_code,303)
        with connect() as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM hq_staff_job_support WHERE work_id=?",(work,)).fetchone()[0],0)
            self.assertEqual(db.execute("SELECT COUNT(*) FROM hq_staff_events").fetchone()[0],8)
        row=read_work_record(work)
        self.assertEqual((row["revision"],row["status"],row["price_pence"]),(0,"draft",None))
