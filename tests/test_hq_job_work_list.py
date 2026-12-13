import os
import tempfile
import unittest
from unittest.mock import patch
from uuid import uuid4

from app import app
from hq_auth import issue_session
from hq_auth_store import auth_db
from hq_core_records import change_work_status, read_work_record, set_draft_financials
from hq_job_work_list import snapshot
from hq_native_work import create_native_work


def job_fixture(kind="job", number=1):
    return create_native_work(dict(operation_id=uuid4().hex, customer_name="Test workshop customer",
        phone=f"07700 900{number:03d}", make="Test", model="Vehicle", model_year="2020",
        registration=("AA20 TST" if number == 1 else "BB20 TST"), kind=kind, service="Valeting & Detailing",
        customer_tier="retail", notes="Original scope stays unchanged"))


class JobWorkListTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.enterContext(patch.dict(os.environ, HQ_DATA_DIR=folder.name, HQ_SESSION_SECRET="local-work-list-test",
                                     GOOGLE_CLIENT_ID="demo", GOOGLE_CLIENT_SECRET="demo", HQ_ALLOWED_GOOGLE_EMAIL="owner@example.invalid"))
        self.enterContext(app.app_context())
        self.client = app.test_client()
        self.job = job_fixture()
        self.path = f"/hq/work/{self.job}/work-list"

    def login(self):
        with self.client.session_transaction() as active, auth_db() as db:
            active.update(hq_sid=issue_session(db, "owner"), csrf="fixture", google_sub="owner")

    def save(self, items, version="0", csrf="fixture"):
        return self.client.post(self.path, data=dict(items=items, version=version, csrf=csrf))

    def test_add_and_remove_on_existing_job_without_rewriting_quote(self):
        self.login()
        set_draft_financials(self.job, 46500, 0, 0)
        change_work_status(self.job, "ready_for_review", 1)
        change_work_status(self.job, "approved", 2)
        original = read_work_record(self.job)
        self.assertEqual(self.save("Deep clean\nMachine polish\nTint two windows").status_code, 303)
        self.assertEqual(snapshot(self.job)["items"], ["Deep clean", "Machine polish", "Tint two windows"])
        self.assertEqual(self.save("Deep clean\nTint two windows", "1").status_code, 303)
        self.assertEqual(self.save("Deep clean\nTint two windows", "1").status_code, 303)
        self.assertEqual(snapshot(self.job)["version"], 2)
        self.assertEqual(self.save("Conflicting scope", "1").status_code, 409)
        self.assertNotIn("Machine polish", self.client.get(self.path).get_data(as_text=True))
        self.assertIn("Original scope stays unchanged", self.client.get(self.path).get_data(as_text=True))
        self.assertEqual(read_work_record(self.job), original)
        change_work_status(self.job, "in_progress", 3)
        change_work_status(self.job, "completed", 4)
        self.assertEqual(self.save("Cannot change closed job", "2").status_code, 400)
        self.assertFalse(snapshot(self.job)["can_edit"])

    def test_access_validation_and_output_escaping(self):
        self.assertNotEqual(self.client.get(self.path).status_code, 200)
        self.login()
        self.assertEqual(self.client.get(f"/hq/work/{job_fixture('quote', 2)}/work-list").status_code, 404)
        self.assertEqual(self.save("No access", csrf="wrong").status_code, 403)
        self.assertEqual(self.save("x" * 181).status_code, 400)
        self.assertEqual(self.save("\n".join(str(i) for i in range(21))).status_code, 400)
        self.assertEqual(self.save("Review <front> glass").status_code, 303)
        view = self.client.get(self.path)
        self.assertEqual(view.headers["Cache-Control"], "no-store")
        self.assertIn(b"Review &lt;front&gt; glass", view.data)
