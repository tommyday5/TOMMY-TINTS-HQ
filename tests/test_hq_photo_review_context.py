"""Synthetic authenticated context tests; no image bytes or real provider calls."""
import os
import tempfile
import time
import unittest
import uuid
from unittest.mock import patch

from app import app
from hq_auth import issue_session
from hq_auth_store import auth_db
from hq_native_work import create_native_work, native_work_record, update_native_work


class PhotoReviewContextTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        env = patch.dict(os.environ, {
            "HQ_DATA_DIR": tmp.name, "HQ_SESSION_SECRET": "synthetic-test",
            "GOOGLE_CLIENT_ID": "synthetic", "GOOGLE_CLIENT_SECRET": "synthetic",
            "HQ_ALLOWED_GOOGLE_EMAIL": "owner@example.invalid",
        })
        env.start()
        self.addCleanup(env.stop)
        self.client = self.login()
        with app.app_context():
            self.door = native_work_record(create_native_work(dict(
                operation_id=uuid.uuid4().hex, customer_id="", vehicle_id="",
                customer_name="Synthetic trade", email="fixture@example.invalid",
                phone="07700 900001", make="Synthetic", model="Example",
                model_year="2022", registration="AB22 AAA", kind="job",
                service="Bodywork & Paint", customer_tier="trade",
                notes="Door fixture", preferred_date="", preferred_time="")))
            self.bonnet = native_work_record(create_native_work(dict(
                operation_id=uuid.uuid4().hex, customer_id=self.door["customer_id"],
                vehicle_id=self.door["vehicle_id"], kind="quote",
                service="Bodywork & Paint", customer_tier="trade",
                notes="Unquoted bonnet fixture", preferred_date="", preferred_time="")))

    def login(self):
        client = app.test_client()
        with auth_db() as db:
            sid = issue_session(db, "synthetic-owner")
        with client.session_transaction() as s:
            s.update(hq_sid=sid, csrf="test-csrf", google_sub="synthetic-owner")
        return client

    def call(self, record, action="select", panel="front_left_door", client=None, **overrides):
        form = dict(csrf="test-csrf", action=action, panel=panel,
                    revision=str(record["revision"]), image_digest="a" * 64)
        form.update(overrides)
        return (client or self.client).post(
            "/hq/work/" + record["id"] + "/photo-review-context", data=form)

    def test_same_bytes_do_not_carry_context_between_work_records_or_back(self):
        door = self.call(self.door)
        self.assertEqual(door.status_code, 200)
        body = door.get_json()
        for field in ("transfer_approved", "scope_approved", "image_bytes_verified"):
            self.assertIs(body[field], False)
        old = body["selection"]
        self.assertEqual(self.call(self.door, "check", selection=old).status_code, 200)
        self.assertEqual(self.call(self.bonnet, "check", selection=old).status_code, 409)
        self.assertEqual(self.call(self.door, "check", panel="bonnet", selection=old).status_code, 409)
        self.assertEqual(self.call(self.door, "check", selection=old, image_digest="b"*64).status_code, 409)
        bonnet = self.call(self.bonnet, panel="bonnet").get_json()["selection"]
        self.assertEqual(self.call(self.door, "check", selection=old).status_code, 409)
        self.assertEqual(self.call(self.bonnet, "check", panel="bonnet", selection=bonnet).status_code, 200)
        new_door = self.call(self.door).get_json()["selection"]
        self.assertNotEqual(old, new_door)
        self.assertEqual(self.call(self.door, "check", selection=old).status_code, 409)
        self.assertEqual(self.call(self.bonnet, "check", panel="bonnet", selection=bonnet).status_code, 409)
        self.assertEqual(self.call(self.door, "check", selection=new_door).status_code, 200)
        self.assertEqual(native_work_record(self.door["id"]), self.door)
        self.assertEqual(native_work_record(self.bonnet["id"]), self.bonnet)

    def test_scope_revision_session_and_input_guards(self):
        token = self.call(self.door).get_json()["selection"]
        self.assertEqual(self.call(self.door, "check", selection=token, client=self.login()).status_code, 409)
        self.assertEqual(self.call(self.door, client=app.test_client()).status_code, 302)
        self.assertEqual(self.call(self.door, csrf="wrong").status_code, 403)
        self.assertEqual(self.call(self.door, image_digest="not-a-digest").status_code, 400)
        self.assertEqual(self.call(self.door, panel="any text").status_code, 400)
        self.assertEqual(self.call(self.door, photo_bytes="synthetic").status_code, 400)
        with app.app_context():
            update_native_work(self.door["id"], dict(
                notes="Revised door fixture", service="Bodywork & Paint",
                customer_tier="trade", preferred_date="", preferred_time=""),
                self.door["revision"])
        current = native_work_record(self.door["id"])
        self.assertGreater(current["revision"], self.door["revision"])
        self.assertEqual(self.call(self.door, "check", selection=token).status_code, 409)
        self.assertEqual(self.call(current, "check", selection=token).status_code, 409)
        self.assertEqual(self.call(current).status_code, 200)
        self.assertEqual(native_work_record(self.bonnet["id"]), self.bonnet)

    def test_expiry_is_not_renewed_by_checks_and_expired_hash_is_removed(self):
        response = self.call(self.door)
        self.assertEqual(response.headers.get("Cache-Control"), "no-store")
        token = response.get_json()["selection"]
        with self.client.session_transaction() as session:
            sid = session["hq_sid"]
        with auth_db() as db:
            deadline = db.execute("SELECT expires FROM photo_review_reservations WHERE session_id=?",
                                  (sid,)).fetchone()["expires"]
        with patch("hq_photo_review_context.time.time", return_value=deadline - 1):
            self.assertEqual(self.call(self.door, "check", selection=token).status_code, 200)
        with auth_db() as db:
            self.assertEqual(db.execute("SELECT expires FROM photo_review_reservations WHERE session_id=?",
                                        (sid,)).fetchone()["expires"], deadline)
        with patch("hq_photo_review_context.time.time", return_value=deadline):
            self.assertEqual(self.call(self.door, "check", selection=token).status_code, 409)
        with auth_db() as db:
            self.assertIsNone(db.execute("SELECT 1 FROM photo_review_reservations WHERE session_id=?",
                                         (sid,)).fetchone())

    def test_same_session_tabs_and_logout_invalidate_selection(self):
        first = self.call(self.door).get_json()["selection"]
        tab = app.test_client()
        with self.client.session_transaction() as session:
            credentials = dict(session)
        with tab.session_transaction() as session:
            session.update(credentials)
        second = self.call(self.bonnet, panel="bonnet", client=tab).get_json()["selection"]
        self.assertEqual(self.call(self.door, "check", selection=first).status_code, 409)
        self.assertEqual(self.call(self.bonnet, "check", panel="bonnet",
                                   selection=second, client=tab).status_code, 200)
        self.assertEqual(self.client.post("/logout", data={"csrf": "test-csrf"}).status_code, 302)
        with auth_db() as db:
            self.assertIsNone(db.execute("SELECT 1 FROM photo_review_reservations WHERE session_id=?",
                                         (credentials["hq_sid"],)).fetchone())
        self.assertEqual(self.call(self.bonnet, "check", panel="bonnet",
                                   selection=second, client=tab).status_code, 302)

    def test_session_rotation_removes_old_hash_and_caps_expiry(self):
        with self.client.session_transaction() as session:
            sid = session["hq_sid"]
        now = int(time.time())
        with auth_db() as db:
            db.execute("UPDATE sessions SET expires=? WHERE id=?", (now + 30, sid))
        token = self.call(self.door).get_json()["selection"]
        with auth_db() as db:
            self.assertEqual(db.execute("SELECT expires FROM photo_review_reservations WHERE session_id=?",
                                        (sid,)).fetchone()["expires"], now + 30)
            issue_session(db, "synthetic-owner", previous=sid)
        with auth_db() as db:
            self.assertIsNone(db.execute("SELECT 1 FROM photo_review_reservations WHERE session_id=?",
                                         (sid,)).fetchone())
        self.assertEqual(self.call(self.door, "check", selection=token).status_code, 302)

    def test_missing_and_non_ascii_csrf_are_rejected(self):
        self.assertEqual(self.call(self.door, csrf="\u00e9").status_code, 403)
        with self.client.session_transaction() as session:
            session.pop("csrf", None)
        self.assertEqual(self.call(self.door, csrf="not-set").status_code, 403)

    def test_mirror_replacement_rejects_photo_path_and_retires_previous_selection(self):
        # Same customer/vehicle and identical claimed bytes do not preserve a
        # door reservation when the owner switches to a manual-only component.
        for mirror in ("mirror", "mirror_replacement", "front_left_mirror"):
            with self.subTest(panel=mirror):
                old = self.call(self.door).get_json()["selection"]
                denied = self.call(self.bonnet, panel=mirror, csrf="wrong")
                self.assertEqual(denied.status_code, 403)
                self.assertEqual(self.call(self.door, "check", selection=old).status_code, 200)
                rejected = self.call(self.bonnet, panel=mirror)
                self.assertEqual(rejected.status_code, 400)
                self.assertEqual(rejected.headers.get("Cache-Control"), "no-store")
                self.assertEqual(rejected.get_json(), {
                    "error": "unsupported_photo_panel",
                    "manual_estimate_only": True,
                    "transfer_approved": False,
                    "scope_approved": False,
                    "image_bytes_verified": False,
                })
                self.assertEqual(self.call(self.door, "check", selection=old).status_code, 409)
                self.assertEqual(self.call(self.bonnet, "check", panel=mirror,
                                           selection=old).status_code, 400)
                self.assertEqual(native_work_record(self.door["id"]), self.door)
                self.assertEqual(native_work_record(self.bonnet["id"]), self.bonnet)
        self.assertEqual(self.call(self.bonnet, panel="bonnet").status_code, 200)
