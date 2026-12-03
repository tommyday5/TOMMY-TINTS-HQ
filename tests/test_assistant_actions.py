import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
import uuid
from unittest.mock import patch

from itsdangerous import TimestampSigner, URLSafeTimedSerializer

from app import app
from hq_assistant_actions import _signer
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

    def test_existing_assistant_pane_loads_confirm_control(self):
        response = self.client.get("/?page=assistant")
        self.assertIn("/static/hq-assistant-actions.js", response.get_data(as_text=True))
        self.assertIn("Update my clearcoat to", response.get_data(as_text=True))
