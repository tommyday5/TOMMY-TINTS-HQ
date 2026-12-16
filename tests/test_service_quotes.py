"""Synthetic end-to-end native service pricing and customer-to-HQ quote tests.

Never posts to Sheets, Calendar, Square or payments.
"""
import os
import tempfile
import unittest
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

from app import app
from customer_request_store import connect
from hq_auth import issue_session
from hq_auth_store import auth_db
from hq_core_records import _schema, change_work_status, read_work_record
from hq_native_work import native_work_record
from hq_job_sync import status as sheet_sync_status
from hq_customer_portal import issue_customer_invite
from hq_service_quotes import (save_service_price, catalogue, create_request,
                               review_request, customer_requests, owner_requests,
                               convert_approved_service_quote,
                               linked_quote_lines, save_linked_quote_lines)

ROOT = Path(__file__).resolve().parents[1]
SERVICE = "Window Tinting"


class ServiceQuoteTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(dir=ROOT)
        self.addCleanup(tmp.cleanup)
        environment = patch.dict(os.environ, {
            "HQ_DATA_DIR": tmp.name, "HQ_SESSION_SECRET": "synthetic-service-only",
            "GOOGLE_CLIENT_ID": "fixture", "GOOGLE_CLIENT_SECRET": "fixture",
            "HQ_ALLOWED_GOOGLE_EMAIL": "owner@example.invalid",
        })
        environment.start()
        self.addCleanup(environment.stop)
        self.customer_a, self.customer_b = uuid.uuid4().hex, uuid.uuid4().hex
        self.vehicle_a, self.vehicle_b = uuid.uuid4().hex, uuid.uuid4().hex
        self.customer_client = app.test_client()
        self.other_client = app.test_client()
        self.owner_client = app.test_client()
        with connect() as db:
            _schema(db)
            for ident, name, vehicle in (
                (self.customer_a, "Synthetic A", self.vehicle_a),
                (self.customer_b, "Synthetic B", self.vehicle_b),
            ):
                db.execute("INSERT INTO hq_customers VALUES(?,?,?,?,?,?)",
                           (ident, None, name, "test@example.invalid",
                            "07700 900000", "2026-11-22"))
                db.execute("INSERT INTO hq_vehicles VALUES(?,?,?,?,?,?,?)",
                           (vehicle, ident, "Test", "Car", "", "TEST123", "2026-11-22"))
        save_service_price(SERVICE, "120.00", "90.00", "80.00", True, 0)

    def login_customer(self, client, ident):
        token = issue_customer_invite(ident, uuid.uuid4().hex)
        with client.session_transaction() as sess:
            sess["customer_portal_login_csrf"] = "test-login"
        response = client.post("/customer/login",
                               data={"csrf": "test-login", "code": token})
        self.assertEqual(response.status_code, 303, response.get_data(as_text=True))
        with client.session_transaction() as sess:
            return sess["customer_portal_csrf"]

    def login_owner(self):
        with self.owner_client.session_transaction() as sess, auth_db() as db:
            sess.update(hq_sid=issue_session(db, "synthetic-owner"),
                        csrf="owner-csrf", google_sub="synthetic-owner")

    def test_public_bookings_quote_appears_in_owner_quote_inbox_without_copy(self):
        with patch.dict(os.environ, {"HQ_PUBLIC_REQUESTS_ENABLED": "true"}):
            response = self.customer_client.post("/api/public/customer-request", json={
                "kind": "quote", "name": "Synthetic Bookings quote", "email": "quote@example.invalid",
                "phone": "07700 900123", "service": SERVICE, "make": "Test", "model": "Car",
                "privacy_acknowledged": True,
            })
        self.assertEqual(response.status_code, 201, response.get_json())
        reference = response.get_json()["reference"]
        self.assertEqual(self.customer_client.get("/hq/service-enquiries").status_code, 302)
        self.login_owner()
        res = self.owner_client.get("/hq/service-enquiries")
        self.assertEqual(res.status_code, 200)
        self.assertIn("no-store", res.headers["Cache-Control"])
        self.assertIn(b"Synthetic Bookings quote", res.data)
        self.assertIn(reference[:10].encode(), res.data)
        self.assertIn(b"/?page=customer-requests", res.data)
        self.assertNotIn(b"quote@example.invalid", res.data)
        original = self.owner_client.get("/api/hq/customer-requests").get_json()["requests"]
        self.assertEqual([row["id"] for row in original], [reference])
        with connect() as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM hq_service_quote_requests").fetchone()[0], 0)

    def test_oldest_online_request_not_buried_and_reference_is_owner_only(self):
        original = "1234567890" + "a" * 22
        with connect() as db:
            for index in range(12):
                pending = index < 2
                ref = original if index == 0 else f"{index:032x}"
                db.execute("""INSERT INTO customer_requests VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                    (ref, "quote", f"Synthetic Queue {index}", "contact@example.invalid", "07700 900123",
                     SERVICE, "Test", "Car", "", "", "", "", "private note", "new" if pending else "quoted",
                     f"2026-12-{index+1:02d}T09:00:00+00:00", "fixture"))
        link = "/hq/service-enquiries?reference=1234567890"
        self.assertEqual(self.customer_client.get(link).status_code, 302)
        self.login_owner()
        page = self.owner_client.get("/hq/service-enquiries").data
        self.assertIn(b"2 online requests awaiting a decision", page)
        self.assertIn(b"Oldest received 2026-12-01", page)
        self.assertLess(page.index(b"Synthetic Queue 0"), page.index(b"Synthetic Queue 11"))
        self.assertNotIn(b"contact@example.invalid", page)
        exact = self.owner_client.get(link).data
        self.assertIn(b"contact@example.invalid", exact)
        self.assertIn(b"private note", exact)
        self.assertIn(b"Enter the 10-character reference", self.owner_client.get(
            "/hq/service-enquiries?reference=*").data)

    def test_owner_tariff_edit_archive_conflicts_and_private_fields(self):
        self.assertEqual(catalogue()[[s["service"] for s in catalogue()].index(SERVICE)]["revision"], 1)
        self.assertEqual(save_service_price(SERVICE, "120.00", "90.00",
                                            "80.00", True, 0), 1)  # replay
        with self.assertRaisesRegex(ValueError, "changed elsewhere"):
            save_service_price(SERVICE, "125.00", "90.00", "80.00", True, 0)
        self.assertEqual(save_service_price(SERVICE, "125.00", "90.00",
                                            "", False, 1), 2)
        with self.assertRaisesRegex(ValueError, "retail tariff"):
            save_service_price(SERVICE, "", "", "", True, 2)
        self.assertEqual(save_service_price(SERVICE, "125.00", "90.00",
                                            "", True, 2), 3)
        self.assertEqual(self.customer_client.get("/hq/services").status_code, 302)
        self.login_owner()
        response = self.owner_client.get("/hq/services")
        self.assertEqual(response.status_code, 200)
        self.assertIn(b"90.00", response.data)
        self.assertEqual(self.owner_client.post("/hq/services", data={
            "service": SERVICE, "revision": 3, "retail": "130.00",
            "trade": "90.00", "maintenance": "", "published": "1",
        }).status_code, 403)
        saved = self.owner_client.post("/hq/services", data={
            "csrf": "owner-csrf", "service": SERVICE, "revision": 3,
            "retail": "130.00", "trade": "90.00", "maintenance": "", "published": "1",
        })
        self.assertEqual(saved.status_code, 303)

    def test_private_canonical_vehicle_replay_and_no_automatic_tier_grant(self):
        operation = uuid.uuid4().hex
        ident = create_request(self.customer_a, operation, self.vehicle_a, "trade",
                               [SERVICE], "Check sun strip")
        self.assertEqual(create_request(self.customer_a, operation, self.vehicle_a,
                                        "trade", [SERVICE], "Check sun strip"), ident)
        with self.assertRaisesRegex(ValueError, "different details"):
            create_request(self.customer_a, operation, self.vehicle_a, "retail",
                           [SERVICE], "Check sun strip")
        with self.assertRaisesRegex(ValueError, "Vehicle is not linked"):
            create_request(self.customer_a, uuid.uuid4().hex, self.vehicle_b,
                           "retail", [SERVICE], "")
        with self.assertRaisesRegex(ValueError, "Duplicate"):
            create_request(self.customer_a, uuid.uuid4().hex, self.vehicle_a,
                           "retail", [SERVICE, SERVICE], "")
        with connect() as db:
            row = db.execute("SELECT customer_id,vehicle_id,status FROM hq_service_quote_requests WHERE id=?",
                             (ident,)).fetchone()
            self.assertEqual((row["customer_id"], row["vehicle_id"], row["status"]),
                             (self.customer_a, self.vehicle_a, "submitted"))
            self.assertEqual(db.execute("SELECT COUNT(*) FROM hq_service_quote_audit").fetchone()[0], 1)
        view = customer_requests(self.customer_a)
        self.assertEqual(len(view), 1)
        self.assertEqual(customer_requests(self.customer_b), [])
        self.assertNotIn("owner_prices_json", view[0])
        self.assertEqual(owner_requests()[0]["owner_prices"][SERVICE], 9000)
        self.assertEqual(review_request(ident, 0, "quoted", "135.00", "Owner approved"), 1)
        self.assertEqual(review_request(ident, 0, "quoted", "135.00", "Owner approved"), 1)
        with self.assertRaisesRegex(ValueError, "changed"):
            review_request(ident, 0, "quoted", "140.00", "Owner approved")

    def test_browser_customer_to_hq_review_with_customer_isolation(self):
        self.assertEqual(self.customer_client.get("/book/services").status_code, 200)
        self.assertIn(b"120.00", self.customer_client.get("/book/services").data)
        self.assertNotIn(b"90.00", self.customer_client.get("/book/services").data)
        self.assertEqual(self.customer_client.get("/customer/service-enquiries").status_code, 302)
        csrf = self.login_customer(self.customer_client, self.customer_a)
        operation = uuid.uuid4().hex
        form = {"csrf": csrf, "operation_id": operation,
                "vehicle_id": self.vehicle_a, "requested_tier": "maintenance",
                "services": SERVICE, "notes": "Synthetic vehicle check"}
        forbidden = self.customer_client.post("/book/services", data={**form, "csrf": "bad"})
        self.assertEqual(forbidden.status_code, 403)
        saved = self.customer_client.post("/book/services", data=form)
        self.assertEqual(saved.status_code, 303, saved.get_data(as_text=True))
        ident = customer_requests(self.customer_a)[0]["id"]
        saved_request = next(r for r in owner_requests() if r["id"] == ident)
        self.assertEqual(saved_request["requested_tier"], "retail")
        self.assertNotIn(b'name="requested_tier"', self.customer_client.get("/book/services").data)
        self.assertEqual(self.customer_client.post("/book/services", data=form).status_code, 303)
        self.assertEqual(len(customer_requests(self.customer_a)), 1)
        self.assertIn(b"Window Tinting", self.customer_client.get("/customer/service-enquiries").data)
        self.assertNotIn(b"80.00", self.customer_client.get("/customer/service-enquiries").data)
        self.login_customer(self.other_client, self.customer_b)
        other = self.other_client.get("/customer/service-enquiries")
        self.assertEqual(other.status_code, 200)
        self.assertNotIn(ident.encode(), other.data)
        self.login_owner()
        self.assertEqual(self.owner_client.get("/hq/service-enquiries").status_code, 200)
        bad = self.owner_client.post("/hq/service-enquiries", data={
            "request_id": ident, "revision": "0", "status": "quoted",
            "approved_pounds": "150.00", "public_note": "Confirmed price",
        })
        self.assertEqual(bad.status_code, 403)
        approved = self.owner_client.post("/hq/service-enquiries", data={
            "csrf": "owner-csrf", "request_id": ident, "revision": "0",
            "status": "quoted", "approved_pounds": "150.00",
            "public_note": "Owner-reviewed only; not booked",
        })
        self.assertEqual(approved.status_code, 303)
        own = self.customer_client.get("/customer/service-enquiries")
        self.assertIn(b"150.00", own.data)
        self.assertIn(b"Owner-reviewed only", own.data)
        self.assertNotIn(b"80.00", own.data)
        self.assertNotIn(b"150.00", self.other_client.get("/customer/service-enquiries").data)
        with connect() as db:
            rows = db.execute("SELECT action FROM hq_service_quote_audit WHERE request_id=? ORDER BY revision",
                              (ident,)).fetchall()
            self.assertEqual([r[0] for r in rows], ["submitted", "quoted"])
            self.assertEqual(db.execute("SELECT COUNT(*) FROM hq_work_records").fetchone()[0], 0)


    def test_customer_withdrawal_is_scoped_revisioned_and_final(self):
        csrf = self.login_customer(self.customer_client, self.customer_a)
        other_csrf = self.login_customer(self.other_client, self.customer_b)
        self.login_owner()
        path = "/customer/service-enquiries"
        ident = create_request(self.customer_a, uuid.uuid4().hex, self.vehicle_a,
                               "retail", [SERVICE], "Original pending enquiry")
        form = {"csrf": csrf, "action": "withdraw_pending", "request_id": ident,
                "revision": "0", "confirm_withdraw": "yes"}
        self.assertIn(b"Withdraw pending enquiry", self.customer_client.get(path).data)
        self.assertEqual(app.test_client().post(path, data=form).status_code, 302)
        self.assertEqual(self.customer_client.post(path, data={**form, "csrf": "wrong"}).status_code, 403)
        self.assertEqual(self.other_client.post(path, data={**form, "csrf": other_csrf}).status_code, 404)
        self.assertEqual(self.customer_client.post(path, data={**form, "confirm_withdraw": ""}).status_code, 409)
        review_request(ident, 0, "reviewing", "", "Review in progress")
        self.assertEqual(self.customer_client.post(path, data=form).status_code, 409)
        form["revision"] = "1"
        with self.customer_client.session_transaction() as sess:
            sid = sess["customer_portal_sid"]
        # Revocation between route authentication and transaction must fail closed.
        with connect() as db:
            from hq_customer_portal import _digest
            db.execute("UPDATE hq_customer_portal_sessions SET revoked_at=1 WHERE sid_hash=?",
                       (_digest(sid),))
        with patch("hq_service_quotes.active_customer", return_value=self.customer_a):
            self.assertEqual(self.customer_client.post(path, data=form).status_code, 404)
        form["csrf"] = self.login_customer(self.customer_client, self.customer_a)
        self.assertEqual(self.customer_client.post(path, data=form).status_code, 303)
        self.assertEqual(self.customer_client.post(path, data=form).status_code, 303)
        self.assertEqual(self.customer_client.post(path, data={**form,"revision":"2"}).status_code, 409)
        own = self.customer_client.get(path)
        self.assertIn(b"Withdrawn by you", own.data)
        self.assertNotIn(b"Withdraw pending enquiry", own.data)
        self.assertNotIn(ident.encode(), self.other_client.get(path).data)
        owner = self.owner_client.get("/hq/service-enquiries")
        self.assertIn(b"Withdrawn by customer", owner.data)
        self.assertNotIn(b"Save owner review", owner.data)
        self.assertNotIn(b"Create linked native HQ quote", owner.data)
        with self.assertRaisesRegex(ValueError, "Final requests"):
            review_request(ident, 2, "quoted", "150.00", "Cannot reopen")
        with self.assertRaises(ValueError):
            convert_approved_service_quote(ident, 2, "retail")
        with connect() as db:
            row = db.execute("SELECT status,revision,notes,public_note FROM hq_service_quote_requests WHERE id=?",
                             (ident,)).fetchone()
            self.assertEqual(tuple(row), ("closed", 2, "Original pending enquiry", "Review in progress"))
            events = db.execute("SELECT action,revision FROM hq_service_quote_audit WHERE request_id=? ORDER BY revision",
                                (ident,)).fetchall()
            self.assertEqual([tuple(e) for e in events],
                             [("submitted",0),("reviewing",1),("customer_withdrawn",2)])
            self.assertEqual(db.execute("SELECT COUNT(*) FROM hq_work_records").fetchone()[0], 0)
        # Once quoted, a customer must use the existing accept/decline route.
        quoted = create_request(self.customer_a, uuid.uuid4().hex, self.vehicle_a,
                                "retail", [SERVICE], "")
        review_request(quoted, 0, "quoted", "120.00", "Reviewed")
        self.assertEqual(self.customer_client.post(path, data={**form,"request_id":quoted}).status_code, 409)
        self.assertIn(b"Decline reviewed quote", self.customer_client.get(path).data)

    def test_revoked_session_cannot_submit_or_accept_either_quote(self):
        from hq_core_records import set_draft_financials
        from hq_customer_portal import _digest
        from hq_service_quotes import publish_native_quote

        csrf = self.login_customer(self.customer_client, self.customer_a)
        reviewed = create_request(self.customer_a, uuid.uuid4().hex, self.vehicle_a,
                                  "retail", [SERVICE], "Reviewed")
        review_request(reviewed, 0, "quoted", "150.00", "Reviewed terms")
        linked = create_request(self.customer_a, uuid.uuid4().hex, self.vehicle_a,
                                "retail", [SERVICE], "Native")
        review_request(linked, 0, "quoted", "150.00", "Original terms")
        work = convert_approved_service_quote(linked, 1, "retail")
        set_draft_financials(work, 16500, 2000, expected_revision=0)
        publish_native_quote(linked, 1, "Revised public terms")
        create_form = {"csrf": csrf, "operation_id": uuid.uuid4().hex,
                       "vehicle_id": self.vehicle_a, "requested_tier": "retail",
                       "services": SERVICE, "notes": "New pending request"}
        forms = [
            {"csrf": csrf, "request_id": reviewed, "revision": "1", "decision": "accepted"},
            {"csrf": csrf, "request_id": linked, "revision": "1", "decision": "accepted",
             "action": "native_response"},
        ]
        with self.customer_client.session_transaction() as sess:
            sid = sess["customer_portal_sid"]
        with connect() as db:
            db.execute("UPDATE hq_customer_portal_sessions SET revoked_at=1 WHERE sid_hash=?",
                       (_digest(sid),))
        # Simulate revocation after route-level authentication but before the write.
        with patch("hq_service_quotes.active_customer", return_value=self.customer_a):
            self.assertEqual(self.customer_client.post("/book/services", data=create_form).status_code, 409)
            for form in forms:
                self.assertEqual(self.customer_client.post("/customer/service-enquiries", data=form).status_code, 404)
        with connect() as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM hq_service_quote_requests").fetchone()[0], 2)
            self.assertEqual(db.execute("SELECT COUNT(*) FROM hq_service_quote_responses").fetchone()[0], 0)
            self.assertIsNone(db.execute("SELECT decision FROM hq_native_quote_publications").fetchone()[0])
        csrf = self.login_customer(self.customer_client, self.customer_a)
        self.assertEqual(self.customer_client.post("/book/services", data={**create_form, "csrf": csrf}).status_code, 303)
        for form in forms:
            self.assertEqual(self.customer_client.post("/customer/service-enquiries",
                                 data={**form, "csrf": csrf}).status_code, 303)
        with connect() as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM hq_service_quote_requests").fetchone()[0], 3)
            self.assertEqual(db.execute("SELECT COUNT(*) FROM hq_service_quote_responses").fetchone()[0], 1)
            self.assertEqual(db.execute("SELECT decision FROM hq_native_quote_publications").fetchone()[0], "accepted")
            self.assertEqual(db.execute("SELECT COUNT(*) FROM hq_work_records").fetchone()[0], 1)

    def test_owner_explicit_conversion_to_native_quote_and_customer_approval_status(self):
        save_service_price("Bodywork & Paint", "270.00", "", "", True, 0)
        ident = create_request(self.customer_a, uuid.uuid4().hex, self.vehicle_a,
                               "trade", [SERVICE, "Bodywork & Paint"], "Multi-panel repair")
        with self.assertRaisesRegex(ValueError, "owner-reviewed"):
            convert_approved_service_quote(ident, 0, "trade")
        review_request(ident, 0, "quoted", "350.00", "Original owner quote")
        self.login_owner()
        path = "/hq/service-enquiries/" + ident + "/create-work"
        self.assertEqual(self.customer_client.post(path, data={
            "csrf": "owner-csrf", "revision": "1", "customer_tier": "trade"
        }).status_code, 302)
        self.assertEqual(self.owner_client.post(path, data={
            "revision": "1", "customer_tier": "trade"
        }).status_code, 403)
        self.assertEqual(self.owner_client.post(path, data={
            "csrf": "owner-csrf", "revision": "0", "customer_tier": "trade"
        }).status_code, 409)
        self.assertEqual(self.owner_client.post(path, data={
            "csrf": "owner-csrf", "revision": "1", "customer_tier": "owner"
        }).status_code, 400)
        created = self.owner_client.post(path, data={
            "csrf": "owner-csrf", "revision": "1", "customer_tier": "retail"
        })
        self.assertEqual(created.status_code, 303, created.get_data(as_text=True))
        work_id = created.headers["Location"].split("/")[3]
        work = native_work_record(work_id)
        self.assertEqual((work["customer_id"], work["vehicle_id"]),
                         (self.customer_a, self.vehicle_a))
        self.assertEqual((work["kind"], work["status"], work["customer_tier"]),
                         ("quote", "ready_for_review", "retail"))
        self.assertEqual(work["price_pence"], 35000)
        self.assertEqual(work["source_request_id"], "HQ-" + work_id)
        self.assertIn("Bodywork & Paint", work["notes"])
        self.assertIn(SERVICE, work["notes"])
        self.assertIn("Multi-panel repair", work["notes"])
        self.assertEqual(sheet_sync_status(work_id)["state"], "not_linked")
        with connect() as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM hq_work_records").fetchone()[0], 1)
            self.assertEqual(db.execute("SELECT COUNT(*) FROM hq_customers").fetchone()[0], 2)
            self.assertEqual(db.execute("SELECT COUNT(*) FROM hq_vehicles").fetchone()[0], 2)
            link = db.execute("SELECT * FROM hq_service_quote_work_links").fetchone()
            self.assertEqual(link["request_id"], ident)
            self.assertEqual(link["work_id"], work_id)
            self.assertEqual(link["approved_total_pence"], 35000)
            self.assertEqual(link["customer_tier"], "retail")
            self.assertIn("Bodywork & Paint", link["services_json"])
            self.assertEqual(db.execute("SELECT COUNT(*) FROM hq_job_sync_outbox").fetchone()[0]
                             if db.execute("SELECT name FROM sqlite_master WHERE name='hq_job_sync_outbox'").fetchone()
                             else 0, 0)
        self.assertEqual(self.owner_client.get(created.headers["Location"]).status_code, 200)
        self.assertIn(work_id.encode(), self.owner_client.get("/hq/service-enquiries").data)
        self.assertIn(b"Edit and approve it in HQ", self.owner_client.get("/hq/service-enquiries").data)
        self.assertEqual(convert_approved_service_quote(ident, 1, "retail"), work_id)
        self.assertEqual(self.owner_client.post(path, data={
            "csrf": "owner-csrf", "revision": "1", "customer_tier": "retail"
        }).headers["Location"], created.headers["Location"])
        with self.assertRaisesRegex(ValueError, "already has"):
            review_request(ident, 1, "quoted", "400.00", "Changed price")
        with self.assertRaisesRegex(ValueError, "already exists"):
            convert_approved_service_quote(ident, 1, "trade")

        self.login_customer(self.customer_client, self.customer_a)
        self.login_customer(self.other_client, self.customer_b)
        self.assertIsNone(customer_requests(self.customer_a)[0]["linked_status"])
        self.assertNotIn(b"HQ work status", self.customer_client.get("/customer/service-enquiries").data)
        change_work_status(work_id, "approved", expected_revision=0)
        self.assertEqual(read_work_record(work_id)["kind"], "job")
        own = self.customer_client.get("/customer/service-enquiries")
        self.assertIn(b"HQ work status: Approved", own.data)
        self.assertIn(b"Current owner-approved work amount", own.data)
        self.assertNotIn(ident.encode(), self.other_client.get("/customer/service-enquiries").data)
        self.assertEqual(sheet_sync_status(work_id)["state"], "not_linked")


    def test_itemised_services_are_editable_reconciled_and_customer_private(self):
        save_service_price("Bodywork & Paint", "250.00", "", "", True, 0)
        ident = create_request(self.customer_a, uuid.uuid4().hex, self.vehicle_a,
                               "retail", [SERVICE, "Bodywork & Paint"], "Synthetic paint and tint")
        review_request(ident, 0, "quoted", "350.00", "Approved total")
        work_id = convert_approved_service_quote(ident, 1, "retail")
        path = "/hq/service-enquiries/" + ident + "/lines"
        original = linked_quote_lines(ident)
        self.assertEqual(original["work_revision"], 0)
        self.assertEqual(len(original["lines"]), 2)
        self.assertTrue(all(line["amount_pence"] is None for line in original["lines"]))
        self.assertFalse(original["fully_allocated"])
        self.assertEqual(self.customer_client.get(path).status_code, 302)
        self.login_owner()
        self.assertEqual(self.owner_client.get(path).status_code, 200)
        self.assertIn(b"350.00", self.owner_client.get(path).data)
        form = {"csrf": "owner-csrf", "revision": "0",
                "price_0": "200.00", "price_1": "150.00",
                "description_0": "PRIVATE: internal paint workflow",
                "description_1": "Internal tint assessment"}
        self.assertEqual(self.owner_client.post(path, data={**form, "csrf": "wrong"}).status_code, 403)
        self.assertEqual(self.owner_client.post(path, data={**form, "price_1": "149.99"}).status_code, 409)
        self.assertEqual(self.owner_client.post(path, data={**form, "price_1": "not-money"}).status_code, 409)
        self.assertEqual(linked_quote_lines(ident)["work_revision"], 0)
        saved = self.owner_client.post(path, data=form)
        self.assertEqual(saved.status_code, 303, saved.get_data(as_text=True))
        snapshot = linked_quote_lines(ident)
        self.assertTrue(snapshot["fully_allocated"])
        self.assertEqual(snapshot["work_revision"], 1)
        self.assertEqual([x["amount_pence"] for x in snapshot["lines"]], [20000, 15000])
        self.assertIn(b"PRIVATE: internal paint workflow", self.owner_client.get(path).data)
        self.assertEqual(self.owner_client.post(path, data=form).status_code, 303)  # idempotent retry
        with connect() as db:
            self.assertEqual(db.execute("""SELECT count(*) FROM hq_work_audit
                WHERE work_id=? AND action='service_line_allocation'""",
                (work_id,)).fetchone()[0], 1)
            self.assertEqual(db.execute("""SELECT count(*) FROM hq_service_quote_lines
                WHERE work_id=?""", (work_id,)).fetchone()[0], 2)
            self.assertEqual(db.execute("SELECT price_pence FROM hq_work_records WHERE id=?",
                                        (work_id,)).fetchone()[0], 35000)
        self.assertEqual(self.owner_client.post(path, data={
            **form, "price_0": "195.00", "price_1": "155.00"
        }).status_code, 409)  # stale revision, no lost update
        updated = {**form, "revision": "1", "price_0": "210.00", "price_1": "140.00"}
        self.assertEqual(self.owner_client.post(path, data=updated).status_code, 303)
        self.assertEqual(linked_quote_lines(ident)["work_revision"], 2)
        self.assertEqual(save_linked_quote_lines(ident, 1, [
            {"service": item["service"], "price": updated["price_" + str(i)],
             "description": updated.get("description_" + str(i), "")}
            for i, item in enumerate(original["lines"])
        ]), 2)  # same retry through a fresh SQLite connection

        self.login_customer(self.customer_client, self.customer_a)
        self.login_customer(self.other_client, self.customer_b)
        draft = self.customer_client.get("/customer/service-enquiries").data
        self.assertNotIn(b"210.00", draft)
        self.assertNotIn(b"PRIVATE:", draft)
        change_work_status(work_id, "approved", expected_revision=2)
        approved = self.customer_client.get("/customer/service-enquiries").data
        self.assertIn(b"Approved itemised services", approved)
        self.assertIn(b"210.00", approved)
        self.assertIn(b"140.00", approved)
        self.assertNotIn(b"PRIVATE:", approved)
        self.assertNotIn(ident.encode(), self.other_client.get("/customer/service-enquiries").data)
        self.assertEqual(self.owner_client.post(path, data={
            **updated, "revision": "3", "price_0": "220.00", "price_1": "130.00"
        }).status_code, 409)
        self.assertEqual(linked_quote_lines(ident)["work_revision"], 3)
        self.assertEqual(sheet_sync_status(work_id)["state"], "not_linked")

    def test_old_linked_quote_reads_without_backfill_and_detects_work_price_drift(self):
        save_service_price("Bodywork & Paint", "100.00", "", "", True, 0)
        ident = create_request(self.customer_a, uuid.uuid4().hex, self.vehicle_a,
                               "retail", ["Bodywork & Paint", SERVICE], "")
        review_request(ident, 0, "quoted", "300.00", "")
        work_id = convert_approved_service_quote(ident, 1, "retail")
        # Simulate PR #214's pre-line-ledger linked quote, without a data migration.
        with connect() as db:
            db.execute("DELETE FROM hq_service_quote_lines WHERE work_id=?", (work_id,))
        virtual = linked_quote_lines(ident)
        self.assertEqual(len(virtual["lines"]), 2)
        with connect() as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM hq_service_quote_lines").fetchone()[0], 0)
        from hq_core_records import set_draft_financials
        set_draft_financials(work_id, 29000, 0, expected_revision=0)
        with self.assertRaisesRegex(ValueError, "differs"):
            save_linked_quote_lines(ident, 1, [
                {"service": item["service"], "price": "150.00", "description": ""}
                for item in virtual["lines"]])
        with connect() as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM hq_service_quote_lines").fetchone()[0], 0)
        self.assertEqual(linked_quote_lines(ident)["work_revision"], 1)

    def test_customer_quote_response_revision_isolation_and_booking_handoff(self):
        ident = create_request(self.customer_a, uuid.uuid4().hex, self.vehicle_a,
                               "retail", [SERVICE], "Synthetic quotation")
        review_request(ident, 0, "quoted", "150.00", "First terms")
        csrf = self.login_customer(self.customer_client, self.customer_a)
        other_csrf = self.login_customer(self.other_client, self.customer_b)
        self.login_owner()
        url = "/customer/service-enquiries"
        form = {"csrf": csrf, "request_id": ident, "revision": "1", "decision": "declined"}
        self.assertIn(b"Decline reviewed quote", self.customer_client.get(url).data)
        self.assertEqual(self.customer_client.post(url, data={**form, "csrf": "bad"}).status_code, 403)
        self.assertEqual(self.other_client.post(url, data={**form, "csrf": other_csrf}).status_code, 404)
        self.assertEqual(self.customer_client.post(url, data=form).status_code, 303)
        self.assertEqual(self.customer_client.post(url, data=form).status_code, 303)
        self.assertEqual(self.customer_client.post(url, data={**form, "decision": "accepted"}).status_code, 409)
        self.assertIn(b"Customer response to reviewed quote: Declined", self.owner_client.get("/hq/service-enquiries").data)
        with self.assertRaisesRegex(ValueError, "Customer declined"):
            convert_approved_service_quote(ident, 1, "retail")
        review_request(ident, 1, "quoted", "145.00", "Revised terms")
        self.assertEqual(self.customer_client.post(url, data=form).status_code, 409)
        accepted = {**form, "revision": "2", "decision": "accepted"}
        self.assertEqual(self.customer_client.post(url, data=accepted).status_code, 303)
        self.assertIn(b"Your response to this quote: Accepted", self.customer_client.get(url).data)
        self.assertNotIn(ident.encode(), self.other_client.get(url).data)
        self.assertIn(b"Customer response to reviewed quote: Accepted", self.owner_client.get("/hq/service-enquiries").data)
        with connect() as db:
            rows = db.execute("SELECT * FROM hq_service_quote_responses ORDER BY quote_revision").fetchall()
            self.assertEqual([(r["quote_revision"], r["amount_pence"], r["decision"], r["public_note"]) for r in rows],
                             [(1, 15000, "declined", "First terms"), (2, 14500, "accepted", "Revised terms")])
            self.assertEqual(db.execute("SELECT COUNT(*) FROM hq_work_records").fetchone()[0], 0)
        work_id = convert_approved_service_quote(ident, 2, "retail")
        self.assertEqual(native_work_record(work_id)["status"], "ready_for_review")
        self.assertEqual(self.customer_client.post(url, data=accepted).status_code, 303)
        change_work_status(work_id, "approved", expected_revision=0)
        self.assertIn(b"HQ work status: Approved", self.customer_client.get(url).data)
        self.assertIn(work_id.encode(), self.customer_client.get("/customer/availability").data)
        self.assertNotIn(work_id.encode(), self.other_client.get("/customer/availability").data)
        self.assertEqual(sheet_sync_status(work_id)["state"], "not_linked")

    def test_publish_revised_native_quote_and_gate_job_approval(self):
        from hq_core_records import set_draft_financials
        ident = create_request(self.customer_a, uuid.uuid4().hex, self.vehicle_a,
                               "retail", [SERVICE], "Synthetic private scope")
        review_request(ident, 0, "quoted", "150.00", "Original terms")
        work_id = convert_approved_service_quote(ident, 1, "retail")
        set_draft_financials(work_id, 16500, 2000, expected_revision=0)
        self.login_owner()
        csrf = self.login_customer(self.customer_client, self.customer_a)
        other_csrf = self.login_customer(self.other_client, self.customer_b)
        owner_url = "/hq/service-enquiries"
        customer_url = "/customer/service-enquiries"
        pub = {"csrf": "owner-csrf", "action": "publish_native", "request_id": ident,
               "revision": "1", "public_note": "Revised customer-visible scope"}
        self.assertNotIn(b"Accept native quote", self.customer_client.get(customer_url).data)
        self.assertEqual(self.owner_client.post(owner_url, data={**pub, "csrf": "bad"}).status_code, 403)
        self.assertEqual(self.owner_client.post(owner_url, data=pub).status_code, 303)
        self.assertEqual(self.owner_client.post(owner_url, data=pub).status_code, 303)
        with self.assertRaisesRegex(ValueError, "requires customer acceptance"):
            change_work_status(work_id, "approved", expected_revision=1)
        own = self.customer_client.get(customer_url).data
        self.assertIn(b"Published total", own)
        self.assertIn(b"165.00", own)
        self.assertIn(b"Revised customer-visible scope", own)
        self.assertNotIn(b"Revised customer-visible scope", self.other_client.get(customer_url).data)
        form = {"csrf": csrf, "action": "native_response", "request_id": ident,
                "revision": "1", "decision": "declined"}
        self.assertEqual(self.other_client.post(customer_url, data={**form, "csrf": other_csrf}).status_code, 404)
        self.assertEqual(self.customer_client.post(customer_url, data={**form, "csrf": "bad"}).status_code, 403)
        self.assertEqual(self.customer_client.post(customer_url, data=form).status_code, 303)
        with self.assertRaisesRegex(ValueError, "requires customer acceptance"):
            change_work_status(work_id, "approved", expected_revision=1)
        set_draft_financials(work_id, 16000, 1500, expected_revision=1)
        self.assertEqual(self.customer_client.post(customer_url, data=form).status_code, 409)
        self.assertEqual(self.owner_client.post(owner_url, data={**pub, "revision": "2",
            "public_note": "Second revised scope"}).status_code, 303)
        accept = {**form, "revision": "2", "decision": "accepted"}
        self.assertEqual(self.customer_client.post(customer_url, data=accept).status_code, 303)
        self.assertEqual(self.customer_client.post(customer_url, data=accept).status_code, 303)
        self.assertIn(b"Your response: Accepted", self.customer_client.get(customer_url).data)
        with connect() as db:
            rows = db.execute("SELECT * FROM hq_native_quote_publications ORDER BY work_revision").fetchall()
            self.assertEqual([(x["work_revision"], x["price_pence"], x["deposit_pence"], x["decision"]) for x in rows],
                             [(1, 16500, 2000, "declined"), (2, 16000, 1500, "accepted")])
        change_work_status(work_id, "approved", expected_revision=2)
        self.assertEqual(read_work_record(work_id)["kind"], "job")
        self.assertIn(work_id.encode(), self.customer_client.get("/customer/availability").data)
        self.assertNotIn(work_id.encode(), self.other_client.get("/customer/availability").data)
        self.assertEqual(sheet_sync_status(work_id)["state"], "not_linked")

    def test_revised_itemisation_publication_and_approved_pdf(self):
        from hq_core_records import set_draft_financials
        from hq_quote_pdf import approved_quote_snapshot, QuoteNotPrintable
        save_service_price("Bodywork & Paint", "250.00", "", "", True, 0)
        ident = create_request(self.customer_a, uuid.uuid4().hex, self.vehicle_a,
                               "retail", [SERVICE, "Bodywork & Paint"], "Private enquiry")
        review_request(ident, 0, "quoted", "350.00", "Original terms only")
        work_id = convert_approved_service_quote(ident, 1, "retail")
        set_draft_financials(work_id, 37500, 2500, expected_revision=0)
        self.login_owner()
        csrf = self.login_customer(self.customer_client, self.customer_a)
        other_csrf = self.login_customer(self.other_client, self.customer_b)
        path = "/hq/service-enquiries/" + ident + "/lines"
        customer_url = "/customer/service-enquiries"
        pdf = customer_url + "/" + ident + "/quote.pdf"
        form = {"csrf": "owner-csrf", "revision": "1", "price_0": "155.00",
                "price_1": "220.00", "description_0": "PRIVATE margin notes"}
        self.assertEqual(self.owner_client.post(path, data=form).status_code, 409)
        self.assertEqual(self.owner_client.post(path, data={**form, "revised": "1", "price_1": "219.99"}).status_code, 409)
        self.assertEqual(self.owner_client.post(path, data={**form, "revised": "1"}).status_code, 303)
        self.assertTrue(linked_quote_lines(ident)["fully_allocated"])
        self.assertNotIn(b"155.00", self.customer_client.get(customer_url).data)
        publication = {"csrf": "owner-csrf", "action": "publish_native",
                       "request_id": ident, "revision": "2", "public_note": "Revised public terms"}
        self.assertEqual(self.owner_client.post("/hq/service-enquiries", data=publication).status_code, 303)
        customer_page = self.customer_client.get(customer_url).data
        self.assertIn(b"155.00", customer_page)
        self.assertIn(b"220.00", customer_page)
        self.assertNotIn(b"PRIVATE margin", customer_page)
        self.assertNotIn(b"155.00", self.other_client.get(customer_url).data)
        self.assertEqual(self.customer_client.get(pdf).status_code, 404)
        accept = {"csrf": csrf, "action": "native_response", "request_id": ident,
                  "revision": "2", "decision": "accepted"}
        self.assertEqual(self.other_client.post(customer_url, data={**accept, "csrf": other_csrf}).status_code, 404)
        self.assertEqual(self.customer_client.post(customer_url, data=accept).status_code, 303)
        # Reallocation after acceptance invalidates it even with an unchanged total.
        self.assertEqual(self.owner_client.post(path, data={**form, "revision": "2",
            "revised": "1", "price_0": "160.00", "price_1": "215.00"}).status_code, 303)
        with self.assertRaisesRegex(ValueError, "requires customer acceptance"):
            change_work_status(work_id, "approved", expected_revision=3)
        stale = self.customer_client.get(customer_url).data
        self.assertIn(b"155.00", stale)  # Original immutable publication, not live edited lines.
        self.assertNotIn(b"215.00", stale)
        self.assertEqual(self.owner_client.post("/hq/service-enquiries",
            data={**publication, "revision": "3", "public_note": "Final public terms"}).status_code, 303)
        self.assertEqual(self.customer_client.post(customer_url,
            data={**accept, "revision": "3"}).status_code, 303)
        change_work_status(work_id, "approved", expected_revision=3)
        snapshot = approved_quote_snapshot(ident, customer_id=self.customer_a)
        self.assertEqual(snapshot["total_pence"], 37500)
        self.assertEqual(snapshot["public_note"], "Final public terms")
        self.assertEqual([x["pence"] for x in snapshot["services"]], [16000, 21500])
        self.assertNotIn("PRIVATE", str(snapshot))
        result = self.customer_client.get(pdf)
        self.assertEqual(result.status_code, 200)
        self.assertTrue(result.data.startswith(b"%PDF"))
        self.assertIn("no-store", result.headers["Cache-Control"])
        self.assertEqual(self.other_client.get(pdf).status_code, 404)
        self.assertIn(b"Approved itemised services", self.customer_client.get(customer_url).data)
        with connect() as db:
            rows = db.execute("""SELECT work_revision,amount_pence FROM hq_native_quote_publication_lines
                WHERE work_id=? ORDER BY work_revision,position""", (work_id,)).fetchall()
            self.assertEqual([tuple(x) for x in rows], [(2,15500),(2,22000),(3,16000),(3,21500)])
            # Simulate inconsistent storage; approved customer page and PDF must fail closed.
            db.execute("UPDATE hq_service_quote_lines SET amount_pence=16100 WHERE work_id=? AND position=0", (work_id,))
            db.execute("UPDATE hq_service_quote_lines SET amount_pence=21400 WHERE work_id=? AND position=1", (work_id,))
        with self.assertRaises(QuoteNotPrintable):
            approved_quote_snapshot(ident, customer_id=self.customer_a)
        self.assertEqual(self.customer_client.get(pdf).status_code, 404)
        self.assertNotIn(b"Approved itemised services", self.customer_client.get(customer_url).data)
        self.assertEqual(sheet_sync_status(work_id)["state"], "not_linked")

    def test_revised_service_quote_to_confirmed_appointment_and_cancellation(self):
        from datetime import datetime, timedelta
        from zoneinfo import ZoneInfo
        from hq_core_records import set_draft_financials
        from hq_appointment_requests import owner_availability_snapshot
        self.login_owner()
        csrf = self.login_customer(self.customer_client, self.customer_a)
        other_csrf = self.login_customer(self.other_client, self.customer_b)
        customer_url = "/customer/service-enquiries"
        owner_url = "/hq/service-enquiries"
        availability = "/customer/availability"
        inbox = "/hq/availability-requests"
        form = {"csrf": csrf, "operation_id": uuid.uuid4().hex,
                "vehicle_id": self.vehicle_a, "requested_tier": "retail",
                "services": SERVICE, "notes": "PRIVATE synthetic enquiry"}
        self.assertEqual(self.customer_client.post("/book/services", data=form).status_code, 303)
        ident = customer_requests(self.customer_a)[0]["id"]
        self.assertEqual(self.owner_client.post(owner_url, data={
            "csrf": "owner-csrf", "request_id": ident, "revision": "0",
            "status": "quoted", "approved_pounds": "150.00", "public_note": "Initial quote"
        }).status_code, 303)
        created = self.owner_client.post(owner_url + "/" + ident + "/create-work", data={
            "csrf": "owner-csrf", "revision": "1", "customer_tier": "retail"})
        self.assertEqual(created.status_code, 303)
        work_id = created.headers["Location"].split("/")[3]
        set_draft_financials(work_id, 16500, 2000, expected_revision=0)
        self.assertEqual(self.owner_client.post(owner_url + "/" + ident + "/lines", data={
            "csrf": "owner-csrf", "revision": "1", "revised": "1",
            "price_0": "165.00", "description_0": "PRIVATE owner costs"
        }).status_code, 303)
        self.assertEqual(self.owner_client.post(owner_url, data={
            "csrf": "owner-csrf", "action": "publish_native", "request_id": ident,
            "revision": "2", "public_note": "Revised service terms"
        }).status_code, 303)
        self.assertNotIn(b"Request an appointment preference", self.customer_client.get(customer_url).data)
        self.assertEqual(self.customer_client.post(customer_url, data={
            "csrf": csrf, "action": "native_response", "request_id": ident,
            "revision": "2", "decision": "accepted"
        }).status_code, 303)
        self.assertNotIn(b"Request an appointment preference", self.customer_client.get(customer_url).data)
        change_work_status(work_id, "approved", expected_revision=2)
        page = self.customer_client.get(customer_url)
        self.assertIn(("work_id=" + work_id).encode(), page.data)
        self.assertIn(b"Request an appointment preference", page.data)
        self.assertNotIn(work_id.encode(), self.other_client.get(customer_url).data)
        self.assertEqual(self.customer_client.get(customer_url + "/" + ident + "/quote.pdf").status_code, 200)
        day = (datetime.now(ZoneInfo("Europe/London")).date() + timedelta(days=10)).isoformat()
        request_form = {"csrf": csrf, "action": "request", "work_id": work_id,
                        "operation_id": uuid.uuid4().hex, "date": day, "time": "11:00",
                        "note": "Synthetic preference"}
        self.assertEqual(self.customer_client.post(availability, data=request_form).status_code, 303)
        self.assertEqual(self.customer_client.post(availability, data=request_form).status_code, 303)
        self.assertEqual(len(owner_availability_snapshot()), 1)
        record = owner_availability_snapshot()[0]
        self.assertEqual(record["work_id"], work_id)
        ref = record["id"]
        self.assertIn(b"awaiting owner review", self.customer_client.get(customer_url).data)
        offer = {"csrf": "owner-csrf", "request_id": ref, "revision": "0",
                 "decision": "offered", "date": day, "time": "13:00"}
        self.assertEqual(self.owner_client.post(inbox, data=offer).status_code, 303)
        self.assertIn(b"proposed a tentative appointment", self.customer_client.get(customer_url).data)
        confirm = {"csrf": "owner-csrf", "request_id": ref, "revision": "1",
                   "decision": "confirm", "duration_hours": "2", "external_checked": "yes",
                   "message": "Synthetic confirmation"}
        self.assertEqual(self.owner_client.post(inbox, data=confirm).status_code, 409)
        reply = {"csrf": csrf, "action": "respond", "request_id": ref,
                 "revision": "1", "decision": "accepted"}
        self.assertEqual(self.other_client.post(availability, data={**reply, "csrf": other_csrf}).status_code, 404)
        self.assertEqual(self.customer_client.post(availability, data=reply).status_code, 303)
        self.assertIn(b"awaiting owner confirmation", self.customer_client.get(customer_url).data)
        with connect() as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM hq_portal_booking_confirmations").fetchone()[0], 0)
        self.assertEqual(self.owner_client.post(inbox, data=confirm).status_code, 303)
        self.assertEqual(self.owner_client.post(inbox, data=confirm).status_code, 303)
        page = self.customer_client.get(customer_url)
        self.assertIn(b"Appointment confirmed in HQ", page.data)
        self.assertIn(day.encode(), page.data)
        self.assertNotIn(b"PRIVATE owner costs", page.data)
        self.assertNotIn(b"Appointment confirmed in HQ", self.other_client.get(customer_url).data)
        self.assertNotIn(b"Request an appointment preference", page.data)
        with connect() as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM hq_work_records").fetchone()[0], 1)
            self.assertEqual(db.execute("SELECT COUNT(*) FROM hq_portal_booking_confirmations").fetchone()[0], 1)
            self.assertEqual(db.execute("SELECT COUNT(*) FROM hq_portal_booking_events").fetchone()[0], 1)
        cancel = {"csrf": "owner-csrf", "request_id": ref, "decision": "cancel",
                  "booking_revision": "0", "cancel_reason": "Synthetic cancellation"}
        self.assertEqual(self.owner_client.post(inbox, data=cancel).status_code, 303)
        self.assertIn(b"previous HQ appointment was cancelled", self.customer_client.get(customer_url).data)
        self.assertNotIn(b"Appointment confirmed in HQ", self.customer_client.get(customer_url).data)
        self.assertEqual(sheet_sync_status(work_id)["state"], "not_linked")

    def test_parallel_conversion_replays_one_work_record(self):
        ident = create_request(self.customer_a, uuid.uuid4().hex, self.vehicle_a,
                               "retail", [SERVICE], "Synthetic enquiry")
        review_request(ident, 0, "quoted", "140.00", "Reviewed")
        with ThreadPoolExecutor(max_workers=3) as pool:
            ids = list(pool.map(lambda _: convert_approved_service_quote(
                ident, 1, "retail"), range(3)))
        self.assertEqual(len(set(ids)), 1)
        with connect() as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM hq_work_records").fetchone()[0], 1)
            self.assertEqual(db.execute("SELECT COUNT(*) FROM hq_service_quote_work_links").fetchone()[0], 1)
            self.assertEqual(db.execute("""SELECT COUNT(*) FROM hq_service_quote_audit
                WHERE action='native_quote_created'""").fetchone()[0], 1)


if __name__ == "__main__":
    unittest.main()
