import os
import re
import tempfile
import unittest
from unittest.mock import patch

from app import app
from hq_auth import issue_session
from hq_auth_store import auth_db
from hq_creditor_sheet_review import RANGES, reconcile, _transfer_form
from hq_creditor_cases import snapshot, save_case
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

    def test_casework_candidates_are_hints_not_new_debts(self):
        blob = fixture()
        blob["valueRanges"][2]["values"].extend([
            ["SYNTH-2", "Example Finch", "", "", "DIFFERENT999"],
            ["SYNTH-3", "Synthetic Agent", "", "", "CASE8888", "ABCD9876"],
            ["SYNTH-4", "Unknown Synthetic", "", "", "UNMATCHED555"],
        ])
        records = [
            dict(id="a"*32, creditor="Synthetic Other", scope="personal", reference="ABCD9876"),
            dict(id="b"*32, creditor="Example Finch", scope="business", reference="DIFFERENT999"),
        ]
        rows, cases = reconcile(blob, records, 250)
        self.assertEqual(len(rows), 4)
        self.assertEqual(len(cases), 4)
        self.assertEqual(cases[0]["native_candidates"][0]["reason"], "Name only — check separate accounts")
        self.assertEqual([c["row"] for c in cases[1]["commitment_candidates"]], [5, 6])
        self.assertEqual(cases[1]["native_candidates"][0]["reason"], "Reference overlap")
        self.assertEqual(cases[2]["native_candidates"][0]["record"]["id"], "a"*32)
        self.assertEqual(cases[2]["commitment_candidates"][0]["row"], 8)
        self.assertIn("not a verified identity", cases[2]["review"])
        self.assertEqual(cases[3]["native_candidates"], [])
        self.assertIn("records shown", cases[3]["review"])
        self.assertNotIn("transfer_eligible", cases[3])

    def test_short_reference_in_multi_reference_casework_blocks_transfer(self):
        blob = fixture()
        blob["valueRanges"][1]["values"][4][7] = "Q7"
        blob["valueRanges"][2]["values"].append(
            ["SYNTH-5", "Synthetic Agent", "", "", "CASE8888", "Q7"])
        rows, cases = reconcile(blob, [], 0)
        row = next(r for r in rows if r["row"] == 8)
        self.assertIn("SYNTH-5", row["support"])
        self.assertEqual(cases[-1]["commitment_candidates"][0]["reason"], "Reference overlap")
        with self.assertRaises(ValueError):
            _transfer_form(row, cases, 0, [])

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
                sess.update(hq_sid=issue_session(db, "synthetic-owner"), google_sub="synthetic-owner", csrf="test-csrf")
            self.assertEqual(client.get(URL).status_code, 200)
            self.assertEqual(client.post(URL, data={"csrf": "bad"}).status_code, 403)
            read.assert_not_called()
            result = client.post(URL, data={"csrf": "test-csrf"})
            self.assertEqual(result.status_code, 200)
            self.assertIn("no-store", result.headers["Cache-Control"])
            self.assertIn(b"TEST-01", result.data)
            self.assertIn(b"Possible commitment rows:", result.data)
            self.assertIn(b"not a verified identity", result.data)
            self.assertEqual(snapshot()[1], 0)

    def test_reviewed_transfer_stale_source_and_replay(self):
        with tempfile.TemporaryDirectory(dir=os.getcwd()) as folder, patch.dict(os.environ, {
            "HQ_DATA_DIR": folder, "HQ_SESSION_SECRET": "synthetic",
            "GOOGLE_CLIENT_ID": "synthetic", "GOOGLE_CLIENT_SECRET": "synthetic",
            "HQ_ALLOWED_GOOGLE_EMAIL": "owner@example.invalid",
        }), patch("hq_creditor_sheet_review._read", return_value=fixture()) as read:
            client = app.test_client()
            self.assertEqual(client.post(URL, data={"action": "preview", "row": "8"}).status_code, 302)
            with client.session_transaction() as sess, auth_db() as db:
                sess.update(hq_sid=issue_session(db, "synthetic-owner"), google_sub="synthetic-owner", csrf="test-csrf")
            base = {"csrf": "test-csrf", "action": "preview"}
            for row in ("5", "6", "9"):
                self.assertEqual(client.post(URL, data=dict(base, row=row)).status_code, 409)
            def preview():
                response = client.post(URL, data=dict(base, row="8"))
                self.assertEqual(response.status_code, 200)
                self.assertIn(b"Confirm and save case", response.data)
                self.assertIn(b"Sheet listed amount: ", response.data)
                self.assertEqual(snapshot()[1], 0)
                return dict(csrf="test-csrf", action="confirm", row="8", confirm="yes", **{
                    key: re.search(rb'name="' + key.encode() + rb'" value="([^"]+)"', response.data).group(1).decode()
                    for key in ("transfer_id", "signature")})
            form = preview()
            closed = fixture()
            closed["valueRanges"][1]["values"][4][0] = "Arrangement completed"
            read.return_value = closed
            self.assertEqual(client.post(URL, data=form).status_code, 409)
            self.assertEqual(client.post(URL, data=dict(base, row="8")).status_code, 409)
            read.return_value = fixture()
            self.assertEqual(client.post(URL, data=dict(form, confirm="")).status_code, 409)
            self.assertEqual(client.post(URL, data=dict(form, signature="0"*64)).status_code, 409)
            changed = fixture()
            changed["valueRanges"][0]["values"][4][1] = "£200"
            read.return_value = changed
            self.assertEqual(client.post(URL, data=form).status_code, 409)
            self.assertEqual(snapshot()[1], 0)
            read.return_value = fixture()
            self.assertEqual(client.post(URL, data=form).status_code, 303)
            self.assertEqual(client.post(URL, data=form).status_code, 303)
            records, count, selected, events, _ = snapshot(form["transfer_id"])
            self.assertEqual(count, 1)
            self.assertEqual(len(events), 1)
            self.assertEqual(selected["scope"], "personal")
            self.assertEqual(selected["reference"], "ABCD9876")
            self.assertEqual(selected["inclusion"], "unknown")
            self.assertIsNone(selected["claimed_balance"])
            self.assertIn("£100", selected["notes"])
            self.assertIn("Recorded date", selected["notes"])
            self.assertEqual(client.post(URL, data=dict(base, row="8")).status_code, 409)

    def test_new_overlap_blocks_confirm_and_atomic_guard(self):
        with tempfile.TemporaryDirectory(dir=os.getcwd()) as folder, patch.dict(os.environ, {
            "HQ_DATA_DIR": folder, "HQ_SESSION_SECRET": "synthetic",
            "GOOGLE_CLIENT_ID": "synthetic", "GOOGLE_CLIENT_SECRET": "synthetic",
            "HQ_ALLOWED_GOOGLE_EMAIL": "owner@example.invalid",
        }), patch("hq_creditor_sheet_review._read", return_value=fixture()):
            client = app.test_client()
            with client.session_transaction() as sess, auth_db() as db:
                sess.update(hq_sid=issue_session(db, "synthetic-owner"), google_sub="synthetic-owner", csrf="test-csrf")
            response = client.post(URL, data={"csrf":"test-csrf","action":"preview","row":"8"})
            self.assertEqual(response.status_code, 200)
            form = dict(csrf="test-csrf", action="confirm", row="8", confirm="yes", **{
                key: re.search(rb'name="' + key.encode() + rb'" value="([^"]+)"', response.data).group(1).decode()
                for key in ("transfer_id", "signature")})
            other = dict(creditor="Another synthetic claimant", reference="ABCD-9876",
                         scope="personal", status="unreviewed", inclusion="unknown")
            with app.app_context():
                save_case("a"*32, "b"*32, 0, other, "synthetic-owner")
            self.assertEqual(client.post(URL, data=form).status_code, 409)
            with app.app_context(), self.assertRaises(ValueError):
                save_case("c"*32, "d"*32, 0, dict(other, creditor="Synthetic Other", reference="ABCD9876"),
                          "synthetic-owner", sheet_transfer=True)
            self.assertEqual(snapshot()[1], 1)
