import os
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import Mock, patch

from hq_auth import issue_session
from hq_auth_store import auth_db
from app import app
import hq_square_bookings as square


class SquareSnapshotTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory(dir=Path.cwd())
        self.addCleanup(directory.cleanup)
        env = patch.dict(os.environ, HQ_DATA_DIR=directory.name, HQ_SQUARE_READ_TOKEN="test",
                         HQ_SQUARE_LOCATION_ID="location", HQ_SESSION_SECRET="test",
                         GOOGLE_CLIENT_ID="test", GOOGLE_CLIENT_SECRET="test",
                         HQ_ALLOWED_GOOGLE_EMAIL="owner@example.invalid")
        env.start()
        self.addCleanup(env.stop)

    def response(self, version, status, cursor=None):
        return Mock(json=Mock(return_value={"bookings": [{
            "id": "booking", "status": status, "version": version,
            "location_id": "location", "start_at": "2099-07-10T10:00:00+01:00",
            "customer_note": "private",
        }], "cursor": cursor}))

    def test_replay_and_out_of_order_versions_preserve_cancellation(self):
        with patch.object(square.requests, "get", side_effect=[
            self.response(3, "CANCELLED_BY_SELLER"), self.response(3, "CANCELLED_BY_SELLER"),
            self.response(2, "ACCEPTED"),
        ]) as get:
            self.assertEqual([square.refresh_bookings() for _ in range(3)], [1, 0, 0])
        self.assertEqual(get.call_args.args[0], "https://connect.squareup.com/v2/bookings")
        row, = square.upcoming_bookings()
        self.assertEqual(dict(row), {"id": "booking", "status": "CANCELLED_BY_SELLER",
                                     "start_at": "2099-07-10T09:00:00+00:00"})

    def test_same_version_contradiction_rejected_without_changing_existing_booking(self):
        # The provider version is the concurrency boundary: a changed status
        # or appointment time must be accompanied by a higher version.
        with patch.object(square.requests, "get",
                          return_value=self.response(3, "ACCEPTED")):
            self.assertEqual(square.refresh_bookings(), 1)
        for replacement in (
                dict(status="CANCELLED_BY_SELLER"),
                dict(start_at="2099-07-10T12:00:00+01:00")):
            with self.subTest(replacement=replacement):
                item = self.response(3, "ACCEPTED").json()["bookings"][0]
                item.update(replacement)
                with patch.object(square.requests, "get", return_value=Mock(
                        json=Mock(return_value={"bookings": [item]}))):
                    with self.assertRaisesRegex(RuntimeError, "unchanged booking version"):
                        square.refresh_bookings()
                with sqlite3.connect(square._path()) as db:
                    self.assertEqual(db.execute(
                        "SELECT version,status,start_at FROM bookings WHERE id='booking'"
                    ).fetchone(), (3, "ACCEPTED", "2099-07-10T09:00:00+00:00"))
        with patch.object(square.requests, "get",
                          return_value=self.response(4, "CANCELLED_BY_SELLER")):
            self.assertEqual(square.refresh_bookings(), 1)

    def test_conflicting_version_in_multi_booking_page_rolls_back_entire_batch(self):
        with patch.object(square.requests, "get",
                          return_value=self.response(3, "ACCEPTED")):
            square.refresh_bookings()
        original = self.response(3, "ACCEPTED").json()["bookings"][0]
        other = dict(original, id="new-booking", version=1)
        conflict = dict(original, status="NO_SHOW")
        with patch.object(square.requests, "get", return_value=Mock(
                json=Mock(return_value={"bookings": [other, conflict]}))):
            with self.assertRaisesRegex(RuntimeError, "unchanged booking version"):
                square.refresh_bookings()
        with sqlite3.connect(square._path()) as db:
            self.assertEqual(db.execute(
                "SELECT id,version,status FROM bookings"
            ).fetchall(), [("booking", 3, "ACCEPTED")])

    def test_pagination_and_failure_do_not_write_a_partial_snapshot(self):
        with patch.object(square.requests, "get", side_effect=[
            self.response(3, "ACCEPTED", "next"), RuntimeError("failed page"),
        ]) as get:
            with self.assertRaises(RuntimeError):
                square.refresh_bookings()
        self.assertEqual(get.call_args.kwargs["params"]["cursor"], "next")
        self.assertFalse(square._path().exists())

    def test_provider_errors_leave_existing_snapshot_untouched(self):
        error = Mock(json=Mock(return_value={"errors": [{"code": "ERROR"}]}))
        with patch.object(square.requests, "get", side_effect=[self.response(3, "ACCEPTED"), error]):
            square.refresh_bookings()
            with self.assertRaises(RuntimeError):
                square.refresh_bookings()
        with sqlite3.connect(square._path()) as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM bookings").fetchone()[0], 1)

    def test_invalid_provider_pages_are_rejected_before_any_snapshot(self):
        valid_booking = self.response(1, "ACCEPTED").json()["bookings"][0]
        invalid_pages = (
            {"bookings": None},
            {"bookings": "booking"},
            {"bookings": {"id": "booking"}},
            {"bookings": [None]},
            {"bookings": [dict(valid_booking, id="bad id")]},
            {"bookings": [dict(valid_booking, status="")]},
            {"bookings": [dict(valid_booking, version=True)]},
            {"bookings": [valid_booking] * 101},
            {"bookings": [], "cursor": ""},
            {"bookings": [], "cursor": []},
            {"bookings": [], "cursor": "next\\npage"},
            {"bookings": [], "cursor": "x" * 2001},
        )
        for payload in invalid_pages:
            with self.subTest(payload=repr(payload)[:100]):
                with patch.object(square.requests, "get", return_value=Mock(
                        json=Mock(return_value=payload))):
                    with self.assertRaises(RuntimeError):
                        square.refresh_bookings()
                self.assertFalse(square._path().exists())

    def test_duplicate_booking_across_pages_cannot_create_snapshot(self):
        item = self.response(3, "ACCEPTED").json()["bookings"][0]
        pages = (
            {"bookings": [item], "cursor": "next-page"},
            {"bookings": [dict(item, version=4)]},
        )
        with patch.object(square.requests, "get", side_effect=[
                Mock(json=Mock(return_value=p)) for p in pages]):
            with self.assertRaisesRegex(RuntimeError, "duplicate booking"):
                square.refresh_bookings()
        self.assertFalse(square._path().exists())

    def test_ambiguous_refresh_preserves_previous_booking_snapshot(self):
        with patch.object(square.requests, "get",
                          return_value=self.response(3, "ACCEPTED")):
            self.assertEqual(square.refresh_bookings(), 1)
        ambiguous = {"bookings": [], "cursor": []}
        with patch.object(square.requests, "get", return_value=Mock(
                json=Mock(return_value=ambiguous))):
            with self.assertRaisesRegex(RuntimeError, "pagination cursor"):
                square.refresh_bookings()
        with sqlite3.connect(square._path()) as db:
            self.assertEqual(db.execute(
                "SELECT id,version,status FROM bookings").fetchall(),
                [("booking", 3, "ACCEPTED")])

    def test_owner_refresh_requires_csrf_and_success_updates_health(self):
        path = "/hq/square-bookings"
        with app.test_client() as client:
            self.assertEqual(client.get(path).status_code, 302)
            with client.session_transaction() as session:
                with auth_db() as db:
                    session["hq_sid"] = issue_session(db, "test-owner")
                session.update(csrf="csrf")
            self.assertEqual(client.post(path).status_code, 403)
            with patch.object(square.requests, "get", return_value=self.response(1, "ACCEPTED")):
                result = client.post(path, data={"csrf": "csrf"})
            self.assertEqual(result.status_code, 200)
            self.assertIn(b"ACCEPTED", result.data)
            health = client.get("/api/hq/integrations").json["integrations"]
            status = next(item for item in health if item["name"] == "Square")
            self.assertEqual(status["status"], "Last read succeeded")


    def test_versioned_service_segments_are_one_booking_and_not_receipt_evidence(self):
        item = self.response(3, "ACCEPTED").json()["bookings"][0]
        item["appointment_segments"] = [
            dict(service_variation_id="synthetic-wash", service_variation_version=11,
                 duration_minutes=40, team_member_id="PRIVATE-STAFF"),
            dict(service_variation_id="synthetic-interior", service_variation_version=12,
                 duration_minutes=20, customer_note="PRIVATE-SEGMENT-NOTE"),
        ]
        item["customer_id"] = "PRIVATE-CUSTOMER"
        def refresh(value):
            with patch.object(square.requests, "get", return_value=Mock(
                    json=Mock(return_value={"bookings": [value]}))):
                return square.refresh_bookings()
        # Existing snapshots without segments stay readable; enrichment of the
        # same exact version is safe, but does not create another appointment.
        old = dict(item)
        del old["appointment_segments"]
        self.assertEqual(refresh(old), 1)
        self.assertIsNone(square.upcoming_booking_evidence()[0]["service_lines"])
        self.assertEqual(refresh(item), 0)
        self.assertEqual(refresh(item), 0)
        booking, = square.upcoming_booking_evidence()
        self.assertEqual(booking["version"], 3)
        self.assertEqual(booking["service_lines"], [
            dict(service_variation_id="synthetic-wash", version=11, scheduled_minutes=40),
            dict(service_variation_id="synthetic-interior", version=12, scheduled_minutes=20),
        ])
        with app.test_client() as client:
            self.assertEqual(client.get("/hq/square-bookings").status_code, 302)
            with client.session_transaction() as session:
                with auth_db() as db:
                    session["hq_sid"] = issue_session(db, "test-owner")
                session.update(csrf="csrf")
            with patch.object(square.requests, "get", side_effect=AssertionError("GET must not refresh")):
                page = client.get("/hq/square-bookings")
            self.assertEqual(page.status_code, 200)
            self.assertIn(b"booking version 3", page.data)
            self.assertIn(b"2 scheduled service segment(s)", page.data)
            self.assertIn(b"Completion and payment are not established", page.data)
            self.assertIn(b"synthetic-wash", page.data)
            self.assertIn(b"synthetic-interior", page.data)
            self.assertNotIn(b"PRIVATE-", page.data)
        conflict = dict(item, appointment_segments=[dict(
            item["appointment_segments"][0], duration_minutes=41)])
        with self.assertRaisesRegex(RuntimeError, "conflicting service evidence"):
            refresh(conflict)
        self.assertEqual(square.upcoming_booking_evidence()[0], booking)
        self.assertEqual(refresh(dict(old, version=4)), 1)
        self.assertIsNone(square.upcoming_booking_evidence()[0]["service_lines"])
        self.assertEqual(refresh(item), 0)
        self.assertIsNone(square.upcoming_booking_evidence()[0]["service_lines"])
        self.assertNotIn(b"PRIVATE-", square._path().read_bytes())

    def test_legacy_snapshot_read_does_not_create_service_table(self):
        with sqlite3.connect(square._path()) as db:
            db.execute("""CREATE TABLE bookings(location TEXT, id TEXT, version INTEGER,
                       status TEXT, start_at TEXT, PRIMARY KEY(location,id))""")
            db.execute("INSERT INTO bookings VALUES (?,?,?,?,?)",
                       ("location", "legacy", 1, "ACCEPTED", "2099-07-10T09:00:00+00:00"))
        row, = square.upcoming_booking_evidence()
        self.assertIsNone(row["service_lines"])
        with sqlite3.connect(square._path()) as db:
            self.assertIsNone(db.execute("SELECT 1 FROM sqlite_master WHERE name='booking_service_evidence'").fetchone())
