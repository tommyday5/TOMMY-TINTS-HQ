"""Synthetic end-to-end tests for private, durable HQ native work."""
import os
import re
import tempfile
import unittest
import uuid
from concurrent.futures import ThreadPoolExecutor
from html import unescape
from pathlib import Path
from urllib.parse import parse_qs, urlsplit
from unittest.mock import patch

from app import app
from customer_request_store import connect
from hq_auth import issue_session
from hq_auth_store import auth_db
from hq_core_records import (change_work_status, list_work_records,
                             read_work_record, set_draft_financials)
from hq_job_sync import status as sheet_sync_status
from hq_native_work import (StaleWorkRecordError, create_native_work,
                            native_work_record, update_native_work)


ROOT = Path(__file__).resolve().parents[1]


class NativeWorkTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(dir=ROOT)
        self.addCleanup(self.tmp.cleanup)
        env = patch.dict(os.environ, {
            "HQ_DATA_DIR": self.tmp.name, "HQ_SESSION_SECRET": "native-test-secret",
            "GOOGLE_CLIENT_ID": "synthetic", "GOOGLE_CLIENT_SECRET": "synthetic",
            "HQ_ALLOWED_GOOGLE_EMAIL": "owner@example.invalid",
        })
        env.start()
        self.addCleanup(env.stop)
        self.client = app.test_client()
        self.payload = {
            "operation_id": uuid.uuid4().hex, "customer_id": "",
            "vehicle_id": "", "customer_name": "Synthetic Customer",
            "email": "owner-test@example.invalid", "phone": "07700 900001",
            "make": "Hyundai", "model": "i30", "model_year": "2022",
            "registration": "AB22 AAA", "kind": "quote",
            "service": "Bodywork & Paint", "customer_tier": "retail",
            "notes": "Synthetic bonnet repaint", "preferred_date": "",
            "preferred_time": "",
        }

    def test_job_directory_creation_prefill_and_return_after_save(self):
        self.login()
        with app.app_context():
            original = native_work_record(create_native_work(dict(self.payload, kind="job")))
        customer, vehicle = original["customer_id"], original["vehicle_id"]

        def from_group(query):
            response = self.client.get("/hq/jobs", query_string=query)
            self.assertEqual(response.status_code, 200)
            target = unescape(re.search(r'class="jobs-btn jobs-primary" href="([^"]+)"',
                                        response.get_data(as_text=True))[1])
            return target, parse_qs(urlsplit(target).query)

        for group, key in (("customer", customer), ("vehicle", vehicle), ("status", "draft"), ("customer", "")):
            target, args = from_group({"group_by": group, "selected": key})
            self.assertEqual(args["kind"], ["job"])
            self.assertEqual(args.get("customer_id"), [customer] if key and group != "status" else None)
            self.assertEqual(args.get("vehicle_id"), [vehicle] if group == "vehicle" else None)
            self.assertEqual(self.client.get(target).status_code, 200)

        origin = dict(group_by="vehicle", selected=vehicle, q="AB22", status="draft", from_page="2")
        target, args = from_group(origin)
        back = args["return_to"][0]
        self.assertEqual(parse_qs(urlsplit(back).query), {k: [v] for k, v in origin.items()})
        form = self.client.get(target).get_data(as_text=True)
        self.assertIn('value="job" selected', form)
        self.assertIn(f'value="{customer}" selected', form)
        self.assertIn(f'data-customer="{customer}" value="{vehicle}" selected', form)
        self.assertIn(f'href="{back}">← Back to grouped jobs', unescape(form))

        form_tag = re.search(r'<form\b[^>]*\bid="nativeWorkForm"[^>]*>', form)
        self.assertIsNotNone(form_tag)
        action = re.search(r'\baction="([^"]+)"', form_tag.group())
        self.assertIsNotNone(action)
        submit = unescape(action[1])
        operation = re.search(r'name="operation_id" value="([^"]+)"', form)[1]
        data = dict(operation_id=operation, csrf="test-csrf", kind="job", customer_id=customer,
                    vehicle_id=vehicle, customer_tier="retail", service="Bodywork & Paint")
        invalid = self.client.post(submit, data=dict(data, service=""))
        self.assertEqual(invalid.status_code, 400)
        self.assertIn(f'href="{back}">← Back to grouped jobs', unescape(invalid.get_data(as_text=True)))

        saved = self.client.post(submit, data=data)
        self.assertEqual(saved.status_code, 303)
        self.assertEqual(parse_qs(urlsplit(saved.location).query)["return_to"], [back])
        record = native_work_record(urlsplit(saved.location).path.split("/")[-2])
        self.assertEqual((record["kind"], record["customer_id"], record["vehicle_id"]),
                         ("job", customer, vehicle))
        edit = self.client.get(saved.location)
        self.assertEqual(edit.status_code, 200)
        self.assertIn(f'href="{back}">← Back to grouped jobs', unescape(edit.get_data(as_text=True)))

    def test_job_receipt_navigation_is_exact_private_and_read_only(self):
        from hq_receivables import save as save_invoice
        self.login()
        with app.app_context():
            job = native_work_record(create_native_work(dict(self.payload, kind="job")))
            other = native_work_record(create_native_work(dict(
                operation_id=uuid.uuid4().hex, kind="job",
                customer_id=job["customer_id"], vehicle_id=job["vehicle_id"],
                customer_tier="retail", service="Bodywork & Paint",
                notes="Separate synthetic work on the same vehicle")))
        # Follow the finance suite's isolated persistent-storage fixture.
        with patch("hq_receivables.storage_ready", return_value=True):
            for record, ref in ((job, "SYN-JOB-INVOICE"), (other, "SYN-OTHER-INVOICE")):
                self.assertEqual(save_invoice(dict(id=uuid.uuid4().hex, operation_id=uuid.uuid4().hex,
                    customer_id=record["customer_id"], work_id=record["id"], revision=0,
                    invoice_ref=ref, issue_date="2026-12-01", due_date="2026-12-10",
                    amount_pence=35000, status="issued", memo="", archived=False)), 1)
        work = job["id"]
        edit = "/hq/work/" + work + "/edit"
        costs = "/hq/work/" + work + "/costs"
        target = "/hq/finance/work-receipt-coverage?work=" + work
        before = native_work_record(work)
        with patch("hq_provider_receipts.storage_ready", return_value=True), \
                patch("requests.get") as provider_get, patch("requests.post") as provider_post:
            for url in (edit, costs):
                self.assertEqual(app.test_client().get(url).status_code, 302)
                page = self.client.get(url)
                self.assertEqual(page.status_code, 200)
                self.assertIn(('href="' + target + '"').encode(), page.data)
            self.assertEqual(app.test_client().get(target).status_code, 302)
            page = self.client.get(target)
            self.assertEqual(page.status_code, 200)
            self.assertEqual(page.headers["Cache-Control"], "no-store")
            self.assertIn(b"SYN-JOB-INVOICE", page.data)
            self.assertNotIn(b"SYN-OTHER-INVOICE", page.data)
            self.assertIn(b"Eligible point-in-time Square receipts: Unknown", page.data)
            for url in (edit, costs):
                self.assertIn(('href="' + url + '"').encode(), page.data)
            provider_get.assert_not_called()
            provider_post.assert_not_called()
        self.assertEqual(native_work_record(work), before)
        with connect() as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM hq_receivables").fetchone()[0], 2)
            self.assertEqual(db.execute("SELECT COUNT(*) FROM hq_receivable_allocations").fetchone()[0], 0)

    def test_photo_handoff_native_baseline_keeps_same_customer_jobs_separate(self):
        """Existing authenticated routes only; photo review binding is a later gate."""
        from hq_receivables import save as save_invoice
        from hq_work_cost_overview import cost_overview_snapshot
        from hq_work_cost_pdf import render
        self.login()
        door_response = self.post(dict(self.payload, kind="job", customer_tier="trade",
                                       notes="Synthetic door repair"))
        self.assertEqual(door_response.status_code, 303)
        door_id = door_response.headers["Location"].split("/")[3]
        door = native_work_record(door_id)
        bonnet_response = self.post(dict(operation_id=uuid.uuid4().hex, kind="job",
            customer_id=door["customer_id"], vehicle_id=door["vehicle_id"],
            customer_tier="trade", service="Bodywork & Paint",
            notes="Synthetic bonnet repaint; paint reaction and welding unreviewed"))
        self.assertEqual(bonnet_response.status_code, 303)
        bonnet_id = bonnet_response.headers["Location"].split("/")[3]
        self.assertNotEqual(door_id, bonnet_id)
        bonnet = native_work_record(bonnet_id)
        self.assertEqual(door["customer_id"], bonnet["customer_id"])
        self.assertEqual(door["vehicle_id"], bonnet["vehicle_id"])

        def submit(work_id, action, revision, **fields):
            return self.client.post("/hq/work/" + work_id + "/review",
                data=dict(csrf="test-csrf", action=action, revision=str(revision), **fields))

        for action, revision, fields in (
            ("plan", 0, dict(planned_minutes="180", planned_material="21", planned_sale_rate="70")),
            ("amounts", 1, dict(price="275", deposit="0")),
            ("review", 2, {}),
            ("approve", 3, dict(confirm="yes")),
        ):
            self.assertEqual(submit(door_id, action, revision, **fields).status_code, 303)
        self.assertEqual(submit(bonnet_id, "plan", 0, planned_minutes="240",
            planned_material="32", planned_sale_rate="70").status_code, 303)
        self.assertEqual(submit(bonnet_id, "approve", 1, confirm="yes").status_code, 400)
        self.assertEqual(submit(bonnet_id, "review", 1).status_code, 400)

        cost_overview_snapshot(door_id)
        with connect() as db:
            db.execute("""INSERT INTO hq_work_time_entries
                (entry_id,work_id,operation_id,payload_fingerprint,minutes,stage,note,
                 hourly_cost_pence,actor_fingerprint,created_at) VALUES (?,?,?,?,?,?,?,?,?,?)""",
                (uuid.uuid4().hex, door_id, uuid.uuid4().hex, "fixture", 195, "repair", "",
                 2400, "fixture", "2026-12-01T12:00:00Z"))
            db.execute("""INSERT INTO hq_work_material_entries
                (entry_id,work_id,operation_id,payload_fingerprint,material_name,quantity_milli,
                 unit,actual_cost_pence,source_note,actor_fingerprint,created_at)
                 VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
                (uuid.uuid4().hex, door_id, uuid.uuid4().hex, "fixture", "Synthetic door abrasive",
                 1000, "each", 175, "", "fixture", "2026-12-01T12:00:00Z"))
        with patch("hq_receivables.storage_ready", return_value=True):
            self.assertEqual(save_invoice(dict(id=uuid.uuid4().hex, operation_id=uuid.uuid4().hex,
                customer_id=door["customer_id"], work_id=door_id, revision=0,
                invoice_ref="SYN-DOOR-ONLY", issue_date="2026-12-01", due_date="2026-12-10",
                amount_pence=27500, status="issued", memo="", archived=False)), 1)

        before = {w: native_work_record(w) for w in (door_id, bonnet_id)}
        d, b = cost_overview_snapshot(door_id), cost_overview_snapshot(bonnet_id)
        self.assertEqual((d["labour_minutes"], d["material_known_pence"],
                          d["approved_sale_price"]), (195, 175, 27500))
        self.assertEqual(b["status"], "draft")
        self.assertEqual(b["workshop_plan_comparison"]["pricing_basis_pence"], 31200)
        self.assertEqual((b["labour_minutes"], b["material_entry_count"],
                          b["expense_entry_count"]), (0, 0, 0))
        self.assertIsNone(b["material_known_pence"])
        self.assertIsNone(b["price_pence"])
        self.assertIsNone(b["approved_sale_price"])
        self.assertIsNone(b["original_labour_review"])
        self.assertIsNone(b["final_profit_pence"])
        self.assertFalse(b["payment_verified"])
        self.assertFalse(d["payment_verified"])

        # Check actual private PDF renderer inputs on alternating authenticated routes.
        with patch("hq_work_cost_pdf.render", wraps=render) as renderer, \
                patch("hq_provider_receipts.storage_ready", return_value=True), \
                patch("requests.get") as provider_get, patch("requests.post") as provider_post:
            for work_id, expected in ((door_id, d), (bonnet_id, b), (door_id, d)):
                pdf_url = "/hq/work/" + work_id + "/costs.pdf"
                self.assertEqual(app.test_client().get(pdf_url).status_code, 302)
                pdf = self.client.get(pdf_url)
                self.assertEqual(pdf.status_code, 200)
                self.assertEqual(pdf.mimetype, "application/pdf")
                self.assertEqual(pdf.headers["Cache-Control"], "private, no-store")
                self.assertEqual(renderer.call_args.args[0], expected)
                receipt_url = "/hq/finance/work-receipt-coverage?work=" + work_id
                page = self.client.get(receipt_url)
                self.assertEqual(page.status_code, 200)
                self.assertEqual(b"SYN-DOOR-ONLY" in page.data, work_id == door_id)
            provider_get.assert_not_called()
            provider_post.assert_not_called()
        for work_id, original in before.items():
            self.assertEqual(native_work_record(work_id), original)
        with connect() as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM hq_receivable_allocations").fetchone()[0], 0)

    def test_job_receipt_coverage_separates_reported_payment_methods(self):
        from hq_receivables import save as save_invoice
        from hq_receivable_payments import save as save_allocation
        self.login()
        with app.app_context():
            job = native_work_record(create_native_work(dict(self.payload, kind="job")))
        invoice = uuid.uuid4().hex
        with patch("hq_receivables.storage_ready", return_value=True):
            save_invoice(dict(id=invoice, operation_id=uuid.uuid4().hex,
                customer_id=job["customer_id"], work_id=job["id"], revision=0,
                invoice_ref="SYN-SPLIT-METHODS", issue_date="2026-12-01", due_date="2026-12-10",
                amount_pence=35000, status="issued", memo="", archived=False))
        def allocation(method, amount):
            return dict(id=uuid.uuid4().hex, invoice_id=invoice, operation_id=uuid.uuid4().hex,
                        revision=0, amount_pence=amount, received_on="2026-12-02",
                        method=method, evidence_ref="", memo="", status="reported")
        rows = [allocation("bank_reported", 12000), allocation("card_reported", 10000),
                allocation("cash_reported", 5000), allocation("cash_reported", 2000),
                allocation("other_reported", 1000)]
        with patch("hq_receivable_payments.storage_ready", return_value=True):
            for row in rows:
                self.assertEqual(save_allocation(row), 1)
            self.assertEqual(save_allocation(dict(rows[3], revision=1,
                operation_id=uuid.uuid4().hex, status="reversed")), 2)
        target = "/hq/finance/work-receipt-coverage?work=" + job["id"]
        exact = "/hq/finance/provider-confirmed-receipts?allocation=" + rows[0]["id"]
        with patch("hq_provider_receipts.storage_ready", return_value=True), \
                patch("requests.get") as provider_get, patch("requests.post") as provider_post:
            for url in (target, exact):
                self.assertEqual(app.test_client().get(url).status_code, 302)
                page = self.client.get(url)
                self.assertEqual(page.status_code, 200)
                self.assertEqual(page.headers["Cache-Control"], "no-store")
                for expected in ("Bank transfer: £120.00 (1 active records)",
                                 "Card: £100.00 (1 active records)",
                                 "Cash: £50.00 (1 active records)",
                                 "Other: £10.00 (1 active records)",
                                 "Active owner-reported allocations: £280.00",
                                 "Eligible point-in-time Square receipts: Unknown"):
                    self.assertIn(expected, page.get_data(as_text=True))
            self.assertIn("Invoice less owner-reported allocations: £70.00",
                          self.client.get(target).get_data(as_text=True))
            provider_get.assert_not_called()
            provider_post.assert_not_called()
        with connect() as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM hq_receivable_allocations").fetchone()[0], 5)
            self.assertEqual(db.execute("SELECT COUNT(*) FROM hq_receivable_allocation_events").fetchone()[0], 6)

    def test_job_vehicle_prefill_requires_exact_customer_and_internal_return(self):
        self.login()
        with app.app_context():
            first = native_work_record(create_native_work(self.payload))
            other = dict(self.payload, operation_id=uuid.uuid4().hex, email="second@example.invalid", phone="", registration="OTHER")
            second = native_work_record(create_native_work(other))
        for customer, vehicle in ((first["customer_id"], "bad"),
                                  (first["customer_id"], uuid.uuid4().hex),
                                  (second["customer_id"], first["vehicle_id"]),
                                  ("", first["vehicle_id"])):
            with self.subTest(customer=customer, vehicle=vehicle):
                resp = self.client.get("/hq/work/new", query_string=dict(customer_id=customer, vehicle_id=vehicle))
                self.assertEqual(resp.status_code, 404)
        for target in ("https://example.invalid/", "//example.invalid", "/hq/jobs/other", "/hq/jobs-extra"):
            form = self.client.get("/hq/work/new", query_string={"return_to": target})
            self.assertEqual(form.status_code, 200)
            self.assertNotIn(b"Back to grouped jobs", form.data)
            self.assertIn(b"Back to HQ job cards", form.data)

    def login(self):
        with self.client.session_transaction() as sess, auth_db() as db:
            sess.update(hq_sid=issue_session(db, "test-owner"), csrf="test-csrf",
                        google_sub="test-owner")

    def post(self, payload=None):
        return self.client.post("/hq/work/new", data={
            **(self.payload if payload is None else payload), "csrf": "test-csrf"})

    def test_owner_can_create_save_reload_and_edit_real_native_draft_schema(self):
        self.assertEqual(self.client.get("/hq/work/new").status_code, 302)
        self.assertEqual(self.post().status_code, 302)
        self.login()
        page = self.client.get("/hq/work/new")
        self.assertEqual(page.status_code, 200)
        self.assertEqual(page.headers["Cache-Control"], "no-store")
        self.assertIn(b"Save new HQ record", page.data)
        self.assertEqual(self.client.post("/hq/work/new", data=self.payload).status_code, 403)

        created = self.post()
        self.assertEqual(created.status_code, 303, created.get_data(as_text=True))
        self.assertIn("/hq/work/", created.headers["Location"])
        work_id = created.headers["Location"].split("/")[3]
        self.assertEqual(len(work_id), 32)
        saved = self.client.get(created.headers["Location"])
        self.assertEqual(saved.status_code, 200)
        self.assertIn(b"record created and saved", saved.data)
        self.assertIn(b"Synthetic bonnet repaint", saved.data)
        self.assertEqual(saved.headers["Cache-Control"], "no-store")
        row = read_work_record(work_id)
        self.assertEqual(row["source_request_id"], "HQ-" + work_id)
        self.assertEqual((row["name"], row["registration"], row["kind"]),
                         ("Synthetic Customer", "AB22 AAA", "quote"))
        self.assertEqual(native_work_record(work_id)["customer_tier"], "retail")
        self.assertEqual(sheet_sync_status(work_id)["state"], "not_linked")
        with connect() as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM hq_native_work_operations").fetchone()[0], 1)
            self.assertEqual(db.execute("SELECT COUNT(*) FROM hq_native_work_events").fetchone()[0], 1)

        # Save and re-open using a separate HTTP request and SQLite connection.
        edited = self.client.post("/hq/work/" + work_id + "/edit", data={
            "csrf": "test-csrf", "revision": "0", "service": "Window Tinting",
            "customer_tier": "trade", "notes": "Synthetic rear tint",
            "preferred_date": "2026-12-01", "preferred_time": "10:30"})
        self.assertEqual(edited.status_code, 303)
        updated = native_work_record(work_id)
        self.assertEqual((updated["service"], updated["customer_tier"], updated["revision"]),
                         ("Window Tinting", "trade", 1))
        self.assertIn(b"Synthetic rear tint", self.client.get(edited.headers["Location"]).data)
        with connect() as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM hq_work_audit").fetchone()[0], 1)
            self.assertEqual(db.execute("SELECT COUNT(*) FROM hq_native_work_events").fetchone()[0], 2)
            audit = db.execute("SELECT before_value,after_value FROM hq_work_audit").fetchone()
            self.assertNotIn("Synthetic", audit["before_value"] + audit["after_value"])
        self.assertEqual(sheet_sync_status(work_id)["state"], "not_linked")

        stale = self.client.post("/hq/work/" + work_id + "/edit", data={
            "csrf": "test-csrf", "revision": "0", "service": "Wheel Refurbishment",
            "customer_tier": "retail", "notes": "Old form",
            "preferred_date": "", "preferred_time": ""})
        self.assertEqual(stale.status_code, 409)
        self.assertEqual(native_work_record(work_id)["revision"], 1)
        replay = self.client.post("/hq/work/" + work_id + "/edit", data={
            "csrf": "test-csrf", "revision": "0", "service": "Window Tinting",
            "customer_tier": "trade", "notes": "Synthetic rear tint",
            "preferred_date": "2026-12-01", "preferred_time": "10:30"})
        self.assertEqual(replay.status_code, 303)
        self.assertEqual(native_work_record(work_id)["revision"], 1)

        set_draft_financials(work_id, 25000, 5000, expected_revision=1)
        change_work_status(work_id, "ready_for_review", expected_revision=2)
        change_work_status(work_id, "approved", expected_revision=3)
        self.assertEqual(read_work_record(work_id)["kind"], "job")
        self.assertEqual(native_work_record(work_id)["customer_tier"], "trade")
        self.assertEqual(self.client.post("/hq/work/" + work_id + "/edit", data={
            "csrf": "test-csrf", "revision": "4", "service": "Vehicle Wrapping",
            "customer_tier": "trade", "notes": "Should fail",
            "preferred_date": "", "preferred_time": ""}).status_code, 400)
        self.assertEqual(sheet_sync_status(work_id)["state"], "not_linked")

    def test_idempotent_creation_duplicate_detection_and_no_partial_writes(self):
        self.login()
        first = self.post()
        self.assertEqual(first.status_code, 303)
        self.assertEqual(self.post().headers["Location"], first.headers["Location"])
        with connect() as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM hq_work_records").fetchone()[0], 1)
            self.assertEqual(db.execute("SELECT COUNT(*) FROM hq_customers").fetchone()[0], 1)
            self.assertEqual(db.execute("SELECT COUNT(*) FROM hq_vehicles").fetchone()[0], 1)
        altered = self.post({**self.payload, "notes": "Different job with reused operation ID"})
        self.assertEqual(altered.status_code, 409)
        duplicate = self.post({**self.payload, "operation_id": uuid.uuid4().hex,
                               "email": "OWNER-TEST@example.invalid"})
        self.assertEqual(duplicate.status_code, 400)
        self.assertIn(b"already in HQ", duplicate.data)
        with connect() as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM hq_work_records").fetchone()[0], 1)
            self.assertEqual(db.execute("SELECT COUNT(*) FROM hq_customers").fetchone()[0], 1)

    def test_existing_customer_vehicle_reuse_and_cross_customer_vehicle_protection(self):
        self.login()
        first = self.post()
        self.assertEqual(first.status_code, 303)
        row = list_work_records()[0]
        vehicle_id = native_work_record(row["id"])["vehicle_id"]
        chosen = {**self.payload, "operation_id": uuid.uuid4().hex,
                  "customer_id": row["customer_id"], "vehicle_id": vehicle_id,
                  "customer_name": "", "email": "", "phone": "",
                  "make": "", "model": "", "model_year": "", "registration": "",
                  "kind": "job", "customer_tier": "maintenance"}
        self.assertEqual(self.post(chosen).status_code, 303)
        with connect() as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM hq_customers").fetchone()[0], 1)
            self.assertEqual(db.execute("SELECT COUNT(*) FROM hq_vehicles").fetchone()[0], 1)
        self.assertEqual(len(list_work_records()), 2)
        self.assertEqual(list_work_records()[0]["customer_id"], row["customer_id"])
        self.assertEqual(self.post({**chosen, "operation_id": uuid.uuid4().hex,
                    "customer_id": uuid.uuid4().hex}).status_code, 400)
        other = self.post({**chosen, "operation_id": uuid.uuid4().hex,
                    "vehicle_id": "", "make": "BMW", "model": "3 Series"})
        self.assertEqual(other.status_code, 303)
        with connect() as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM hq_vehicles").fetchone()[0], 2)

    def test_timer_draft_entry_and_same_customer_registration_collision(self):
        self.assertEqual(self.client.get("/hq/work/new?kind=job").status_code, 302)
        self.login()
        first = self.post()
        self.assertEqual(first.status_code, 303)
        row = list_work_records()[0]
        vehicle_id = native_work_record(row["id"])["vehicle_id"]
        page = self.client.get("/hq/work/new?kind=job&q=Synthetic")
        self.assertEqual(page.status_code, 200)
        self.assertIn(b'<option value="job" selected>', page.data)
        self.assertIn(b'name="kind" value="job"', page.data)
        self.assertEqual(self.client.get("/hq/work/new?kind=invalid").status_code, 400)
        chosen = {**self.payload, "operation_id": uuid.uuid4().hex,
                  "customer_id": row["customer_id"], "vehicle_id": "",
                  "customer_name": "", "email": "", "phone": "",
                  "kind": "job", "registration": "ab22aaa"}
        duplicate = self.post(chosen)
        self.assertEqual(duplicate.status_code, 400)
        self.assertIn(b"Select the existing vehicle", duplicate.data)
        with connect() as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM hq_vehicles").fetchone()[0], 1)
            self.assertEqual(db.execute("SELECT COUNT(*) FROM hq_work_records").fetchone()[0], 1)
        reused = self.post({**chosen, "vehicle_id": vehicle_id, "registration": "",
                            "make": "", "model": "", "model_year": ""})
        self.assertEqual(reused.status_code, 303)
        work_id = reused.headers["Location"].split("/")[3]
        self.assertEqual(read_work_record(work_id)["status"], "draft")
        self.assertEqual(native_work_record(work_id)["vehicle_id"], vehicle_id)
        self.assertEqual(sheet_sync_status(work_id)["state"], "not_linked")
        from hq_work_timer import snapshot
        self.assertIsNone(snapshot(work_id))
        self.assertIn(b"Create a new job draft", self.client.get("/hq/timer").data)

    def test_exact_native_draft_review_price_approval_and_timer_handoff(self):
        self.login()
        created = self.post({**self.payload, "kind": "job"})
        work_id = created.headers["Location"].split("/")[3]
        url = "/hq/work/" + work_id + "/review"
        self.assertIn(url.encode(), self.client.get(created.headers["Location"]).data)
        self.assertIn(url.encode(), self.client.get("/hq/timer").data)
        self.assertEqual(app.test_client().get(url).status_code, 302)
        self.assertEqual(self.client.get(url).headers["Cache-Control"], "no-store")
        def submit(action, revision, **extra):
            return self.client.post(url, data={"csrf": "test-csrf", "action": action,
                                              "revision": str(revision), **extra})
        self.assertEqual(self.client.post(url, data={"action": "amounts"}).status_code, 403)
        self.assertEqual(submit("review", 0).status_code, 400)
        for price, deposit in (("", "0"), ("550.001", "0"), ("5e2", "0"),
                               ("550", ""), ("550", "551"), ("-1", "0")):
            self.assertEqual(submit("amounts", 0, price=price, deposit=deposit).status_code, 400)
        self.assertIsNone(read_work_record(work_id)["price_pence"])
        self.assertEqual(submit("amounts", 0, price="550.01", deposit="0").status_code, 303)
        self.assertEqual(submit("amounts", 0, price="550.01", deposit="0").status_code, 303)
        self.assertEqual(submit("amounts", 0, price="551", deposit="0").status_code, 409)
        row = read_work_record(work_id)
        self.assertEqual((row["price_pence"], row["deposit_pence"], row["status"], row["revision"]),
                         (55001, 0, "draft", 1))
        self.assertIn(b"550.01", self.client.get(url).data)
        self.assertEqual(submit("approve", 1, confirm="yes").status_code, 400)
        self.assertEqual(submit("review", 1).status_code, 303)
        self.assertEqual(submit("approve", 2).status_code, 400)
        self.assertEqual(submit("approve", 1, confirm="yes").status_code, 409)
        self.assertEqual(submit("approve", 2, confirm="yes").status_code, 303)
        row = read_work_record(work_id)
        self.assertEqual((row["status"], row["revision"]), ("approved", 3))
        self.assertIn(("/hq/work/" + work_id + "/time").encode(), self.client.get(url).data)
        self.assertEqual(submit("amounts", 3, price="551", deposit="0").status_code, 400)
        self.assertEqual(sheet_sync_status(work_id)["state"], "not_linked")
        from hq_work_timer import snapshot
        self.assertIsNone(snapshot(work_id))
        with connect() as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM hq_work_records").fetchone()[0], 1)
            self.assertEqual(db.execute("SELECT COUNT(*) FROM hq_work_audit WHERE work_id=?", (work_id,)).fetchone()[0], 3)

    def test_native_workshop_plan_persists_and_suggests_first_timer_allowance(self):
        self.login()
        created = self.post({**self.payload, "kind": "job", "customer_tier": "trade"})
        work_id = created.headers["Location"].split("/")[3]
        url = "/hq/work/" + work_id + "/review"
        plan = {"csrf": "test-csrf", "action": "plan", "revision": "0",
                "planned_minutes": "390", "planned_material": "54",
                "planned_sale_rate": "70"}
        self.assertEqual(app.test_client().post(url, data=plan).status_code, 302)
        self.assertEqual(self.client.post(url, data={**plan, "csrf": ""}).status_code, 403)
        for change in ({"planned_minutes": "0"}, {"planned_minutes": "390.5"},
                       {"planned_material": "-1"}, {"planned_sale_rate": "70.001"}):
            self.assertEqual(self.client.post(url, data={**plan, **change}).status_code, 400)
        self.assertIsNone(native_work_record(work_id)["planned_minutes"])
        self.assertEqual(self.client.post(url, data=plan).status_code, 303)
        self.assertEqual(self.client.post(url, data=plan).status_code, 303)
        self.assertEqual(self.client.post(url, data={**plan, "planned_minutes": "391"}).status_code, 409)
        row = native_work_record(work_id)
        self.assertEqual((row["planned_minutes"], row["planned_material_pence"],
                          row["planned_sale_rate_pence"], row["revision"]), (390, 5400, 7000, 1))
        self.assertIsNone(row["price_pence"])
        self.assertIn(b"6h 30m", self.client.get(url).data)
        self.assertIn(b"54.00", self.client.get(url).data)
        from hq_work_timer import snapshot, history
        from hq_work_cost_overview import cost_overview_snapshot
        self.assertIsNone(snapshot(work_id))
        actual = cost_overview_snapshot(work_id)
        self.assertEqual(actual["labour_minutes"], 0)
        self.assertIsNone(actual["material_known_pence"])
        self.assertIsNone(actual["final_profit_pence"])
        self.assertEqual(history(work_id)["planned_allowance"], 390)
        for action, revision, extra in (
            ("amounts", "1", {"price": "550", "deposit": "0"}),
            ("review", "2", {}), ("approve", "3", {"confirm": "yes"}),
        ):
            self.assertEqual(self.client.post(url, data={"csrf": "test-csrf",
                "action": action, "revision": revision, **extra}).status_code, 303)
        timer = self.client.get("/hq/work/" + work_id + "/time")
        self.assertEqual(timer.status_code, 200)
        self.assertIn(b'Saved workshop plan suggested', timer.data)
        self.assertIn(b'value="390"', timer.data)
        self.assertIsNone(snapshot(work_id))
        self.assertEqual(self.client.post(url, data={**plan, "revision": "4"}).status_code, 400)
        with connect() as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM hq_work_audit WHERE work_id=? AND action='native_workshop_plan'",
                                        (work_id,)).fetchone()[0], 1)

    def test_workshop_plan_comparison_keeps_missing_and_partial_actuals_distinct(self):
        self.login()
        created = self.post({**self.payload, "kind": "job", "customer_tier": "trade"})
        work_id = created.headers["Location"].split("/")[3]
        url = "/hq/work/" + work_id + "/review"
        for action, revision, extra in (
            ("plan", "0", {"planned_minutes": "390", "planned_material": "54", "planned_sale_rate": "70"}),
            ("amounts", "1", {"price": "550", "deposit": "0"}),
            ("review", "2", {}), ("approve", "3", {"confirm": "yes"}),
        ):
            self.assertEqual(self.client.post(url, data={"csrf": "test-csrf", "action": action,
                "revision": revision, **extra}).status_code, 303)
        from hq_work_cost_overview import cost_overview_snapshot
        costs_url = "/hq/work/" + work_id + "/costs"
        self.assertEqual(app.test_client().get(costs_url).status_code, 302)
        missing = cost_overview_snapshot(work_id)
        plan = missing["workshop_plan_comparison"]
        self.assertEqual((plan["pricing_basis_pence"], plan["price_minus_basis_pence"]), (50900, 4100))
        self.assertIsNone(plan["saved_minutes_minus_plan"])
        self.assertIsNone(plan["recorded_material_minus_plan_pence"])
        self.assertIsNone(missing["final_profit_pence"])
        explanation = missing["customer_cost_explanation"]
        for key in ("minutes", "labour_value_pence", "recorded_direct_pence",
                    "calculated_value_pence", "difference_pence", "contribution_pence",
                    "hourly_contribution_pence"):
            self.assertIsNone(explanation[key])
        self.assertEqual(explanation["recorded_price_pence"], 55000)
        # Synthetic stored ledger entries only: use the existing schema, without any provider.
        with connect() as db:
            db.execute("""INSERT INTO hq_work_time_entries
                (entry_id,work_id,operation_id,payload_fingerprint,minutes,stage,note,
                 hourly_cost_pence,actor_fingerprint,created_at) VALUES (?,?,?,?,?,?,?,?,?,?)""",
                (uuid.uuid4().hex, work_id, uuid.uuid4().hex, "fixture", 420, "repair", "",
                 None, "fixture", "2026-11-27T12:00:00Z"))
            db.execute("""INSERT INTO hq_work_material_entries
                (entry_id,work_id,operation_id,payload_fingerprint,material_name,quantity_milli,
                 unit,actual_cost_pence,source_note,actor_fingerprint,created_at)
                 VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
                (uuid.uuid4().hex, work_id, uuid.uuid4().hex, "fixture", "Synthetic material",
                 1000, "each", 0, "", "fixture", "2026-11-27T12:00:00Z"))
        actual = cost_overview_snapshot(work_id)
        plan = actual["workshop_plan_comparison"]
        self.assertEqual(plan["saved_minutes_minus_plan"], 30)
        self.assertEqual(plan["recorded_material_minus_plan_pence"], -5400)
        self.assertIsNone(actual["labour_recorded_total_pence"])
        self.assertIsNone(actual["final_profit_pence"])
        self.assertFalse(actual["payment_verified"])
        x = actual["customer_cost_explanation"]
        self.assertEqual((x["minutes"], x["sale_rate_pence"], x["labour_value_pence"],
                          x["recorded_direct_pence"], x["calculated_value_pence"],
                          x["difference_pence"], x["contribution_pence"],
                          x["hourly_contribution_pence"]),
                         (420, 7000, 49000, 0, 49000, -6000, 55000, 7857))
        page = self.client.get(costs_url)
        self.assertEqual(page.status_code, 200)
        self.assertIn(b"Workshop plan versus recorded work", page.data)
        self.assertIn(b"+30 minutes", page.data)
        self.assertIn(b"-54.00 GBP", page.data)
        self.assertIn(b"Customer Cost Explanation", page.data)
        self.assertIn("£78.57".encode(), page.data)
        with connect() as db:
            db.execute("UPDATE hq_work_material_entries SET actual_cost_pence=60000 WHERE work_id=?", (work_id,))
        x = cost_overview_snapshot(work_id)["customer_cost_explanation"]
        self.assertEqual((x["calculated_value_pence"], x["difference_pence"],
                          x["contribution_pence"], x["hourly_contribution_pence"]),
                         (109000, 54000, -5000, -714))
        with connect() as db:
            db.execute("UPDATE hq_work_material_entries SET actual_cost_pence=NULL WHERE work_id=?", (work_id,))
        unknown = cost_overview_snapshot(work_id)
        self.assertIsNone(unknown["workshop_plan_comparison"]["recorded_material_minus_plan_pence"])
        for key in ("recorded_direct_pence", "calculated_value_pence", "difference_pence",
                    "contribution_pence", "hourly_contribution_pence"):
            self.assertIsNone(unknown["customer_cost_explanation"][key])
        with connect() as db:
            db.execute("UPDATE hq_work_time_entries SET voided_at='2026-11-30' WHERE work_id=?", (work_id,))
        self.assertIsNone(cost_overview_snapshot(work_id)["customer_cost_explanation"]["labour_value_pence"])

    def test_native_workshop_plan_distinguishes_zero_and_unknown(self):
        self.login()
        created = self.post()
        work_id = created.headers["Location"].split("/")[3]
        url = "/hq/work/" + work_id + "/review"
        self.assertEqual(self.client.post(url, data={"csrf": "test-csrf", "action": "plan",
            "revision": "0", "planned_minutes": "", "planned_material": "0",
            "planned_sale_rate": ""}).status_code, 303)
        row = native_work_record(work_id)
        self.assertIsNone(row["planned_minutes"])
        self.assertIsNone(row["planned_sale_rate_pence"])
        self.assertEqual(row["planned_material_pence"], 0)

    def test_exact_native_quote_review_converts_same_record(self):
        self.login()
        created = self.post()
        work_id = created.headers["Location"].split("/")[3]
        url = "/hq/work/" + work_id + "/review"
        for action, revision, extra in (
            ("amounts", "0", {"price": "200", "deposit": "20"}),
            ("review", "1", {}),
            ("approve", "2", {"confirm": "yes"}),
        ):
            self.assertEqual(self.client.post(url, data={"csrf": "test-csrf",
                "action": action, "revision": revision, **extra}).status_code, 303)
        self.assertEqual(read_work_record(work_id)["kind"], "job")
        self.assertEqual(native_work_record(work_id)["status"], "approved")
        self.assertEqual(len(list_work_records()), 1)

    def test_strict_form_validation_and_no_public_native_access(self):
        self.login()
        bad = [
            {**self.payload, "kind": "confirmed"},
            {**self.payload, "customer_tier": "owner-only-profit"},
            {**self.payload, "operation_id": "bad"},
            {**self.payload, "preferred_date": "2026-02-30"},
            {**self.payload, "preferred_time": "25:95"},
            {**self.payload, "email": "not-an-email"},
            {**self.payload, "model_year": "1890"},
            {**self.payload, "service": "Unknown"},
        ]
        for p in bad:
            with self.subTest(p=p):
                self.assertEqual(self.post(p).status_code, 400)
        with connect() as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM hq_work_records").fetchone()[0], 0)
        self.assertEqual(self.client.get("/api/public/customer-request/status").status_code, 200)
        self.assertEqual(self.client.get("/hq/work/" + uuid.uuid4().hex + "/edit").status_code, 404)

    def test_concurrent_replay_creates_only_one_record(self):
        # Each synthetic worker has an app context but shares the same SQLite file.
        def create():
            with app.app_context():
                return create_native_work(self.payload)
        with ThreadPoolExecutor(max_workers=2) as pool:
            ids = list(pool.map(lambda _: create(), range(2)))
        self.assertEqual(ids[0], ids[1])
        with connect() as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM hq_work_records").fetchone()[0], 1)


    def test_existing_public_book_to_owner_hq_draft_uses_same_canonical_records(self):
        # Public /book remains unconfirmed; owner converts request only after review.
        with patch.dict(os.environ, {"HQ_PUBLIC_REQUESTS_ENABLED": "true"}):
            response = self.client.post("/api/public/customer-request", json={
                "kind": "quote", "name": "Synthetic booking customer",
                "email": "public@example.invalid", "phone": "07700 900012",
                "service": "Window Tinting", "make": "Ford", "model": "Focus",
                "year": "2020", "registration": "EF20 ABC",
                "notes": "Please quote rear tint", "privacy_acknowledged": True,
            })
            self.assertEqual(response.status_code, 201, response.json)
            self.assertFalse(response.json["confirmed_booking"])
            request_ref = response.json["reference"]
        self.assertEqual(self.client.get("/api/hq/customer-requests").status_code, 302)
        self.login()
        inbox = self.client.get("/api/hq/customer-requests")
        self.assertEqual(inbox.status_code, 200)
        self.assertEqual(inbox.json["requests"][0]["id"], request_ref)
        headers = {"X-HQ-CSRF": "test-csrf"}
        draft = self.client.post("/api/hq/customer-requests/" + request_ref + "/draft",
            json={"draft_type": "quote"}, headers=headers)
        self.assertEqual(draft.status_code, 201, draft.json)
        created = self.client.post("/api/hq/customer-requests/" + request_ref + "/work-record",
            json={}, headers=headers)
        self.assertEqual(created.status_code, 201, created.json)
        work = read_work_record(created.json["id"])
        self.assertEqual(work["source_request_id"], request_ref)
        self.assertEqual(work["kind"], "quote")
        self.assertEqual(work["name"], "Synthetic booking customer")
        self.assertEqual(work["registration"], "EF20 ABC")
        self.assertEqual(len(list_work_records()), 1)
        # A public-origin record is not a manually created HQ-UUID draft.
        self.assertEqual(self.client.get("/hq/work/" + created.json["id"] + "/edit").status_code, 404)
        self.assertEqual(self.client.post("/api/hq/customer-requests/" + request_ref + "/work-record",
            json={}, headers=headers).json["id"], created.json["id"])


    def test_private_price_resolution_persistence_and_workbook_formula_subset(self):
        from hq_price_resolution import calculate, parse
        self.login()
        created = self.post()
        self.assertEqual(created.status_code, 303)
        work_id = created.headers["Location"].split("/")[3]
        set_draft_financials(work_id, 55000, 0, expected_revision=0)
        path = "/hq/work/" + work_id + "/price-resolution"
        form = dict(csrf="test-csrf", operation=uuid.uuid4().hex,
                    revision="0", work_revision="1", confirm="yes",
                    hours="6.5", materials="54", consumables="10",
                    extra="5", vehicle_cost="6", travel_time="15",
                    preferred_rate="65", floor_rate="50", rounding="5",
                    travel_separately_approved="no", basis="Synthetic reviewed estimate")
        expected = dict(nonlabour=9000, anchor=56500, preferred=51500,
                        floor=41500, preferred_adjustment=5000, floor_adjustment=15000)
        self.assertEqual(calculate(parse(form), 55000), expected)
        self.assertEqual(calculate(parse(dict(form, travel_separately_approved="yes")),
                                   55000)["anchor"], 55000)
        fractional = dict(form, hours="0.01", preferred_rate="1.01", floor_rate="1.01",
                          rounding="0.01", materials="0", consumables="0", extra="0",
                          vehicle_cost="0", travel_time="0")
        self.assertEqual(calculate(parse(fractional), 100)["preferred"], 2)
        self.assertEqual(self.client.get(path).status_code, 200)
        self.assertIn(b"Private price resolution", self.client.get("/hq/work/"+work_id+"/costs").data)
        self.assertEqual(app.test_client().get(path).status_code, 302)
        self.assertEqual(self.client.post(path, data=dict(form,csrf="bad")).status_code,403)
        self.assertEqual(self.client.post(path, data=dict(form,materials="")).status_code,409)
        self.assertEqual(self.client.post(path, data=dict(form,floor_rate="100")).status_code,409)
        self.assertEqual(self.client.post(path, data=form).status_code,303)
        self.assertEqual(self.client.post(path, data=form).status_code,303)
        page = self.client.get(path)
        self.assertEqual(page.headers["Cache-Control"],"no-store")
        self.assertIn(b"515.00", page.data)
        self.assertIn(b"415.00", page.data)
        self.assertEqual(self.client.post(path, data=dict(form,operation=uuid.uuid4().hex)).status_code,409)
        with connect() as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM hq_price_resolution_scenarios").fetchone()[0],1)
        self.assertEqual(read_work_record(work_id)["price_pence"],55000)
        set_draft_financials(work_id, 57000, 0, expected_revision=1)
        self.assertIn(b"Historical scenario", self.client.get(path).data)
        self.assertEqual(self.client.post(path,data=dict(form,revision="1",operation=uuid.uuid4().hex)).status_code,409)
        self.assertEqual(self.client.post(path,data=dict(form,revision="1",work_revision="2",
                         operation=uuid.uuid4().hex)).status_code,303)
        with connect() as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM hq_price_resolution_scenarios").fetchone()[0],2)
        self.assertEqual(read_work_record(work_id)["price_pence"],57000)
        with patch("hq_price_resolution.storage_ready",return_value=False):
            self.assertEqual(self.client.get(path).status_code,503)




    def test_actual_expense_cost_correction_updates_job_cost_and_preserves_evidence(self):
        from hq_work_expenses import expense_ledger_snapshot
        self.login()
        created = self.post()
        self.assertEqual(created.status_code, 303)
        work_id = created.headers["Location"].split("/")[3]
        set_draft_financials(work_id, 55000, 0, expected_revision=0)
        change_work_status(work_id, "ready_for_review", expected_revision=1)
        change_work_status(work_id, "approved", expected_revision=2)
        path = "/hq/work/" + work_id + "/expenses"
        new = dict(csrf="test-csrf", revision="3", operation_id=uuid.uuid4().hex,
                   expense_type="transport", description="Synthetic transport",
                   allocated_cost_pounds="", source_note="Initial amount unknown")
        self.assertEqual(self.client.post(path, data=new).status_code, 303)
        initial = expense_ledger_snapshot(work_id)
        self.assertEqual(initial["unknown_cost_count"], 1)
        self.assertIsNone(initial["actual_expenses_pence"])
        first = initial["entries"][0]["entry_id"]
        route = path + "/" + first + "/cost"
        self.assertIn(b"Correct actual cost", self.client.get(path).data)
        form = dict(csrf="test-csrf", revision="4", operation_id=uuid.uuid4().hex,
                    allocated_cost_pounds="12.34", reason="Synthetic supplier evidence")
        self.assertEqual(app.test_client().post(route, data=form).status_code, 302)
        self.assertEqual(self.client.post(route, data=dict(form, csrf="bad")).status_code, 403)
        self.assertIn("cost_invalid=1", self.client.post(route, data=dict(form, reason="")).location)
        self.assertIn("cost_invalid=1", self.client.post(route, data=dict(form, allocated_cost_pounds="1.001")).location)
        self.assertIn("conflict=1", self.client.post(route, data=dict(form, revision="3")).location)
        result = self.client.post(route, data=form)
        self.assertIn("cost_corrected=1", result.location)
        self.assertIn("cost_corrected=1", self.client.post(route, data=form).location)
        self.assertIn("conflict=1", self.client.post(route, data=dict(form, allocated_cost_pounds="20")).location)
        saved = expense_ledger_snapshot(work_id)
        self.assertEqual((saved["revision"], saved["entry_count"], saved["actual_expenses_pence"]), (5, 1, 1234))
        old = next(e for e in saved["entries"] if e["entry_id"] == first)
        active = next(e for e in saved["entries"] if not e["voided_at"])
        self.assertIsNotNone(old["voided_at"])
        self.assertEqual(old["source_note"], "Initial amount unknown")
        self.assertEqual(active["source_note"], "Synthetic supplier evidence")
        self.assertEqual(active["description"], old["description"])
        self.assertEqual(active["expense_type"], old["expense_type"])
        with connect() as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM hq_work_expense_entries WHERE work_id=?", (work_id,)).fetchone()[0], 2)
            self.assertEqual(db.execute("SELECT COUNT(*) FROM hq_work_audit WHERE action='actual_expense_cost_corrected'").fetchone()[0], 1)
        with app.app_context():
            from hq_work_cost_overview import cost_overview_snapshot
            self.assertEqual(cost_overview_snapshot(work_id)["expense_recorded_total_pence"], 1234)
        self.assertIn(b"12.34", self.client.get(path).data)
        self.assertNotIn(b"Synthetic supplier evidence", app.test_client().get("/book").data)
        # Correct to an explicit zero, distinct from unknown.
        next_route = path + "/" + active["entry_id"] + "/cost"
        zero = dict(form, revision="5", operation_id=uuid.uuid4().hex, allocated_cost_pounds="0",
                    reason="Synthetic reviewed free allocation")
        self.assertIn("cost_corrected=1", self.client.post(next_route, data=zero).location)
        self.assertEqual(expense_ledger_snapshot(work_id)["actual_expenses_pence"], 0)
        self.assertIn("conflict=1", self.client.post(route, data=form).location)
        # Archived jobs cannot be changed even via direct crafted POST.
        with connect() as db:
            db.execute("INSERT INTO hq_work_archive_state (work_id,is_archived) VALUES (?,1) ON CONFLICT(work_id) DO UPDATE SET is_archived=1", (work_id,))
        final = expense_ledger_snapshot(work_id)
        self.assertFalse(final["can_edit_expenses"])
        last = next(e for e in final["entries"] if not e["voided_at"])
        attempt = dict(form, revision="6", operation_id=uuid.uuid4().hex)
        self.assertIn("cost_invalid=1", self.client.post(path+"/"+last["entry_id"]+"/cost", data=attempt).location)
        self.assertEqual(expense_ledger_snapshot(work_id)["actual_expenses_pence"], 0)


    def test_completed_job_late_expense_review_preserves_completion_and_cost_history(self):
        from hq_work_expenses import expense_ledger_snapshot
        from hq_work_cost_overview import cost_overview_snapshot
        self.login()
        work_id = self.post().headers["Location"].split("/")[3]
        set_draft_financials(work_id, 55000, 0, expected_revision=0)
        change_work_status(work_id, "ready_for_review", expected_revision=1)
        change_work_status(work_id, "approved", expected_revision=2)
        change_work_status(work_id, "in_progress", expected_revision=3)
        change_work_status(work_id, "completed", expected_revision=4)
        path = "/hq/work/" + work_id + "/expenses"
        self.assertIn(b"Record late completed-job expense", self.client.get(path).data)
        form = dict(csrf="test-csrf", revision="5", operation_id=uuid.uuid4().hex,
                    expense_type="transport", description="Fixture late invoice",
                    allocated_cost_pounds="12.34", source_note="Fixture evidence")
        self.assertEqual(self.client.post(path, data=form).status_code, 400)
        approved = dict(form, completed_review="yes")
        self.assertEqual(self.client.post(path, data=dict(approved, source_note="")).status_code, 400)
        self.assertEqual(self.client.post(path, data=dict(approved, csrf="bad")).status_code, 403)
        self.assertEqual(app.test_client().post(path, data=approved).status_code, 302)
        self.assertEqual(self.client.post(path, data=approved).status_code, 303)
        self.assertEqual(self.client.post(path, data=approved).status_code, 303)
        state = expense_ledger_snapshot(work_id)
        self.assertEqual((state["status"], state["revision"], state["actual_expenses_pence"]), ("completed", 6, 1234))
        entry = state["entries"][0]["entry_id"]
        route = path + "/" + entry + "/cost"
        correction = dict(csrf="test-csrf", revision="6", operation_id=uuid.uuid4().hex,
                          allocated_cost_pounds="15.67", reason="Fixture corrected evidence")
        self.assertIn("cost_invalid=1", self.client.post(route, data=correction).location)
        correction["completed_review"] = "yes"
        self.assertIn("conflict=1", self.client.post(route, data=dict(correction, revision="5")).location)
        self.assertIn("cost_corrected=1", self.client.post(route, data=correction).location)
        self.assertIn("cost_corrected=1", self.client.post(route, data=correction).location)
        final = expense_ledger_snapshot(work_id)
        self.assertEqual((final["status"], final["revision"], final["entry_count"], final["actual_expenses_pence"]),
                         ("completed", 7, 1, 1567))
        self.assertEqual(len(final["entries"]), 2)
        self.assertEqual(next(e for e in final["entries"] if e["entry_id"] == entry)["source_note"], "Fixture evidence")
        self.assertIsNotNone(next(e for e in final["entries"] if e["entry_id"] == entry)["voided_at"])
        with app.app_context():
            cost = cost_overview_snapshot(work_id)
            self.assertEqual((cost["approved_sale_price"], cost["expense_recorded_total_pence"]), (55000, 1567))
            self.assertFalse(cost["payment_verified"])
        with connect() as db:
            actions = [r[0] for r in db.execute("SELECT action FROM hq_work_audit WHERE work_id=? ORDER BY revision", (work_id,))]
            self.assertEqual(actions.count("completed_expense_added"), 1)
            self.assertEqual(actions.count("completed_expense_cost_corrected"), 1)
            self.assertEqual(actions[-2:], ["completed_expense_added", "completed_expense_cost_corrected"])
            db.execute("INSERT INTO hq_work_archive_state (work_id,is_archived) VALUES (?,1) ON CONFLICT(work_id) DO UPDATE SET is_archived=1", (work_id,))
        self.assertEqual(self.client.post(path, data=dict(approved, revision="7", operation_id=uuid.uuid4().hex)).status_code, 400)
        self.assertFalse(expense_ledger_snapshot(work_id)["can_review_completed_expenses"])
        self.assertNotIn(b"Fixture corrected evidence", app.test_client().get("/book").data)


    def test_completed_job_material_review_preserves_lifecycle_and_history(self):
        from hq_work_materials import material_ledger_snapshot
        self.login()
        work_id = self.post().headers["Location"].split("/")[3]
        set_draft_financials(work_id, 55000, 0, expected_revision=0)
        change_work_status(work_id, "ready_for_review", expected_revision=1)
        change_work_status(work_id, "approved", expected_revision=2)
        change_work_status(work_id, "in_progress", expected_revision=3)
        change_work_status(work_id, "completed", expected_revision=4)
        path = "/hq/work/" + work_id + "/materials"
        self.assertIn(b"Record late completed-job material", self.client.get(path).data)
        form = dict(csrf="test-csrf", revision="5", operation_id=uuid.uuid4().hex,
                    material_name="Fixture primer", quantity="100", unit="ml",
                    actual_cost_pounds="", source_note="Fixture measured usage")
        self.assertEqual(self.client.post(path, data=form).status_code, 400)
        approved = dict(form, completed_review="yes")
        self.assertEqual(self.client.post(path, data=dict(approved, source_note="")).status_code, 400)
        self.assertEqual(self.client.post(path, data=dict(approved, csrf="bad")).status_code, 403)
        self.assertEqual(app.test_client().post(path, data=approved).status_code, 302)
        self.assertEqual(self.client.post(path, data=approved).status_code, 303)
        self.assertEqual(self.client.post(path, data=approved).status_code, 303)
        state = material_ledger_snapshot(work_id)
        self.assertEqual((state["status"], state["revision"], state["entry_count"], state["actual_material_cost_pence"]),
                         ("completed", 6, 1, None))
        self.assertEqual(self.client.post(path, data=dict(approved, revision="6", operation_id=uuid.uuid4().hex)).status_code, 400)
        entry = state["entries"][0]["entry_id"]
        route = path + "/" + entry + "/cost"
        correction = dict(csrf="test-csrf", revision="6", operation_id=uuid.uuid4().hex,
                          actual_cost_pounds="15.67", reason="Fixture invoice evidence")
        self.assertIn("cost_invalid=1", self.client.post(route, data=correction).location)
        correction["completed_review"] = "yes"
        self.assertIn("conflict=1", self.client.post(route, data=dict(correction, revision="5")).location)
        self.assertIn("cost_corrected=1", self.client.post(route, data=correction).location)
        self.assertIn("cost_corrected=1", self.client.post(route, data=correction).location)
        final = material_ledger_snapshot(work_id)
        self.assertEqual((final["status"], final["revision"], final["entry_count"], final["actual_material_cost_pence"]),
                         ("completed", 7, 1, 1567))
        self.assertEqual(len(final["entries"]), 2)
        self.assertTrue(all(e["quantity_milli"] == 100000 for e in final["entries"]))
        self.assertTrue(all(e["source_note"] == "Fixture measured usage" for e in final["entries"]))
        self.assertFalse(final["payment_verified"])
        with connect() as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM hq_workshop_stock_material_links").fetchone()[0], 0)
            actions = [r[0] for r in db.execute("SELECT action FROM hq_work_audit WHERE work_id=? ORDER BY revision", (work_id,))]
            self.assertEqual(actions[-2:], ["completed_material_usage_added", "completed_material_cost_corrected"])
            db.execute("INSERT INTO hq_work_archive_state (work_id,is_archived) VALUES (?,1) ON CONFLICT(work_id) DO UPDATE SET is_archived=1", (work_id,))
        self.assertEqual(self.client.post(path, data=dict(approved, revision="7", operation_id=uuid.uuid4().hex, material_name="Other")).status_code, 400)
        self.assertFalse(material_ledger_snapshot(work_id)["can_review_completed_materials"])
        self.assertNotIn(b"Fixture invoice evidence", app.test_client().get("/book").data)


if __name__ == "__main__":
    unittest.main()
