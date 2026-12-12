"""One isolated owner-only push handoff; no external network."""
import base64
import os
import tempfile
import unittest
from contextlib import closing
from datetime import datetime, timezone
from unittest.mock import Mock, patch
from cryptography.hazmat.primitives.asymmetric.ec import generate_private_key, SECP256R1
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
from hq_timer_push import enroll, revoke
from hq_today_push import set_consent
from hq_today import _connect
from hq_today_delivery import dispatch_once
from hq_today_webpush import _send_child

def wire(raw):
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")

def pub(key):
    return wire(key.public_key().public_bytes(Encoding.X962, PublicFormat.UncompressedPoint))

class IsolatedOwnerPushTest(unittest.TestCase):
    def test_registration_revoke_real_encryption_without_http(self):
        sender = generate_private_key(SECP256R1())
        private = wire(sender.private_numbers().private_value.to_bytes(32, "big"))
        public = pub(sender)
        today = "2026-12-12"
        now = datetime(2026, 12, 12, 17, 30, tzinfo=timezone.utc)
        kwargs = dict(endpoint="https://web.push.apple.com/synthetic-owner-test",
                      p256dh=pub(generate_private_key(SECP256R1())),
                      auth_key=wire(b"r"*16),application_key=public,
                      operation_id="1"*32)
        with tempfile.TemporaryDirectory() as directory, patch.dict(os.environ, {
                "HQ_DATA_DIR": directory, "HQ_TIMER_PUSH_PUBLIC_KEY": public}), patch(
                "requests.Session.request",return_value=Mock(status_code=201,text="")) as http:
            with self.assertRaises(ValueError):
                enroll("synthetic-owner",consent="no",**kwargs)
            with self.assertRaises(ValueError):
                enroll("synthetic-owner",consent="yes",**dict(kwargs,endpoint="https://example.invalid/untrusted"))
            dev = enroll("synthetic-owner",consent="yes",**kwargs)
            self.assertEqual(dev,enroll("synthetic-owner",consent="yes",**kwargs))
            set_consent("synthetic-owner",dev,0,0,True)
            with closing(_connect()) as db, db:
                for ident, day in (("first",today),("second","2026-12-13")):
                    db.execute("INSERT INTO owner_checklist (id,title,due,urgent,state,created,completed) VALUES (?,?,?,0,'open',?,NULL)",(ident,"private synthetic detail",day,day))
            def transport(subscription,payload):
                self.assertEqual(payload, {"kind":"today"})
                return _send_child(dict(subscription=subscription,private=private,public=public,
                                        contact="mailto:owner@example.invalid"))
            def call(actor="synthetic-owner",at=now):
                return dispatch_once(actor,dev,0,1,at=at,transport=transport)
            self.assertEqual(call(actor="different-owner"),"skipped")
            self.assertEqual(call(at=now.replace(hour=20)),"skipped")
            self.assertEqual(call(),"accepted")
            self.assertEqual(call(),"skipped")
            revoke("synthetic-owner",dev,0)
            self.assertEqual(call(at=now.replace(day=13)),"skipped")
            http.assert_called_once()
            args, detail = http.call_args
            self.assertEqual(args[1], kwargs["endpoint"])
            self.assertFalse(detail["allow_redirects"])
            headers={key.lower():value for key,value in detail["headers"].items()}
            self.assertEqual(headers["content-encoding"],"aes128gcm")
            self.assertEqual(str(headers["ttl"]),"0")
            self.assertNotIn(b"private synthetic detail",detail["data"])

if __name__ == "__main__":
    unittest.main()
