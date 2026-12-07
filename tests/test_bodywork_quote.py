import os
import tempfile
import unittest
from unittest.mock import patch

from app import app
from hq_auth import issue_session
from hq_auth_store import auth_db
from hq_bodywork_quote import actual_hour_reference
from customer_request_store import connect


SERVICE = "Door Repair & Paint"


def job(ref, hours, status="Completed", services=None):
    return dict(job_id=ref, status=status, services=services or [SERVICE],
                worksheet=dict(actual_hours=hours), estimated_hours="1.00")


class BodyworkQuoteTests(unittest.TestCase):
    def test_reference_comparables_have_observed_time_and_unique_refs(self):
        rows = [job("J1", "4.12"), job("J2", "5.9", "Awaiting Payment"), job("J3", "7.1", "Paid"),
                job("J4", "80", "Booked"), job("J5", "9", services=[SERVICE, "Blending"]),
                job("J6", "80"), job("J7", None), job("J8", "NaN")]
        counts = {row["job_id"]: 1 for row in rows}
        counts["J6"] = 2
        result = actual_hour_reference({row["job_id"]: row for row in rows}, counts, SERVICE)
        self.assertEqual(result, dict(sample_count=3, median_hours=6.0, upper_hours=7.25))
        self.assertEqual(actual_hour_reference({"J1": rows[0]}, counts, SERVICE)["median_hours"], None)
        with self.assertRaises(ValueError):
            actual_hour_reference({}, None, SERVICE)

    def test_reference_rejects_duplicate_detailed_identity_even_with_unique_full_count(self):
        rows = {"a": job("J1", "4"), "b": job("J1", "9"),
                "c": job("J2", "5"), "d": job("J3", "6")}
        counts = {"J1": 1, "J2": 1, "J3": 1}
        self.assertEqual(actual_hour_reference(rows, counts, SERVICE),
                         dict(sample_count=2, median_hours=None, upper_hours=None))
        self.assertEqual(actual_hour_reference({"a": rows["a"]}, {"J1": True}, SERVICE)["sample_count"], 0)

    def test_authenticated_panel_history_and_prefill_do_not_create_work(self):
        with tempfile.TemporaryDirectory() as d, patch.dict(os.environ, HQ_DATA_DIR=d,
                HQ_SESSION_SECRET="test", GOOGLE_CLIENT_ID="test", GOOGLE_CLIENT_SECRET="test",
                HQ_ALLOWED_GOOGLE_EMAIL="owner@example.invalid"), app.app_context():
            c = app.test_client()
            self.assertEqual(c.get("/api/quote/bodywork-reference").status_code, 302)
            with c.session_transaction() as s, auth_db() as db:
                s.update(hq_sid=issue_session(db, "owner"), csrf="test", google_sub="owner")
            page = c.get("/?page=calculator")
            self.assertIn(b"Bodywork time &amp; paint scope", page.data)
            data = dict(intent="bodywork_prefill", customer_tier="trade", notes="Body-line repair; check & blend")
            self.assertEqual(c.post("/hq/work/new", data=data).status_code, 403)
            response = c.post("/hq/work/new", data={**data, "csrf": "test"})
            self.assertEqual(response.status_code, 200)
            self.assertIn(b"Body-line repair; check &amp; blend", response.data)
            self.assertIn(b'value="Bodywork &amp; Paint" selected', response.data)
            search = c.post("/hq/work/new", data={**data, "csrf": "test", "q": "test customer"})
            self.assertEqual(search.status_code, 200)
            self.assertIn(b"Body-line repair; check &amp; blend", search.data)
            with connect() as db:
                self.assertEqual(db.execute("SELECT COUNT(*) FROM hq_work_records").fetchone()[0], 0)
            with patch("app._google_connection", return_value=("mock-token", float("inf"))), patch(
                    "app.read_job_comparison_source", return_value=({"J1": job("J1", "4.12")}, {"J1": 1})):
                ref = c.get("/api/quote/bodywork-reference", query_string={"service": SERVICE})
                self.assertEqual(ref.status_code, 200)
                self.assertEqual(ref.json, dict(sample_count=1, median_hours=None, upper_hours=None,
                    source="worksheet_service_only", native_linked_review_candidates=0,
                    native_direct_saved_timer_candidates=0))
                self.assertIn("no-store", ref.headers["Cache-Control"])
