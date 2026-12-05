"""Disposable recovery rehearsal; no production mount, credentials or providers."""
import os
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch
import uuid

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa

from app import app, google
from hq_auth_store import auth_db
from hq_core_records import set_draft_financials, change_work_status
from hq_native_work import create_native_work, native_work_record
from hq_work_time import append_work_time, time_ledger_snapshot
from hq_work_materials import append_work_material, material_ledger_snapshot
from hq_receivables import save as save_invoice
from hq_receivable_payments import save as save_allocation
from hq_google_connections import stored_grant_present, save_connection
from hq_integration_health import record_check
from hq_private_recovery import create_snapshot
from hq_recovery_export import export_snapshot, decrypt_for_isolated_verification

ROOT = Path(__file__).resolve().parents[1]
OWNER = "recovery-owner@example.invalid"
SUBJECT = "disposable-recovery-owner"
ORIGIN = "https://recovery.example.invalid"


def uid():
    return uuid.uuid4().hex


class DetachedOwnerRecoveryTests(unittest.TestCase):
    def test_detached_work_archive_requires_fresh_owner_and_grant(self):
        identity = dict(email=OWNER, email_verified=True, sub=SUBJECT)
        grant = dict(userinfo=identity, scope="https://www.googleapis.com/auth/spreadsheets.readonly",
                     access_token="synthetic-access", refresh_token="synthetic-refresh",
                     expires_in=3600)
        with tempfile.TemporaryDirectory(dir=ROOT) as source, \
                tempfile.TemporaryDirectory(dir=ROOT) as custody, \
                tempfile.TemporaryDirectory(dir=ROOT) as detached, \
                patch.dict(os.environ, dict(HQ_DATA_DIR=source,
                    HQ_SESSION_SECRET="synthetic-source-recovery-secret",
                    GOOGLE_CLIENT_ID="synthetic", GOOGLE_CLIENT_SECRET="synthetic",
                    HQ_ALLOWED_GOOGLE_EMAIL=OWNER, HQ_WEBAUTHN_ORIGIN=ORIGIN)), \
                patch("requests.sessions.Session.request",
                      side_effect=AssertionError("No provider request in recovery rehearsal")):
            old_client = app.test_client()
            with patch.object(google, "authorize_access_token", return_value={"userinfo": identity}):
                self.assertEqual(old_client.get("/auth/google/callback").status_code, 302)
            with old_client.session_transaction() as sess:
                old_session = dict(sess)
            self.assertTrue(save_connection("sheets", SUBJECT, grant))
            record_check("pricing_sheets")
            with app.app_context():
                job = native_work_record(create_native_work(dict(operation_id=uid(),
                    customer_id="", vehicle_id="", customer_name="Synthetic Recovery Customer",
                    email="synthetic@example.invalid", phone="07700 900001", make="Hyundai",
                    model="i30", model_year="2022", registration="AB22 AAA", kind="job",
                    service="Bodywork & Paint", customer_tier="retail", notes="Recovery fixture",
                    preferred_date="", preferred_time="")))
                work = job["id"]
                set_draft_financials(work, 35000, 0, expected_revision=0)
                change_work_status(work, "ready_for_review", expected_revision=1)
                change_work_status(work, "approved", expected_revision=2)
                time_id = append_work_time(work, dict(operation_id=uid(), minutes="60",
                    stage="repair", note="Synthetic saved labour", hourly_cost_pounds="20"),
                    3, SUBJECT)
                material_id = append_work_material(work, dict(operation_id=uid(),
                    material_name="Synthetic clearcoat", quantity="600", unit="ml",
                    actual_cost_pounds="8", source_note="Synthetic 7500 ml mixed kit"),
                    4, SUBJECT)
            invoice, allocation = uid(), uid()
            save_invoice(dict(id=invoice, operation_id=uid(), customer_id=job["customer_id"],
                work_id=work, revision=0, invoice_ref="SYN-RECOVERY-INVOICE",
                issue_date="2026-12-01", due_date="2026-12-10", amount_pence=35000,
                status="issued", memo="", archived=False))
            save_allocation(dict(id=allocation, invoice_id=invoice, operation_id=uid(),
                revision=0, amount_pence=12000, received_on="2026-12-02",
                method="bank_reported", evidence_ref="", memo="", status="reported"))
            snapshot = create_snapshot(uid())
            private = rsa.generate_private_key(public_exponent=65537, key_size=3072)
            public = private.public_key().public_bytes(serialization.Encoding.PEM,
                serialization.PublicFormat.SubjectPublicKeyInfo).decode("ascii")
            archive = Path(custody) / "synthetic-work.tthq"
            archive.write_bytes(export_snapshot(snapshot, public))
            # Separate directory, only authenticated canonical work bytes, never copy auth stores.
            target = Path(detached)
            (target / "customer_requests.sqlite3").write_bytes(
                decrypt_for_isolated_verification(archive.read_bytes(), private))
            self.assertFalse((target / "owner_security.sqlite3").exists())
            self.assertFalse((target / "integration_health.sqlite3").exists())
            with patch.dict(os.environ, dict(HQ_DATA_DIR=detached,
                           HQ_SESSION_SECRET="synthetic-detached-recovery-secret")):
                client = app.test_client()
                edit = "/hq/work/" + work + "/edit"
                with client.session_transaction() as sess:
                    sess.update(old_session)
                self.assertEqual(client.get(edit).status_code, 302)
                self.assertFalse(stored_grant_present("sheets", SUBJECT))
                with patch.object(google, "authorize_access_token", return_value={"userinfo": identity}):
                    self.assertEqual(client.get("/auth/google/callback").status_code, 302)
                self.assertEqual(client.get(edit).status_code, 200)
                with client.session_transaction() as sess:
                    self.assertNotEqual(sess["hq_sid"], old_session["hq_sid"])
                    headers = {"Origin": ORIGIN, "X-HQ-Passkey": "1", "X-HQ-CSRF": sess["csrf"]}
                # Real enrollment route, stubbed cryptographic authenticator response.
                options = client.post("/api/hq/passkeys/register/options", json={}, headers=headers)
                self.assertEqual(options.status_code, 200)
                self.assertEqual(options.json["excludeCredentials"], [])
                with patch("hq_passkeys.verify_registration_response", return_value=SimpleNamespace(
                        credential_id=b"disposable-id", credential_public_key=b"disposable-key",
                        sign_count=0)) as verification:
                    self.assertEqual(client.post("/api/hq/passkeys/register/verify",
                                                 json={}, headers=headers).status_code, 200)
                    verification.assert_called_once()
                with auth_db() as db:
                    self.assertEqual(db.execute("SELECT COUNT(*) FROM passkeys").fetchone()[0], 1)
                # Reconnect via actual scope/identity callback; Google response is a stub.
                with patch.object(google, "authorize_access_token", return_value=grant):
                    self.assertEqual(client.get("/auth/sheets/callback").status_code, 302)
                self.assertTrue(stored_grant_present("sheets", SUBJECT))
                self.assertFalse(stored_grant_present("sheets", "other-subject"))
                with app.app_context():
                    labour = time_ledger_snapshot(work)
                    materials = material_ledger_snapshot(work)
                    self.assertEqual(labour["minutes_total"], 60)
                    self.assertEqual(labour["entries"][0]["entry_id"], time_id)
                    self.assertEqual(materials["actual_material_cost_pence"], 800)
                    self.assertEqual(materials["entries"][0]["entry_id"], material_id)
                page = client.get("/hq/finance/work-receipt-coverage?work=" + work)
                self.assertEqual(page.status_code, 200)
                self.assertIn(b"SYN-RECOVERY-INVOICE", page.data)
                self.assertIn("Active owner-reported allocations: £120.00", page.get_data(as_text=True))
                self.assertIn(b"Eligible point-in-time Square receipts: Unknown", page.data)
                from customer_request_store import connect
                with connect() as db:
                    self.assertEqual(db.execute("SELECT invoice_id FROM hq_receivable_allocations WHERE id=?",
                                                (allocation,)).fetchone()[0], invoice)
                self.assertFalse((target / "integration_health.sqlite3").exists())
                self.assertEqual(app.test_client().get(edit).status_code, 302)


if __name__ == "__main__":
    unittest.main()
