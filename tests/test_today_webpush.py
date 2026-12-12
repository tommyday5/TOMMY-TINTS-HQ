import base64
import json
import os
import subprocess
import unittest
from unittest.mock import patch, Mock
from cryptography.hazmat.primitives.asymmetric.ec import generate_private_key, SECP256R1
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
import hq_today_webpush as sender


def encoded(raw):
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


class TodayWebPushTests(unittest.TestCase):
    def setUp(self):
        key = generate_private_key(SECP256R1())
        self.private = encoded(key.private_numbers().private_value.to_bytes(32, "big"))
        self.public = encoded(key.public_key().public_bytes(
            Encoding.X962, PublicFormat.UncompressedPoint))
        self.contact = "mailto:synthetic@example.invalid"
        self.subscription = {"endpoint": "https://web.push.apple.com/synthetic",
            "keys": {"p256dh": self.public, "auth": encoded(bytes(16))}}
        env = patch.dict(os.environ, {"HQ_TODAY_PUSH_PRIVATE_KEY": self.private,
            "HQ_TIMER_PUSH_PUBLIC_KEY": self.public, "HQ_TODAY_PUSH_CONTACT": self.contact})
        env.start()
        self.addCleanup(env.stop)

    @patch("hq_today_webpush.subprocess.run")
    def test_configuration_status_never_dispatches_or_exposes_values(self, run):
        with patch.dict(os.environ, HQ_TODAY_PUSH_MANUAL_ENABLED=""):
            self.assertEqual(sender.configuration_status(), "disabled")
        with patch.dict(os.environ, HQ_TODAY_PUSH_MANUAL_ENABLED="1"):
            self.assertEqual(sender.configuration_status(), "configured")
            for name in ("HQ_TIMER_PUSH_PUBLIC_KEY", "HQ_TODAY_PUSH_PRIVATE_KEY",
                         "HQ_TODAY_PUSH_CONTACT"):
                with patch.dict(os.environ, {name: ""}):
                    self.assertEqual(sender.configuration_status(), "missing")
            with patch.dict(os.environ, HQ_TODAY_PUSH_CONTACT="not-a-contact"):
                self.assertEqual(sender.configuration_status(), "invalid")
            other = generate_private_key(SECP256R1())
            different = encoded(other.private_numbers().private_value.to_bytes(32, "big"))
            with patch.dict(os.environ, HQ_TODAY_PUSH_PRIVATE_KEY=different):
                self.assertEqual(sender.configuration_status(), "invalid")
            with patch.dict(os.environ, HQ_TIMER_PUSH_PUBLIC_KEY="bad"):
                self.assertEqual(sender.configuration_status(), "invalid")
        run.assert_not_called()

    @patch("hq_today_webpush.subprocess.run")
    def test_configuration_and_payload_fail_closed(self, run):
        transport = sender.make_transport()
        self.assertIsNotNone(transport)
        self.assertFalse(transport(self.subscription, {"kind": "timer"}))
        self.assertFalse(transport(self.subscription, {"kind": "today", "url": "/other"}))
        self.assertFalse(transport(dict(self.subscription, endpoint="https://example.invalid/a"),
                                   {"kind": "today"}))
        with patch.dict(os.environ, HQ_TODAY_PUSH_PRIVATE_KEY=""):
            self.assertIsNone(sender.make_transport())
        with patch.dict(os.environ, HQ_TODAY_PUSH_CONTACT=""):
            self.assertIsNone(sender.make_transport())
        with patch.dict(os.environ, HQ_TIMER_PUSH_PUBLIC_KEY=""):
            self.assertIsNone(sender.make_transport())
            self.assertFalse(transport(self.subscription, {"kind": "today"}))
        run.assert_not_called()

    @patch("hq_today_webpush.subprocess.run")
    def test_bounded_single_attempt_no_secret_in_command_or_logs(self, run):
        run.return_value.returncode = 0
        transport = sender.make_transport()
        self.assertTrue(transport(self.subscription, {"kind": "today"}))
        args, kwargs = run.call_args
        self.assertNotIn(self.private, str(args))
        self.assertNotIn(self.subscription["endpoint"], str(args))
        self.assertEqual(kwargs["env"], {})
        self.assertEqual(kwargs["timeout"], 4)
        self.assertEqual(kwargs["stdout"], subprocess.DEVNULL)
        self.assertEqual(kwargs["stderr"], subprocess.DEVNULL)
        self.assertEqual(json.loads(kwargs["input"])["subscription"], self.subscription)
        run.assert_called_once()
        run.reset_mock()
        run.side_effect = subprocess.TimeoutExpired("synthetic", 4)
        self.assertFalse(transport(self.subscription, {"kind": "today"}))
        run.assert_called_once()

    @patch("hq_today_webpush.subprocess.run")
    def test_manual_test_flag_and_fixed_payload(self, run):
        run.return_value.returncode = 0
        with patch.dict(os.environ,HQ_OWNER_PUSH_TEST_ENABLED="",
                        HQ_TODAY_PUSH_MANUAL_ENABLED="1"):
            self.assertIsNone(sender.reviewed_test_transport())
        with patch.dict(os.environ,HQ_OWNER_PUSH_TEST_ENABLED="1",
                        HQ_TODAY_PUSH_MANUAL_ENABLED=""):
            self.assertIsNone(sender.reviewed_transport())
            transport=sender.reviewed_test_transport()
            self.assertFalse(transport(self.subscription,{"kind":"today"}))
            self.assertFalse(transport(self.subscription,{"kind":"today_test","url":"/other"}))
            self.assertTrue(transport(self.subscription,{"kind":"today_test"}))
        run.assert_called_once()
        self.assertEqual(json.loads(run.call_args.kwargs["input"])["kind"],"today_test")

    @patch("requests.Session.request")
    def test_real_encryption_and_vapid_with_mock_http_only(self, request):
        response = Mock(status_code=201, text="")
        request.return_value = response
        data = {"private": self.private, "public": self.public,
                "contact": self.contact, "subscription": self.subscription}
        self.assertTrue(sender._send_child(data))
        request.assert_called_once()
        args, kwargs = request.call_args
        self.assertEqual(args[0].lower(), "post")
        self.assertEqual(args[1], self.subscription["endpoint"])
        self.assertFalse(kwargs["allow_redirects"])
        self.assertEqual(kwargs["timeout"], 2)
        headers = {k.lower(): v for k, v in kwargs["headers"].items()}
        self.assertEqual(headers["content-encoding"], "aes128gcm")
        self.assertEqual(str(headers["ttl"]), "0")
        self.assertTrue(headers["authorization"].lower().startswith("vapid "))
        self.assertNotIn(b'{"kind":"today"}', kwargs["data"])
        response.close.assert_called_once()

    @patch("requests.Session.request")
    def test_mismatched_key_never_calls_http(self, request):
        other = generate_private_key(SECP256R1())
        data = {"private": encoded(other.private_numbers().private_value.to_bytes(32, "big")),
                "public": self.public, "contact": self.contact,
                "subscription": self.subscription}
        with self.assertRaises(ValueError):
            sender._send_child(data)
        request.assert_not_called()
