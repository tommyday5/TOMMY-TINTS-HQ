import os
import base64
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import datetime, timezone
from unittest.mock import patch
from cryptography.hazmat.primitives.asymmetric.ec import generate_private_key, SECP256R1
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

from customer_request_store import connect
from hq_today import _connect, checklist_counts
from hq_today_delivery import reserve_attempt, dispatch_once
from hq_today_push import set_consent, _tables


class TodayDeliveryGateTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        env = patch.dict(os.environ, HQ_DATA_DIR=directory.name)
        env.start()
        self.addCleanup(env.stop)
        key = patch("hq_timer_push.public_key", return_value="synthetic-key")
        self.key = key.start()
        self.addCleanup(key.stop)
        self.at = datetime(2026, 7, 10, 16, 0, tzinfo=timezone.utc)
        self.day = "2026-07-10"
        raw = generate_private_key(SECP256R1()).public_key().public_bytes(
            Encoding.X962, PublicFormat.UncompressedPoint)
        point = base64.urlsafe_b64encode(raw).decode().rstrip("=")
        auth = base64.urlsafe_b64encode(bytes(16)).decode().rstrip("=")
        with closing(connect()) as db, db:
            _tables(db)
            for ident, actor in (("a", "owner"), ("b", "owner"), ("c", "other")):
                db.execute("""INSERT INTO hq_timer_push_devices
                    (id,owner_sub,application_key,endpoint,p256dh,auth_key,enrolled_at,revision)
                    VALUES (?,?,?,?,?,?,0,0)""", (ident, actor, "synthetic-key",
                        "https://web.push.apple.com/synthetic-"+ident, point, auth))

    def task(self, ident, due, state="open"):
        with closing(_connect()) as db, db:
            db.execute("""INSERT INTO owner_checklist
                (id,title,due,urgent,state,created,completed)
                VALUES (?,?,?,0,?,?,?)""",
                (ident, "Synthetic private task", due, state, self.day,
                 self.day+"T09:00:00" if state=="done" else None))

    def claim(self, ident="a", actor="owner", rev=0, consent=1, at=None):
        return reserve_attempt(actor, ident, rev, consent, at=at or self.at)

    def test_default_off_no_noise_and_independent_device(self):
        self.task("due", self.day)
        self.assertIsNone(self.claim())
        set_consent("owner", "a", 0, 0, True)
        self.assertIsNone(self.claim("a", actor="other"))
        self.assertIsNone(self.claim("b"))
        self.assertEqual(self.claim(), {"kind": "today"})
        self.assertIsNone(self.claim())
        set_consent("owner", "b", 0, 0, True)
        self.assertEqual(self.claim("b"), {"kind": "today"})

    def test_undated_open_and_future_waiting_are_not_all_done_or_alerts(self):
        set_consent("owner", "a", 0, 0, True)
        self.task("undated", None)
        self.task("wait", "2026-07-11", "waiting")
        self.task("no-date-wait", None, "waiting")
        self.task("done", self.day, "done")
        self.assertEqual(checklist_counts(self.day), {"completed_today": 1,
            "due_today": 0, "overdue": 0, "waiting": 2, "undated_open": 1})
        self.assertIsNone(self.claim())
        self.task("review", self.day, "waiting")
        self.assertEqual(self.claim(), {"kind": "today"})

    def test_london_window_dst_and_next_day(self):
        set_consent("owner", "a", 0, 0, True)
        self.task("overdue", "2026-01-01")
        for hour, minute in ((15,59), (19,0), (23,30)):
            self.assertIsNone(self.claim(at=self.at.replace(hour=hour,minute=minute)))
        self.assertEqual(self.claim(), {"kind": "today"})
        self.assertIsNone(self.claim(at=self.at.replace(hour=18)))
        self.assertEqual(self.claim(at=self.at.replace(day=11)), {"kind": "today"})
        winter = datetime(2026, 12, 10, 16, 59, tzinfo=timezone.utc)
        self.assertIsNone(self.claim(at=winter))
        self.assertEqual(self.claim(at=winter.replace(hour=17)), {"kind":"today"})
        with self.assertRaises(ValueError):
            self.claim(at=datetime(2026, 7, 10, 17))

    def test_stale_consent_key_and_device_revision(self):
        self.task("due", self.day)
        set_consent("owner", "a", 0, 0, True)
        set_consent("owner", "a", 0, 1, False)
        self.assertIsNone(self.claim())
        set_consent("owner", "a", 0, 2, True)
        self.assertIsNone(self.claim())
        self.key.return_value = None
        self.assertIsNone(self.claim(consent=3))
        self.key.return_value = "synthetic-key"
        self.assertEqual(self.claim(consent=3), {"kind":"today"})
        with closing(connect()) as db, db:
            db.execute("UPDATE hq_timer_push_devices SET revision=1 WHERE id='a'")
        self.assertIsNone(self.claim(consent=3, rev=0, at=self.at.replace(day=11)))
        self.assertIsNone(self.claim(consent=3, rev=1, at=self.at.replace(day=11)))
        set_consent("owner", "a", 1, 3, True)
        self.assertIsNone(self.claim(consent=4, rev=1))
        self.assertEqual(self.claim(consent=4, rev=1, at=self.at.replace(day=11)), {"kind":"today"})

    def test_invalid_subscription_or_revoked_device_cannot_reserve(self):
        self.task("due", self.day)
        set_consent("owner", "a", 0, 0, True)
        with closing(connect()) as db, db:
            db.execute("UPDATE hq_timer_push_devices SET endpoint='https://example.invalid/path' WHERE id='a'")
        self.assertIsNone(self.claim())
        with closing(connect()) as db, db:
            db.execute("UPDATE hq_timer_push_devices SET endpoint='https://web.push.apple.com/synthetic-a',revoked_at=1 WHERE id='a'")
        self.assertIsNone(self.claim())

    def test_concurrent_reservations_once_and_no_delivery_receipt(self):
        self.task("due", self.day)
        set_consent("owner", "a", 0, 0, True)
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(lambda _: self.claim(), range(2)))
        self.assertEqual(results.count({"kind":"today"}), 1)
        self.assertEqual(results.count(None), 1)
        with closing(connect()) as db:
            rows = db.execute("SELECT * FROM hq_today_push_attempts").fetchall()
            self.assertEqual(len(rows), 1)
            self.assertEqual(rows[0]["london_day"], self.day)
            self.assertNotIn("sent_at", rows[0].keys())


    def dispatch(self, transport, **kwargs):
        return dispatch_once("owner", "a", 0, 1, transport=transport,
                             at=self.at, **kwargs)

    def test_handoff_only_typed_payload_and_provider_acceptance_not_receipt(self):
        self.task("due", self.day)
        set_consent("owner", "a", 0, 0, True)
        calls = []
        def fake_transport(subscription, payload):
            calls.append((subscription, payload))
            return True
        self.assertEqual(self.dispatch(fake_transport), "accepted")
        self.assertEqual(self.dispatch(fake_transport), "skipped")
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0][1], {"kind": "today"})
        self.assertEqual(set(calls[0][0]), {"endpoint", "keys"})
        with closing(connect()) as db:
            row = db.execute("SELECT * FROM hq_today_push_outcomes").fetchone()
            self.assertEqual(row["outcome"], "accepted")
            self.assertNotIn("delivered_at", row.keys())
            self.assertNotIn("endpoint", row.keys())

    def test_uncertain_transport_not_retried(self):
        self.task("due", self.day)
        set_consent("owner", "a", 0, 0, True)
        calls = []
        def fake_transport(subscription, payload):
            calls.append(payload)
            raise TimeoutError("Synthetic transport exception")
        self.assertEqual(self.dispatch(fake_transport), "uncertain")
        self.assertEqual(self.dispatch(fake_transport), "skipped")
        self.assertEqual(len(calls), 1)

    def test_revoked_between_reservation_and_handoff_is_withheld(self):
        self.task("due", self.day)
        set_consent("owner", "a", 0, 0, True)
        def reserve_then_revoke(*args, **kwargs):
            result = reserve_attempt(*args, **kwargs)
            set_consent("owner", "a", 0, 1, False)
            return result
        with patch("hq_today_delivery.reserve_attempt", side_effect=reserve_then_revoke):
            self.assertEqual(self.dispatch(lambda *_: self.fail("Unexpected transport")), "withheld")
        set_consent("owner", "a", 0, 2, True)
        self.assertEqual(dispatch_once("owner", "a", 0, 3,
            transport=lambda *_: self.fail("Unexpected retry"), at=self.at), "skipped")

    def test_no_action_or_no_consent_never_invokes_transport(self):
        fake = lambda *_: self.fail("Unexpected transport")
        self.assertEqual(self.dispatch(fake), "skipped")
        set_consent("owner", "a", 0, 0, True)
        self.task("undated", None)
        self.assertEqual(self.dispatch(fake), "skipped")

    def test_concurrent_dispatch_only_one_handoff(self):
        self.task("due", self.day)
        set_consent("owner", "a", 0, 0, True)
        calls = []
        def fake_transport(subscription, payload):
            calls.append(payload)
            return False
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(lambda _: self.dispatch(fake_transport), range(2)))
        self.assertCountEqual(results, ["skipped", "uncertain"])
        self.assertEqual(len(calls), 1)

    def test_action_completed_between_reservation_and_handoff_is_withheld(self):
        self.task("due", self.day)
        set_consent("owner", "a", 0, 0, True)
        def reserve_then_complete(*args, **kwargs):
            result = reserve_attempt(*args, **kwargs)
            with closing(_connect()) as db, db:
                db.execute("UPDATE owner_checklist SET state='done' WHERE id='due'")
            return result
        with patch("hq_today_delivery.reserve_attempt", side_effect=reserve_then_complete):
            self.assertEqual(self.dispatch(lambda *_: self.fail("Unexpected transport")), "withheld")
