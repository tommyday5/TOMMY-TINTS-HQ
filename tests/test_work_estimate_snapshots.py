"""Synthetic regression tests for owner-editable, frozen HQ Cost Library job plans."""
import json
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
from hq_cost_library import apply_change
from hq_core_records import change_work_status, set_draft_financials
from hq_native_work import create_native_work
from hq_work_cost_estimates import apply_estimate, estimate_snapshot

ROOT = Path(__file__).resolve().parents[1]


class WorkEstimateTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(dir=ROOT)
        self.addCleanup(tmp.cleanup)
        env = patch.dict(os.environ, {
            "HQ_DATA_DIR": tmp.name,
            "HQ_SESSION_SECRET": "synthetic-estimates-session",
            "GOOGLE_CLIENT_ID": "synthetic",
            "GOOGLE_CLIENT_SECRET": "synthetic",
            "HQ_ALLOWED_GOOGLE_EMAIL": "owner@example.invalid",
        })
        env.start()
        self.addCleanup(env.stop)
        self.owner = app.test_client()
        self.other = app.test_client()
        self.csrf = "synthetic-estimate-csrf"
        self.library = {
            "service_name": "Synthetic bodywork bonnet estimate",
            "default_hours": "2.75", "material_cost": "19.25",
            "consumables_cost": "6.00",
            "retail_multiplier": "1.3500",
            "trade_multiplier": "1.0000",
            "maintenance_multiplier": "1.1000",
            "insurance_multiplier": "1.5500",
            "notes": "Planning baseline only", "pricing_method": "Review",
            "approval_rule": "Owner approval", "breakdown_note": "",
        }
        with app.app_context():
            self.item_id = apply_change(
                action="create", item_id="", expected_revision=None,
                operation_id=uuid.uuid4().hex, fields=self.library,
                owner="synthetic-owner", secret=app.secret_key)
            self.work_id = create_native_work({
                "operation_id": uuid.uuid4().hex, "customer_id": "",
                "vehicle_id": "", "customer_name": "Synthetic only",
                "email": "synthetic-estimate@example.invalid",
                "phone": "07700 900111",
                "make": "Hyundai", "model": "i30", "model_year": "2022",
                "registration": "ZZ22 SYN", "kind": "quote",
                "service": "Bodywork & Paint", "customer_tier": "retail",
                "notes": "", "preferred_date": "", "preferred_time": "",
            })
        self.path = "/hq/work/" + self.work_id + "/estimate"
        self.form = {
            "csrf": self.csrf, "action": "save",
            "operation_id": uuid.uuid4().hex,
            "work_revision": "0", "expected_revision": "0",
            "source_item_id": self.item_id, "source_item_revision": "0",
            "hours": "2.75", "materials": "19.25",
            "consumables": "6.00", "note": "Synthetic scope",
        }

    def login(self):
        with self.owner.session_transaction() as sess, auth_db() as db:
            sess.update(
                hq_sid=issue_session(db, "synthetic-owner"),
                csrf=self.csrf, google_sub="synthetic-owner")

    def save(self):
        self.login()
        response = self.owner.post(self.path, data=self.form)
        self.assertEqual(response.status_code, 303, response.data[:300])
        return response

    def test_owner_auth_csrf_and_initial_prefill(self):
        self.assertEqual(self.other.get(self.path).status_code, 302)
        self.assertEqual(self.other.post(self.path, data=self.form).status_code, 302)
        self.login()
        page = self.owner.get(self.path + "?library_id=" + self.item_id)
        self.assertEqual(page.status_code, 200)
        self.assertIn(b"2.75", page.data)
        self.assertIn(b"19.25", page.data)
        self.assertIn(b"Planning only", page.data)
        self.assertIn("no-store", page.headers["Cache-Control"])
        self.assertEqual(self.owner.post(self.path, data={
            **self.form, "csrf": "bad"}).status_code, 403)
        with app.app_context():
            self.assertIsNone(estimate_snapshot(self.work_id)[1])
        self.assertEqual(self.owner.get(self.path + "?library_id=wrong").status_code, 400)
        self.assertEqual(self.owner.get("/hq/work/" + ("f"*32) + "/estimate").status_code, 404)

    def test_cost_overview_uses_active_job_estimate_when_no_workshop_plan_exists(self):
        from hq_work_cost_overview import cost_overview_snapshot

        self.form["hours"] = "2.76"
        self.save()
        with app.app_context():
            actual = cost_overview_snapshot(self.work_id)["actual_time_costs"]
        self.assertEqual((actual["expected_source"], actual["expected_minutes"]), ("Cost estimate", 166))
        archived = {"csrf": self.csrf, "operation_id": uuid.uuid4().hex,
                    "action": "archive", "work_revision": "0", "expected_revision": "0"}
        self.assertEqual(self.owner.post(self.path, data=archived).status_code, 303)
        with app.app_context():
            after = cost_overview_snapshot(self.work_id)["actual_time_costs"]
        self.assertIsNone(after["expected_minutes"])

    def test_persistent_revisions_idempotency_and_archive_restore(self):
        self.save()
        self.assertEqual(self.owner.post(self.path, data=self.form).status_code, 303)
        with app.app_context():
            work, existing, _ = estimate_snapshot(self.work_id)
            self.assertEqual(work["kind"], "quote")
            self.assertEqual(existing["hours_hundredths"], 275)
            self.assertEqual(existing["material_pence"], 1925)
            self.assertEqual(existing["consumables_pence"], 600)
            self.assertEqual(existing["revision"], 0)
        self.assertIn(b"Synthetic scope", self.owner.get(self.path).data)
        changed = {**self.form, "operation_id": uuid.uuid4().hex,
                   "materials": "24.70", "expected_revision": "0"}
        self.assertEqual(self.owner.post(self.path, data=changed).status_code, 303)
        self.assertEqual(self.owner.post(self.path, data=changed).status_code, 303)
        with app.app_context():
            self.assertEqual(estimate_snapshot(self.work_id)[1]["material_pence"], 2470)
        stale = {**self.form, "operation_id": uuid.uuid4().hex}
        self.assertEqual(self.owner.post(self.path, data=stale).status_code, 409)
        archived = {"csrf": self.csrf, "operation_id": uuid.uuid4().hex,
                    "action": "archive", "work_revision": "0", "expected_revision": "1"}
        self.assertEqual(self.owner.post(self.path, data=archived).status_code, 303)
        self.assertEqual(self.owner.post(self.path, data=archived).status_code, 303)
        self.assertEqual(self.owner.post(self.path, data={
            **changed, "operation_id": uuid.uuid4().hex,
            "expected_revision": "2"}).status_code, 409)
        restored = {**archived, "operation_id": uuid.uuid4().hex,
                    "action": "restore", "expected_revision": "2"}
        self.assertEqual(self.owner.post(self.path, data=restored).status_code, 303)
        with app.app_context(), connect() as db:
            self.assertEqual(
                [r[0] for r in db.execute(
                    "SELECT action FROM hq_work_cost_estimate_events "
                    "WHERE work_id=? ORDER BY revision", (self.work_id,))],
                ["save", "save", "archive", "restore"])
            self.assertEqual(
                db.execute("SELECT COUNT(*) FROM hq_job_sheet_links").fetchone()[0], 0
            ) if db.execute(
                "SELECT 1 FROM sqlite_master WHERE name='hq_job_sheet_links'"
            ).fetchone() else None
            self.assertIsNone(db.execute(
                "SELECT * FROM hq_work_records WHERE id=?", (self.work_id,)
            ).fetchone()["price_pence"])

    def test_source_is_snapshot_and_approved_work_locks(self):
        self.save()
        with app.app_context():
            apply_change(
                action="save", item_id=self.item_id, expected_revision=0,
                operation_id=uuid.uuid4().hex,
                fields={**self.library, "material_cost": "88.80"},
                owner="synthetic-owner", secret=app.secret_key)
            work, saved, active = estimate_snapshot(self.work_id)
            self.assertEqual(saved["material_pence"], 1925)
            self.assertEqual(saved["source_item_revision"], 0)
            self.assertEqual(active[0]["revision"], 1)
        # Reopening the original version remains editable, even if source later changes.
        self.assertEqual(self.owner.post(self.path, data={
            **self.form, "note": "Revised plan",
            "operation_id": uuid.uuid4().hex,
        }).status_code, 303)
        # A fresh attempt to claim a stale source version is rejected.
        with app.app_context():
            with self.assertRaises(ValueError):
                apply_estimate(self.work_id, "save", {
                    **self.form, "operation_id": uuid.uuid4().hex,
                    "source_item_id": "f" * 32,
                }, "synthetic-owner", app.secret_key)
            set_draft_financials(self.work_id, 20000, 0, expected_revision=0)
            change_work_status(self.work_id, "ready_for_review", expected_revision=1)
            change_work_status(self.work_id, "approved", expected_revision=2)
        page = self.owner.get(self.path)
        self.assertEqual(page.status_code, 200)
        self.assertIn(b"remains read-only", page.data)
        self.assertEqual(self.owner.post(self.path, data={
            **self.form, "operation_id": uuid.uuid4().hex,
            "expected_revision": "1", "work_revision": "3",
        }).status_code, 409)
        with app.app_context():
            self.assertEqual(estimate_snapshot(self.work_id)[1]["material_pence"], 1925)
            with connect() as db:
                self.assertEqual(db.execute(
                    "SELECT COUNT(*) FROM hq_work_cost_estimates"
                ).fetchone()[0], 1)
                approved = db.execute("SELECT after_value FROM hq_work_audit WHERE work_id=? AND action='status' AND revision=3",
                                      (self.work_id,)).fetchone()
                self.assertNotIn("approved_labour_estimate_v1", json.loads(approved[0]))

    def test_explicit_approval_captures_exact_labour_estimate_and_rejects_stale_preview(self):
        self.save()
        review = "/hq/work/" + self.work_id + "/review"
        with app.app_context():
            set_draft_financials(self.work_id, 20000, 0, expected_revision=0)
            change_work_status(self.work_id, "ready_for_review", expected_revision=1)
        page = self.owner.get(review)
        self.assertEqual(page.status_code, 200)
        self.assertIn(b"2.75 hours", page.data)
        self.assertIn(b'confirm_labour_estimate', page.data)
        form = {"csrf": self.csrf, "revision": "2", "action": "approve",
                "confirm": "yes", "confirm_labour_estimate": "yes", "estimate_revision": "0"}
        self.assertEqual(self.other.post(review, data=form).status_code, 302)
        self.assertEqual(self.owner.post(review, data={**form, "csrf": "bad"}).status_code, 403)
        revised = {**self.form, "work_revision": "2", "operation_id": uuid.uuid4().hex,
                   "hours": "3.25"}
        self.assertEqual(self.owner.post(self.path, data=revised).status_code, 303)
        self.assertEqual(self.owner.post(review, data=form).status_code, 409)
        with app.app_context(), connect() as db:
            row = db.execute("SELECT status,revision FROM hq_work_records WHERE id=?",
                             (self.work_id,)).fetchone()
            self.assertEqual(tuple(row), ("ready_for_review", 2))
        self.assertEqual(self.owner.post(review, data={**form, "estimate_revision": "1"}).status_code, 303)
        with app.app_context(), connect() as db:
            row = db.execute("SELECT status,kind,price_pence,deposit_pence,revision FROM hq_work_records WHERE id=?",
                             (self.work_id,)).fetchone()
            self.assertEqual(tuple(row), ("approved", "job", 20000, 0, 3))
            events = db.execute("SELECT after_value FROM hq_work_audit WHERE work_id=? AND action='status' AND revision=3",
                                (self.work_id,)).fetchall()
            self.assertEqual(len(events), 1)
            evidence = json.loads(events[0][0])["approved_labour_estimate_v1"]
            self.assertEqual(evidence, {"source_item_id": self.item_id, "source_item_revision": 0,
                "service_snapshot": self.library["service_name"], "hours_hundredths": 325,
                "estimate_revision": 1})
            self.assertNotIn("note", evidence)
        with app.app_context():
            with self.assertRaises(ValueError):
                change_work_status(self.work_id, "approved", expected_revision=3, approved_estimate_revision=1)
        self.assertEqual(self.owner.post(review, data={**form, "estimate_revision": "1"}).status_code, 400)
        with app.app_context(), connect() as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM hq_work_audit WHERE work_id=? AND action='status' AND revision=3",
                                        (self.work_id,)).fetchone()[0], 1)

    def test_private_original_labour_review_withholds_comparison_and_ambiguous_approval(self):
        self.save()
        from hq_work_timer import transition
        from hq_work_time import append_work_time
        path = "/hq/work/" + self.work_id + "/costs"
        with app.app_context():
            set_draft_financials(self.work_id, 20000, 0, expected_revision=0)
            change_work_status(self.work_id, "ready_for_review", expected_revision=1)
        self.assertEqual(self.other.get(path).status_code, 302)
        form = {"csrf": self.csrf, "revision": "2", "action": "approve",
                "confirm": "yes", "confirm_labour_estimate": "yes", "estimate_revision": "0"}
        self.assertEqual(self.owner.post("/hq/work/" + self.work_id + "/review", data=form).status_code, 303)
        page = self.owner.get(path)
        self.assertEqual(page.status_code, 200)
        self.assertIn("no-store", page.headers["Cache-Control"])
        self.assertIn(b"Original explicitly approved Cost Library estimate", page.data)
        self.assertIn(b"2.75 hours", page.data)
        self.assertIn(b"Exact saved estimate revision matches its journal", page.data)
        self.assertIn(b"Original saved estimate note (private): Synthetic scope", page.data)
        # Changing just the saved note would not affect the existing approval
        # evidence fields. It must nevertheless withhold the untrusted note.
        with app.app_context(), connect() as db:
            db.execute("UPDATE hq_work_cost_estimates SET note=? WHERE work_id=?",
                       ("Unverified changed scope", self.work_id))
        changed_page = self.owner.get(path)
        self.assertIn(b"Original estimate journal not verified; scope note withheld", changed_page.data)
        self.assertNotIn(b"Unverified changed scope", changed_page.data)
        self.assertNotIn(b"Original saved estimate note (private): Synthetic scope", changed_page.data)
        with app.app_context(), connect() as db:
            db.execute("UPDATE hq_work_cost_estimates SET note=? WHERE work_id=?",
                       ("Synthetic scope", self.work_id))
            event = db.execute("SELECT * FROM hq_work_cost_estimate_events WHERE work_id=?",
                               (self.work_id,)).fetchone()
            db.execute("DELETE FROM hq_work_cost_estimate_events WHERE work_id=?", (self.work_id,))
        self.assertIn(b"Original estimate journal not verified; scope note withheld",
                      self.owner.get(path).data)
        with app.app_context(), connect() as db:
            db.execute("INSERT INTO hq_work_cost_estimate_events VALUES (?,?,?,?,?,?,?,?)",
                       tuple(event))
        self.assertIn(b"Original saved estimate note (private): Synthetic scope",
                      self.owner.get(path).data)
        self.assertIn(b"Final labour evidence is not available", page.data)
        self.assertIn(b"comparison withheld", page.data)
        with app.app_context():
            change_work_status(self.work_id, "in_progress", expected_revision=3)
            with patch("hq_work_timer.now", side_effect=[100, 1900, 2500, 4300]):
                transition(self.work_id, "start", -1, uuid.uuid4().hex)
                with connect() as db:
                    timer = db.execute("SELECT id,revision FROM hq_timer_sessions WHERE work_id=?",
                                       (self.work_id,)).fetchone()
                transition(self.work_id, "pause", timer["revision"], uuid.uuid4().hex, timer["id"])
                transition(self.work_id, "resume", timer["revision"] + 1, uuid.uuid4().hex, timer["id"])
                transition(self.work_id, "finish", timer["revision"] + 2, uuid.uuid4().hex, timer["id"])
            with connect() as db:
                revision = db.execute("SELECT revision FROM hq_work_records WHERE id=?",
                                      (self.work_id,)).fetchone()[0]
            append_work_time(self.work_id, dict(operation_id=timer["id"], minutes="60", stage="repair"),
                             revision, "synthetic-owner")
            change_work_status(self.work_id, "completed")
        page = self.owner.get(path)
        self.assertIn(b"saved active labour has intact direct timer event evidence", page.data)
        self.assertIn(b"Breaks are excluded", page.data)
        self.assertIn(b"comparison withheld", page.data)
        with app.app_context(), connect() as db:
            db.execute("UPDATE hq_timer_events SET occurred_at=1960 WHERE session_id=? AND action='pause'",
                       (timer["id"],))
        self.assertIn(b"Final direct timer evidence not verified", self.owner.get(path).data)
        with app.app_context(), connect() as db:
            db.execute("""INSERT INTO hq_work_audit
                SELECT ?,work_id,revision,action,before_value,after_value,created_at
                FROM hq_work_audit WHERE work_id=? AND action='status' AND revision=3""",
                (uuid.uuid4().hex, self.work_id))
        page = self.owner.get(path)
        self.assertIn(b"No uniquely verified original approved labour estimate", page.data)
        self.assertNotIn(b"Original explicitly approved Cost Library estimate", page.data)

    def test_private_final_timer_evidence_without_original_estimate_approval(self):
        self.save()
        from hq_work_timer import transition
        from hq_work_time import append_work_time
        root = "/hq/work/" + self.work_id
        with app.app_context():
            set_draft_financials(self.work_id, 20000, 0, expected_revision=0)
            change_work_status(self.work_id, "ready_for_review", expected_revision=1)
            # A saved plan without explicit original estimate confirmation is
            # not an approved baseline, but the subsequent timer is independent.
            change_work_status(self.work_id, "approved", expected_revision=2)
            change_work_status(self.work_id, "in_progress", expected_revision=3)
            with patch("hq_work_timer.now", side_effect=[100, 1900, 2500, 4300]):
                transition(self.work_id, "start", -1, uuid.uuid4().hex)
                with connect() as db:
                    timer = db.execute("SELECT id,revision FROM hq_timer_sessions WHERE work_id=?",
                                       (self.work_id,)).fetchone()
                transition(self.work_id, "pause", timer["revision"], uuid.uuid4().hex, timer["id"])
                transition(self.work_id, "resume", timer["revision"] + 1, uuid.uuid4().hex, timer["id"])
                transition(self.work_id, "finish", timer["revision"] + 2, uuid.uuid4().hex, timer["id"])
            with connect() as db:
                revision = db.execute("SELECT revision FROM hq_work_records WHERE id=?",
                                      (self.work_id,)).fetchone()[0]
            append_work_time(self.work_id, dict(operation_id=timer["id"], minutes="60", stage="repair"),
                             revision, "synthetic-owner")
        self.assertIn(b"Final labour evidence is not available until the job is completed", self.owner.get(root + "/costs").data)
        with app.app_context():
            change_work_status(self.work_id, "completed")
        def records():
            with app.app_context(), connect() as db:
                return tuple(db.execute("SELECT price_pence,deposit_pence,revision FROM hq_work_records WHERE id=?",
                                        (self.work_id,)).fetchone())
        before = records()
        self.assertEqual(self.other.get(root + "/costs").status_code, 302)
        page = self.owner.get(root + "/costs")
        self.assertEqual(page.status_code, 200)
        self.assertIn("no-store", page.headers["Cache-Control"])
        self.assertIn(b"No uniquely verified original approved labour estimate", page.data)
        self.assertIn(b"1h 0m</strong> saved active labour has intact direct timer event evidence", page.data)
        self.assertIn(b"Breaks are excluded", page.data)
        self.assertIn(b"comparison withheld", page.data)
        self.assertNotIn(b"Original explicitly approved Cost Library estimate", page.data)
        self.assertEqual(records(), before)
        with app.app_context(), connect() as db:
            db.execute("UPDATE hq_timer_events SET occurred_at=1960 WHERE session_id=? AND action='pause'",
                       (timer["id"],))
        page = self.owner.get(root + "/costs")
        self.assertIn(b"Final direct timer evidence not verified", page.data)
        self.assertNotIn(b"saved active labour has intact direct timer event evidence", page.data)
        self.assertIn(b"comparison withheld", page.data)
        self.assertEqual(records(), before)

    def test_private_original_labour_extra_marker_is_not_scope_approval(self):
        self.save()
        with app.app_context():
            set_draft_financials(self.work_id, 20000, 0, expected_revision=0)
            change_work_status(self.work_id, "ready_for_review", expected_revision=1)
        root = "/hq/work/" + self.work_id
        self.assertEqual(self.owner.post(root + "/review", data={
            "csrf": self.csrf, "revision": "2", "action": "approve",
            "confirm": "yes", "confirm_labour_estimate": "yes",
            "estimate_revision": "0"}).status_code, 303)
        self.assertIn(b"No recorded extra-charge review found", self.owner.get(root + "/costs").data)
        for revision, state, label in ((0, "proposed", b"Proposed"),
                                       (1, "disputed", b"Disputed"),
                                       (2, "closed", b"Closed for review")):
            form = {"csrf": self.csrf, "intent": "extra",
                    "operation": uuid.uuid4().hex, "work_revision": "3",
                    "extra_revision": str(revision), "confirm_extra": "yes",
                    "extra_state": state, "extra_amount": "50.00",
                    "paid_amount": "", "extra_basis": "Synthetic private extra basis"}
            self.assertEqual(self.other.post(root + "/price-resolution", data=form).status_code, 302)
            response = self.owner.post(root + "/price-resolution", data=form)
            self.assertEqual(response.status_code, 303, response.data[:300])
            page = self.owner.get(root + "/costs")
            self.assertEqual(page.status_code, 200)
            self.assertIn(b"Extra-charge review recorded: <strong>" + label, page.data)
            self.assertIn(b"not evidence of approved additional labour", page.data)
            self.assertIn(b"comparison withheld", page.data)
            self.assertNotIn(b"Synthetic private extra basis", page.data)
        self.assertEqual(self.other.get(root + "/costs").status_code, 302)
        with app.app_context(), connect() as db:
            row = db.execute("SELECT price_pence,deposit_pence,revision FROM hq_work_records WHERE id=?",
                             (self.work_id,)).fetchone()
            self.assertEqual(tuple(row), (20000, 0, 3))
            self.assertEqual(db.execute("SELECT COUNT(*) FROM hq_job_extra_reviews WHERE work_id=?",
                                        (self.work_id,)).fetchone()[0], 3)

    def test_explicit_current_revision_rebaseline_does_not_silently_reprice(self):
        self.save()
        with app.app_context():
            apply_change(
                action="save", item_id=self.item_id, expected_revision=0,
                operation_id=uuid.uuid4().hex,
                fields={**self.library, "material_cost": "88.80"},
                owner="synthetic-owner", secret=app.secret_key)
            self.assertEqual(estimate_snapshot(self.work_id)[1]["material_pence"], 1925)
        selected = self.owner.get(self.path + "?library_id=" + self.item_id)
        self.assertEqual(selected.status_code, 200)
        self.assertIn(b"88.80", selected.data)
        invalid = {**self.form, "operation_id": uuid.uuid4().hex,
                   "source_item_revision": "2", "materials": "88.80"}
        self.assertEqual(self.owner.post(self.path, data=invalid).status_code, 409)
        with app.app_context():
            self.assertEqual(estimate_snapshot(self.work_id)[1]["revision"], 0)
        fresh = {**invalid, "source_item_revision": "1",
                 "operation_id": uuid.uuid4().hex}
        self.assertEqual(self.owner.post(self.path, data=fresh).status_code, 303)
        with app.app_context(), connect() as db:
            saved = estimate_snapshot(self.work_id)[1]
            self.assertEqual(saved["revision"], 1)
            self.assertEqual(saved["source_item_revision"], 1)
            self.assertEqual(saved["material_pence"], 8880)
            old = db.execute("""SELECT after_state FROM hq_work_cost_estimate_events
                WHERE work_id=? AND revision=0""", (self.work_id,)).fetchone()
            self.assertIn('"material_pence": 1925', old["after_state"])
        self.assertIn(b"Estimate revision history", self.owner.get(self.path).data)

    def test_invalid_submission_cannot_mutate_real_work_or_public_app(self):
        self.login()
        for patch_values in (
            {"hours": "-1"}, {"hours": "201"}, {"materials": "1.999"},
            {"consumables": ""}, {"source_item_id": "bogus"},
            {"source_item_revision": "-1"}, {"note": "x"*301},
        ):
            with self.subTest(patch=patch_values):
                response = self.owner.post(self.path, data={
                    **self.form, **patch_values, "operation_id": uuid.uuid4().hex})
                self.assertEqual(response.status_code, 409)
        with app.app_context():
            self.assertIsNone(estimate_snapshot(self.work_id)[1])
        self.assertEqual(self.other.get("/book").status_code, 302)
        self.assertNotIn(b"Synthetic scope", self.other.get("/book").data)


if __name__ == "__main__":
    unittest.main()
