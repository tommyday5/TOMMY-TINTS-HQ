import os
import re
import tempfile
import unittest
from unittest.mock import patch

from app import app
from hq_auth import issue_session
from hq_auth_store import auth_db
from hq_native_work import native_work_record
from hq_sheets_live import SPREADSHEET_ID


class HistoryShortcuts(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        ctx = patch.dict(os.environ, HQ_DATA_DIR=tmp.name, HQ_SESSION_SECRET="history-test",
                         GOOGLE_CLIENT_ID="example", GOOGLE_CLIENT_SECRET="example",
                         HQ_ALLOWED_GOOGLE_EMAIL="owner@example.invalid")
        ctx.start()
        self.addCleanup(ctx.stop)
        self.client = app.test_client()
        with self.client.session_transaction() as session, auth_db() as db:
            session.update(hq_sid=issue_session(db, "owner"), csrf="csrf", google_sub="owner")

    def chat(self, message):
        response = self.client.post("/api/hq/assistant/chat", json={"message": message}, headers={"X-HQ-CSRF": "csrf"})
        self.assertEqual(response.status_code, 200, response.data)
        return response.get_json()

    def test_save_and_edit_using_review_forms(self):
        message = "Create a tint job for Example Motors on a Kia Sportage"
        with patch("app.openai_chat", side_effect=AssertionError):
            self.assertEqual(self.chat(message)["shortcut"], "Review new job")
            url = "/hq/work/assistant-review"
            self.assertEqual(self.client.post(url, data={"message": message}).status_code, 403)
            body = self.client.post(url, data=dict(message=message, csrf="csrf")).get_data(as_text=True)
            for text in ('value="Example Motors"', 'value="Kia"', 'value="Sportage"', 'value="Window Tinting" selected'):
                self.assertIn(text, body)
            operation = re.search('name="operation_id" value="([^"]+)', body)[1]
            data = dict(customer_name="Example Motors", phone="07700900001", make="Kia", model="Sportage",
                        kind="job", service="Window Tinting", customer_tier="trade", operation_id=operation, csrf="csrf")
            created = self.client.post("/hq/work/new", data=data)
            self.assertEqual(created.status_code, 303)
            job = re.search(r"/work/([0-9a-f]{32})/", created.location)[1]
            edit = "Change the notes on HQ-" + job + " to Rear windows only"
            self.assertEqual(self.chat(edit)["shortcut"], "Review job edit")
            body = self.client.post(url, data=dict(message=edit, csrf="csrf")).get_data(as_text=True)
            self.assertIn(">Rear windows only</textarea>", body)
            saved = self.client.post("/hq/work/" + job + "/edit", data=dict(
                csrf="csrf", revision="0", customer_tier="trade", service="Window Tinting", notes="Rear windows only"))
            self.assertEqual(saved.status_code, 303)
            self.assertEqual(native_work_record(job)["notes"], "Rear windows only")

    def test_complete_sheet_and_generic_question(self):
        data = [["Job ID", "Date", "Customer", "Vehicle/Reg", "Status", "Service 1"]] + [[] for _ in range(700)]
        data += [["J0001"], ["J0742", "", "Example Motors", "Kia", "Completed", "Window Tinting"]]
        payload = dict(spreadsheetId=SPREADSHEET_ID, valueRanges=[dict(range="Jobs!A4:AO1500", values=data)])
        with patch.dict(app.extensions, hq_sheets_connection=lambda: ("token", 9999999999)), \
                patch("hq_complete_jobs._oauth_batch", return_value=payload) as reader, \
                patch("hq_assistant_local.storage_ready", return_value=True):
            reply = self.chat("Can you check that the job cards are in the app and alright then that way they should be here")
            self.assertEqual(reply["history_query"], "")
            self.assertIn("J0742", reply["reply"])
            self.assertNotIn("J0001", reply["reply"])
            body = self.client.get("/hq/jobs/history?q=Kia").get_data(as_text=True)
            self.assertIn("J0742", body)
            reader.assert_called_once_with("token", ["'Jobs'!A4:AO"], job_details=True)
