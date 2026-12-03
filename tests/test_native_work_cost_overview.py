"""Synthetic same-transaction owner costing and public /book isolation tests."""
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
from hq_core_records import change_work_status, read_work_record, set_draft_financials
from hq_native_work import create_native_work
from hq_work_time import append_work_time, void_work_time
from hq_work_materials import append_work_material, void_work_material
from hq_work_cost_overview import cost_overview_snapshot

ROOT = Path(__file__).resolve().parents[1]


class NativeWorkCostOverviewTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory(dir=ROOT)
        self.addCleanup(self.directory.cleanup)
        env = patch.dict(os.environ, {
            "HQ_DATA_DIR": self.directory.name,
            "HQ_SESSION_SECRET": "synthetic-overview-secret",
            "GOOGLE_CLIENT_ID": "synthetic",
            "GOOGLE_CLIENT_SECRET": "synthetic",
            "HQ_ALLOWED_GOOGLE_EMAIL": "owner@example.invalid",
        })
        env.start()
        self.addCleanup(env.stop)
        self.client = app.test_client()
        with app.app_context():
            self.work_id = create_native_work({
                "operation_id": uuid.uuid4().hex, "customer_id": "", "vehicle_id": "",
                "customer_name": "Synthetic review customer", "email": "review@example.invalid",
                "phone": "07700 900099", "make": "Hyundai", "model": "i30",
                "model_year": "2022", "registration": "RX22 AAA", "kind": "job",
                "service": "Bodywork & Paint", "customer_tier": "retail",
                "notes": "Synthetic case", "preferred_date": "", "preferred_time": "",
            })
        self.url = "/hq/work/" + self.work_id + "/costs"

    def login(self):
        with self.client.session_transaction() as sess, auth_db() as db:
            sess.update(hq_sid=issue_session(db, "cost-owner"),
                        csrf="overview-csrf", google_sub="cost-owner")

    def approve(self):
        set_draft_financials(self.work_id, 35000, 5000, expected_revision=0)
        change_work_status(self.work_id, "ready_for_review", expected_revision=1)
        change_work_status(self.work_id, "approved", expected_revision=2)

    def time(self, revision, rate, minutes="120"):
        with app.app_context():
            return append_work_time(self.work_id, {
                "operation_id": uuid.uuid4().hex, "minutes": minutes,
                "stage": "repair", "hourly_cost_pence": rate, "note": "private"},
                revision, "cost-owner")

    def material(self, revision, cost):
        with app.app_context():
            return append_work_material(self.work_id, {
                "operation_id": uuid.uuid4().hex, "material_name": "Octoral primer",
                "quantity": "300", "unit": "ml", "actual_cost_pence": cost,
                "source_note": "private"}, revision, "cost-owner")

    def test_missing_costs_do_not_become_zero_or_imply_profit(self):
        with app.app_context():
            before = cost_overview_snapshot(self.work_id)
            self.assertEqual(before["labour_entry_count"], 0)
            self.assertEqual(before["material_entry_count"], 0)
            self.assertIsNone(before["recorded_labour_material_total_pence"])
            self.assertIsNone(before["partial_known_subtotal_pence"])
            self.assertIsNone(before["approved_sale_price"])
        self.login()
        page = self.client.get(self.url)
        self.assertEqual(page.status_code, 200)
        self.assertEqual(page.headers["Cache-Control"], "no-store")
        self.assertIn(b"Not determinable", page.data)
        self.assertNotIn(b"Final profit: ", page.data)
        self.assertIn(b"/time", page.data)
        self.assertIn(b"/materials", page.data)
        self.assertIn(b"Open private review PDF", page.data)
        self.assertIn(b"Download private review PDF", page.data)
        self.assertEqual(self.client.post(self.url).status_code, 405)

    def test_mobile_review_connects_known_shortfall_to_the_job_editors(self):
        set_draft_financials(self.work_id, 3500, 0, expected_revision=0)
        change_work_status(self.work_id, "ready_for_review", expected_revision=1)
        change_work_status(self.work_id, "approved", expected_revision=2)
        self.time(3, "7000", "39")
        self.material(4, "664")
        self.login()
        page = self.client.get(self.url)
        self.assertEqual(page.status_code, 200)
        for copy in ("£52.14", "£17.14", "£43.63", "not assumed to be £0",
                     "No customer hourly rate saved", "before labour and expenses",
                     "Saved actual time is still counted"):
            self.assertIn(copy.encode(), page.data)
        job = "/hq/work/" + self.work_id
        for anchor in ("actual-time-costs", "customerCostExplanation", "recorded-cost-allocations", "private-cost-pdf"):
            self.assertIn(f'href="#{anchor}"'.encode(), page.data)
            self.assertIn(f'id="{anchor}"'.encode(), page.data)
        for editor in ("/time", "/materials", "/labour-breakdown", "/expenses", "/price-resolution"):
            self.assertIn((job + editor).encode(), page.data)
            self.assertEqual(self.client.get(job + editor).status_code, 200)
        self.assertNotIn("£61.89".encode(), page.data)
        rate = self.client.post(job + "/labour-breakdown", data={
            "rate": "85.00", "csrf": "overview-csrf", "operation": uuid.uuid4().hex,
            "revision": "5",
        })
        self.assertEqual(rate.status_code, 303)
        rate_result = self.client.get(rate.location)
        self.assertIn((self.url + "#customerCostExplanation").encode(), rate_result.data)
        materials_result = self.client.get(job + "/materials?saved=1")
        self.assertIn((self.url + "#actual-time-costs").encode(), materials_result.data)
        updated = self.client.get(self.url)
        self.assertIn("£61.89".encode(), updated.data)
        self.assertIn("£17.14".encode(), updated.data)
        self.assertNotIn(b"No customer hourly rate saved", updated.data)
        expense = self.client.post(job + "/expenses", data={
            "csrf": "overview-csrf", "revision": "6", "operation_id": uuid.uuid4().hex,
            "expense_type": "other", "description": "Synthetic job delivery",
            "allocated_cost_pounds": "4.13",
        })
        self.assertEqual(expense.status_code, 303)
        with app.app_context(), connect() as db:
            entry_id = db.execute("SELECT entry_id FROM hq_work_expense_entries WHERE work_id=?",
                                  (self.work_id,)).fetchone()[0]
        expense_result = self.client.get(expense.location)
        evidence_url = "/hq/finance/job-expense-evidence?expense_id=" + entry_id
        self.assertIn((self.url + "#actual-time-costs").encode(), expense_result.data)
        self.assertIn(evidence_url.encode(), expense_result.data)
        evidence = self.client.get(evidence_url)
        self.assertEqual(evidence.status_code, 200)
        self.assertIn(f'name="expense" list="expenses" value="{entry_id}"'.encode(), evidence.data)
        self.assertIn(b"No link is saved until you review", evidence.data)
        self.assertIn((job + "/expenses").encode(), evidence.data)
        self.assertEqual(self.client.get("/hq/finance/job-expense-evidence?expense_id=" + "f" * 32).status_code, 404)
        with app.app_context(), connect() as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM finance_job_expense_links").fetchone()[0], 0)
        final = self.client.get(self.url)
        self.assertIn("£56.27".encode(), final.data)
        self.assertIn("£-21.27".encode(), final.data)
        self.assertNotIn("£17.14".encode(), final.data)
        self.assertNotIn(b"Additional expenses not recorded", final.data)
        with app.app_context():
            self.assertEqual(read_work_record(self.work_id)["price_pence"], 3500)

    def test_extra_price_dispute_is_private_revisioned_and_not_an_invoice_or_payment(self):
        self.login()
        job = "/hq/work/" + self.work_id
        route = job + "/price-resolution"
        form = dict(csrf="overview-csrf", intent="extra", operation=uuid.uuid4().hex,
                    extra_revision="0", work_revision="3", extra_state="disputed",
                    extra_amount="17.14", paid_amount="35.00",
                    extra_basis="Private evidence: owner discussed optional additional scope.",
                    confirm_extra="yes")
        self.assertEqual(self.client.post(route, data=form).status_code, 409)
        set_draft_financials(self.work_id, 3500, 0, expected_revision=0)
        change_work_status(self.work_id, "ready_for_review", expected_revision=1)
        change_work_status(self.work_id, "approved", expected_revision=2)
        self.assertEqual(app.test_client().post(route, data=form).status_code, 302)
        self.assertEqual(self.client.post(route, data=dict(form, csrf="bad")).status_code, 403)
        self.assertEqual(self.client.post(route, data=dict(form, confirm_extra="")).status_code, 409)
        self.assertEqual(self.client.post(route, data=dict(form, extra_amount="0")).status_code, 409)
        self.assertEqual(self.client.post(route, data=form).status_code, 303)
        self.assertEqual(self.client.post(route, data=form).status_code, 303)
        self.assertEqual(self.client.post(route, data=dict(form, operation=uuid.uuid4().hex)).status_code, 409)
        summary = self.client.get(self.url).get_data(as_text=True)
        self.assertIn("Extra charge disputed: £17.14", summary)
        self.assertIn("This note does not change the approved price.", summary)
        self.assertNotIn("owner discussed optional", summary)
        private = self.client.get(route)
        for label in (b"Recorded approved price at review", b"Extra amount requested",
                      b"Payment you reported", b"owner discussed optional"):
            self.assertIn(label, private.data)
        self.assertNotIn(b"17.14", self.client.get(job + "/labour-breakdown").data)
        self.assertNotIn(b"owner discussed optional", self.client.get(job + "/labour-breakdown").data)
        with app.app_context(), connect() as db:
            self.assertEqual(read_work_record(self.work_id)["price_pence"], 3500)
            self.assertEqual(read_work_record(self.work_id)["revision"], 3)
            row = db.execute("SELECT COUNT(*), agreed_pence, extra_pence, paid_reported_pence FROM hq_job_extra_reviews").fetchone()
            self.assertEqual(tuple(row), (1, 3500, 1714, 3500))
            self.assertIsNone(db.execute("SELECT name FROM sqlite_master WHERE name='hq_receivable_allocations'").fetchone())
        close = dict(form, extra_state="closed", extra_revision="1", operation=uuid.uuid4().hex)
        self.assertEqual(self.client.post(route, data=close).status_code, 303)
        self.assertNotIn(b"Extra charge disputed:", self.client.get(self.url).data)
        self.assertIn(b"Earlier extra charge notes", self.client.get(route).data)

    def test_known_totals_missing_rate_reversal_and_single_source_revision(self):
        self.approve()
        self.time(3, "", "60")
        self.material(4, "861")
        with app.app_context():
            partial = cost_overview_snapshot(self.work_id)
            self.assertEqual(partial["revision"], 5)
            self.assertEqual(partial["labour_unknown_count"], 1)
            self.assertEqual(partial["partial_known_subtotal_pence"], 861)
            self.assertIsNone(partial["recorded_labour_material_total_pence"])
            self.assertIsNone(partial["total_job_cost_pence"])
        self.login()
        self.assertIn(b"Incomplete", self.client.get(self.url).data)
        with app.app_context():
            with connect() as db:
                entry_id = db.execute(
                    "SELECT entry_id FROM hq_work_time_entries WHERE work_id=?",
                    (self.work_id,)).fetchone()[0]
            void_work_time(self.work_id, entry_id, 5, "cost-owner")
        self.time(6, "1800", "120")
        with app.app_context():
            complete = cost_overview_snapshot(self.work_id)
            self.assertEqual(complete["labour_recorded_total_pence"], 3600)
            self.assertEqual(complete["material_recorded_total_pence"], 861)
            self.assertEqual(complete["recorded_labour_material_total_pence"], 4461)
            self.assertEqual(complete["approved_sale_price"], 35000)
            self.assertIsNone(complete["final_profit_pence"])
            self.assertFalse(complete["payment_verified"])
            self.assertEqual(read_work_record(self.work_id)["deposit_pence"], 5000)
        page = self.client.get(self.url)
        self.assertIn(b"44.61", page.data)
        self.assertIn(b"350.00", page.data)
        self.assertIn(b"prevent double counting", page.data)
        self.assertIn(b"recorded labour and material entries only", page.data)
        self.assertIn(b"Record / reverse materials", page.data)
        self.assertEqual(self.client.get("/hq/work/" + self.work_id + "/edit").status_code, 200)

    def test_explicit_zero_and_voided_entries_without_fabricated_completeness(self):
        self.approve()
        self.time(3, "0")
        material_id = self.material(4, "0")
        with app.app_context():
            snap = cost_overview_snapshot(self.work_id)
            self.assertEqual(snap["recorded_labour_material_total_pence"], 0)
            self.assertIsNone(snap["total_job_cost_pence"])
            void_work_material(self.work_id, material_id, 5, "cost-owner")
            absent = cost_overview_snapshot(self.work_id)
            self.assertEqual(absent["labour_recorded_total_pence"], 0)
            self.assertIsNone(absent["material_recorded_total_pence"])
            self.assertIsNone(absent["recorded_labour_material_total_pence"])
            self.assertEqual(absent["partial_known_subtotal_pence"], 0)

    def test_saved_timer_revises_the_same_card_and_overview_once(self):
        from hq_work_timer import snapshot, transition
        from hq_work_expenses import append_work_expense

        self.approve()
        self.login()
        with app.app_context(), patch("hq_work_timer.now", return_value=100000) as clock:
            with connect() as db:
                db.execute("""INSERT OR REPLACE INTO hq_native_workshop_plans
                    (work_id,planned_minutes,planned_sale_rate_pence) VALUES(?,60,7000)""",
                    (self.work_id,))
            transition(self.work_id, "start", -1, uuid.uuid4().hex, allowance="60")
            timer = snapshot(self.work_id)["id"]
            transition(self.work_id, "allowance", 0, uuid.uuid4().hex, timer, allowance="90")
            clock.return_value += 90 * 60
            transition(self.work_id, "finish", 1, uuid.uuid4().hex, timer)
            pending = cost_overview_snapshot(self.work_id)["actual_time_costs"]
            self.assertEqual((pending["open_timer_state"], pending["saved_minutes"]), ("review", None))
            self.assertEqual((pending["expected_source"], pending["expected_minutes"]), ("Workshop plan", 60))
            self.assertEqual(pending["timer_allowance_minutes"], 90)
            payload = dict(operation_id=timer, minutes="90", stage="repair", hourly_cost_pence="1500")
            append_work_time(self.work_id, payload, 3, "cost-owner")
            append_work_time(self.work_id, payload, 3, "cost-owner")
            self.material(4, "250")
            append_work_expense(self.work_id, dict(operation_id=uuid.uuid4().hex, expense_type="overhead",
                description="Booth", allocated_cost_pence="500", source_note="Test meter"), 5, "cost-owner")
            actual = cost_overview_snapshot(self.work_id)["actual_time_costs"]
            self.assertEqual((actual["open_timer_state"], actual["saved_minutes"], actual["variance_minutes"]),
                             (None, 90, 30))
            self.assertEqual((actual["timer_allowance_minutes"], actual["variance_against_timer_minutes"]), (90, 0))
            self.assertEqual((actual["labour_cost_pence"], actual["overrun_labour_cost_pence"],
                              actual["labour_sale_value_pence"], actual["overrun_sale_value_pence"]),
                             (2250, 750, 10500, 3500))
            self.assertEqual((actual["approved_price_pence"], actual["recorded_cost_pence"],
                              actual["recorded_contribution_pence"], actual["recorded_margin_percent"]),
                             (35000, 3000, 32000, "91.43"))
        api = self.client.get("/api/hq/work-records/" + self.work_id + "/costing")
        self.assertEqual(api.status_code, 200)
        self.assertFalse(api.json["costing_saved"])
        self.assertEqual(api.json["actual_time_costs"], actual)
        page = self.client.get(self.url).get_data(as_text=True)
        for item in ("0h 30m over", "£22.50", "£7.50", "£35.00", "£350.00", "timer allowance reached", "Private · Internal costs"):
            self.assertIn(item, page)

    def test_timer_only_estimate_is_used_without_a_saved_job_plan(self):
        from hq_work_timer import transition

        self.approve()
        with app.app_context():
            transition(self.work_id, "start", -1, uuid.uuid4().hex, allowance="45")
            actual = cost_overview_snapshot(self.work_id)["actual_time_costs"]
            self.assertEqual((actual["expected_source"], actual["expected_minutes"], actual["timer_allowance_minutes"]),
                             ("Timer allowance", 45, 45))
            self.assertIsNone(actual["variance_minutes"])

    def test_missing_and_mixed_cost_rates_keep_verified_hours_without_guessing_cost(self):
        self.approve()
        self.login()
        with app.app_context():
            with connect() as db:
                db.execute("""INSERT OR REPLACE INTO hq_native_workshop_plans
                    (work_id,planned_minutes,planned_sale_rate_pence) VALUES(?,30,8500)""",
                    (self.work_id,))
            first = self.time(3, "", "30")
            self.time(4, "1800", "60")
            actual = cost_overview_snapshot(self.work_id)["actual_time_costs"]
            self.assertEqual((actual["expected_source"], actual["variance_minutes"], actual["missing_rate_count"]),
                             ("Workshop plan", 60, 1))
            self.assertEqual(actual["known_labour_cost_pence"], 1800)
            self.assertIsNone(actual["labour_cost_pence"])
            self.assertIsNone(actual["overrun_labour_cost_pence"])
            self.assertIsNone(actual["recorded_margin_percent"])
            self.assertIn(b"rates=missing#saved-time-entries", self.client.get(self.url).data)
            void_work_time(self.work_id, first, 5, "cost-owner")
            self.time(6, "2400", "30")
            actual = cost_overview_snapshot(self.work_id)["actual_time_costs"]
            self.assertEqual((actual["saved_minutes"], actual["labour_cost_pence"]), (90, 3000))
            self.assertIsNone(actual["overrun_labour_cost_pence"])
            self.assertEqual(actual["overrun_sale_value_pence"], 8500)

    def test_missing_rate_action_respects_existing_time_edit_rules(self):
        self.approve()
        self.time(3, "")
        self.login()
        self.assertIn(b"Add missing rates", self.client.get(self.url).data)
        change_work_status(self.work_id, "in_progress", expected_revision=4)
        change_work_status(self.work_id, "completed", expected_revision=5)
        result = self.client.get("/api/hq/work-records/" + self.work_id + "/costing")
        self.assertFalse(result.json["actual_time_costs"]["can_edit_time"])
        page = self.client.get(self.url)
        self.assertIn(b"View saved time entries", page.data)
        self.assertNotIn(b"Add missing rates", page.data)

    def test_private_records_and_validation(self):
        self.assertEqual(self.client.get(self.url).status_code, 302)
        public_page = self.client.get("/book")
        self.assertIn(public_page.status_code, (200, 302))  # Existing public entry may redirect.
        self.assertNotIn(b"Synthetic review customer", public_page.data)
        self.assertEqual(self.client.get("/hq/work/" + uuid.uuid4().hex + "/costs").status_code, 302)
        self.login()
        self.assertEqual(self.client.get("/hq/work/" + uuid.uuid4().hex + "/costs").status_code, 404)
        self.assertEqual(self.client.get("/hq/work/not-valid/costs").status_code, 404)
        self.assertEqual(self.client.get(self.url).status_code, 200)

    def test_public_quote_to_canonical_job_costs_remain_private(self):
        with patch.dict(os.environ, {"HQ_PUBLIC_REQUESTS_ENABLED": "true"}):
            posted = self.client.post("/api/public/customer-request", json={
                "kind": "quote", "name": "Synthetic public quote",
                "email": "customer-cost@example.invalid", "phone": "07700 900998",
                "service": "Window Tinting", "make": "Ford", "model": "Focus",
                "year": "2020", "registration": "TP20 ABC",
                "notes": "Synthetic public request", "privacy_acknowledged": True,
            })
        self.assertEqual(posted.status_code, 201, posted.json)
        self.assertFalse(posted.json["confirmed_booking"])
        self.login()
        ref = posted.json["reference"]
        headers = {"X-HQ-CSRF": "overview-csrf"}
        draft = self.client.post("/api/hq/customer-requests/" + ref + "/draft",
                                 json={"draft_type": "quote"}, headers=headers)
        self.assertEqual(draft.status_code, 201, draft.json)
        converted = self.client.post("/api/hq/customer-requests/" + ref + "/work-record",
                                     json={}, headers=headers)
        self.assertEqual(converted.status_code, 201, converted.json)
        linked = converted.json["id"]
        set_draft_financials(linked, 15000, 0, expected_revision=0)
        change_work_status(linked, "ready_for_review", expected_revision=1)
        change_work_status(linked, "approved", expected_revision=2)
        with app.app_context():
            result = cost_overview_snapshot(linked)
            self.assertEqual(result["id"], linked)
            self.assertEqual(result["source_request_id"], ref)
            self.assertEqual(result["labour_entry_count"], 0)
            self.assertIsNone(result["final_profit_pence"])
        self.assertEqual(self.client.get("/hq/work/" + linked + "/costs").status_code, 200)
        visitor = app.test_client()
        self.assertEqual(visitor.get("/hq/work/" + linked + "/costs").status_code, 302)
        self.assertNotIn(b"cost-overview", visitor.get("/book").data)
        self.assertEqual(self.client.get("/hq/work/" + linked + "/progress").status_code, 200)
