import os
import tempfile
import unittest
from unittest.mock import patch

from app import app
from hq_auth import issue_session
from hq_auth_store import auth_db


class WorkbookCashPlanTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        config = patch.dict(os.environ, HQ_DATA_DIR=directory.name, HQ_SESSION_SECRET="test",
                            GOOGLE_CLIENT_ID="test", GOOGLE_CLIENT_SECRET="test",
                            HQ_ALLOWED_GOOGLE_EMAIL="owner@example.invalid")
        config.start()
        self.addCleanup(config.stop)
        self.client = app.test_client()
        with self.client.session_transaction() as session, auth_db() as db:
            session.update(hq_sid=issue_session(db, "owner"), google_sub="owner", csrf="test")

    def view(self, source):
        with patch("hq_finance_live_source.get_source", return_value=source) as read:
            response = self.client.get("/hq/finance/visual?period=custom&start=2020-01-01&end=2020-01-31")
        self.assertEqual(response.status_code, 200)
        self.assertIn("no-store", response.headers["Cache-Control"])
        read.assert_called_once_with(force=False)
        return response.get_data(as_text=True)

    def panel(self, source):
        return self.view(source).split('id="cash-plan"', 1)[1].split('<h3>Selected-period', 1)[0]

    def source(self):
        stamp = "2026-07-01T11:02:00+00:00"
        return {"refreshed": stamp, "entries": [], "jobs": [],
                "statuses": {key: {"state": "current", "refreshed": stamp, "error": None}
                             for key in ("monzo", "finance", "jobs", "labels")},
                "finance": {
            "refreshed_at": "2026-07-01T11:01:00+00:00", "bank_data_date": "2026-06-29", "stale": False,
            "metrics": [{"key": "gap", "pence": 0}, {"key": "receipts", "pence": 250000},
                        {"key": "forecast", "pence": -10001}, {"key": "target", "pence": 600000},
                        {"key": "deposits", "pence": 6575}, {"key": "daily", "pence": 700, "status": "missing or formula error"}]}}

    def test_current_workbook_numbers_remain_separate_from_selected_history(self):
        panel = self.panel(self.source())
        for label, value in (("Cash shortfall", "£0.00"), ("Cash to collect per day", "Unavailable"),
                             ("Expected receipts", "£2,500.00"), ("Core commitments", "Unavailable"),
                             ("Forecast closing cash", "−£100.01"), ("Monthly revenue target", "£6,000.00"),
                             ("Daily sales target", "Unavailable"), ("Deposits to collect", "£65.75")):
            self.assertRegex(panel, label + r"</dt><dd[^>]*>" + value.replace(".", r"\.") + "</dd>")
        self.assertIn("01 Jul 2026 at 12:01 BST", panel)
        self.assertIn("Bank data through 2026-06-29", panel)
        self.assertIn('href="/hq/finance/sheets"', panel)
        self.assertNotIn("out of date", panel)

    def test_stale_retained_figures_and_missing_source_are_labelled(self):
        source = self.source()
        source["error"] = "Jobs unavailable."
        source["statuses"]["jobs"]["state"] = "stale"
        self.assertNotIn("may be out of date", self.panel(source))
        source["statuses"]["finance"]["state"] = "stale"
        self.assertIn("may be out of date", self.panel(source))
        source["statuses"]["finance"]["state"] = "current"
        source["finance"]["stale"] = True
        self.assertIn("may be out of date", self.panel(source))
        empty = self.panel({"statuses": {key: {"state": "unavailable", "error": "Refresh unavailable.", "refreshed": None}
                                        for key in ("monzo", "finance", "jobs", "labels")}})
        self.assertIn("Review Sheets connection", empty)
        self.assertNotIn("Forecast closing cash", empty)


    def test_unavailable_movement_source_keeps_plan_and_omits_bank_flow_figures(self):
        source = self.source()
        source["statuses"]["monzo"] = {"state": "unavailable", "error": "Monzo export could not be read.",
                                      "refreshed": None}
        source.pop("entries")
        html = self.view(source)
        connected = html.split("<h2>Workbook and Monzo feed</h2>", 1)[1].split("Reported balance &amp;", 1)[0]
        self.assertIn("Monzo export is unavailable", connected)
        self.assertNotIn("<h3>Money in</h3>", connected)
        self.assertIn("−£100.01", connected)
        self.assertIn("Jobs sheet read", connected)
