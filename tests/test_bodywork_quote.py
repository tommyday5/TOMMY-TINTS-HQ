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

    def test_draft_search_retains_exact_selected_customer_vehicle_without_save(self):
        from hq_native_work import create_native_work, native_work_record
        with tempfile.TemporaryDirectory() as d, patch.dict(os.environ, HQ_DATA_DIR=d,
                HQ_SESSION_SECRET="test", GOOGLE_CLIENT_ID="test", GOOGLE_CLIENT_SECRET="test",
                HQ_ALLOWED_GOOGLE_EMAIL="owner@example.invalid"), app.app_context():
            c = app.test_client()
            with c.session_transaction() as s, auth_db() as db:
                s.update(hq_sid=issue_session(db, "owner"), csrf="test", google_sub="owner")
            original = native_work_record(create_native_work(dict(
                operation_id="1" * 32, kind="quote", service="Bodywork & Paint", customer_tier="trade",
                customer_name="Synthetic customer", email="synthetic@example.invalid",
                make="Synthetic", model="Test", registration="AB22 AAA", notes="Original")))
            data = dict(intent="bodywork_search", bodywork_draft="1", csrf="test", operation_id="2" * 32,
                        kind="job", service="Bodywork & Paint", customer_tier="trade",
                        customer_id=original["customer_id"], vehicle_id=original["vehicle_id"],
                        notes="Unsaved revised scope", q="does not match")
            response = c.post("/hq/work/new", data=data)
            self.assertEqual(response.status_code, 200)
            for key in ("customer_id", "vehicle_id"):
                self.assertIn(('value="' + original[key] + '" selected').encode(), response.data)
            self.assertIn(b"Unsaved revised scope", response.data)
            self.assertEqual(c.post("/hq/work/new", data={**data, "vehicle_id": "3" * 32}).status_code, 404)
            with connect() as db:
                self.assertEqual(db.execute("SELECT COUNT(*) FROM hq_work_records").fetchone()[0], 1)
            self.assertEqual(native_work_record(original["id"])["notes"], "Original")
            self.assertIn(b'value="job" selected', response.data)
            self.assertIn(b'name="intent" value="bodywork_save"', response.data)
            # An omitted submitter cannot turn search or a keyboard event into a save.
            implicit = {key: value for key, value in data.items() if key != "intent"}
            self.assertEqual(c.post("/hq/work/new", data=implicit).status_code, 400)
            invalid = c.post("/hq/work/new", data={**data, "intent": "bodywork_save", "service": ""})
            self.assertEqual(invalid.status_code, 400)
            self.assertIn(b'name="bodywork_draft" value="1"', invalid.data)
            self.assertIn(b'value="bodywork_search"', invalid.data)
            with connect() as db:
                self.assertEqual(db.execute("SELECT COUNT(*) FROM hq_work_records").fetchone()[0], 1)
            saved = c.post("/hq/work/new", data={**data, "intent": "bodywork_save"})
            self.assertEqual(saved.status_code, 303)
            record_id = saved.location.split("?")[0].split("/")[-2]
            record = native_work_record(record_id)
            self.assertEqual((record["kind"], record["status"], record["customer_id"], record["vehicle_id"]),
                             ("job", "draft", original["customer_id"], original["vehicle_id"]))
            self.assertEqual(record["notes"], "Unsaved revised scope")
            self.assertEqual(record["customer_tier"], "trade")
            self.assertIn(b"Unsaved revised scope", c.get(saved.location).data)
            retry = c.post("/hq/work/new", data={**data, "intent": "bodywork_save"})
            self.assertEqual(retry.status_code, 303)
            self.assertEqual(retry.location, saved.location)
            with connect() as db:
                self.assertEqual(db.execute("SELECT COUNT(*) FROM hq_work_records").fetchone()[0], 2)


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
            self.assertIn(b'form="nativeWorkForm" name="intent" value="bodywork_search" formnovalidate', response.data)
            operation = "a" * 32
            edited = dict(intent="bodywork_search", csrf="test", operation_id=operation,
                          kind="quote", service="Bodywork & Paint", customer_tier="retail",
                          notes="Revised panel only; no blend", customer_name="Synthetic unfinished",
                          email="partial", make="Synthetic", model_unknown="yes",
                          preferred_date="2026-12-09", q="no matching customer")
            searched = c.post("/hq/work/new", data=edited)
            self.assertEqual(searched.status_code, 200)
            self.assertIn(b"Revised panel only; no blend", searched.data)
            self.assertIn(b'value="retail" selected', searched.data)
            self.assertIn(b'value="Synthetic unfinished"', searched.data)
            self.assertIn(b'value="partial"', searched.data)
            self.assertIn(b'value="2026-12-09"', searched.data)
            self.assertIn(('name="operation_id" value="' + operation + '"').encode(), searched.data)
            self.assertEqual(c.post("/hq/work/new", data={**edited, "csrf": "wrong"}).status_code, 403)
            self.assertEqual(c.post("/hq/work/new", data={**edited, "customer_id": "b" * 32}).status_code, 404)
            self.assertEqual(c.post("/hq/work/new", data={**edited, "operation_id": "invalid"}).status_code, 400)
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


    def test_private_range_evidence_survives_prefill_search_save_and_customer_documents(self):
        for stale in (False, True):
            with self.subTest(stale=stale):
                self._check_private_range_handoff(stale)

    def _check_private_range_handoff(self, stale):
        import io
        import re
        from pypdf import PdfReader
        from hq_native_work import create_native_work, native_work_record
        notes = ("Panel-only repair; no adjacent panels blended.\n\n"
                 "Internal planning estimate — Reviewed stage total: 4.75 hours. "
                 "Panel repair and preparation: 4.75h.\n\n"
                 "Private owner-entered planning bounds (panel): 4.00–5.00h. "
                 "Panel repair and preparation: 4.00–5.00h (earlier midpoint 4.50h); chosen 4.75h; "
                 "Extra time allowance: 0.00–0.00h; chosen 0.00h. "
                 "Earlier midpoint hours were editable planning suggestions, not recommendations or approved hours. "
                 "Historical calculator snapshot; recheck scope or tier changes.\n\n"
                 "Private owner-entered proposed selling amount: £350.00. VAT basis not recorded; "
                 "verify scope, pending stages and pricing at price review. Not saved as a price or approved.")
        if stale:
            notes = notes.replace(" (earlier midpoint 4.50h)", "").replace(
                "Earlier midpoint hours were editable planning suggestions, not recommendations or approved hours.",
                "Earlier midpoint origin invalidated by changed planning context; current hours are not attributed to it.")
        origin_phrase = b"origin invalidated" if stale else b"earlier midpoint 4.50h"
        with tempfile.TemporaryDirectory() as d, patch.dict(os.environ, HQ_DATA_DIR=d,
                HQ_SESSION_SECRET="test", GOOGLE_CLIENT_ID="test", GOOGLE_CLIENT_SECRET="test",
                HQ_ALLOWED_GOOGLE_EMAIL="owner@example.invalid"), app.app_context():
            c = app.test_client()
            with c.session_transaction() as s, auth_db() as db:
                s.update(hq_sid=issue_session(db, "owner"), csrf="test", google_sub="owner")
            original = native_work_record(create_native_work(dict(
                operation_id="1" * 32, kind="job", service="Bodywork & Paint", customer_tier="trade",
                customer_name="Synthetic customer", email="synthetic@example.invalid",
                make="Synthetic", model="Test", registration="AB22 AAA", notes="Original")))
            prefill = c.post("/hq/work/new", data=dict(intent="bodywork_prefill",
                csrf="test", customer_tier="trade", notes=notes))
            self.assertEqual(prefill.status_code, 200)
            self.assertIn(origin_phrase, prefill.data)
            self.assertIn(b"Historical calculator snapshot", prefill.data)
            operation = re.search(rb'name="operation_id" value="([^"]+)"', prefill.data)[1].decode()
            data = dict(intent="bodywork_search", bodywork_draft="1", csrf="test", operation_id=operation,
                        kind="quote", service="Bodywork & Paint", customer_tier="trade",
                        customer_id=original["customer_id"], vehicle_id=original["vehicle_id"],
                        notes=notes, q="no match")
            found = c.post("/hq/work/new", data=data)
            self.assertEqual(found.status_code, 200)
            for key in ("customer_id", "vehicle_id"):
                self.assertIn(('value="' + original[key] + '" selected').encode(), found.data)
            for phrase in (origin_phrase, b"chosen 4.75h", b"Extra time allowance", b"Historical calculator snapshot",
                           "proposed selling amount: £350.00".encode()):
                self.assertIn(phrase, found.data)
            with connect() as db:
                self.assertEqual(db.execute("SELECT COUNT(*) FROM hq_work_records").fetchone()[0], 1)
            saved = c.post("/hq/work/new", data={**data, "intent": "bodywork_save"})
            self.assertEqual(saved.status_code, 303)
            work_id = saved.location.split("?")[0].split("/")[-2]
            record = native_work_record(work_id)
            self.assertEqual(record["notes"], notes)
            self.assertEqual(record["status"], "draft")
            self.assertIn(origin_phrase, c.get(saved.location).data)
            if stale:
                self.assertNotIn("earlier midpoint 4.50h", record["notes"])
            self.assertEqual(c.post("/hq/work/new", data={**data, "intent": "bodywork_save"}).location,
                             saved.location)
            with connect() as db:
                self.assertEqual(db.execute("SELECT COUNT(*) FROM hq_work_records").fetchone()[0], 2)
                price = db.execute("SELECT price_pence FROM hq_work_records WHERE id=?", (work_id,)).fetchone()[0]
                self.assertIn(price, (None, 0))
            # Check the actual single-job customer-facing HTML and PDF, not just a serializer.
            path = "/hq/work/" + work_id + "/labour-breakdown"
            private = ("planning bounds", "earlier midpoint", "chosen 4.75h", "Extra time allowance",
                       "Historical calculator snapshot", "origin invalidated",
                       "Private owner-entered proposed selling amount", "VAT basis not recorded", "350.00")
            view = c.get(path)
            self.assertEqual(view.status_code, 200)
            for phrase in private:
                self.assertNotIn(phrase, view.get_data(as_text=True))
            document = c.get(path + "?format=preview")
            self.assertEqual(document.status_code, 200)
            extracted = " ".join(page.extract_text() or "" for page in PdfReader(io.BytesIO(document.data)).pages)
            for phrase in private:
                self.assertNotIn(phrase, extracted)
            with connect() as db:
                self.assertEqual(db.execute("SELECT price_pence FROM hq_work_records WHERE id=?", (work_id,)).fetchone()[0], price)
            self.assertEqual(native_work_record(work_id)["notes"], notes)

            # Grouped customer PDF uses jobs rather than quotes. Create a separate
            # disposable job draft via the same explicit owner save route.
            job_saved = c.post("/hq/work/new", data={**data, "kind": "job",
                "operation_id": "f" * 32, "intent": "bodywork_save"})
            self.assertEqual(job_saved.status_code, 303)
            job_id = job_saved.location.split("?")[0].split("/")[-2]
            job_record = native_work_record(job_id)
            self.assertEqual(job_record["notes"], notes)
            grouped = c.post("/hq/jobs/breakdown", data={"csrf": "test", "jobs": job_id})
            self.assertEqual(grouped.status_code, 200)
            for phrase in private:
                self.assertNotIn(phrase, grouped.get_data(as_text=True))
            preview = c.post("/hq/jobs/breakdown", data={"csrf": "test", "jobs": job_id,
                "action": "preview_file"})
            self.assertEqual(preview.status_code, 303)
            pdf = c.get(preview.location)
            self.assertEqual(pdf.status_code, 200)
            extracted = " ".join(page.extract_text() or "" for page in PdfReader(io.BytesIO(pdf.data)).pages)
            for phrase in private:
                self.assertNotIn(phrase, extracted)
            self.assertEqual(native_work_record(job_id), job_record)
