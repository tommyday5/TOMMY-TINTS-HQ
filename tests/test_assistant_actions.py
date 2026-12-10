import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
import uuid
from unittest.mock import patch

from itsdangerous import TimestampSigner, URLSafeTimedSerializer

from app import app
from hq_assistant_actions import _signer
from hq_native_work import create_native_work, native_work_record, update_native_work
from hq_work_materials import material_ledger_snapshot, void_work_material
from hq_work_expenses import expense_ledger_snapshot, void_work_expense
from hq_work_time import time_ledger_snapshot, void_work_time
from hq_work_progress import work_progress_snapshot, record_work_progress
from hq_work_timer import snapshot as timer_snapshot, transition as timer_transition
from assistant_memory import history
from customer_request_store import connect
from hq_auth import issue_session
from hq_auth_store import auth_db


class AssistantActionsTests(unittest.TestCase):
    chat = "/api/hq/assistant/chat"
    confirm = "/api/hq/assistant/actions/confirm"
    catalogue = "/api/hq/quote/clearcoat-kit"
    headers = {"X-HQ-CSRF": "csrf"}

    def setUp(self):
        tmp = TemporaryDirectory(dir=Path(__file__).resolve().parents[1])
        self.addCleanup(tmp.cleanup)
        env = patch.dict(os.environ, HQ_DATA_DIR=tmp.name, GOOGLE_CLIENT_ID="test", GOOGLE_CLIENT_SECRET="test",
                         HQ_ALLOWED_GOOGLE_EMAIL="owner@example.invalid", HQ_SESSION_SECRET="synthetic")
        env.start()
        self.addCleanup(env.stop)
        provider = patch("app.openai_chat", side_effect=AssertionError("Kit chat must remain local"))
        provider.start()
        self.addCleanup(provider.stop)
        self.client = self.owner()
        self.kit = self.create_kit("MaxMeyer 8000 7.5 L kit")

    def owner(self):
        client = app.test_client()
        with client.session_transaction() as session, auth_db() as db:
            session.update(hq_sid=issue_session(db, "owner"), google_sub="owner", csrf="csrf")
        return client

    def post(self, path, **data):
        return self.client.post(path, json=data, headers=self.headers)

    def create_kit(self, name, **changes):
        data = dict(action="save", operation=uuid.uuid4().hex, product_id="", product_revision="0", name=name,
                    price="100.00", clear_ml="5000", hardener_ml="2500")
        data.update(changes)
        response = self.post(self.catalogue, **data)
        self.assertEqual(response.status_code, 200, response.get_data(as_text=True))
        return response.json["selected"]

    def price(self):
        row = next(k for k in self.client.get(self.catalogue).json["kits"] if k["id"] == self.kit)
        return row["basis"]["purchase_price"], row["revision"]

    def proposal(self, message="My MaxMeyer 8000 7.5 L kit is £95 now."):
        review = self.post(self.chat, message=message)
        self.assertEqual(review.status_code, 200)
        self.assertEqual(review.json["actions_executed"], 0)
        self.assertIn("no-store", review.headers["Cache-Control"])
        return review.json

    def confirm_review(self, token, **overrides):
        data = dict(token=token, decision="confirm")
        data.update(overrides)
        return self.post(self.confirm, **data)

    def test_chat_review_confirm_and_idempotent_replay(self):
        review = self.proposal()
        self.assertIn("£100.00 → £95.00", review["reply"])
        self.assertEqual(self.price(), ("100.00", 1))
        self.assertEqual(history(provider_visible_only=True), [])
        self.assertNotIn(review["action"]["token"], str(history()))
        token = review["action"]["token"]
        self.assertIn("kit price saved", self.confirm_review(token).json["reply"])
        self.assertEqual(self.price(), ("95", 2))
        self.assertEqual(self.confirm_review(token).status_code, 200)
        self.assertEqual(self.price(), ("95", 2))
        with connect() as db:
            self.assertEqual(db.execute("select count(*) from hq_material_cost_product_events").fetchone()[0], 2)
        self.assertEqual(self.post(self.catalogue, action="estimate", product=self.kit,
                                   revision=2, used="300").json["cost_pence"], 380)

    def test_generic_request_needs_unique_kit_and_confirms_nothing_by_itself(self):
        self.assertIn("action", self.proposal("Update my clearcoat to £95"))
        self.assertIn("action", self.proposal("I paid £95 for my clear coat, can you update it?"))
        self.assertIn("action", self.proposal("My clearcoat is £95 now, can you update it?"))
        self.create_kit("A different clearcoat")
        self.assertIn("More than one", self.proposal("Update my clearcoat to £95")["reply"])
        self.assertIn("action", self.proposal("Update the price of my MaxMeyer 8000 to £95"))
        self.assertEqual(self.price(), ("100.00", 1))

    def test_volume_mismatch_and_stale_review_never_write(self):
        result = self.proposal("Update MaxMeyer 8000 clearcoat 5 L to £95")
        self.assertIn("couldn't match", result["reply"])
        self.assertNotIn("action", result)
        token = self.proposal()["action"]["token"]
        self.create_kit("MaxMeyer 8000 7.5 L kit", product_id=self.kit, product_revision="1", price="120")
        self.assertEqual(self.confirm_review(token).status_code, 409)
        self.assertEqual(self.price(), ("120", 2))

    def test_auth_csrf_session_and_token_integrity(self):
        token = self.proposal()["action"]["token"]
        payload = dict(token=token, decision="confirm")
        self.assertEqual(app.test_client().post(self.confirm, json=payload, headers=self.headers).status_code, 302)
        self.assertEqual(self.client.post(self.confirm, json=payload).status_code, 403)
        self.assertEqual(self.owner().post(self.confirm, json=payload, headers=self.headers).status_code, 400)
        self.assertEqual(self.confirm_review(token, price="1").status_code, 400)
        self.assertEqual(self.confirm_review(token + "AA").status_code, 400)
        class OldSigner(TimestampSigner):
            def get_timestamp(self):
                return 0
        with app.app_context():
            current = _signer()
            old = URLSafeTimedSerializer(app.secret_key, salt=current.salt, signer=OldSigner)
            expired = old.dumps(current.loads(token))
        self.assertEqual(self.confirm_review(expired).status_code, 400)
        self.assertEqual(self.price(), ("100.00", 1))

    def make_work(self, kind="job", **overrides):
        values = dict(kind=kind, operation_id=uuid.uuid4().hex, service="Bodywork & Paint",
                      customer_tier="trade", customer_name="Synthetic garage",
                      email="draft-" + uuid.uuid4().hex + "@example.invalid", phone="",
                      make="Kia", model="Synthetic", registration="ZZ00ZZZ", notes="Repair bumper")
        values.update(overrides)
        with app.app_context():
            return create_native_work(values)

    def test_saved_job_quote_brief_uses_private_native_estimate_without_writes(self):
        ident = self.make_work(notes="Replace and test mirror")
        command = f"Set draft estimate HQ-{ident}: 90 min | £54 materials | £70/h"
        self.assertEqual(self.confirm_review(self.proposal(command)["action"]["token"]).status_code, 200)
        before = native_work_record(ident)
        history_before = history()
        with connect() as db:
            work_count = db.execute("SELECT COUNT(*) FROM hq_work_records").fetchone()[0]
        lookup = "Could you draft a quote for the job ZZ00 ZZZ?"
        result = self.proposal(lookup)
        self.assertNotIn("action", result)
        self.assertTrue(result["private_contact_review"])
        for value in (f"HQ-{ident}", f"revision {before['revision']}", "Replace and test mirror",
                      "90 minutes", "£54.00", "£70.00", f"/hq/work/{ident}/review", "No quote or price was saved"):
            self.assertIn(value, result["reply"])
        self.assertNotIn(before["email"], result["reply"])
        self.assertEqual(native_work_record(ident), before)
        self.assertEqual(history(), history_before)
        with connect() as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM hq_work_records").fetchone()[0], work_count)
        self.assertEqual(app.test_client().post(self.chat, json={"message": lookup},
                                                headers=self.headers).status_code, 302)
        self.assertEqual(self.client.post(self.chat, json={"message": lookup}).status_code, 403)

    def test_quote_brief_marks_missing_inputs_and_never_guesses_job(self):
        first = self.make_work()
        other = self.make_work(notes="Unrelated second job")
        quote = self.make_work("quote", registration="XX10XXX")
        exact = self.proposal(f"Prepare a quote for job HQ-{first}")
        self.assertIn("estimated labour time, estimated materials, labour selling rate", exact["reply"])
        self.assertNotIn("£0", exact["reply"])
        cases = (("Prepare a quote for ZZ00ZZZ", "No unique"),
                 ("Prepare a quote for the Peugeot mirror job", "won't guess"),
                 (f"Prepare a quote for job HQ-{quote}", "non-historical native draft"),
                 ("Prepare a quote for job HQ-" + "0" * 32, "No matching native draft"))
        for message, expected in cases:
            with self.subTest(message=message):
                result = self.proposal(message)
                self.assertIn(expected, result["reply"])
                self.assertNotIn("action", result)
                self.assertNotIn(other, result["reply"])
                self.assertTrue(result["private_contact_review"])
        self.assertEqual(history(), [])

    def test_review_exact_draft_description_confirm_and_replay(self):
        ident = self.make_work()
        before = native_work_record(ident)
        review = self.proposal("Add to draft job ZZ00 ZZZ: Repair rear quarter")
        self.assertEqual(review["action"]["work_id"], ident)
        self.assertIn("Synthetic garage", review["reply"])
        self.assertIn("Repair bumper\nRepair rear quarter", review["reply"])
        self.assertEqual(native_work_record(ident)["notes"], "Repair bumper")
        self.assertEqual(history(provider_visible_only=True), [])
        token = review["action"]["token"]
        self.assertEqual(self.confirm_review(token).status_code, 200)
        self.assertEqual(self.confirm_review(token).status_code, 200)
        after = native_work_record(ident)
        self.assertEqual(after["notes"], "Repair bumper\nRepair rear quarter")
        self.assertEqual(after["revision"], before["revision"] + 1)
        for key in ("price_pence", "status", "customer_id", "vehicle_id", "service", "preferred_date", "preferred_time"):
            self.assertEqual(after[key], before[key])
        self.assertNotIn("action", self.proposal("Add to draft job ZZ00ZZZ: Repair rear quarter"))
        with connect() as db:
            self.assertEqual(db.execute("SELECT count(*) FROM hq_native_work_events WHERE work_id=? AND action='details_edited'", (ident,)).fetchone()[0], 1)

    def test_ambiguous_registration_exact_id_and_stale_draft_review(self):
        first = self.make_work()
        second = self.make_work()
        ambiguous = self.proposal("Add to draft job ZZ00ZZZ: Blend wing")
        self.assertNotIn("action", ambiguous)
        self.assertIn("No unique", ambiguous["reply"])
        review = self.proposal(f"Add to draft job HQ-{first}: Blend wing")
        token = review["action"]["token"]
        current = native_work_record(first)
        fields = {key: current[key] for key in ("service", "customer_tier", "preferred_date", "preferred_time")}
        update_native_work(first, dict(fields, notes="Different scope"), current["revision"])
        self.assertEqual(self.confirm_review(token).status_code, 409)
        self.assertEqual(native_work_record(first)["notes"], "Different scope")
        self.assertEqual(native_work_record(second)["notes"], "Repair bumper")
        self.assertNotIn("action", self.proposal(f"Add to draft quote HQ-{first}: Wrong kind"))
        self.assertNotIn("action", self.proposal("Add to draft job " + "0" * 32 + ": Not found"))

    def test_quote_review_cannot_cross_session_or_edit_approved_record(self):
        ident = self.make_work("quote")
        review = self.proposal(f"Add to draft quote {ident}: Check blend")
        token = review["action"]["token"]
        self.assertEqual(self.owner().post(self.confirm, json=dict(token=token, decision="confirm"), headers=self.headers).status_code, 400)
        self.assertEqual(self.client.post(self.confirm, json=dict(token=token, decision="confirm")).status_code, 403)
        with connect() as db:
            db.execute("UPDATE hq_work_records SET status='approved',revision=revision+1 WHERE id=?", (ident,))
        self.assertEqual(self.confirm_review(token).status_code, 400)
        self.assertEqual(native_work_record(ident)["notes"], "Repair bumper")

    def test_private_contact_review_and_confirm_use_canonical_directory(self):
        from hq_core_records import _schema
        with connect() as db:
            _schema(db)
            before = db.execute("SELECT count(*) FROM hq_customers").fetchone()[0]
        old_history = history()
        command = "Create customer: Synthetic Contact | synthetic@example.invalid | 07000 123456"
        review = self.proposal(command)
        self.assertTrue(review["private_contact_review"])
        self.assertIn("synthetic@example.invalid", review["reply"])
        self.assertEqual(history(), old_history)
        token = review["action"]["token"]
        with connect() as db:
            self.assertEqual(db.execute("SELECT count(*) FROM hq_customers").fetchone()[0], before)
        self.assertEqual(self.owner().post(self.confirm, json=dict(token=token, decision="confirm"), headers=self.headers).status_code, 400)
        self.assertEqual(self.client.post(self.confirm, json=dict(token=token, decision="confirm")).status_code, 403)
        saved = self.confirm_review(token)
        self.assertEqual(saved.status_code, 200, saved.get_data(as_text=True))
        ident = saved.json["customer_id"]
        self.assertEqual(self.confirm_review(token).json["customer_id"], ident)
        self.assertEqual(self.client.get("/hq/customers/" + ident).status_code, 200)
        with connect() as db:
            row = db.execute("SELECT * FROM hq_customers WHERE id=?", (ident,)).fetchone()
            self.assertEqual(row["email"], "synthetic@example.invalid")
            self.assertIsNone(row["source_request_id"])
            self.assertEqual(db.execute("SELECT count(*) FROM hq_customers").fetchone()[0], before + 1)
            self.assertEqual(db.execute("SELECT count(*) FROM hq_standalone_customer_events WHERE customer_id=?", (ident,)).fetchone()[0], 1)
            self.assertEqual(db.execute("SELECT count(*) FROM hq_vehicles WHERE customer_id=?", (ident,)).fetchone()[0], 0)
            self.assertEqual(db.execute("SELECT count(*) FROM hq_work_records WHERE customer_id=?", (ident,)).fetchone()[0], 0)
        self.assertNotIn("action", self.proposal(command))
        self.assertEqual(history(), old_history)

    def test_contact_review_rejects_invalid_and_concurrent_duplicate(self):
        for bad in ("Create customer: Synthetic | invalid email | ",
                    "Create customer: Synthetic | |",
                    "Add new customer Synthetic without contact details"):
            result = self.proposal(bad)
            self.assertTrue(result["private_contact_review"])
            self.assertNotIn("action", result)
        first = self.proposal("Create customer: First Synthetic | first@example.invalid | 07000 123456")
        second = self.proposal("Create customer: Second Synthetic | second@example.invalid | 07000123456")
        self.assertEqual(self.confirm_review(first["action"]["token"]).status_code, 200)
        self.assertEqual(self.confirm_review(second["action"]["token"]).status_code, 400)
        self.assertNotIn("action", self.proposal("Create customer: Second Synthetic | second@example.invalid | 07000123456"))

    def test_private_vehicle_review_confirm_replay_and_collision(self):
        contact = self.proposal("Create customer: Synthetic Vehicle Owner | vehicle@example.invalid | ")
        customer = self.confirm_review(contact["action"]["token"]).json["customer_id"]
        previous = history()
        command = f"Create vehicle for {customer}: Ford | Focus | 2020 | AB12 CDE"
        review = self.proposal(command)
        self.assertTrue(review["private_contact_review"])
        self.assertIn("Synthetic Vehicle Owner", review["reply"])
        self.assertEqual(history(), previous)
        token = review["action"]["token"]
        with connect() as db:
            self.assertEqual(db.execute("SELECT count(*) FROM hq_vehicles").fetchone()[0], 0)
        self.assertEqual(self.owner().post(self.confirm, json=dict(token=token, decision="confirm"), headers=self.headers).status_code, 400)
        self.assertEqual(self.client.post(self.confirm, json=dict(token=token, decision="confirm")).status_code, 403)
        duplicate = self.proposal(command)
        saved = self.confirm_review(token)
        self.assertEqual(saved.status_code, 200, saved.get_data(as_text=True))
        ident = saved.json["vehicle_id"]
        self.assertEqual(saved.json["customer_id"], customer)
        self.assertEqual(self.confirm_review(token).json["vehicle_id"], ident)
        self.assertEqual(self.confirm_review(duplicate["action"]["token"]).status_code, 400)
        self.assertNotIn("action", self.proposal(command))
        with connect() as db:
            row = db.execute("SELECT * FROM hq_vehicles WHERE id=?", (ident,)).fetchone()
            self.assertEqual(row["customer_id"], customer)
            self.assertEqual(row["registration"], "AB12 CDE")
            self.assertEqual(db.execute("SELECT count(*) FROM hq_standalone_vehicle_events").fetchone()[0], 1)
            self.assertEqual(db.execute("SELECT count(*) FROM hq_work_records").fetchone()[0], 0)
        self.assertEqual(history(), previous)

    def test_private_vehicle_review_rejects_stale_customer_and_invalid_fields(self):
        contact = self.proposal("Create customer: Original Synthetic | stale@example.invalid | ")
        customer = self.confirm_review(contact["action"]["token"]).json["customer_id"]
        for command in (f"Create vehicle for {customer}: Ford | Focus | 9999 | AB12 CDE",
                        f"Create vehicle for {customer}: Ford | Focus | 2020 | ",
                        "Add new vehicle without an exact customer ID"):
            result = self.proposal(command)
            self.assertTrue(result["private_contact_review"])
            self.assertNotIn("action", result)
        review = self.proposal(f"Create vehicle for {customer}: Ford | Focus | 2020 | AB12 CDE")
        with connect() as db:
            db.execute("UPDATE hq_customers SET name='Changed Synthetic' WHERE id=?", (customer,))
        self.assertEqual(self.confirm_review(review["action"]["token"]).status_code, 409)
        with connect() as db:
            self.assertEqual(db.execute("SELECT count(*) FROM hq_vehicles").fetchone()[0], 0)

    def test_workshop_estimate_review_saves_only_native_plan_and_replays(self):
        ident = self.make_work("quote")
        before = native_work_record(ident)
        command = f"Set draft estimate HQ-{ident}: 390 min | £54 materials | £70/h"
        review = self.proposal(command)
        self.assertIn("not measured time", review["reply"])
        self.assertIn("£54.00", review["reply"])
        self.assertEqual(native_work_record(ident)["planned_minutes"], before["planned_minutes"])
        self.assertEqual(history(provider_visible_only=True), [])
        token = review["action"]["token"]
        self.assertEqual(self.owner().post(self.confirm, json=dict(token=token, decision="confirm"), headers=self.headers).status_code, 400)
        self.assertEqual(self.confirm_review(token).status_code, 200)
        self.assertEqual(self.confirm_review(token).status_code, 200)
        after = native_work_record(ident)
        self.assertEqual(after["planned_minutes"], 390)
        self.assertEqual(after["planned_material_pence"], 5400)
        self.assertEqual(after["planned_sale_rate_pence"], 7000)
        self.assertEqual(after["revision"], before["revision"] + 1)
        for key in ("price_pence", "deposit_pence", "status", "notes", "customer_id", "vehicle_id"):
            self.assertEqual(after[key], before[key])
        self.assertNotIn("action", self.proposal(command))

    def test_detailed_workshop_plan_persists_and_protects_stage_breakdown(self):
        ident = self.make_work("quote")
        before = native_work_record(ident)
        command = (f"Set draft estimate HQ-{ident}: prep=60 | repair=120 | colour=30 | priming=30 | "
                   "paint=45 | finishing=30 | reassembly=15 | blending=0 | £54 materials | £70/h | nonoverlap")
        for bad in (command.replace(" | blending=0", ""), command.replace(" | nonoverlap", ""),
                    command.replace("paint=45", "paint=0.5")):
            self.assertNotIn("action", self.proposal(bad))
        review = self.proposal(command)
        self.assertIn("330 minutes", review["reply"])
        self.assertIn("Priming: 30 min", review["reply"])
        self.assertEqual(native_work_record(ident)["planned_stages"], {})
        token = review["action"]["token"]
        self.assertEqual(self.confirm_review(token).status_code, 200)
        self.assertEqual(self.confirm_review(token).status_code, 200)
        after = native_work_record(ident)
        self.assertEqual(after["planned_minutes"], 330)
        self.assertEqual(after["planned_stages"]["paint"], 45)
        self.assertEqual(after["planned_stages"]["blending"], 0)
        self.assertEqual(after["revision"], before["revision"] + 1)
        for key in ("price_pence", "deposit_pence", "status", "notes"):
            self.assertEqual(after[key], before[key])
        self.assertNotIn("action", self.proposal(command))
        self.assertNotIn("action", self.proposal(f"Set draft estimate {ident}: 331 min | £54 materials | £70/h"))
        route = f"/hq/work/{ident}/review"
        page = self.client.get(route)
        self.assertEqual(page.status_code, 200)
        self.assertIn("Saved detailed labour estimates", page.get_data(as_text=True))
        # Ordinary aggregate material edits preserve the detailed stage estimates.
        self.assertEqual(self.client.post(route, data=dict(csrf="csrf", revision=after["revision"],
            action="plan", planned_minutes="330", planned_material="55", planned_sale_rate="70")).status_code, 303)
        self.assertEqual(native_work_record(ident)["planned_stages"], after["planned_stages"])
        # An old confirmation cannot silently replace a newer plan.
        self.assertEqual(self.confirm_review(token).status_code, 409)
        current = native_work_record(ident)
        fields = dict(csrf="csrf", revision=current["revision"], action="plan",
                      planned_minutes="300", planned_material="55", planned_sale_rate="70")
        self.assertEqual(self.client.post(route, data=fields).status_code, 400)
        self.assertEqual(self.client.post(route, data=dict(fields, clear_stages="yes")).status_code, 303)
        self.assertEqual(native_work_record(ident)["planned_stages"], {})
        self.assertEqual(native_work_record(ident)["planned_minutes"], 300)

    def test_workshop_estimate_rejects_stale_approved_and_invalid_inputs(self):
        ident = self.make_work("quote")
        command = f"Set draft estimate {ident}: 390 min | £54 materials | £70/h"
        for bad in (command.replace("390", "0"), command.replace("£54", "£-54"),
                    command.replace("£70/h", "£10001/h"), command.replace(ident, "ZZ00ZZZ")):
            self.assertNotIn("action", self.proposal(bad))
        token = self.proposal(command)["action"]["token"]
        current = native_work_record(ident)
        fields = {key: current[key] for key in ("service", "customer_tier", "preferred_date", "preferred_time")}
        update_native_work(ident, dict(fields, notes="Scope changed"), current["revision"])
        self.assertEqual(self.confirm_review(token).status_code, 409)
        token = self.proposal(command)["action"]["token"]
        with connect() as db:
            db.execute("UPDATE hq_work_records SET status='approved',revision=revision+1 WHERE id=?", (ident,))
        self.assertEqual(self.confirm_review(token).status_code, 400)
        self.assertNotIn("action", self.proposal(command))
        self.assertIsNone(native_work_record(ident)["planned_minutes"])

    def test_review_create_draft_reuses_existing_customer_vehicle_and_blocks_duplicates(self):
        existing = native_work_record(self.make_work())
        command = "Create draft quote for ZZ00 ZZZ: Bodywork & Paint | trade | Repair rear quarter"
        first = self.proposal(command)
        other = self.proposal(command)
        self.assertIn("Synthetic garage", first["reply"])
        self.assertIn("unpriced draft", first["reply"])
        with connect() as db:
            self.assertEqual(db.execute("SELECT count(*) FROM hq_work_records").fetchone()[0], 1)
        self.assertEqual(history(provider_visible_only=True), [])
        token = first["action"]["token"]
        self.assertEqual(self.owner().post(self.confirm, json=dict(token=token, decision="confirm"), headers=self.headers).status_code, 400)
        saved = self.confirm_review(token)
        self.assertEqual(saved.status_code, 200, saved.get_data(as_text=True))
        ident = saved.json["work_id"]
        self.assertEqual(self.confirm_review(token).json["work_id"], ident)
        self.assertEqual(self.confirm_review(other["action"]["token"]).status_code, 409)
        self.assertNotIn("action", self.proposal(command))
        row = native_work_record(ident)
        for key in ("customer_id", "vehicle_id"):
            self.assertEqual(row[key], existing[key])
        self.assertEqual(row["status"], "draft")
        self.assertEqual(row["kind"], "quote")
        self.assertEqual(row["notes"], "Repair rear quarter")
        self.assertIsNone(row["price_pence"])
        with connect() as db:
            for table, count in (("hq_customers", 1), ("hq_vehicles", 1), ("hq_work_records", 2)):
                self.assertEqual(db.execute("SELECT count(*) FROM " + table).fetchone()[0], count)
            self.assertEqual(db.execute("SELECT count(*) FROM hq_native_work_events WHERE work_id=? AND action='created'", (ident,)).fetchone()[0], 1)

    def test_review_create_draft_rejects_stale_vehicle_ambiguous_registration_and_invalid_service(self):
        row = native_work_record(self.make_work())
        command = "Create draft job for ZZ00ZZZ: Bodywork & Paint | trade | Repair wing"
        review = self.proposal(command)
        self.make_work()
        self.assertNotIn("action", self.proposal(command))
        self.assertEqual(self.confirm_review(review["action"]["token"]).status_code, 409)
        exact = command.replace("ZZ00ZZZ", row["vehicle_id"])
        self.assertNotIn("action", self.proposal(exact.replace("Bodywork & Paint", "Unknown service")))
        token = self.proposal(exact)["action"]["token"]
        with connect() as db:
            db.execute("UPDATE hq_vehicles SET registration='ZZ00AAA' WHERE id=?", (row["vehicle_id"],))
        self.assertEqual(self.confirm_review(token).status_code, 409)
        with connect() as db:
            self.assertEqual(db.execute("SELECT count(*) FROM hq_work_records").fetchone()[0], 2)

    def material_job(self):
        ident = self.make_work()
        with connect() as db:
            db.execute("UPDATE hq_work_records SET status='in_progress',price_pence=55000 WHERE id=?", (ident,))
        return ident

    def material_command(self, ident, quantity="150", unit="ml", name="MaxMeyer 8000 7.5 L kit"):
        return f"Record measured material HQ-{ident}: {quantity} {unit} of {name}"

    def test_recorded_job_cost_review_is_private_and_distinguishes_missing_costs(self):
        ident = self.material_job()
        command = f"Review recorded job costs HQ-{ident}"
        before = native_work_record(ident)
        saved_history = history()
        review = self.proposal(command)
        self.assertTrue(review["private_contact_review"])
        self.assertNotIn("action", review)
        self.assertIn("Combined recorded cost incomplete", review["reply"])
        self.assertIn("Approved customer price: £550.00", review["reply"])
        self.assertNotIn("Approved price less recorded allocations:", review["reply"])
        self.assertEqual(history(), saved_history)
        self.assertEqual(native_work_record(ident)["revision"], before["revision"])
        for invalid in ("ZZ00ZZZ", "f" * 32, ident + " and change price"):
            rejected = self.proposal("Review job costs " + invalid)
            self.assertNotIn("action", rejected)
            self.assertTrue(rejected["private_contact_review"])
            self.assertNotIn("£550.00", rejected["reply"])
        quote = self.make_work(kind="quote")
        self.assertIn("not a job", self.proposal("Review job costs " + quote)["reply"])

    def test_recorded_job_cost_review_matches_native_snapshot_and_excludes_voids(self):
        ident = self.material_job()
        self.finished_timer(ident)
        command = f"Review job costs HQ-{ident}"
        self.assertIn("unsaved timer", self.proposal(command)["reply"])
        for entry in (f"Review finished timer HQ-{ident}: repair | £25.50/h internal cost",
                      self.material_command(ident), self.expense_command(ident)):
            self.assertEqual(self.confirm_review(self.proposal(entry)["action"]["token"]).status_code, 200)
        before = native_work_record(ident)
        saved_history = history()
        result = self.proposal(command)
        self.assertNotIn("action", result)
        self.assertIn("Saved working time: 62 min", result["reply"])
        self.assertIn("Internal labour: £26.35", result["reply"])
        self.assertIn("Materials: £2.00", result["reply"])
        self.assertIn("Other expenses / allocated overhead: £12.50", result["reply"])
        self.assertIn("Combined recorded allocations: £40.85", result["reply"])
        self.assertIn("Approved price less recorded allocations: £509.15", result["reply"])
        self.assertIn("Not final profit", result["reply"])
        self.assertNotIn("unsaved timer", result["reply"])
        self.assertEqual(history(), saved_history)
        self.assertEqual(native_work_record(ident)["revision"], before["revision"])
        after = material_ledger_snapshot(ident)
        with app.app_context():
            void_work_material(ident, after["entries"][0]["entry_id"], after["revision"], "owner")
        result = self.proposal(command)
        self.assertIn("Combined recorded cost incomplete; known costs so far: £38.85", result["reply"])
        self.assertNotIn("Approved price less recorded allocations:", result["reply"])

    def test_measured_material_review_and_confirm_replay_reuses_cost_ledger(self):
        ident = self.material_job()
        before = material_ledger_snapshot(ident)
        review = self.proposal(self.material_command(ident))
        self.assertEqual(review["action"]["work_id"], ident)
        self.assertIn("£2.00", review["reply"])
        self.assertEqual(material_ledger_snapshot(ident)["entry_count"], 0)
        self.assertEqual(history(provider_visible_only=True), [])
        token = review["action"]["token"]
        self.assertEqual(self.owner().post(self.confirm, json=dict(token=token, decision="confirm"), headers=self.headers).status_code, 400)
        self.assertEqual(self.confirm_review(token).status_code, 200)
        self.assertEqual(self.confirm_review(token).status_code, 200)
        after = material_ledger_snapshot(ident)
        self.assertEqual(after["entry_count"], 1)
        self.assertEqual(after["actual_material_cost_pence"], 200)
        self.assertEqual(after["entries"][0]["quantity_milli"], 150000)
        self.assertEqual(after["price_pence"], before["price_pence"])
        self.assertEqual(after["status"], before["status"])
        self.assertEqual(after["revision"], before["revision"] + 1)
        self.assertNotIn("action", self.proposal(self.material_command(ident)))
        with app.app_context():
            void_work_material(ident, after["entries"][0]["entry_id"], after["revision"], "owner")
        self.assertEqual(self.confirm_review(token).status_code, 400)
        self.assertEqual(material_ledger_snapshot(ident)["entry_count"], 0)

    def test_material_review_rejects_nonexact_or_invalid_and_stale_cost_basis(self):
        ident = self.material_job()
        for command in (
            self.material_command(ident, unit="g"),
            self.material_command(ident, quantity="0"),
            self.material_command(ident, name="MaxMeyer"),
            self.material_command(self.make_work()),
            self.material_command("0" * 32),
            "Record measured material ZZ00ZZZ: 150 ml of MaxMeyer 8000 7.5 L kit",
        ):
            self.assertNotIn("action", self.proposal(command))
        token = self.proposal(self.material_command(ident))["action"]["token"]
        self.create_kit("MaxMeyer 8000 7.5 L kit", product_id=self.kit, product_revision="1", price="120")
        self.assertEqual(self.confirm_review(token).status_code, 409)
        token = self.proposal(self.material_command(ident))["action"]["token"]
        with connect() as db:
            db.execute("UPDATE hq_work_records SET revision=revision+1 WHERE id=?", (ident,))
        self.assertEqual(self.confirm_review(token).status_code, 409)
        self.assertEqual(material_ledger_snapshot(ident)["entry_count"], 0)

    def test_measured_direct_material_review_preserves_explicit_total_and_source(self):
        ident = self.material_job()
        command = f"Record measured material HQ-{ident}: 150 ml of Octoral mixed basecoat | actual cost £2.97 | source Mix SYN-001"
        before = material_ledger_snapshot(ident)
        review = self.proposal(command)
        self.assertIn("£2.97", review["reply"])
        self.assertIn("Mix SYN-001", review["reply"])
        self.assertEqual(history(provider_visible_only=True), [])
        self.assertEqual(material_ledger_snapshot(ident)["entry_count"], 0)
        token = review["action"]["token"]
        self.assertEqual(self.owner().post(self.confirm, json=dict(token=token, decision="confirm"), headers=self.headers).status_code, 400)
        self.assertEqual(self.confirm_review(token).status_code, 200)
        self.assertEqual(self.confirm_review(token).status_code, 200)
        after = material_ledger_snapshot(ident)
        self.assertEqual(after["entry_count"], 1)
        self.assertEqual(after["actual_material_cost_pence"], 297)
        self.assertEqual(after["entries"][0]["quantity_milli"], 150000)
        self.assertEqual(after["entries"][0]["source_note"], "Owner-entered actual cost: Mix SYN-001")
        self.assertEqual(after["price_pence"], before["price_pence"])
        self.assertEqual(after["status"], before["status"])
        self.assertNotIn("action", self.proposal(command))
        with app.app_context():
            void_work_material(ident, after["entries"][0]["entry_id"], after["revision"], "owner")
        self.assertEqual(self.confirm_review(token).status_code, 400)

    def test_private_material_cost_correction_preserves_usage_and_source(self):
        ident = self.material_job()
        other = self.material_job()
        command = f"Record measured material HQ-{ident}: 150 ml of Octoral mixed basecoat | actual cost £2.97 | source Mix SYN-001"
        self.assertEqual(self.confirm_review(self.proposal(command)["action"]["token"]).status_code, 200)
        before = material_ledger_snapshot(ident)
        original = before["entries"][0]
        saved_history = history()
        listing = self.proposal(f"Review job materials HQ-{ident}")
        self.assertTrue(listing["private_contact_review"])
        self.assertIn(original["entry_id"], listing["reply"])
        self.assertNotIn("action", listing)
        correction = f"Correct job material HQ-{ident} entry {original['entry_id']}: £3.25 | Synthetic mixing receipt"
        for bad in (correction.replace(ident, other, 1), correction.replace("£3.25", "£2.97"),
                    correction.replace("£3.25", "£3.255"), correction.split("|")[0] + "|"):
            result = self.proposal(bad)
            self.assertTrue(result["private_contact_review"])
            self.assertNotIn("action", result)
        review = self.proposal(correction)
        self.assertTrue(review["private_contact_review"])
        self.assertIn("£2.97 → £3.25", review["reply"])
        self.assertEqual(material_ledger_snapshot(ident)["revision"], before["revision"])
        self.assertEqual(history(), saved_history)
        token = review["action"]["token"]
        competing = self.proposal(correction)["action"]["token"]
        self.assertEqual(self.owner().post(self.confirm, json=dict(token=token, decision="confirm"), headers=self.headers).status_code, 400)
        self.assertEqual(self.client.post(self.confirm, json=dict(token=token, decision="confirm")).status_code, 403)
        self.assertEqual(self.confirm_review(token).status_code, 200)
        self.assertEqual(self.confirm_review(token).status_code, 200)
        self.assertEqual(self.confirm_review(competing).status_code, 409)
        after = material_ledger_snapshot(ident)
        self.assertEqual(after["entry_count"], 1)
        self.assertEqual(after["actual_material_cost_pence"], 325)
        self.assertEqual(after["price_pence"], before["price_pence"])
        self.assertEqual(len(after["entries"]), 2)
        active = next(e for e in after["entries"] if e["voided_at"] is None)
        for key in ("material_name", "quantity_milli", "unit", "source_note"):
            self.assertEqual(active[key], original[key])
        self.assertEqual(active["corrected_from"], original["entry_id"])
        self.assertEqual(active["correction_reason"], "Synthetic mixing receipt")
        self.assertNotIn("action", self.proposal(correction))
        unknown = self.proposal(f"Correct job material HQ-{ident} entry {active['entry_id']}: unknown | Receipt not verified")
        self.assertEqual(self.confirm_review(unknown["action"]["token"]).status_code, 200)
        final = material_ledger_snapshot(ident)
        self.assertEqual(final["entry_count"], 1)
        self.assertIsNone(final["actual_material_cost_pence"])
        self.assertEqual(final["unknown_cost_count"], 1)
        self.assertEqual(self.confirm_review(token).status_code, 409)
        self.assertEqual(history(), saved_history)

    def test_measured_direct_material_rejects_missing_evidence_and_stale_review(self):
        ident = self.material_job()
        prefix = f"Record measured material HQ-{ident}: "
        for details in ("150 ml of Mixed basecoat | actual cost £2.97",
                        "150 ml of Mixed basecoat | actual cost £2.971 | source MIX",
                        "1.5 each of Clip | actual cost £2.97 | source MIX",
                        "0 ml of Mixed basecoat | actual cost £2.97 | source MIX",
                        "150 ml of Mixed basecoat | actual cost £2.97 | source   "):
            self.assertNotIn("action", self.proposal(prefix + details))
        token = self.proposal(prefix + "150 ml of Mixed basecoat | actual cost £2.97 | source MIX")["action"]["token"]
        with connect() as db:
            db.execute("UPDATE hq_work_records SET revision=revision+1 WHERE id=?", (ident,))
        self.assertEqual(self.confirm_review(token).status_code, 409)
        self.assertEqual(material_ledger_snapshot(ident)["entry_count"], 0)

    def material_batch_command(self, ident):
        return (f"Record measured materials HQ-{ident}: 150 ml of MaxMeyer 8000 7.5 L kit; "
                "100 ml of Mixed basecoat | actual cost £2.97 | source Mix SYN-001")

    def test_reviewed_material_batch_atomic_save_replay_and_reverse(self):
        ident = self.material_job()
        before = material_ledger_snapshot(ident)
        command = self.material_batch_command(ident)
        review = self.proposal(command)
        self.assertIn("£4.97", review["reply"])
        self.assertIn("Mix SYN-001", review["reply"])
        self.assertEqual(history(provider_visible_only=True), [])
        self.assertEqual(material_ledger_snapshot(ident)["entry_count"], 0)
        token = review["action"]["token"]
        self.assertEqual(self.owner().post(self.confirm, json=dict(token=token, decision="confirm"), headers=self.headers).status_code, 400)
        self.assertEqual(self.confirm_review(token).status_code, 200)
        self.assertEqual(self.confirm_review(token).status_code, 200)
        after = material_ledger_snapshot(ident)
        self.assertEqual(after["entry_count"], 2)
        self.assertEqual(after["actual_material_cost_pence"], 497)
        self.assertEqual(after["revision"], before["revision"] + 2)
        self.assertEqual(after["price_pence"], before["price_pence"])
        self.assertEqual(after["status"], before["status"])
        self.assertNotIn("action", self.proposal(command))
        with app.app_context():
            void_work_material(ident, after["entries"][0]["entry_id"], after["revision"], "owner")
        self.assertEqual(self.confirm_review(token).status_code, 400)
        self.assertEqual(material_ledger_snapshot(ident)["entry_count"], 1)

    def test_material_batch_rolls_back_first_line_when_second_pack_is_stale(self):
        ident = self.material_job()
        command = (f"Record measured materials HQ-{ident}: "
                   "100 ml of Mixed basecoat | actual cost £2.97 | source Mix SYN-001; "
                   "150 ml of MaxMeyer 8000 7.5 L kit")
        token = self.proposal(command)["action"]["token"]
        before = material_ledger_snapshot(ident)
        self.create_kit("MaxMeyer 8000 7.5 L kit", product_id=self.kit, product_revision="1", price="120")
        self.assertEqual(self.confirm_review(token).status_code, 409)
        after = material_ledger_snapshot(ident)
        self.assertEqual(after["entry_count"], 0)
        self.assertEqual(after["revision"], before["revision"])
        with connect() as db:
            self.assertEqual(db.execute("SELECT count(*) FROM hq_material_calculated_entries WHERE work_id=?", (ident,)).fetchone()[0], 0)

    def test_material_batch_rejects_duplicates_invalid_and_changed_job(self):
        ident = self.material_job()
        prefix = f"Record measured materials HQ-{ident}: "
        line = "150 ml of MaxMeyer 8000 7.5 L kit"
        for details in (line, line + "; " + line, line + "; 0 ml of Mixed basecoat",
                        line + "; 100 ml of Mixed basecoat | actual cost £2.97",
                        line + "; " + line + "; " + line + "; " + line + "; " + line):
            self.assertNotIn("action", self.proposal(prefix + details))
        token = self.proposal(self.material_batch_command(ident))["action"]["token"]
        other = self.proposal(self.material_command(ident))["action"]["token"]
        self.assertEqual(self.confirm_review(other).status_code, 200)
        self.assertIn(self.confirm_review(token).status_code, (400, 409))
        self.assertEqual(material_ledger_snapshot(ident)["entry_count"], 1)

    def finished_timer(self, ident):
        with app.app_context(), patch("hq_work_timer.now", return_value=1000):
            timer_transition(ident, "start", -1, uuid.uuid4().hex)
            timer = timer_snapshot(ident)
        with app.app_context(), patch("hq_work_timer.now", return_value=4725):
            timer_transition(ident, "finish", timer["revision"], uuid.uuid4().hex, timer["id"])
        return timer["id"]

    def test_review_finished_timer_saves_actual_minutes_once_without_assumed_rate(self):
        ident = self.material_job()
        timer_id = self.finished_timer(ident)
        command = f"Review finished timer HQ-{ident}: repair"
        review = self.proposal(command)
        self.assertIn("Save 62 whole minutes", review["reply"])
        self.assertEqual(review["action"]["work_id"], ident)
        self.assertEqual(time_ledger_snapshot(ident)["entry_count"], 0)
        self.assertEqual(history(provider_visible_only=True), [])
        token = review["action"]["token"]
        self.assertEqual(self.owner().post(self.confirm, json=dict(token=token, decision="confirm"), headers=self.headers).status_code, 400)
        self.assertEqual(self.confirm_review(token).status_code, 200)
        self.assertEqual(self.confirm_review(token).status_code, 200)
        after = time_ledger_snapshot(ident)
        self.assertEqual(after["minutes_total"], 62)
        self.assertEqual(after["entry_count"], 1)
        self.assertEqual(after["entries"][0]["stage"], "repair")
        self.assertIsNone(after["actual_labour_cost_pence"])
        self.assertEqual(after["price_pence"], 55000)
        with connect() as db:
            self.assertEqual(db.execute("SELECT state FROM hq_timer_sessions WHERE id=?", (timer_id,)).fetchone()[0], "saved")
        self.assertNotIn("action", self.proposal(command))
        with app.app_context():
            void_work_time(ident, after["entries"][0]["entry_id"], after["revision"], "owner")
        self.assertEqual(self.confirm_review(token).status_code, 409)
        self.assertEqual(time_ledger_snapshot(ident)["entry_count"], 0)

    def test_finished_timer_explicit_internal_rate_is_reviewed_and_saved_once(self):
        ident = self.material_job()
        self.finished_timer(ident)
        command = f"Review finished timer HQ-{ident}: repair"
        for suffix in (" | £70/h", " | £70/h selling rate", " | £25.001/h internal cost",
                       " | £10001/h internal cost"):
            self.assertNotIn("action", self.proposal(command + suffix))
        before = native_work_record(ident)
        review = self.proposal(command + " | £25.50/h internal cost")
        self.assertIn("£25.50/h", review["reply"])
        self.assertIn("£26.35", review["reply"])
        self.assertIn("not the customer selling rate", review["reply"])
        self.assertEqual(time_ledger_snapshot(ident)["entry_count"], 0)
        competing = self.proposal(command + " | £30/h internal cost")["action"]["token"]
        token = review["action"]["token"]
        self.assertEqual(self.owner().post(self.confirm, json=dict(token=token, decision="confirm"),
                                          headers=self.headers).status_code, 400)
        self.assertEqual(self.confirm_review(token).status_code, 200)
        self.assertEqual(self.confirm_review(token).status_code, 200)
        self.assertEqual(self.confirm_review(competing).status_code, 409)
        after = time_ledger_snapshot(ident)
        self.assertEqual(after["entry_count"], 1)
        self.assertEqual(after["minutes_total"], 62)
        self.assertEqual(after["entries"][0]["hourly_cost_pence"], 2550)
        self.assertEqual(after["actual_labour_cost_pence"], 2635)
        self.assertEqual(after["price_pence"], before["price_pence"])
        with app.app_context():
            void_work_time(ident, after["entries"][0]["entry_id"], after["revision"], "owner")
        self.assertEqual(self.confirm_review(token).status_code, 409)

    def test_private_saved_time_corrections_preserve_original_timer_and_cost(self):
        ident = self.material_job()
        other = self.material_job()
        timer_id = self.finished_timer(ident)
        command = f"Review finished timer HQ-{ident}: repair | £25.50/h internal cost"
        self.assertEqual(self.confirm_review(self.proposal(command)["action"]["token"]).status_code, 200)
        before = time_ledger_snapshot(ident)
        original = before["entries"][0]
        saved_history = history()
        listing = self.proposal(f"Review job time HQ-{ident}")
        self.assertTrue(listing["private_contact_review"])
        self.assertIn(original["entry_id"], listing["reply"])
        self.assertNotIn("action", listing)
        command = f"Correct job time HQ-{ident} entry {original['entry_id']}: 45 min | Synthetic break correction"
        for bad in (command.replace(ident, other, 1), command.replace("45 min", "63 min"),
                    command.replace("45 min", "62 min"), command.replace("45 min", "0 min"),
                    command.replace("45 min", "£70/h selling rate"), command.split("|")[0] + "|"):
            review = self.proposal(bad)
            self.assertTrue(review["private_contact_review"])
            self.assertNotIn("action", review)
        review = self.proposal(command)
        self.assertTrue(review["private_contact_review"])
        self.assertIn("62 → 45", review["reply"])
        self.assertIn("£26.35 → £19.13", review["reply"])
        self.assertEqual(time_ledger_snapshot(ident)["revision"], before["revision"])
        self.assertEqual(history(), saved_history)
        token = review["action"]["token"]
        competing = self.proposal(command)["action"]["token"]
        self.assertEqual(self.owner().post(self.confirm, json=dict(token=token, decision="confirm"), headers=self.headers).status_code, 400)
        self.assertEqual(self.client.post(self.confirm, json=dict(token=token, decision="confirm")).status_code, 403)
        self.assertEqual(self.confirm_review(token).status_code, 200)
        self.assertEqual(self.confirm_review(token).status_code, 200)
        self.assertEqual(self.confirm_review(competing).status_code, 409)
        after = time_ledger_snapshot(ident)
        self.assertEqual(after["minutes_total"], 45)
        self.assertEqual(after["actual_labour_cost_pence"], 1913)
        self.assertEqual(after["price_pence"], before["price_pence"])
        active = next(e for e in after["entries"] if e["voided_at"] is None)
        self.assertEqual(active["minutes_corrected_from"], original["entry_id"])
        self.assertEqual(active["minute_correction_reason"], "Synthetic break correction")
        self.assertEqual(active["stage"], original["stage"])
        self.assertEqual(active["hourly_cost_pence"], original["hourly_cost_pence"])
        with connect() as db:
            self.assertEqual(db.execute("SELECT state FROM hq_timer_sessions WHERE id=?", (timer_id,)).fetchone()[0], "saved")
        rate = self.proposal(f"Correct job time HQ-{ident} entry {active['entry_id']}: £30/h internal cost | Verified synthetic rate")
        self.assertIn("£19.13 → £22.50", rate["reply"])
        rate_token = rate["action"]["token"]
        self.assertEqual(self.confirm_review(rate_token).status_code, 200)
        self.assertEqual(self.confirm_review(token).status_code, 409)
        after = time_ledger_snapshot(ident)
        self.assertEqual(after["minutes_total"], 45)
        self.assertEqual(after["actual_labour_cost_pence"], 2250)
        active = next(e for e in after["entries"] if e["voided_at"] is None)
        unknown = self.proposal(f"Correct job time HQ-{ident} entry {active['entry_id']}: unknown | Rate evidence withdrawn")
        self.assertEqual(self.confirm_review(unknown["action"]["token"]).status_code, 200)
        self.assertEqual(self.confirm_review(rate_token).status_code, 409)
        after = time_ledger_snapshot(ident)
        self.assertEqual(after["entry_count"], 1)
        self.assertEqual(after["minutes_total"], 45)
        self.assertIsNone(after["actual_labour_cost_pence"])
        self.assertEqual(history(), saved_history)

    def test_same_length_timer_sessions_identified_by_exact_saved_dates(self):
        ident = self.material_job()
        entries = []
        sessions = []
        for start, saved_at in ((1000, "2026-11-01T10:00:00+00:00"),
                                (87400, "2026-11-02T10:00:00+00:00")):
            with app.app_context(), patch("hq_work_timer.now", return_value=start):
                timer_transition(ident, "start", -1, uuid.uuid4().hex)
                timer = timer_snapshot(ident)
            with app.app_context(), patch("hq_work_timer.now", return_value=start+3725):
                timer_transition(ident, "finish", timer["revision"], uuid.uuid4().hex, timer["id"])
            sessions.append(timer["id"])
            review = self.proposal(f"Review finished timer HQ-{ident}: repair | £25.50/h internal cost")
            with patch("hq_work_time._now", return_value=saved_at):
                self.assertEqual(self.confirm_review(review["action"]["token"]).status_code, 200)
            entries.append(next(e for e in time_ledger_snapshot(ident)["entries"] if e["created_at"] == saved_at))
        first, second = entries
        self.assertNotEqual(first["entry_id"], second["entry_id"])
        self.assertEqual((first["minutes"], first["stage"]), (second["minutes"], second["stage"]))
        listing = self.proposal(f"Review job time HQ-{ident}")
        self.assertNotIn("action", listing)
        for entry, date in ((first, "2026-11-01"), (second, "2026-11-02")):
            line = next(x for x in listing["reply"].splitlines() if entry["entry_id"] in x)
            self.assertIn("Entry ID " + entry["entry_id"], line)
            self.assertIn("Entry saved: " + date + " 10:00:00 UTC", line)
            self.assertIn("posting time, not work time", line)
            self.assertIn("Work interval: not recorded in this ledger entry", line)
        before = time_ledger_snapshot(ident)
        review = self.proposal(f"Correct job time HQ-{ident} entry {first['entry_id']}: 45 min | Synthetic correction")
        self.assertIn(first["entry_id"], review["reply"])
        self.assertIn("2026-11-01 10:00:00 UTC", review["reply"])
        self.assertNotIn("2026-11-02", review["reply"])
        self.assertEqual(time_ledger_snapshot(ident)["revision"], before["revision"])
        with patch("hq_work_time._now", return_value="2026-11-03T10:00:00+00:00"):
            self.assertEqual(self.confirm_review(review["action"]["token"]).status_code, 200)
        after = time_ledger_snapshot(ident)
        active = {e["entry_id"]: e for e in after["entries"] if e["voided_at"] is None}
        self.assertEqual(active[second["entry_id"]]["minutes"], 62)
        self.assertNotIn(first["entry_id"], active)
        replacement = next(e for e in active.values() if e["minutes_corrected_from"] == first["entry_id"])
        self.assertEqual(replacement["minutes"], 45)
        self.assertEqual(after["minutes_total"], 107)
        listing = self.proposal(f"Review job time HQ-{ident}")
        line = next(x for x in listing["reply"].splitlines() if replacement["entry_id"] in x)
        self.assertIn("Entry saved: 2026-11-03 10:00:00 UTC (posting time, not work time)", line)
        self.assertIn("Work interval: not recorded in this ledger entry", line)
        with connect() as db:
            for sid in sessions:
                self.assertEqual(db.execute("SELECT state FROM hq_timer_sessions WHERE id=?", (sid,)).fetchone()[0], "saved")

    def test_saved_time_interval_is_independent_of_posting_and_correction_date(self):
        ident = self.material_job()
        command = (f"Record earlier time HQ-{ident}: 2020-01-02T16:55+00:00 | "
                   "2020-01-02T18:00+00:00 | 60 min | repair | £25.50/h internal cost | nonoverlap")
        review = self.proposal(command)
        with patch("hq_work_time._now", return_value="2026-11-01T10:00:00+00:00"):
            self.assertEqual(self.confirm_review(review["action"]["token"]).status_code, 200)
        entry = time_ledger_snapshot(ident)["entries"][0]
        correction = self.proposal(f"Correct job time HQ-{ident} entry {entry['entry_id']}: 45 min | Synthetic correction")
        interval = "Recorded work interval: 2020-01-02 16:55:00 UTC to 2020-01-02 18:00:00 UTC"
        self.assertIn(interval, correction["reply"])
        self.assertIn("Entry saved: 2026-11-01 10:00:00 UTC", correction["reply"])
        with patch("hq_work_time._now", return_value="2026-11-03T10:00:00+00:00"):
            self.assertEqual(self.confirm_review(correction["action"]["token"]).status_code, 200)
        listing = self.proposal(f"Review job time HQ-{ident}")
        self.assertIn("Entry saved: 2026-11-03 10:00:00 UTC", listing["reply"])
        self.assertIn(interval, listing["reply"])

    def test_finished_timer_review_rejects_missing_invalid_or_changed_record(self):
        ident = self.material_job()
        command = f"Review finished timer HQ-{ident}: paint"
        self.assertNotIn("action", self.proposal(command))
        self.finished_timer(ident)
        self.assertNotIn("action", self.proposal(f"Review finished timer HQ-{ident}: fake_stage"))
        self.assertNotIn("action", self.proposal("Review finished timer ZZ00ZZZ: paint"))
        token = self.proposal(command)["action"]["token"]
        with connect() as db:
            db.execute("UPDATE hq_work_records SET revision=revision+1 WHERE id=?", (ident,))
        self.assertEqual(self.confirm_review(token).status_code, 409)
        token = self.proposal(command)["action"]["token"]
        with app.app_context():
            timer = timer_snapshot(ident)
            timer_transition(ident, "discard", timer["revision"], uuid.uuid4().hex, timer["id"], reason="Synthetic review withdrawn")
        self.assertEqual(self.confirm_review(token).status_code, 409)
        self.assertEqual(time_ledger_snapshot(ident)["entry_count"], 0)


    def test_earlier_time_review_confirm_and_overlap_guard(self):
        ident = self.material_job()
        before = native_work_record(ident)
        command = (f"Record earlier time HQ-{ident}: 2020-01-02T16:55+00:00 | "
                   "2020-01-02T18:00+00:00 | 60 min | repair | £25.50/h internal cost | nonoverlap")
        for invalid in (command.replace("60 min", "66 min"), command.replace(" | nonoverlap", ""),
                        command.replace("16:55+00:00", "16:55"),
                        command.replace("£25.50/h internal cost", "£70/h selling rate")):
            self.assertNotIn("action", self.proposal(invalid))
        review = self.proposal(command)
        self.assertIn("£25.50", review["reply"])
        self.assertTrue(review["private_contact_review"])
        self.assertEqual(time_ledger_snapshot(ident)["entry_count"], 0)
        token = review["action"]["token"]
        self.assertEqual(self.owner().post(self.confirm, json=dict(token=token, decision="confirm"),
                                          headers=self.headers).status_code, 400)
        self.assertEqual(self.confirm_review(token).status_code, 200)
        self.assertEqual(self.confirm_review(token).status_code, 200)
        after = time_ledger_snapshot(ident)
        self.assertEqual(after["entry_count"], 1)
        self.assertEqual(after["minutes_total"], 60)
        self.assertEqual(after["actual_labour_cost_pence"], 2550)
        self.assertEqual(after["price_pence"], before["price_pence"])
        self.assertLess(after["entries"][0]["started_at"], after["entries"][0]["ended_at"])
        duplicate = self.proposal(command)["action"]["token"]
        self.assertEqual(self.confirm_review(duplicate).status_code, 400)
        self.assertEqual(time_ledger_snapshot(ident)["entry_count"], 1)
        with app.app_context():
            void_work_time(ident, after["entries"][0]["entry_id"], after["revision"], "owner")
        self.assertEqual(self.confirm_review(token).status_code, 409)

    def test_earlier_time_unknown_rate_and_stale_review(self):
        ident = self.material_job()
        command = (f"Record earlier time HQ-{ident}: 2020-01-03T16:55+00:00 | "
                   "2020-01-03T18:00+00:00 | 60 min | repair | unknown | nonoverlap")
        review = self.proposal(command)
        self.assertIn("unknown, not zero", review["reply"])
        token = review["action"]["token"]
        with connect() as db:
            db.execute("UPDATE hq_work_records SET revision=revision+1 WHERE id=?", (ident,))
        self.assertEqual(self.confirm_review(token).status_code, 409)
        self.assertEqual(time_ledger_snapshot(ident)["entry_count"], 0)
        self.assertEqual(self.confirm_review(self.proposal(command)["action"]["token"]).status_code, 200)
        self.assertIsNone(time_ledger_snapshot(ident)["actual_labour_cost_pence"])

    def test_internal_stage_review_confirm_replay_and_stale(self):
        ident = self.material_job()
        command = f"Record work stage HQ-{ident}: paint"
        before = native_work_record(ident)
        review = self.proposal(command)
        self.assertIn("Paint / finish application", review["reply"])
        self.assertEqual(review["action"]["work_id"], ident)
        self.assertIsNone(work_progress_snapshot(ident)["current_stage"])
        self.assertEqual(history(provider_visible_only=True), [])
        token = review["action"]["token"]
        self.assertEqual(self.owner().post(self.confirm, json=dict(token=token, decision="confirm"), headers=self.headers).status_code, 400)
        self.assertEqual(self.confirm_review(token).status_code, 200)
        self.assertEqual(self.confirm_review(token).status_code, 200)
        progress = work_progress_snapshot(ident)
        self.assertEqual(progress["current_stage"], "paint")
        self.assertEqual(len(progress["events"]), 1)
        self.assertEqual(progress["revision"], before["revision"] + 1)
        after = native_work_record(ident)
        for key in ("price_pence", "status", "customer_id", "vehicle_id", "notes"):
            self.assertEqual(after[key], before[key])
        self.assertNotIn("action", self.proposal(command))
        with app.app_context():
            record_work_progress(ident, "quality_check", progress["revision"], "owner")
        self.assertEqual(self.confirm_review(token).status_code, 409)
        self.assertEqual(work_progress_snapshot(ident)["current_stage"], "quality_check")

    def test_internal_stage_review_rejects_ambiguous_unsupported_and_stale(self):
        ident = self.material_job()
        for command in (
            "Record work stage ZZ00ZZZ: paint",
            f"Record work stage HQ-{ident}: completed",
            f"Record work stage HQ-{self.make_work()}: paint",
            "Record work stage HQ-" + "0" * 32 + ": paint",
        ):
            self.assertNotIn("action", self.proposal(command))
        token = self.proposal(f"Record work stage HQ-{ident}: ready_for_collection")["action"]["token"]
        with connect() as db:
            db.execute("UPDATE hq_work_records SET revision=revision+1 WHERE id=?", (ident,))
        self.assertEqual(self.confirm_review(token).status_code, 409)
        self.assertIsNone(work_progress_snapshot(ident)["current_stage"])

    def price_command(self, ident, **overrides):
        values = dict(hours="6.5", materials="54", other="0", monthly="6100",
                      growth="0", debt="0", drawings="0", capacity="100", rate="70", offer="550")
        values.update(overrides)
        return f"Review price HQ-{ident}: " + " | ".join(f"{k}={v}" for k,v in values.items()) + " | reviewed"

    def test_private_price_scenario_distinguishes_offer_from_recorded_price(self):
        ident = self.material_job()
        before = native_work_record(ident)
        saved_history = history()
        review = self.proposal(self.price_command(ident, offer="490"))
        self.assertIn("Recorded approved price: £550.00; trial offer: £490.00", review["reply"])
        self.assertIn("planning floor: £509.00; shortfall: £19.00", review["reply"])
        self.assertIn("not verified profitability", review["reply"])
        self.assertNotIn("action", review)
        self.assertTrue(review["private_contact_review"])
        self.assertEqual(history(), saved_history)
        self.assertEqual(native_work_record(ident), before)

    def test_saved_plan_price_scenario_reuses_native_estimate_without_writing(self):
        ident = self.make_work("quote")
        command = (f"Review price HQ-{ident}: plan=saved | other=0 | monthly=6100 | "
                   "growth=0 | debt=0 | drawings=0 | capacity=100 | offer=420 | reviewed")
        self.assertIn("estimate is incomplete", self.proposal(command)["reply"])
        plan = (f"Set draft estimate HQ-{ident}: prep=60 | repair=120 | colour=30 | priming=30 | "
                "paint=45 | finishing=30 | reassembly=15 | blending=0 | £54 materials | £70/h | nonoverlap")
        self.assertEqual(self.confirm_review(self.proposal(plan)["action"]["token"]).status_code, 200)
        before = native_work_record(ident)
        saved_history = history()
        review = self.proposal(command)
        self.assertIn("Saved workshop estimate: 330 minutes", review["reply"])
        self.assertIn("planning floor: £439.00; shortfall: £19.00", review["reply"])
        self.assertNotIn("action", review)
        self.assertTrue(review["private_contact_review"])
        for bad in (command.replace("plan=saved", "plan=saved | hours=1"),
                    command.replace("plan=saved", "plan=saved | plan=saved"),
                    command.replace(" | other=0", "")):
            self.assertIn("Example values only", self.proposal(bad)["reply"])
        self.assertEqual(native_work_record(ident), before)
        self.assertEqual(history(), saved_history)


    def test_saved_negotiation_prepares_only_explicit_safe_private_draft_offer(self):
        from hq_core_records import set_draft_financials
        ident = self.make_work("quote")
        initial = native_work_record(ident)
        set_draft_financials(ident, 40000, 5000, initial["revision"])
        plan = f"Set draft estimate HQ-{ident}: 330 min | £54 materials | £70/h"
        self.assertEqual(self.confirm_review(self.proposal(plan)["action"]["token"]).status_code, 200)
        before = native_work_record(ident)
        command = (f"Review price HQ-{ident}: plan=saved | other=0 | monthly=6100 | "
                   "growth=0 | debt=0 | drawings=0 | capacity=100 | offer=450 | reviewed")
        suffix = " | prepare draft offer"
        saved_history = history()
        self.assertNotIn("action", self.proposal(command))
        below = self.proposal(command.replace("offer=450", "offer=420") + suffix)
        self.assertNotIn("action", below)
        self.assertIn("Below the reviewed planning floor", below["reply"])
        self.assertNotIn("action", self.proposal(command.replace("offer=450", "offer=450.001") + suffix))
        self.assertNotIn("action", self.proposal(self.price_command(ident) + suffix))
        review = self.proposal(command + suffix)
        self.assertTrue(review["private_contact_review"])
        self.assertIn("planning floor: £439.00", review["reply"])
        self.assertIn("£50.00", review["reply"])
        self.assertEqual(history(), saved_history)
        self.assertEqual(native_work_record(ident), before)
        token = review["action"]["token"]
        self.assertEqual(self.owner().post(self.confirm, json=dict(token=token, decision="confirm"), headers=self.headers).status_code, 400)
        self.assertEqual(self.confirm_review(token).status_code, 200)
        self.assertEqual(self.confirm_review(token).status_code, 200)
        after = native_work_record(ident)
        self.assertEqual(after["price_pence"], 45000)
        self.assertEqual(after["revision"], before["revision"] + 1)
        for key in ("deposit_pence", "status", "notes", "customer_id", "vehicle_id"):
            self.assertEqual(after[key], before[key])
        with connect() as db:
            self.assertEqual(db.execute("SELECT count(*) FROM hq_job_sync_outbox WHERE work_id=?", (ident,)).fetchone()[0], 0)
        next_review = self.proposal(command.replace("offer=450", "offer=460") + suffix)
        next_token = next_review["action"]["token"]
        set_draft_financials(ident, 45500, 5000, after["revision"])
        self.assertEqual(self.confirm_review(next_token).status_code, 409)
        self.assertEqual(native_work_record(ident)["price_pence"], 45500)

    def test_price_scenario_rejects_missing_ambiguous_and_understated_costs(self):
        ident = self.material_job()
        token = self.proposal(self.material_command(ident))["action"]["token"]
        self.assertEqual(self.confirm_review(token).status_code, 200)
        before = native_work_record(ident)
        commands = (
            (self.price_command(ident, materials="0"), "recorded known cost of £2.00"),
            (self.price_command(ident, capacity="0"), "greater than zero"),
            (self.price_command(ident).replace(" | reviewed", ""), "Example values only"),
            (self.price_command(ident).replace("other=0", "materials=1"), "Example values only"),
            ("Review price ZZ00ZZZ: 550", "Example values only"),
        )
        for command, expected in commands:
            result = self.proposal(command)
            self.assertIn(expected, result["reply"])
            self.assertNotIn("action", result)
            self.assertTrue(result["private_contact_review"])
        self.assertEqual(native_work_record(ident), before)

    def expense_command(self, ident, amount="12.50", category="disposal", note="Synthetic source"):
        return f"Record job expense HQ-{ident}: {category} | £{amount} | Waste disposal | {note}"

    def test_expense_review_confirm_replay_and_void(self):
        ident = self.material_job()
        before = native_work_record(ident)
        saved_history = history()
        review = self.proposal(self.expense_command(ident))
        self.assertIn("£12.50", review["reply"])
        self.assertTrue(review["private_contact_review"])
        self.assertEqual(history(), saved_history)
        self.assertEqual(expense_ledger_snapshot(ident)["entry_count"], 0)
        token = review["action"]["token"]
        self.assertEqual(self.owner().post(self.confirm, json=dict(token=token, decision="confirm"), headers=self.headers).status_code, 400)
        self.assertEqual(self.confirm_review(token).status_code, 200)
        self.assertEqual(self.confirm_review(token).status_code, 200)
        after = expense_ledger_snapshot(ident)
        self.assertEqual(after["entry_count"], 1)
        self.assertEqual(after["actual_expenses_pence"], 1250)
        self.assertEqual(after["entries"][0]["source_note"], "Synthetic source")
        self.assertEqual(native_work_record(ident)["price_pence"], before["price_pence"])
        self.assertEqual(native_work_record(ident)["status"], before["status"])
        self.assertNotIn("action", self.proposal(self.expense_command(ident)))
        with app.app_context():
            void_work_expense(ident, after["entries"][0]["entry_id"], after["revision"], "owner")
        self.assertEqual(self.confirm_review(token).status_code, 400)
        self.assertEqual(expense_ledger_snapshot(ident)["entry_count"], 0)

    def test_expense_rejects_missing_evidence_invalid_job_and_stale_review(self):
        ident = self.material_job()
        for command in (
            self.expense_command(ident, amount="12.555"),
            self.expense_command(ident, category="pay"),
            self.expense_command(ident, note=""),
            self.expense_command(self.make_work()),
            "Record job expense ZZ00ZZZ: disposal | £12.50 | Waste | source",
        ):
            result = self.proposal(command)
            self.assertNotIn("action", result)
            self.assertTrue(result["private_contact_review"])
        first = self.proposal(self.expense_command(ident))["action"]["token"]
        second = self.proposal(self.expense_command(ident))["action"]["token"]
        self.assertEqual(self.confirm_review(first).status_code, 200)
        self.assertEqual(self.confirm_review(second).status_code, 409)
        self.assertEqual(expense_ledger_snapshot(ident)["entry_count"], 1)

    def test_private_expense_correction_preserves_original_and_replays(self):
        ident = self.material_job()
        self.assertEqual(self.confirm_review(self.proposal(self.expense_command(ident))["action"]["token"]).status_code, 200)
        before = expense_ledger_snapshot(ident)
        original = before["entries"][0]["entry_id"]
        price = native_work_record(ident)["price_pence"]
        saved_history = history()
        listing = self.proposal(f"Review job expenses HQ-{ident}")
        self.assertIn(original, listing["reply"])
        self.assertTrue(listing["private_contact_review"])
        self.assertNotIn("action", listing)
        command = f"Correct job expense HQ-{ident} entry {original}: £9.25 | Synthetic corrected receipt"
        review = self.proposal(command)
        self.assertIn("£12.50 → £9.25", review["reply"])
        self.assertTrue(review["private_contact_review"])
        self.assertEqual(history(), saved_history)
        self.assertEqual(expense_ledger_snapshot(ident)["revision"], before["revision"])
        token = review["action"]["token"]
        self.assertEqual(self.owner().post(self.confirm, json=dict(token=token, decision="confirm"), headers=self.headers).status_code, 400)
        self.assertEqual(self.client.post(self.confirm, json=dict(token=token, decision="confirm")).status_code, 403)
        competing = self.proposal(command)["action"]["token"]
        self.assertEqual(self.confirm_review(token).status_code, 200)
        self.assertEqual(self.confirm_review(token).status_code, 200)
        self.assertEqual(self.confirm_review(competing).status_code, 409)
        after = expense_ledger_snapshot(ident)
        self.assertEqual(after["entry_count"], 1)
        self.assertEqual(after["actual_expenses_pence"], 925)
        self.assertEqual(len(after["entries"]), 2)
        self.assertIsNotNone(next(e for e in after["entries"] if e["entry_id"] == original)["voided_at"])
        active = next(e for e in after["entries"] if e["voided_at"] is None)
        self.assertEqual(active["source_note"], "Synthetic corrected receipt")
        self.assertEqual(native_work_record(ident)["price_pence"], price)
        self.assertNotIn("action", self.proposal(command))
        unknown = self.proposal(f"Correct job expense HQ-{ident} entry {active['entry_id']}: unknown | Receipt not verified")
        self.assertIn("Unknown / not recorded", unknown["reply"])
        self.assertEqual(self.confirm_review(unknown["action"]["token"]).status_code, 200)
        final = expense_ledger_snapshot(ident)
        self.assertEqual(final["entry_count"], 1)
        self.assertIsNone(final["actual_expenses_pence"])
        self.assertEqual(final["unknown_cost_count"], 1)
        self.assertEqual(self.confirm_review(token).status_code, 409)
        self.assertEqual(history(), saved_history)

    def test_expense_correction_rejects_wrong_job_no_change_and_stale_revision(self):
        ident = self.material_job()
        other = self.material_job()
        self.assertEqual(self.confirm_review(self.proposal(self.expense_command(ident))["action"]["token"]).status_code, 200)
        before = expense_ledger_snapshot(ident)
        entry = before["entries"][0]["entry_id"]
        for target, item, amount, reason in (
            (other, entry, "£8.50", "wrong job"),
            (ident, "f" * 32, "£8.50", "unknown entry"),
            (ident, entry, "£12.50", "no change"),
            (ident, entry, "£8.555", "invalid"),
            (ident, entry, "£8.50", ""),
        ):
            result = self.proposal(f"Correct job expense HQ-{target} entry {item}: {amount} | {reason}")
            self.assertNotIn("action", result)
            self.assertTrue(result["private_contact_review"])
        self.assertEqual(expense_ledger_snapshot(ident)["revision"], before["revision"])
        token = self.proposal(f"Correct job expense HQ-{ident} entry {entry}: £8.50 | corrected evidence")["action"]["token"]
        self.assertEqual(self.confirm_review(self.proposal(self.expense_command(ident, amount="7.50"))["action"]["token"]).status_code, 200)
        self.assertEqual(self.confirm_review(token).status_code, 409)
        self.assertEqual(expense_ledger_snapshot(ident)["actual_expenses_pence"], 2000)

    def test_existing_assistant_pane_loads_confirm_control(self):
        response = self.client.get("/?page=assistant")
        self.assertIn("/static/hq-assistant-actions.js", response.get_data(as_text=True))
        self.assertIn("Update my clearcoat to", response.get_data(as_text=True))


    def test_private_draft_quote_price_review_preserves_deposit_and_replays(self):
        from hq_core_records import set_draft_financials
        ident = self.make_work("quote")
        initial = native_work_record(ident)
        set_draft_financials(ident, 40000, 5000, initial["revision"])
        before = native_work_record(ident)
        command = f"Set draft quote price HQ-{ident}: £550.25"
        review = self.proposal(command)
        self.assertIn("£400.00", review["reply"])
        self.assertIn("£550.25", review["reply"])
        self.assertTrue(review["private_contact_review"])
        self.assertEqual(history(), [])
        self.assertEqual(native_work_record(ident)["price_pence"], 40000)
        token = review["action"]["token"]
        self.assertEqual(self.owner().post(self.confirm, json=dict(token=token, decision="confirm"), headers=self.headers).status_code, 400)
        self.assertEqual(self.confirm_review(token).status_code, 200)
        self.assertEqual(self.confirm_review(token).status_code, 200)
        after = native_work_record(ident)
        self.assertEqual(after["price_pence"], 55025)
        self.assertEqual(after["revision"], before["revision"] + 1)
        for key in ("deposit_pence", "status", "notes", "customer_id", "vehicle_id", "preferred_date", "preferred_time"):
            self.assertEqual(after[key], before[key])
        self.assertNotIn("action", self.proposal(command))
        with connect() as db:
            self.assertEqual(db.execute("SELECT count(*) FROM hq_work_audit WHERE work_id=? AND action='financials'", (ident,)).fetchone()[0], 2)
            self.assertEqual(db.execute("SELECT count(*) FROM hq_job_sync_outbox WHERE work_id=?", (ident,)).fetchone()[0], 0)
        fields = {k: after[k] for k in ("service","customer_tier","preferred_date","preferred_time")}
        update_native_work(ident, dict(fields, notes="New scope"), after["revision"])
        self.assertEqual(self.confirm_review(token).status_code, 409)

    def test_private_quote_price_rejects_invalid_amount_stale_and_linked(self):
        from hq_core_records import set_draft_financials
        ident = self.make_work("quote")
        job = self.make_work("job")
        current = native_work_record(ident)
        set_draft_financials(ident, 40000, 5000, current["revision"])
        for command in (f"Set draft quote price {ident}: £0",
                        f"Set draft quote price {ident}: £49.99",
                        f"Set draft quote price {job}: £550",
                        "Set draft quote price ZZ00ZZZ: £550"):
            self.assertNotIn("action", self.proposal(command))
        command = f"Set draft quote price {ident}: £550"
        token = self.proposal(command)["action"]["token"]
        current = native_work_record(ident)
        set_draft_financials(ident, 45000, 6000, current["revision"])
        self.assertEqual(self.confirm_review(token).status_code, 409)
        self.assertEqual(native_work_record(ident)["price_pence"], 45000)
        token = self.proposal(command)["action"]["token"]
        with connect() as db:
            db.execute("UPDATE hq_work_records SET status='approved',revision=revision+1 WHERE id=?", (ident,))
        self.assertEqual(self.confirm_review(token).status_code, 400)
        self.assertEqual(native_work_record(ident)["price_pence"], 45000)

    def test_quote_price_link_added_between_review_and_confirmation_blocks_write(self):
        from hq_job_sync import schema
        ident = self.make_work("quote")
        command = f"Set draft quote price {ident}: £550"
        before = native_work_record(ident)
        token = self.proposal(command)["action"]["token"]
        with connect() as db:
            schema(db)
            db.execute("INSERT INTO hq_job_sheet_links VALUES(?,?,?,?)",
                       (ident, "synthetic-workbook", "TEST-QUOTE", "{}"))
        self.assertEqual(self.confirm_review(token).status_code, 400)
        self.assertNotIn("action", self.proposal(command))
        self.assertEqual(native_work_record(ident)["price_pence"], before["price_pence"])
        with connect() as db:
            self.assertEqual(db.execute("SELECT count(*) FROM hq_job_sync_outbox WHERE work_id=?", (ident,)).fetchone()[0], 0)

    def ready_completion_job(self):
        ident = self.material_job()
        with app.app_context():
            record_work_progress(ident, "ready_for_collection", native_work_record(ident)["revision"], "owner")
        return ident

    def test_private_completion_review_confirm_replay_preserves_financial_fields(self):
        ident = self.ready_completion_job()
        before = native_work_record(ident)
        review = self.proposal(f"Review job completion HQ-{ident}")
        self.assertTrue(review["private_contact_review"])
        self.assertIn("In progress → Completed", review["reply"])
        self.assertIn("Unknown / not recorded", review["reply"])
        self.assertEqual(history(), [])
        self.assertEqual(native_work_record(ident)["status"], "in_progress")
        token = review["action"]["token"]
        self.assertEqual(self.owner().post(self.confirm, json=dict(token=token, decision="confirm"), headers=self.headers).status_code, 400)
        self.assertEqual(self.client.post(self.confirm, json=dict(token=token, decision="confirm")).status_code, 403)
        saved = self.confirm_review(token)
        self.assertEqual(saved.status_code, 200, saved.get_data(as_text=True))
        self.assertEqual(self.confirm_review(token).status_code, 200)
        after = native_work_record(ident)
        self.assertEqual(after["status"], "completed")
        self.assertEqual(after["revision"], before["revision"] + 1)
        for key in ("price_pence", "deposit_pence", "customer_id", "vehicle_id", "notes", "preferred_date", "preferred_time"):
            self.assertEqual(after[key], before[key])
        self.assertEqual(work_progress_snapshot(ident)["current_stage"], "ready_for_collection")
        self.assertNotIn("action", self.proposal(f"Complete job HQ-{ident}"))
        with connect() as db:
            self.assertEqual(db.execute("SELECT count(*) FROM hq_work_audit WHERE work_id=? AND action='status'", (ident,)).fetchone()[0], 1)
            self.assertEqual(db.execute("SELECT count(*) FROM hq_job_sync_outbox WHERE work_id=?", (ident,)).fetchone()[0], 0)
            db.execute("UPDATE hq_work_records SET revision=revision+1 WHERE id=?", (ident,))
        self.assertEqual(self.confirm_review(token).status_code, 409)

    def test_completion_rejects_wrong_stage_stale_revision_and_new_sheet_link(self):
        ident = self.material_job()
        for cmd in ("Complete job ZZ00ZZZ", f"Review job completion HQ-{ident}",
                    f"Complete job HQ-{self.make_work('quote')}"):
            result = self.proposal(cmd)
            self.assertTrue(result["private_contact_review"])
            self.assertNotIn("action", result)
        with app.app_context():
            record_work_progress(ident, "ready_for_collection", native_work_record(ident)["revision"], "owner")
        cmd = f"Review job completion HQ-{ident}"
        token = self.proposal(cmd)["action"]["token"]
        with connect() as db:
            db.execute("UPDATE hq_work_records SET revision=revision+1 WHERE id=?", (ident,))
        self.assertEqual(self.confirm_review(token).status_code, 409)
        token = self.proposal(cmd)["action"]["token"]
        from hq_job_sync import schema
        with connect() as db:
            schema(db)
            db.execute("INSERT INTO hq_job_sheet_links VALUES(?,?,?,?)", (ident, "synthetic-workbook", "TEST-JOB", "{}"))
        self.assertEqual(self.confirm_review(token).status_code, 400)
        self.assertNotIn("action", self.proposal(cmd))
        self.assertEqual(native_work_record(ident)["status"], "in_progress")

    def test_completion_rejects_unsaved_timer_at_review_and_confirmation(self):
        from hq_work_timer import tables
        ident = self.ready_completion_job()
        cmd = f"Review job completion HQ-{ident}"
        token = self.proposal(cmd)["action"]["token"]
        with connect() as db:
            tables(db)
            db.execute("INSERT INTO hq_timer_sessions VALUES(?,?,?,?,?,?,?,?,?)",
                       (uuid.uuid4().hex, ident, "review", 60, 0, 1, 1, None, None))
        self.assertNotIn("action", self.proposal(cmd))
        self.assertEqual(self.confirm_review(token).status_code, 400)
        self.assertEqual(native_work_record(ident)["status"], "in_progress")

    def test_private_handover_review_distinguishes_completion_invoices_and_payment(self):
        from hq_receivables import save as save_invoice
        ident = self.ready_completion_job()
        other = self.material_job()
        before = native_work_record(ident)
        missing = self.proposal(f"Review job handover HQ-{ident}")
        self.assertTrue(missing["private_contact_review"])
        self.assertNotIn("action", missing)
        self.assertIn("Physical handover: not established", missing["reply"])
        self.assertIn("Verified receipts and outstanding balance: not established", missing["reply"])

        def invoice(work, ref, status, amount, archived=False):
            row = native_work_record(work)
            save_invoice(dict(id=uuid.uuid4().hex, operation_id=uuid.uuid4().hex,
                customer_id=row["customer_id"], work_id=work, revision=0,
                invoice_ref=ref, issue_date="2026-11-30", due_date="2026-12-07",
                amount_pence=amount, status=status, archived=archived, memo="synthetic"))
        invoice(ident, "SYN-ISSUED", "issued", 35000)
        invoice(ident, "SYN-DISPUTED", "disputed", 10000)
        invoice(ident, "SYN-VOID", "void", 20000, True)
        invoice(ident, "SYN-DRAFT", "draft", 5000)
        invoice(other, "OTHER-JOB", "issued", 99000)
        token = self.proposal(f"Review job completion HQ-{ident}")["action"]["token"]
        self.assertEqual(self.confirm_review(token).status_code, 200)
        completed = native_work_record(ident)
        response = self.proposal(f"Review job handover HQ-{ident}")
        self.assertTrue(response["private_contact_review"])
        self.assertNotIn("action", response)
        for phrase in ("Internal job status: completed", "Physical handover: not established",
                       "SYN-ISSUED · issued · £350.00", "SYN-DISPUTED · disputed · £100.00",
                       "SYN-VOID · void / archived · £200.00", "SYN-DRAFT · draft · £50.00",
                       "face amounts, not balances", "Verified receipts and outstanding balance: not established"):
            self.assertIn(phrase, response["reply"])
        self.assertNotIn("OTHER-JOB", response["reply"])
        self.assertEqual(history(provider_visible_only=True), [])
        self.assertEqual(native_work_record(ident), completed)
        self.assertEqual(completed["price_pence"], before["price_pence"])
        self.assertEqual(completed["deposit_pence"], before["deposit_pence"])
        with connect() as db:
            self.assertEqual(db.execute("SELECT count(*) FROM hq_receivables").fetchone()[0], 5)
            self.assertEqual(db.execute("SELECT count(*) FROM hq_receivable_events").fetchone()[0], 5)

    def test_handover_review_rejects_ambiguous_or_wrong_record_and_requires_owner(self):
        quote = self.make_work("quote")
        for cmd in ("Review job handover ZZ00ZZZ", f"Review job handover HQ-{quote}",
                    f"Review job handover HQ-{'f' * 32}"):
            review = self.proposal(cmd)
            self.assertTrue(review["private_contact_review"])
            self.assertNotIn("action", review)
            self.assertIn("Nothing changed", review["reply"])
        result = app.test_client().post(self.chat, json={"message": f"Review job handover HQ-{quote}"},
                                        headers=self.headers)
        self.assertIn(result.status_code, (302, 401, 403))
        self.assertEqual(history(provider_visible_only=True), [])

    def test_physical_handover_confirm_retract_and_replay(self):
        ident = self.ready_completion_job()
        cmd = f"Record physical handover HQ-{ident}"
        self.assertNotIn("action", self.proposal(cmd))
        self.assertEqual(self.confirm_review(self.proposal(f"Complete job HQ-{ident}")["action"]["token"]).status_code, 200)
        before = native_work_record(ident)
        proposal = self.proposal(cmd)
        self.assertTrue(proposal["private_contact_review"])
        self.assertIn("not the actual collection time", proposal["reply"])
        token = proposal["action"]["token"]
        self.assertEqual(native_work_record(ident), before)
        self.assertEqual(self.owner().post(self.confirm, json=dict(token=token, decision="confirm"), headers=self.headers).status_code, 400)
        self.assertEqual(self.confirm_review(token).status_code, 200)
        self.assertEqual(self.confirm_review(token).status_code, 200)
        after = native_work_record(ident)
        self.assertEqual(after["revision"], before["revision"] + 1)
        for field in ("status", "price_pence", "deposit_pence", "customer_id", "vehicle_id"):
            self.assertEqual(after[field], before[field])
        self.assertIn("Physical handover: owner-attested", self.proposal(f"Review job handover HQ-{ident}")["reply"])
        self.assertNotIn("action", self.proposal(cmd))
        retract = self.proposal(f"Retract physical handover HQ-{ident}")["action"]["token"]
        self.assertEqual(self.confirm_review(retract).status_code, 200)
        self.assertEqual(self.confirm_review(retract).status_code, 200)
        self.assertEqual(self.confirm_review(token).status_code, 409)
        self.assertIn("prior attestation retracted", self.proposal(f"Review job handover HQ-{ident}")["reply"])
        with connect() as db:
            self.assertEqual(db.execute("SELECT count(*) FROM hq_work_audit WHERE work_id=? AND action='physical_handover'", (ident,)).fetchone()[0], 2)
            self.assertEqual(db.execute("SELECT count(*) FROM hq_job_sync_outbox WHERE work_id=?", (ident,)).fetchone()[0], 0)
        self.assertEqual(history(provider_visible_only=True), [])

    def test_physical_handover_stale_or_linked_job_rejected(self):
        ident = self.ready_completion_job()
        self.assertEqual(self.confirm_review(self.proposal(f"Complete job HQ-{ident}")["action"]["token"]).status_code, 200)
        cmd = f"Record physical handover HQ-{ident}"
        token = self.proposal(cmd)["action"]["token"]
        with connect() as db:
            db.execute("UPDATE hq_work_records SET revision=revision+1 WHERE id=?", (ident,))
        self.assertEqual(self.confirm_review(token).status_code, 409)
        token = self.proposal(cmd)["action"]["token"]
        from hq_job_sync import schema
        with connect() as db:
            schema(db)
            db.execute("INSERT INTO hq_job_sheet_links VALUES(?,?,?,?)", (ident, "synthetic-workbook", "TEST-JOB", "{}"))
        self.assertEqual(self.confirm_review(token).status_code, 400)
        self.assertNotIn("action", self.proposal(cmd))
        self.assertNotIn("action", self.proposal("Record physical handover ZZ00ZZZ"))
        with connect() as db:
            self.assertEqual(db.execute("SELECT count(*) FROM hq_work_audit WHERE work_id=? AND action='physical_handover'", (ident,)).fetchone()[0], 0)
