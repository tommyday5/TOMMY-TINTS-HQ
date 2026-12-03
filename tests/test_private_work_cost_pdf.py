"""Exercise the exact mobile review link and its private same-tab/download variants."""
import os
import re
import tempfile
import unittest
import uuid
from pathlib import Path
from unittest.mock import patch

from app import app
from hq_auth import issue_session
from hq_auth_store import auth_db
from hq_native_work import create_native_work
from hq_work_cost_pdf import _ledger_amount

ROOT = Path(__file__).resolve().parents[1]


class PrivateWorkCostPdfTests(unittest.TestCase):
    def setUp(self):
        root = tempfile.TemporaryDirectory(dir=ROOT)
        self.addCleanup(root.cleanup)
        environment = patch.dict(os.environ, HQ_DATA_DIR=root.name,
                                 HQ_SESSION_SECRET="test-private-cost", GOOGLE_CLIENT_ID="test",
                                 GOOGLE_CLIENT_SECRET="test", HQ_ALLOWED_GOOGLE_EMAIL="owner@example.invalid")
        environment.start()
        self.addCleanup(environment.stop)
        self.client = app.test_client()
        with app.app_context():
            self.work_id = create_native_work({
                "operation_id": uuid.uuid4().hex, "customer_name": "Synthetic RV & <Test>",
                "email": "synthetic@example.invalid", "make": "Toyota", "model": "Corolla",
                "registration": "TT22 HQX", "kind": "job", "service": "Bodywork & Paint",
                "customer_tier": "trade", "notes": "not for document",
            })
        self.page = f"/hq/work/{self.work_id}/costs"

    def login(self):
        with self.client.session_transaction() as session, auth_db() as database:
            session.update(hq_sid=issue_session(database, "pdf-owner"), csrf="test", google_sub="pdf-owner")

    def test_private_review_print_does_not_navigate_to_raw_pdf(self):
        self.login()
        html = self.client.get(self.page).get_data(as_text=True)
        self.assertNotIn("window.print", html)
        self.assertIn('data-hq-print hidden>Print private review', html)
        self.assertNotIn('Open private review PDF', html)
        open_url = self.page + ".pdf"
        save_url = re.search(r'href="([^"]+)"[^>]*>Download private review PDF', html)[1]
        for url, disposition in ((open_url, "inline"), (save_url, "attachment")):
            with self.subTest(disposition=disposition):
                response = self.client.get(url)
                self.assertEqual(response.status_code, 200)
                self.assertEqual(response.mimetype, "application/pdf")
                self.assertIn(disposition, response.headers["Content-Disposition"])
                self.assertIn("tommy-tints-private-cost-review.pdf", response.headers["Content-Disposition"])
                self.assertEqual(response.headers["Cache-Control"], "private, no-store")
                self.assertEqual(response.headers["Referrer-Policy"], "no-referrer")
                self.assertTrue(response.get_data().startswith(b"%PDF-"))

    def test_owner_auth_and_missing_record_are_fail_closed(self):
        path = self.page + ".pdf"
        self.assertEqual(self.client.get(path).status_code, 302)
        self.login()
        self.assertEqual(self.client.get("/hq/work/not-a-work-id/costs.pdf").status_code, 404)
        self.assertEqual(self.client.get(f"/hq/work/{uuid.uuid4().hex}/costs.pdf").status_code, 404)
        self.assertEqual(self.client.post(path).status_code, 405)

    def test_amount_labels_never_treat_absence_as_zero(self):
        self.assertEqual(_ledger_amount({"expense_recorded_total_pence": None,
                                        "expense_known_pence": None, "expense_entry_count": 0}, "expense"),
                         "Not recorded")
        self.assertEqual(_ledger_amount({"expense_recorded_total_pence": None,
                                        "expense_known_pence": 5044, "expense_entry_count": 3}, "expense"),
                         "£50.44 known only")
        self.assertEqual(_ledger_amount({"expense_recorded_total_pence": 0,
                                        "expense_known_pence": 0, "expense_entry_count": 1}, "expense"),
                         "£0.00")
