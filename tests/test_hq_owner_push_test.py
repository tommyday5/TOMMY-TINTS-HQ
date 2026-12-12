"""Owner manual push fixture; never points at a real subscription."""
import base64
import os
import tempfile
import unittest
from unittest.mock import patch
from cryptography.hazmat.primitives.asymmetric.ec import generate_private_key, SECP256R1
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
from app import app
from hq_auth import issue_session
from hq_auth_store import auth_db
from hq_timer_push import enroll, revoke
from hq_today_push import summary


class OwnerPushTestRoute(unittest.TestCase):
    def test_explicit_authenticated_device_test_and_no_replay(self):
        with tempfile.TemporaryDirectory() as directory:
            def pub():
                raw = generate_private_key(SECP256R1()).public_key().public_bytes(
                    Encoding.X962, PublicFormat.UncompressedPoint)
                return base64.urlsafe_b64encode(raw).decode().rstrip("=")
            key = pub()
            env = {"HQ_DATA_DIR": directory, "HQ_SESSION_SECRET": "synthetic-fixture-only",
                   "GOOGLE_CLIENT_ID": "synthetic", "GOOGLE_CLIENT_SECRET": "synthetic",
                   "HQ_ALLOWED_GOOGLE_EMAIL": "owner@example.invalid", "HQ_TIMER_PUSH_PUBLIC_KEY": key}
            with patch.dict(os.environ, env), app.test_client() as c:
                path="/hq/timer/alerts/push/"
                dev = enroll("owner", endpoint="https://web.push.apple.com/manual-fixture",
                             p256dh=pub(), auth_key="AAAAAAAAAAAAAAAAAAAAAA",
                             application_key=key, consent="yes", operation_id="a"*32)
                form={"action":"today_push_test","choice":"send_test","device_id":dev,
                      "revision":"0","csrf":"fixture"}
                self.assertIn(c.post(path,data=form).status_code,(302,403))
                with auth_db() as db:
                    sid=issue_session(db,"owner")
                with c.session_transaction() as sess:
                    sess["hq_sid"],sess["google_sub"],sess["csrf"]=sid,"owner","fixture"
                self.assertEqual(c.post(path,data=dict(form,csrf="wrong")).status_code,403)
                with patch.dict(os.environ,HQ_OWNER_PUSH_TEST_ENABLED=""):
                    self.assertEqual(c.post(path,data=form).status_code,503)
                self.assertEqual(summary("owner")[dev]["enabled"], 0)
                calls=[]
                def fake(subscription,payload):
                    calls.append((subscription["endpoint"],payload))
                    return True
                with patch("hq_today_webpush.reviewed_test_transport",return_value=fake):
                    self.assertIn(b"Send test to this device", c.get(path).data)
                    self.assertEqual(c.post(path,data=dict(form,choice="enable")).status_code,400)
                    self.assertIn(b"Nothing was sent",c.post(path,data=dict(form,revision="1")).data)
                    self.assertIn(b"accepted the test",c.post(path,data=form).data)
                    self.assertIn(b"Nothing was sent",c.post(path,data=form).data)
                    self.assertEqual(summary("owner")[dev]["enabled"], 0)
                    self.assertEqual(summary("owner")[dev]["consent_revision"], 0)
                    revoke("owner",dev,0)
                    self.assertIn(b"Nothing was sent",c.post(path,data=form).data)
                self.assertEqual(calls,[("https://web.push.apple.com/manual-fixture",{"kind":"today_test"})])


if __name__=="__main__":
    unittest.main()
