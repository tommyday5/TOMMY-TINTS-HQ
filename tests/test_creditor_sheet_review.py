import os
import tempfile
import unittest
from unittest.mock import patch

from app import app
from hq_auth import issue_session
from hq_auth_store import auth_db
from hq_creditor_sheet_review import RANGES, reconcile
from hq_sheets_live import SPREADSHEET_ID

URL = "/hq/finance/creditor-sheets-review"


def fixture():
    def row(status, scope, ref):
        return [status, "", "", "", "", scope, "Yes", ref, "", "Recorded date"]
    groups = [
        [["Creditor", "Balance"], ["Example Finch", "£100"], ["Example Finch", "£100"], [],
         ["Synthetic Other", "£100"], ["Missing Ref", ""]],
        [["Arrangement Status","","","","","Liability Scope","Include in Affordability?",
          "Account / Reference","Arrangement Notes","Last Confirmed"],
         row("Open", "Business", "DEBT1234"), row("Completed", "Business", "DEBT4321"), [],
         row("Open", "Personal", "ABCD9876"), row("Open", "", "")],
        [["Case ID", "Creditor / Claimant"], ["TEST-01", "Example Finch", "", "", "DEBT1234"]],
    ]
    return dict(spreadsheetId=SPREADSHEET_ID, valueRanges=[
        dict(range=address, majorDimension="ROWS", values=rows)
        for address, rows in zip(RANGES, groups)])


class CreditorSheetsReviewTest(unittest.TestCase):
    def test_review_retains_distinct_rows_and_matches_only_by_identity(self):
        record = dict(id="a"*32, creditor="Synthetic Other", scope="personal", reference="ABCD9876")
        rows, cases = reconcile(fixture(), [record], 1)
        self.assertEqual([i["row"] for i in rows], [5, 6, 8, 9])
        self.assertEqual([i["review"] for i in rows], ["Check overlaps before saving",
            "Reported completed — historical", "Exact HQ identity", "Confirm reference or liability"])
        self.assertEqual(rows[0]["support"], ["TEST-01"])
        self.assertEqual(rows[0]["native"], [])
        self.assertEqual(rows[2]["native"], [record])
        self.assertEqual(cases[0]["row"], 8)
        self.assertNotEqual(reconcile(fixture(), [record], 251)[0][2]["review"], "Exact HQ identity")

    def test_wrong_sheet_or_header_fails_closed(self):
        for key, value in (("range", "Wrong!A4:B1003"), ("values", [["Wrong", "Balance"]])):
            blob = fixture()
            blob["valueRanges"][0][key] = value
            with self.subTest(key=key), self.assertRaises(ValueError):
                reconcile(blob, [], 0)

    def test_private_route_requires_owner_and_explicit_refresh(self):
        with tempfile.TemporaryDirectory(dir=os.getcwd()) as folder, patch.dict(os.environ, {
            "HQ_DATA_DIR": folder, "HQ_SESSION_SECRET": "synthetic",
            "GOOGLE_CLIENT_ID": "synthetic", "GOOGLE_CLIENT_SECRET": "synthetic",
            "HQ_ALLOWED_GOOGLE_EMAIL": "owner@example.invalid",
        }), patch("hq_creditor_sheet_review._read", return_value=fixture()) as read:
            client = app.test_client()
            self.assertEqual(client.get(URL).status_code, 302)
            with client.session_transaction() as sess, auth_db() as db:
                sess.update(hq_sid=issue_session(db, "synthetic-owner"), csrf="test-csrf")
            self.assertEqual(client.get(URL).status_code, 200)
            self.assertEqual(client.post(URL, data={"csrf": "bad"}).status_code, 403)
            read.assert_not_called()
            result = client.post(URL, data={"csrf": "test-csrf"})
            self.assertEqual(result.status_code, 200)
            self.assertIn("no-store", result.headers["Cache-Control"])
            self.assertIn(b"TEST-01", result.data)
