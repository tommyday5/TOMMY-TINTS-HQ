"""Test the London day boundary with isolated SQLite and no provider."""
import sqlite3
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import hq_owner_push_test as subject


class OwnerPushMidnightTests(unittest.TestCase):
    def exercise(self, before, after, cross_on):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "fixture.sqlite"
            def connect():
                db = sqlite3.connect(path)
                db.row_factory = sqlite3.Row
                return db
            db = connect()
            try:
                db.executescript("""CREATE TABLE hq_timer_push_devices(id TEXT,owner_sub TEXT,endpoint TEXT,p256dh TEXT,auth_key TEXT,application_key TEXT,revoked_at INTEGER,revision INTEGER);
                CREATE TABLE hq_today_push_consent(device_id TEXT,device_revision INTEGER,revision INTEGER,enabled INTEGER);
                INSERT INTO hq_timer_push_devices VALUES('device','owner','synthetic-endpoint','point','auth','public',NULL,0);
                INSERT INTO hq_today_push_consent VALUES('device',0,1,1);""")
            finally:
                db.close()
            class Clock:
                current = before
                @classmethod
                def now(cls, tz):
                    return cls.current.astimezone(tz)
            calls = []
            opened = 0
            def crossing_connect():
                nonlocal opened
                opened += 1
                if opened == cross_on:
                    Clock.current = after
                return connect()
            def transport(subscription, payload):
                calls.append((Clock.current.astimezone(subject.LONDON).date(), payload))
                return True
            push = SimpleNamespace(_actor=lambda v: v, public_key=lambda: "public",
                                   _endpoint=lambda v: v, _point=lambda v: v, _bytes=lambda v,n: v)
            with patch.multiple(subject, datetime=Clock, connect=crossing_connect,
                                push=push, consent_tables=lambda db: None):
                def send():
                    return subject.dispatch_test_once("owner", "device", 0, 1, transport=transport)
                self.assertEqual(send(), "expired")
                self.assertEqual(calls, [])
                self.assertEqual(send(), "accepted")
                self.assertEqual(send(), "skipped")
            self.assertEqual(calls, [(after.astimezone(subject.LONDON).date(), {"kind": "today_test"})])

    def test_midnight_between_reservation_and_handoff(self):
        self.exercise(datetime(2030,1,1,23,59,59,tzinfo=timezone.utc),
                      datetime(2030,1,2,0,0,1,tzinfo=timezone.utc), 2)

    def test_midnight_before_reservation(self):
        self.exercise(datetime(2030,1,1,23,59,59,tzinfo=timezone.utc),
                      datetime(2030,1,2,0,0,1,tzinfo=timezone.utc), 1)

    def test_summer_london_midnight_not_utc_midnight(self):
        self.exercise(datetime(2030,7,1,22,59,59,tzinfo=timezone.utc),
                      datetime(2030,7,1,23,0,1,tzinfo=timezone.utc), 2)
