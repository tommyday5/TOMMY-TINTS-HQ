import os
import tempfile
import unittest
import uuid
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from app import app
from customer_request_store import connect, list_requests


class BookingsUpdateReleaseTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory(dir=Path.cwd())
        self.addCleanup(self.directory.cleanup)
        env = patch.dict(os.environ, {"HQ_DATA_DIR": self.directory.name,
                                      "HQ_PUBLIC_REQUESTS_ENABLED": "true"})
        env.start()
        self.addCleanup(env.stop)
        self.client = app.test_client()

    def test_public_entry_shell_script_and_version_match_and_are_not_cached(self):
        shell = self.client.get("/book", follow_redirects=True)
        version = self.client.get("/api/public/bookings-version")
        script = self.client.get("/static/booking-updates.js")
        self.addCleanup(script.close)
        self.assertEqual(shell.request.path, "/static/customer-booking-preview.html")
        for response in (shell, version, script):
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.headers["Cache-Control"], "no-store")
            self.assertNotIn("Set-Cookie", response.headers)
        self.assertEqual(set(version.json), {"version"})
        self.assertRegex(version.json["version"], r"^[a-f0-9]{40}$")
        self.assertIn('data-build="' + version.json["version"] + '"', shell.text)
        self.assertNotIn("__BOOKINGS_CURRENT_BUILD__", shell.text)

    def test_each_bookings_asset_changes_version_without_new_deploy_id(self):
        source = Path(app.static_folder)
        assets = Path(self.directory.name)
        names = ("customer-booking-preview.html", "booking-updates.js")
        for name in names:
            (assets / name).write_bytes((source / name).read_bytes())
        with patch.object(app, "_static_folder", str(assets)), patch.dict(
                os.environ, {"RAILWAY_GIT_COMMIT_SHA": "a" * 40}):
            previous = self.client.get("/api/public/bookings-version").json["version"]
            for name in names:
                file = assets / name
                file.write_bytes(file.read_bytes() + b"\n")
                current = self.client.get("/api/public/bookings-version").json["version"]
                self.assertNotEqual(previous, current)
                previous = current
                self.assertIn('data-build="' + current + '"',
                              self.client.get("/book", follow_redirects=True).text)

    def test_guest_quote_retry_stays_one_unconfirmed_record(self):
        self.assertTrue(self.client.get("/api/public/customer-request/status").json["enabled"])
        payload = dict(kind="quote", name="Synthetic Guest", email="test@example.invalid",
                       phone="07700900123", make="Test", model="Car", service="Window Tinting",
                       privacy_acknowledged=True, retry_token=str(uuid.uuid4()))
        url = "/api/public/customer-request"
        first = self.client.post(url, json=payload)
        self.client.get("/api/public/bookings-version")
        second = self.client.post(url, json=payload)
        self.assertEqual((201, 201), (first.status_code, second.status_code))
        self.assertEqual(first.json, second.json)
        self.assertFalse(first.json["confirmed_booking"])
        self.assertEqual([first.json["reference"]], [row["id"] for row in list_requests()])

    def test_public_post_storage_fault_uses_real_flask_and_preserves_retry(self):
        payload = dict(kind="quote", name="Synthetic Guest", email="test@example.invalid",
                       phone="07700900123", make="Test", model="Car", service="Window Tinting",
                       privacy_acknowledged=True, retry_token=str(uuid.uuid4()))
        url = "/api/public/customer-request"
        with closing(connect()) as db:
            db.execute("CREATE TRIGGER synthetic_fault BEFORE INSERT ON customer_request_retries "
                       "BEGIN SELECT RAISE(ABORT, 'synthetic storage failure'); END")
            db.commit()
            failed = self.client.post(url, json=payload)
            self.assertEqual(failed.status_code, 503)
            self.assertEqual(set(failed.json), {"error"})
            self.assertIn("retry without changing your details", failed.json["error"])
            self.assertNotIn("synthetic storage failure", failed.json["error"])
            self.assertNotIn("Set-Cookie", failed.headers)
            for table in ("customer_requests", "customer_request_retries", "customer_request_drafts"):
                self.assertEqual(db.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0], 0)
            db.execute("DROP TRIGGER synthetic_fault")
            db.commit()
            first = self.client.post(url, json=payload)
            replay = self.client.post(url, json=payload)
            self.assertEqual((first.status_code, replay.status_code), (201, 201))
            self.assertEqual(first.json, replay.json)
            self.assertEqual(first.json, {"reference": first.json["reference"],
                                          "status": "received", "confirmed_booking": False})
            self.assertNotIn("Set-Cookie", first.headers)
            self.assertNotIn("Set-Cookie", replay.headers)
            self.assertEqual([tuple(r) for r in db.execute("SELECT id,status FROM customer_requests")],
                             [(first.json["reference"], "new")])
            self.assertEqual(db.execute("SELECT COUNT(*) FROM customer_request_retries").fetchone()[0], 1)
            self.assertEqual(db.execute("SELECT COUNT(*) FROM customer_request_drafts").fetchone()[0], 0)

    def test_public_post_corrupt_database_returns_generic_error_without_modification(self):
        db_path = Path(self.directory.name) / "customer_requests.sqlite3"
        original = b"fictional not a SQLite database"
        db_path.write_bytes(original)
        payload = dict(kind="quote", name="Synthetic Guest", email="test@example.invalid",
                       phone="07700900123", make="Test", model="Car", service="Window Tinting",
                       privacy_acknowledged=True, retry_token=str(uuid.uuid4()))
        failed = self.client.post("/api/public/customer-request", json=payload)
        self.assertEqual(failed.status_code, 503)
        self.assertEqual(set(failed.json), {"error"})
        self.assertIn("retry without changing your details", failed.json["error"])
        self.assertNotIn(str(db_path), failed.json["error"])
        self.assertNotIn("Set-Cookie", failed.headers)
        self.assertEqual(db_path.read_bytes(), original)
