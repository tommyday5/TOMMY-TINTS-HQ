"""Synthetic end-to-end tests for owner-invited customer accounts and approved statuses."""
import os
import re
import tempfile
import unittest
import uuid
from pathlib import Path
from unittest.mock import patch

from app import app
from customer_request_store import connect
from hq_auth import issue_session
from hq_auth_store import auth_db
from hq_core_records import read_work_record, set_draft_financials, change_work_status
from hq_customer_documents import save_public_description, save_portal_update, document_snapshot
from hq_native_work import create_native_work, native_work_record
from hq_customer_portal import (
    active_customer, customer_portal_snapshot, issue_customer_invite,
    portal_access_summary, revoke_customer_access, redeem_customer_invite,
)

ROOT = Path(__file__).resolve().parents[1]


class CustomerPortalTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(dir=ROOT)
        self.addCleanup(self.tmp.cleanup)
        env = patch.dict(os.environ, {
            "HQ_DATA_DIR": self.tmp.name, "HQ_SESSION_SECRET": "portal-fixture-secret",
            "GOOGLE_CLIENT_ID": "synthetic", "GOOGLE_CLIENT_SECRET": "synthetic",
            "HQ_ALLOWED_GOOGLE_EMAIL": "owner@example.invalid",
        })
        env.start()
        self.addCleanup(env.stop)
        self.owner = app.test_client()
        self.customer = app.test_client()
        self.work_id = self.create_work("Portal Customer", "portal@example.invalid", "AA21 AAA")
        self.customer_id = native_work_record(self.work_id)["customer_id"]

    def create_work(self, name, email, reg):
        with app.app_context():
            return create_native_work({
                "operation_id": uuid.uuid4().hex, "customer_id": "",
                "vehicle_id": "", "customer_name": name,
                "email": email, "phone": "07700 900111" if name == "Portal Customer" else "07700 900112",
                "make": "Hyundai", "model": "i30", "model_year": "2021",
                "registration": reg, "kind": "quote",
                "service": "Bodywork & Paint", "customer_tier": "retail",
                "notes": "PRIVATE ACTUAL MATERIAL COST 9999 MARGIN 85",
                "preferred_date": "2026-12-01", "preferred_time": "10:00",
            })

    def login_owner(self):
        with self.owner.session_transaction() as sess, auth_db() as db:
            sess.update(hq_sid=issue_session(db, "synthetic-owner"),
                        csrf="portal-test-csrf", google_sub="synthetic-owner")

    def invite(self, customer_id=None, operation_id=None):
        customer_id = customer_id or self.customer_id
        operation_id = operation_id or uuid.uuid4().hex
        path = f"/hq/customers/{customer_id}/portal-access"
        response = self.owner.post(path, data={
            "csrf": "portal-test-csrf", "action": "issue",
            "operation_id": operation_id,
        })
        self.assertEqual(response.status_code, 200, response.get_data(as_text=True))
        match = re.search(rb'<code id="access-code">([A-Za-z0-9_-]+)</code>', response.data)
        self.assertIsNotNone(match)
        return match.group(1).decode(), operation_id

    def customer_signin(self, code):
        page = self.customer.get("/customer/login")
        self.assertEqual(page.status_code, 200)
        with self.customer.session_transaction() as sess:
            csrf = sess["customer_portal_login_csrf"]
        response = self.customer.post("/customer/login", data={"csrf": csrf, "code": code})
        return response

    def approve(self, work_id, label="Repaint bonnet with matching finish."):
        save_public_description(work_id, label, expected_revision=0)
        set_draft_financials(work_id, 35000, 10000, expected_revision=1)
        change_work_status(work_id, "ready_for_review", expected_revision=2)
        change_work_status(work_id, "approved", expected_revision=3)

    def test_owner_invitation_one_use_and_customer_approved_status_isolation(self):
        path = f"/hq/customers/{self.customer_id}/portal-access"
        self.assertEqual(self.owner.get(path).status_code, 302)
        self.assertEqual(self.customer.get("/customer/account").status_code, 302)
        self.login_owner()
        response = self.owner.get(path)
        self.assertEqual(response.status_code, 200)
        self.assertIn(b"Generate single-use", response.data)
        self.assertNotIn(b"access-code", response.data)
        self.assertEqual(self.owner.post(path, data={"action": "revoke"}).status_code, 403)
        self.assertEqual(self.owner.post(path, data={
            "csrf": "wrong", "action": "issue", "operation_id": uuid.uuid4().hex,
        }).status_code, 403)

        code, op = self.invite()
        self.assertEqual(len(code), 43)
        self.assertNotIn(code, self.owner.get(path).get_data(as_text=True))
        self.assertEqual(portal_access_summary(self.customer_id)["invites"], 1)
        with connect() as db:
            raw_invite = db.execute("SELECT token_hash FROM hq_customer_portal_invites").fetchone()[0]
            self.assertNotEqual(raw_invite, code)
            self.assertNotIn(code, str(db.execute("SELECT * FROM hq_customer_portal_invites").fetchone()))

        # A repeated POST with the same operation must not generate a second code.
        replay = self.owner.post(path, data={
            "csrf": "portal-test-csrf", "action": "issue", "operation_id": op,
        })
        self.assertEqual(replay.status_code, 200)
        self.assertNotIn(code.encode(), replay.data)
        self.assertNotIn(b'id="access-code"', replay.data)

        result = self.customer_signin(code)
        self.assertEqual(result.status_code, 303)
        self.assertEqual(result.headers["Location"], "/customer/account")
        page = self.customer.get("/customer/account")
        self.assertEqual(page.status_code, 200)
        self.assertIn(b"No approved work", page.data)
        self.assertNotIn(b"PRIVATE ACTUAL", page.data)
        self.assertNotIn(b"portal@example.invalid", page.data)
        self.assertIn("no-store", page.headers["Cache-Control"])
        self.assertIn("no-referrer", page.headers["Referrer-Policy"])
        self.assertIn("noindex", page.headers["X-Robots-Tag"])

        # Same one-time code cannot be used from another browser.
        new_browser = app.test_client()
        new_browser.get("/customer/login")
        with new_browser.session_transaction() as sess:
            csrf = sess["customer_portal_login_csrf"]
        self.assertEqual(new_browser.post("/customer/login", data={
            "csrf": csrf, "code": code,
        }).status_code, 401)

        other_id = self.create_work("Other Person", "other@example.invalid", "ZZ20 BBB")
        self.approve(other_id, "PRIVATE OTHER CUSTOMER WORK")
        self.approve(self.work_id, "Repaint bonnet with matching finish.")
        view = self.customer.get("/customer/account").get_data(as_text=True)
        self.assertIn("Repaint bonnet with matching finish.", view)
        self.assertIn("£350.00", view)
        self.assertIn(self.work_id, view)
        self.assertNotIn("PRIVATE ACTUAL", view)
        self.assertNotIn("PRIVATE OTHER CUSTOMER", view)
        self.assertNotIn(other_id, view)
        self.assertNotIn("deposit", view.lower())
        self.assertNotIn("invoice received", view.lower())
        # Random canonical UUIDs and the hidden CSRF value can contain the
        # same four digits as the private fixture. Exclude only these
        # legitimate opaque tokens, not visible notes or currency values.
        private_check = re.sub(r'(<input type="hidden" name="csrf" value=")[^"]+(">)',
                               r'\1\2', view.replace(self.work_id, ""))
        self.assertNotIn("9999", private_check)
        self.assertNotIn("£99.99", private_check)
        self.assertEqual(read_work_record(self.work_id)["kind"], "job")

        self.assertEqual(self.owner.post(path, data={
            "csrf": "portal-test-csrf", "action": "revoke",
        }).status_code, 200)
        self.assertEqual(portal_access_summary(self.customer_id)["sessions"], 0)
        self.assertEqual(self.customer.get("/customer/account").status_code, 302)
        self.assertEqual(new_browser.post("/customer/login", data={
            "csrf": csrf, "code": code,
        }).status_code, 401)

    def test_explicit_invoice_publication_withdrawal_and_stale_evidence(self):
        from hq_receivables import save as save_invoice
        from hq_receivable_payments import save as save_allocation
        from hq_customer_invoice_publications import summaries

        self.login_owner()
        self.approve(self.work_id)
        other_work = self.create_work("Other Person", "other@example.invalid", "ZZ20 BBB")
        self.approve(other_work)
        other_customer = native_work_record(other_work)["customer_id"]
        invoice_id = uuid.uuid4().hex
        fields = dict(id=invoice_id, operation_id=uuid.uuid4().hex, revision=0,
                      customer_id=self.customer_id, work_id=self.work_id,
                      invoice_ref="FIXTURE-PUBLIC-INV", issue_date="2026-11-24",
                      due_date="2026-12-01", amount_pence=35000, status="issued",
                      archived=False, memo="PRIVATE-INVOICE-NOTES")
        save_invoice(fields)
        save_invoice(dict(fields, id=uuid.uuid4().hex, operation_id=uuid.uuid4().hex,
                          customer_id=other_customer, work_id=other_work,
                          invoice_ref="FIXTURE-OTHER-INV"))
        path = f"/hq/customers/{self.customer_id}/invoice-publications"
        self.assertEqual(self.customer.get(path).status_code, 302)
        code, _ = self.invite()
        self.assertEqual(self.customer_signin(code).status_code, 303)
        self.assertNotIn(b"FIXTURE-PUBLIC-INV", self.customer.get("/customer/account").data)

        def payload(action):
            row = summaries(self.customer_id, owner=True)[0]
            return dict(csrf="portal-test-csrf", action=action, confirm="yes",
                        invoice_id=row["invoice_id"], revision=str(row["revision"]),
                        digest=row["digest"], operation_id=row["operation_id"])

        owner_page = self.owner.get(path)
        self.assertEqual(owner_page.status_code, 200)
        self.assertIn(b"Publish invoice summary", owner_page.data)
        self.assertNotIn(b"FIXTURE-OTHER-INV", owner_page.data)
        post = payload("publish")
        self.assertEqual(self.owner.post(path, data=dict(post, csrf="wrong")).status_code, 403)
        self.assertEqual(self.owner.post(path, data=dict(post, confirm="")).status_code, 400)
        self.assertEqual(self.owner.post(path, data=post).status_code, 200)
        self.assertEqual(self.owner.post(path, data=post).status_code, 200)
        customer_view = self.customer.get("/customer/account")
        self.assertIn(b"FIXTURE-PUBLIC-INV", customer_view.data)
        self.assertIn(b"Payment status is not shown", customer_view.data)
        self.assertNotIn(b"FIXTURE-OTHER-INV", customer_view.data)
        self.assertNotIn(b"PRIVATE-INVOICE-NOTES", customer_view.data)
        self.assertEqual(summaries(other_customer), [])
        self.assertIn("no-store", customer_view.headers["Cache-Control"])

        # A new allocation invalidates the publication without exposing private evidence.
        save_allocation(dict(id=uuid.uuid4().hex, operation_id=uuid.uuid4().hex,
            invoice_id=invoice_id, revision=0, amount_pence=10000, received_on="2026-11-25",
            method="cash_reported", evidence_ref="PRIVATE-EVIDENCE-REF",
            memo="PRIVATE-PAYMENT-NOTES", status="reported"))
        self.assertNotIn(b"FIXTURE-PUBLIC-INV", self.customer.get("/customer/account").data)
        self.assertEqual(self.owner.post(path, data=post).status_code, 200)
        self.assertEqual(summaries(self.customer_id), [])
        self.assertEqual(self.owner.post(path, data=payload("publish")).status_code, 200)
        view = self.customer.get("/customer/account").data
        self.assertIn(b"FIXTURE-PUBLIC-INV", view)
        self.assertNotIn(b"PRIVATE-EVIDENCE-REF", view)
        self.assertNotIn(b"PRIVATE-PAYMENT-NOTES", view)
        self.assertEqual(self.owner.post(path, data=payload("withdraw")).status_code, 200)
        self.assertNotIn(b"FIXTURE-PUBLIC-INV", self.customer.get("/customer/account").data)
        with connect() as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM hq_customer_invoice_publications").fetchone()[0], 3)

    def test_card_observations_are_explicit_historical_and_fail_closed(self):
        import json
        from hq_receivables import save as save_invoice
        from hq_receivable_payments import save as save_allocation
        from hq_customer_invoice_publications import summaries, tables
        from hq_square_invoice_evidence import digest

        self.login_owner()
        self.approve(self.work_id)
        other_work = self.create_work("Other Person", "other@example.invalid", "ZZ20 BBB")
        other_customer = native_work_record(other_work)["customer_id"]
        invoice_id, allocation_id = uuid.uuid4().hex, uuid.uuid4().hex
        save_invoice(dict(id=invoice_id, operation_id=uuid.uuid4().hex, revision=0,
                          customer_id=self.customer_id, work_id=self.work_id,
                          invoice_ref="FIXTURE-CARD-INV", issue_date="2026-11-24",
                          due_date="2026-12-01", amount_pence=35000, status="issued",
                          archived=False, memo="PRIVATE-INVOICE-NOTES"))
        save_allocation(dict(id=allocation_id, operation_id=uuid.uuid4().hex,
            invoice_id=invoice_id, revision=0, amount_pence=12500, received_on="2026-11-25",
            method="card_reported", evidence_ref="PRIVATE-SQUARE-ID",
            memo="PRIVATE-PAYMENT-NOTES", status="reported"))
        path = f"/hq/customers/{self.customer_id}/invoice-publications"
        code, _ = self.invite()
        self.assertEqual(self.customer_signin(code).status_code, 303)

        def payload(mode):
            row = summaries(self.customer_id, owner=True)[0]
            return dict(csrf="portal-test-csrf", action="publish", confirm="yes",
                        invoice_id=invoice_id, revision=str(row["revision"]),
                        digest=row["payment_digest"] if mode == "observations" else row["digest"],
                        payment_mode=mode, confirm_payment="yes",
                        operation_id=row["operation_id"])

        self.assertEqual(summaries(self.customer_id, owner=True)[0]["payments"], [])
        self.assertEqual(self.owner.post(path, data=payload("summary")).status_code, 200)
        self.assertNotIn(b"Historical card payment observations", self.customer.get("/customer/account").data)

        # Synthetic retained evidence only; provider lookup itself is covered by
        # the Square allocation tests. No live provider or bank call is made.
        proof = dict(id="PRIVATE-SQUARE-ID", currency="GBP", status="COMPLETED",
                     total_minor=12500, refunded_minor=0)
        with connect() as db:
            tables(db)
            a = db.execute("SELECT revision FROM hq_receivable_allocations WHERE id=?", (allocation_id,)).fetchone()
            i = db.execute("SELECT revision FROM hq_receivables WHERE id=?", (invoice_id,)).fetchone()
            db.execute("""INSERT INTO hq_square_invoice_observations VALUES(?,?,?,?,?,?,?,?,?)""",
                       ("PRIVATE-SQUARE-ID", allocation_id, a["revision"], invoice_id, i["revision"],
                        "fixture-scope", json.dumps(proof), "fixture-manifest", "2026-11-25T03:00:00+00:00"))
        self.assertNotIn(b"FIXTURE-CARD-INV", self.customer.get("/customer/account").data)
        self.assertIn(b"Publish invoice with card observations", self.owner.get(path).data)
        self.assertEqual(self.owner.post(path, data=payload("summary")).status_code, 200)
        self.assertNotIn(b"Historical card payment observations", self.customer.get("/customer/account").data)

        post = payload("observations")
        self.assertEqual(self.owner.post(path, data=dict(post, confirm_payment="")).status_code, 400)
        self.assertEqual(self.owner.post(path, data=dict(post, csrf="wrong")).status_code, 403)
        self.assertNotIn(b"Historical card payment observations", self.customer.get("/customer/account").data)
        self.assertEqual(self.owner.post(path, data=post).status_code, 200)
        self.assertEqual(self.owner.post(path, data=post).status_code, 200)
        page = self.customer.get("/customer/account")
        self.assertIn(b"Historical card payment observations", page.data)
        self.assertIn(b"125.00", page.data)
        self.assertIn(b"2026-11-25 03:00 UTC", page.data)
        for private in (b"PRIVATE-SQUARE-ID", b"PRIVATE-PAYMENT-NOTES", b"fixture-scope", b"fixture-manifest"):
            self.assertNotIn(private, page.data)
        self.assertEqual(summaries(other_customer), [])
        self.assertIn("no-store", page.headers["Cache-Control"])

        # Summary-only re-publication removes the optional observations.
        self.assertEqual(self.owner.post(path, data=payload("summary")).status_code, 200)
        self.assertNotIn(b"Historical card payment observations", self.customer.get("/customer/account").data)
        self.assertEqual(self.owner.post(path, data=payload("observations")).status_code, 200)
        stale = payload("observations")
        with connect() as db:
            changed = dict(proof, refunded_minor=1000)
            db.execute("""INSERT INTO hq_square_invoice_rechecks
                (payment_id,allocation_revision,invoice_revision,provider_snapshot,evidence_digest,observed_at)
                VALUES(?,?,?,?,?,?)""", ("PRIVATE-SQUARE-ID", a["revision"], i["revision"],
                                        json.dumps(changed), digest(changed), "2026-11-25T04:00:00+00:00"))
        self.assertEqual(self.owner.post(path, data=stale).status_code, 400)
        self.assertEqual(summaries(self.customer_id), [])
        self.assertEqual(summaries(self.customer_id, owner=True)[0]["payments"], [])
        self.assertEqual(self.owner.post(path, data=payload("summary")).status_code, 200)
        self.assertNotIn(b"Historical card payment observations", self.customer.get("/customer/account").data)
        with connect() as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM hq_customer_invoice_payment_publications").fetchone()[0], 2)
            self.assertEqual(db.execute("SELECT amount_pence FROM hq_receivable_allocations WHERE id=?", (allocation_id,)).fetchone()[0], 12500)

    def test_expiry_replacement_logout_validation_and_stale_sessions(self):
        self.login_owner()
        code, _ = self.invite()
        replacement, _ = self.invite()
        self.assertNotEqual(code, replacement)
        self.assertEqual(self.customer_signin(code).status_code, 401)
        # Fresh code after a failed login, against the same client.
        self.assertEqual(self.customer_signin(replacement).status_code, 303)
        self.assertEqual(self.customer.post("/customer/logout", data={"csrf": "wrong"}).status_code, 403)
        with self.customer.session_transaction() as sess:
            logout_csrf = sess["customer_portal_csrf"]
        self.assertEqual(self.customer.post("/customer/logout", data={
            "csrf": logout_csrf,
        }).status_code, 303)
        self.assertEqual(self.customer.get("/customer/account").status_code, 302)
        self.assertEqual(self.customer_signin(replacement).status_code, 401)

        fresh, _ = self.invite()
        with connect() as db:
            db.execute("UPDATE hq_customer_portal_invites SET expires_at=0 WHERE used_at IS NULL")
        self.assertEqual(self.customer_signin(fresh).status_code, 401)
        self.assertEqual(portal_access_summary(self.customer_id)["invites"], 0)

    def test_login_attempt_limit_no_public_record_lookup_and_secrets_required(self):
        self.login_owner()
        self.assertEqual(self.customer.get("/hq/customers/" + self.customer_id).status_code, 302)
        self.assertEqual(self.customer.get("/hq/customers/" + self.customer_id +
                                          "/portal-access").status_code, 302)
        self.customer.get("/customer/login")
        with self.customer.session_transaction() as sess:
            csrf = sess["customer_portal_login_csrf"]
        for _ in range(8):
            self.assertEqual(self.customer.post("/customer/login", data={
                "csrf": csrf, "code": "x" * 43,
            }).status_code, 401)
        self.assertEqual(self.customer.post("/customer/login", data={
            "csrf": csrf, "code": "x" * 43,
        }).status_code, 429)
        with patch.dict(os.environ, {"HQ_SESSION_SECRET": ""}):
            self.assertEqual(self.customer.get("/customer/login").status_code, 503)
        self.assertEqual(self.customer.get("/customer/account").status_code, 302)
        self.assertEqual(self.customer.post("/customer/login", data={
            "csrf": "incorrect", "code": "x" * 43,
        }).status_code, 403)

    def test_public_book_request_to_canonical_owner_approved_portal(self):
        # Public /book request is not itself a booking, customer login, or confirmed slot.
        with patch.dict(os.environ, {"HQ_PUBLIC_REQUESTS_ENABLED": "true"}):
            inbound = self.customer.post("/api/public/customer-request", json={
                "kind": "quote", "name": "Enquiry Person",
                "email": "enquiry@example.invalid", "phone": "07700 900333",
                "service": "Window Tinting", "make": "Ford", "model": "Fiesta",
                "year": "2021", "registration": "AB21 AAA",
                "notes": "PRIVATE ENQUIRY NOTES", "privacy_acknowledged": True,
            })
        self.assertEqual(inbound.status_code, 201, inbound.json)
        self.assertFalse(inbound.json["confirmed_booking"])
        request_ref = inbound.json["reference"]
        self.login_owner()
        headers = {"X-HQ-CSRF": "portal-test-csrf"}
        self.assertEqual(self.owner.post(
            "/api/hq/customer-requests/" + request_ref + "/draft",
            json={"draft_type": "quote"}, headers=headers).status_code, 201)
        promoted = self.owner.post(
            "/api/hq/customer-requests/" + request_ref + "/work-record",
            json={}, headers=headers)
        self.assertEqual(promoted.status_code, 201, promoted.json)
        work_id = promoted.json["id"]
        self.assertEqual(read_work_record(work_id)["source_request_id"], request_ref)
        with connect() as db:
            customer_id = db.execute("SELECT customer_id FROM hq_work_records WHERE id=?",
                                     (work_id,)).fetchone()[0]
        code, _ = self.invite(customer_id)
        self.assertEqual(self.customer_signin(code).status_code, 303)
        self.assertNotIn(work_id.encode(), self.customer.get("/customer/account").data)
        self.approve(work_id, "Reviewed and approved rear window tint.")
        page = self.customer.get("/customer/account")
        self.assertIn(work_id.encode(), page.data)
        self.assertIn(b"Reviewed and approved rear window tint", page.data)
        self.assertNotIn(b"PRIVATE ENQUIRY NOTES", page.data)
        self.assertIn(b"appointment confirmation", page.data)

    def test_owner_published_updates_are_explicit_and_customer_isolated(self):
        self.login_owner()
        code, _ = self.invite()
        self.assertEqual(self.customer_signin(code).status_code, 303)
        path = f"/hq/work/{self.work_id}/customer-document"
        self.assertEqual(self.owner.get(path).status_code, 200)
        self.assertEqual(self.owner.post(path, data={
            "csrf": "portal-test-csrf", "action": "portal_update",
            "revision": "0", "portal_update": "Private draft: collecting parts",
        }).status_code, 303)
        self.assertEqual(document_snapshot(self.work_id)["revision"], 1)
        self.assertEqual(self.owner.post(path, data={
            "csrf": "portal-test-csrf", "action": "portal_update",
            "revision": "1", "portal_update": "Premature notice", "publish": "1",
        }).status_code, 400)
        self.assertNotIn(b"Private draft: collecting parts", self.customer.get("/customer/account").data)
        save_public_description(self.work_id, "Bonnet repair and repaint", 1)
        set_draft_financials(self.work_id, 35000, 5000, expected_revision=2)
        change_work_status(self.work_id, "ready_for_review", expected_revision=3)
        change_work_status(self.work_id, "approved", expected_revision=4)
        self.assertNotIn(b"Private draft: collecting parts", self.customer.get("/customer/account").data)

        anonymous = app.test_client()
        self.assertEqual(anonymous.get(path).status_code, 302)
        self.assertEqual(anonymous.post(path, data={
            "revision": "5", "action": "portal_update", "publish": "1",
            "portal_update": "Forged update",
        }).status_code, 302)
        self.assertEqual(self.owner.post(path, data={
            "csrf": "wrong", "revision": "5", "action": "portal_update",
            "portal_update": "Forged update", "publish": "1",
        }).status_code, 403)
        safe_message = "Bonnet prepared — awaiting quality check. <script>alert(1)</script>"
        self.assertEqual(self.owner.post(path, data={
            "csrf": "portal-test-csrf", "revision": "5", "action": "portal_update",
            "portal_update": safe_message, "publish": "1",
        }).status_code, 303)
        page = self.customer.get("/customer/account")
        self.assertIn(b"Bonnet prepared", page.data)
        self.assertIn(b"&lt;script&gt;", page.data)
        self.assertNotIn(b"<script>alert(1)</script>", page.data)
        self.assertNotIn(b"PRIVATE ACTUAL MATERIAL COST", page.data)
        # Random canonical UUIDs and the hidden CSRF value can contain the
        # same four digits as the private fixture. Exclude only these
        # legitimate opaque tokens, not visible notes or currency values.
        private_check = re.sub(r'(<input type="hidden" name="csrf" value=")[^"]+(">)',
                               r'\1\2', page.get_data(as_text=True).replace(self.work_id, ""))
        self.assertNotIn("9999", private_check)
        self.assertNotIn("£99.99", private_check)
        self.assertEqual(document_snapshot(self.work_id)["revision"], 6)
        self.assertEqual(self.owner.post(path, data={
            "csrf": "portal-test-csrf", "revision": "5", "action": "portal_update",
            "portal_update": "Different stale message", "publish": "1",
        }).status_code, 409)
        self.assertEqual(self.owner.post(path, data={
            "csrf": "portal-test-csrf", "revision": "5", "action": "portal_update",
            "portal_update": safe_message, "publish": "1",
        }).status_code, 303)
        self.assertEqual(document_snapshot(self.work_id)["revision"], 6)
        other_id = self.create_work("Portal Other", "otherportal@example.invalid", "GG22 GGG")
        self.approve(other_id, "Other customer description.")
        save_portal_update(other_id, "Other customer's private update", True, 4)
        self.assertNotIn(b"Other customer's private update", self.customer.get("/customer/account").data)

        self.assertEqual(self.owner.post(path, data={
            "csrf": "portal-test-csrf", "revision": "6", "action": "portal_update",
            "portal_update": safe_message,
        }).status_code, 303)
        self.assertNotIn(b"Bonnet prepared", self.customer.get("/customer/account").data)
        with connect() as db:
            row = db.execute("""SELECT is_published FROM hq_work_customer_updates
                WHERE work_id=?""", (self.work_id,)).fetchone()
            self.assertEqual(row["is_published"], 0)
            self.assertEqual(db.execute("""SELECT COUNT(*) FROM hq_work_customer_update_events
                WHERE work_id=?""", (self.work_id,)).fetchone()[0], 3)
            audit = db.execute("""SELECT before_value,after_value FROM hq_work_audit
                WHERE work_id=? AND action='customer_portal_update'""",
                (self.work_id,)).fetchall()
            self.assertEqual(len(audit), 3)
            self.assertTrue(all("Bonnet prepared" not in str(row) for row in audit))
        self.assertEqual(document_snapshot(self.work_id)["revision"], 7)


    def test_job_agreement_explicit_publication_customer_decision_and_stale_revision(self):
        self.login_owner()
        self.approve(self.work_id)
        other_work = self.create_work("Other Person", "other@example.invalid", "ZZ20 BBB")
        self.approve(other_work)
        other_customer = native_work_record(other_work)["customer_id"]
        with connect() as db:
            db.execute("UPDATE hq_work_records SET kind='job' WHERE id=?", (self.work_id,))
        root = f"/hq/work/{self.work_id}/agreements"
        path = f"/hq/work/{self.work_id}/agreement-publications"
        aid, pid = uuid.uuid4().hex, uuid.uuid4().hex
        def draft(rev, terms):
            return self.owner.post(root, data=dict(csrf="portal-test-csrf",confirm="yes",
                agreement=aid,operation=uuid.uuid4().hex,revision=str(rev),action="save",
                title="Paint terms",terms=terms,status="draft"))
        self.assertEqual(draft(0,"Reviewed fixture terms").status_code,303)
        code,_=self.invite()
        self.assertEqual(self.customer_signin(code).status_code,303)
        self.assertNotIn(b"Reviewed fixture terms",self.customer.get("/customer/agreements").data)
        self.assertEqual(self.customer.get(path).status_code,302)
        self.assertIn(b"Reviewed fixture terms",self.owner.get(path).data)
        pub=dict(csrf="portal-test-csrf",confirm="yes",action="publish",publication=pid,agreement=aid,revision="1")
        self.assertEqual(self.owner.post(path,data=dict(pub,csrf="bad")).status_code,403)
        self.assertEqual(self.owner.post(path,data=dict(pub,confirm="")).status_code,400)
        self.assertEqual(self.owner.post(path,data=pub).status_code,303)
        self.assertEqual(self.owner.post(path,data=pub).status_code,303)
        page=self.customer.get("/customer/agreements")
        self.assertEqual(page.status_code,200)
        self.assertIn(b"Reviewed fixture terms",page.data)
        self.assertIn("no-store",page.headers["Cache-Control"])
        self.assertNotIn(b"PRIVATE ACTUAL MATERIAL COST",page.data)
        self.assertIn(b"/customer/agreements",self.customer.get("/customer/account").data)
        with self.customer.session_transaction() as sess:
            csrf=sess["customer_portal_csrf"]
        decision=dict(csrf=csrf,confirm="yes",publication=pid,operation=uuid.uuid4().hex,decision="accepted")
        # Another invited customer cannot read or respond to the publication.
        other=app.test_client()
        other_code,_=self.invite(other_customer)
        other.get("/customer/login")
        with other.session_transaction() as sess:
            login_csrf=sess["customer_portal_login_csrf"]
        self.assertEqual(other.post("/customer/login",data=dict(csrf=login_csrf,code=other_code)).status_code,303)
        with other.session_transaction() as sess:
            other_csrf=sess["customer_portal_csrf"]
        self.assertNotIn(b"Reviewed fixture terms",other.get("/customer/agreements").data)
        self.assertEqual(other.post("/customer/agreements",data=dict(decision,csrf=other_csrf)).status_code,404)
        self.assertEqual(self.customer.post("/customer/agreements",data=dict(decision,csrf="bad")).status_code,403)
        self.assertEqual(self.customer.post("/customer/agreements",data=decision).status_code,303)
        self.assertEqual(self.customer.post("/customer/agreements",data=decision).status_code,303)
        self.assertEqual(self.customer.post("/customer/agreements",data=dict(decision,operation=uuid.uuid4().hex,decision="declined")).status_code,409)
        self.assertIn(b"accepted",self.owner.get(path).data)
        self.assertEqual(draft(1,"Revised fixture terms").status_code,303)
        self.assertNotIn(b"Reviewed fixture terms",self.customer.get("/customer/agreements").data)
        self.assertEqual(self.customer.post("/customer/agreements",data=decision).status_code,404)
        second=dict(pub,publication=uuid.uuid4().hex,revision="2")
        self.assertEqual(self.owner.post(path,data=second).status_code,409)
        self.assertEqual(self.owner.post(path,data=dict(csrf="portal-test-csrf",confirm="yes",action="withdraw",publication=pid)).status_code,303)
        self.assertEqual(self.owner.post(path,data=second).status_code,303)
        self.assertIn(b"Revised fixture terms",self.customer.get("/customer/agreements").data)
        decline=dict(decision,publication=second["publication"],operation=uuid.uuid4().hex,decision="declined")
        self.assertEqual(self.customer.post("/customer/agreements",data=decline).status_code,303)
        with connect() as db:
            rows=db.execute("SELECT agreement_revision,decision,withdrawn_at FROM hq_agreement_publications ORDER BY agreement_revision").fetchall()
            self.assertEqual([(r[0],r[1],bool(r[2])) for r in rows],[(1,"accepted",True),(2,"declined",False)])
            self.assertEqual(tuple(db.execute("SELECT status,price_pence FROM hq_work_records WHERE id=?",(self.work_id,)).fetchone()),("approved",35000))
        self.assertEqual(self.owner.post(f"/hq/customers/{self.customer_id}/portal-access",data=dict(csrf="portal-test-csrf",action="revoke")).status_code,200)
        self.assertEqual(self.customer.get("/customer/agreements").status_code,302)


if __name__ == "__main__":
    unittest.main()
