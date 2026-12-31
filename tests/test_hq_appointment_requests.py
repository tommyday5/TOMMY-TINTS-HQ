"""Synthetic portal → native HQ availability inbox → tentative customer offer."""
import os
import tempfile
import unittest
import uuid
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import patch
from zoneinfo import ZoneInfo

from app import app
from customer_request_store import connect
from hq_auth import issue_session
from hq_auth_store import auth_db
from hq_core_records import change_work_status, set_draft_financials
from hq_customer_portal import issue_customer_invite
from hq_native_work import create_native_work, native_work_record
from hq_appointment_requests import (
    submit_availability_request, customer_availability_snapshot,
    owner_availability_snapshot, owner_decide_availability, withdraw_availability_request
)

ROOT = Path(__file__).resolve().parents[1]


class AvailabilityRequestTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(dir=ROOT)
        self.addCleanup(self.tmp.cleanup)
        env = patch.dict(os.environ, {
            "HQ_DATA_DIR": self.tmp.name,
            "HQ_SESSION_SECRET": "synthetic-availability-secret",
            "HQ_ALLOWED_GOOGLE_EMAIL": "owner@example.invalid",
            "GOOGLE_CLIENT_ID": "synthetic", "GOOGLE_CLIENT_SECRET": "synthetic",
        })
        env.start()
        self.addCleanup(env.stop)
        self.owner = app.test_client()
        self.customer = app.test_client()
        self.other = app.test_client()
        self.work_id = self.create_work("Portal Person", "person@example.invalid", "AA21 AAA")
        self.customer_id = native_work_record(self.work_id)["customer_id"]
        self.other_work = self.create_work("Other Customer", "other@example.invalid", "BB21 BBB")
        self.other_id = native_work_record(self.other_work)["customer_id"]
        self.day = (datetime.now(ZoneInfo("Europe/London")).date()+timedelta(days=10)).isoformat()
        self.next_day = (datetime.now(ZoneInfo("Europe/London")).date()+timedelta(days=11)).isoformat()
        self.approve(self.work_id)

    def create_work(self, name, email, reg):
        with app.app_context():
            return create_native_work({
                "operation_id":uuid.uuid4().hex,"customer_id":"","vehicle_id":"",
                "customer_name":name,"email":email,
                "phone":"07700 900111" if reg=="AA21 AAA" else "07700 900112",
                "make":"Hyundai","model":"i30","model_year":"2021",
                "registration":reg,"kind":"quote","service":"Bodywork & Paint",
                "customer_tier":"retail","notes":"PRIVATE COST DATA 9000",
                "preferred_date":"","preferred_time":"",
            })

    def approve(self, work_id):
        set_draft_financials(work_id,35000,0,expected_revision=0)
        change_work_status(work_id,"ready_for_review",expected_revision=1)
        change_work_status(work_id,"approved",expected_revision=2)

    def owner_login(self):
        with self.owner.session_transaction() as sess, auth_db() as db:
            sess.update(hq_sid=issue_session(db,"synthetic-owner"),
                        csrf="availability-owner-csrf",google_sub="synthetic-owner")

    def signin(self, client, customer_id):
        code = issue_customer_invite(customer_id,uuid.uuid4().hex)
        self.assertEqual(client.get("/customer/login").status_code,200)
        with client.session_transaction() as sess:
            csrf = sess["customer_portal_login_csrf"]
        response=client.post("/customer/login",data={"csrf":csrf,"code":code})
        self.assertEqual(response.status_code,303)
        with client.session_transaction() as sess:
            return sess["customer_portal_csrf"]

    def payload(self, csrf, operation_id=None, **extras):
        data={"csrf":csrf,"action":"request",
              "work_id":self.work_id,"operation_id":operation_id or uuid.uuid4().hex,
              "date":self.day,"time":"11:00",
              "note":"Please check before promising a slot"}
        data.update(extras)
        return data

    def test_saved_query_alone_never_claims_a_saved_decision(self):
        self.owner_login()
        self.signin(self.customer,self.customer_id)
        before_customer=customer_availability_snapshot(self.customer_id)
        before_owner=owner_availability_snapshot()
        self.assertEqual(before_customer[1], [])
        self.assertEqual(before_owner, [])
        customer=self.customer.get("/customer/availability?saved=1")
        owner=self.owner.get("/hq/availability-requests?saved=1")
        self.assertEqual((customer.status_code,owner.status_code),(200,200))
        self.assertIn(b"Showing your current request records below",customer.data)
        self.assertIn(b"Showing the current HQ request records below",owner.data)
        self.assertNotIn(b"Your response has been saved",customer.data)
        self.assertNotIn(b"Owner decision saved in the HQ database",owner.data)
        self.assertNotIn(b"Your appointment is confirmed in Tommy Tints HQ",customer.data)
        self.assertNotIn(b"HQ-confirmed appointment:",owner.data)
        self.assertEqual(customer_availability_snapshot(self.customer_id),before_customer)
        self.assertEqual(owner_availability_snapshot(),before_owner)

    def test_private_customer_to_owner_tentative_offer_and_withdrawal(self):
        self.assertEqual(self.customer.get("/customer/availability").status_code,302)
        self.assertEqual(self.owner.get("/hq/availability-requests").status_code,302)
        self.owner_login()
        customer_csrf=self.signin(self.customer,self.customer_id)
        other_csrf=self.signin(self.other,self.other_id)
        self.assertIn(b"/customer/availability",self.customer.get("/customer/account").data)
        page=self.customer.get("/customer/availability")
        self.assertEqual(page.status_code,200)
        self.assertIn(b"AA21 AAA",page.data)
        self.assertNotIn(b"BB21 BBB",page.data)
        self.assertNotIn(b"PRIVATE COST DATA",page.data)
        self.assertIn("no-store",page.headers["Cache-Control"])
        self.assertIn("no-referrer",page.headers["Referrer-Policy"])
        self.assertEqual(self.customer.post("/customer/availability",data=self.payload("wrong")).status_code,403)

        operation=uuid.uuid4().hex
        sent=self.payload(customer_csrf,operation_id=operation)
        self.assertEqual(self.customer.post("/customer/availability",data=sent).status_code,303)
        self.assertEqual(self.customer.post("/customer/availability",data=sent).status_code,303)
        records=owner_availability_snapshot()
        self.assertEqual(len(records),1)
        self.assertEqual(records[0]["work_id"],self.work_id)
        self.assertEqual(records[0]["status"],"requested")
        self.assertEqual(records[0]["revision"],0)
        ref=records[0]["id"]
        self.assertEqual(len(customer_availability_snapshot(self.customer_id)[1]),1)
        self.assertEqual(len(customer_availability_snapshot(self.other_id)[1]),0)
        self.assertNotIn(ref.encode(),self.other.get("/customer/availability").data)
        self.assertEqual(self.other.post("/customer/availability",data=self.payload(other_csrf)).status_code,409)

        response=self.owner.get("/hq/availability-requests")
        self.assertEqual(response.status_code,200)
        self.assertIn(b"Portal Person",response.data)
        self.assertIn(b"Please check",response.data)
        self.assertEqual(self.owner.post("/hq/availability-requests",data={
            "csrf":"wrong","request_id":ref,"revision":"0","decision":"offered",
            "date":self.next_day,"time":"13:00",
        }).status_code,403)
        decision={"csrf":"availability-owner-csrf","request_id":ref,
                  "revision":"0","decision":"offered",
                  "date":self.next_day,"time":"13:00",
                  "message":"We can tentatively offer this date; not yet confirmed."}
        self.assertEqual(self.owner.post("/hq/availability-requests",data=decision).status_code,303)
        self.assertEqual(self.owner.post("/hq/availability-requests",data=decision).status_code,303)
        customer_page=self.customer.get("/customer/availability")
        self.assertIn(b"Tentative offer",customer_page.data)
        self.assertIn(self.next_day.encode(),customer_page.data)
        self.assertIn(b"not yet confirmed",customer_page.data)
        self.assertNotIn(b"PRIVATE COST DATA",customer_page.data)
        self.assertNotIn(self.next_day.encode(),self.other.get("/customer/availability").data)
        self.assertEqual(self.owner.post("/hq/availability-requests",data={
            **decision,"message":"Different stale answer",
        }).status_code,409)
        self.assertEqual(self.customer.post("/customer/availability",data={
            "csrf":customer_csrf,"action":"withdraw","request_id":ref,"revision":"1",
        }).status_code,303)
        self.assertEqual(owner_availability_snapshot()[0]["status"],"withdrawn")
        with connect() as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM hq_portal_availability_events").fetchone()[0],3)
            self.assertEqual(db.execute("SELECT COUNT(*) FROM hq_portal_availability_requests").fetchone()[0],1)
        self.assertNotIn(b"Confirmed booking",self.customer.get("/customer/availability").data)

    def test_validation_isolation_draft_and_revision_conflicts(self):
        self.owner_login()
        csrf=self.signin(self.customer,self.customer_id)
        other_csrf=self.signin(self.other,self.other_id)
        self.assertEqual(self.customer.post("/customer/availability",data=self.payload(
            csrf,work_id=self.other_work)).status_code,409)
        self.assertEqual(self.customer.post("/customer/availability",data=self.payload(
            csrf,date="2020-01-01")).status_code,409)
        self.assertEqual(self.customer.post("/customer/availability",data=self.payload(
            csrf,time="04:00")).status_code,409)
        self.assertEqual(self.customer.post("/customer/availability",data=self.payload(
            csrf,note="x"*501)).status_code,409)
        self.assertEqual(self.other.post("/customer/availability",data=self.payload(
            other_csrf,work_id=self.other_work)).status_code,409)  # Still draft.
        op=uuid.uuid4().hex
        self.assertEqual(self.customer.post("/customer/availability",data=self.payload(
            csrf,operation_id=op)).status_code,303)
        self.assertEqual(self.customer.post("/customer/availability",data=self.payload(
            csrf,operation_id=op,time="12:00")).status_code,409)
        self.assertEqual(self.customer.post("/customer/availability",data=self.payload(
            csrf)).status_code,409)  # No parallel active slot for one work record.
        ref=owner_availability_snapshot()[0]["id"]
        self.assertEqual(self.customer.post("/customer/availability",data={
            "csrf":csrf,"action":"withdraw","request_id":uuid.uuid4().hex,"revision":"0",
        }).status_code,404)
        self.assertEqual(self.customer.post("/customer/availability",data={
            "csrf":csrf,"action":"withdraw","request_id":ref,"revision":"8",
        }).status_code,409)
        self.assertEqual(self.other.post("/customer/availability",data={
            "csrf":other_csrf,"action":"withdraw","request_id":ref,"revision":"0",
        }).status_code,404)
        self.assertEqual(self.owner.post("/hq/availability-requests",data={
            "csrf":"availability-owner-csrf","decision":"declined",
            "request_id":ref,"revision":"0",
        }).status_code,303)
        self.assertEqual(self.owner.post("/hq/availability-requests",data={
            "csrf":"availability-owner-csrf","decision":"offered",
            "request_id":ref,"revision":"0","date":self.day,"time":"11:00",
        }).status_code,409)
        self.assertEqual(owner_availability_snapshot()[0]["status"],"declined")
        self.assertEqual(self.customer.post("/customer/availability",data=self.payload(
            csrf)).status_code,303)  # New request after owner declined the previous one.
        self.assertEqual(len(owner_availability_snapshot()),2)


    def test_customer_accepts_offer_without_creating_booking(self):
        self.owner_login()
        csrf=self.signin(self.customer,self.customer_id)
        other_csrf=self.signin(self.other,self.other_id)
        self.assertEqual(self.customer.post("/customer/availability",
                        data=self.payload(csrf)).status_code,303)
        ref=owner_availability_snapshot()[0]["id"]
        offered={"csrf":"availability-owner-csrf","request_id":ref,
                 "revision":"0","decision":"offered","date":self.next_day,
                 "time":"13:00","message":"Proposed date subject to calendar"}
        self.assertEqual(self.owner.post("/hq/availability-requests",data=offered).status_code,303)
        reply={"csrf":csrf,"action":"respond","request_id":ref,
               "revision":"1","decision":"accepted"}
        self.assertIn(b"Accept tentative offer",self.customer.get("/customer/availability").data)
        self.assertEqual(self.customer.post("/customer/availability",
                         data={**reply,"csrf":"invalid"}).status_code,403)
        self.assertEqual(self.other.post("/customer/availability",
                         data={**reply,"csrf":other_csrf}).status_code,404)
        self.assertEqual(self.customer.post("/customer/availability",data=reply).status_code,303)
        self.assertEqual(self.customer.post("/customer/availability",data=reply).status_code,303)
        self.assertEqual(self.customer.post("/customer/availability",
                         data={**reply,"decision":"declined"}).status_code,409)
        customer_page=self.customer.get("/customer/availability")
        self.assertIn(b"You accepted this tentative offer",customer_page.data)
        self.assertIn(b"not a booked appointment",customer_page.data)
        self.assertNotIn(b"PRIVATE COST DATA",customer_page.data)
        self.assertNotIn(ref.encode(),self.other.get("/customer/availability").data)
        owner_page=self.owner.get("/hq/availability-requests")
        self.assertIn(b"Customer accepted the tentative offer",owner_page.data)
        self.assertIn(b"not a confirmed booking",owner_page.data)
        self.assertNotIn(b"Save tentative offer",owner_page.data)
        self.assertEqual(self.owner.post("/hq/availability-requests",
                         data={**offered,"revision":"1","message":"Changed date"}).status_code,409)
        with connect() as db:
            rows=db.execute("""SELECT decision,offer_revision FROM
                hq_portal_availability_offer_responses WHERE request_id=?""",
                (ref,)).fetchall()
            self.assertEqual(len(rows),1)
            self.assertEqual((rows[0]["decision"],rows[0]["offer_revision"]),("accepted",1))
            self.assertEqual(db.execute("""SELECT status FROM
                hq_portal_availability_requests WHERE id=?""",(ref,)).fetchone()[0],"offered")
        # Customer can still withdraw an accepted-but-unconfirmed preference.
        self.assertEqual(self.customer.post("/customer/availability",data={
            "csrf":csrf,"action":"withdraw","request_id":ref,"revision":"1",
        }).status_code,303)
        self.assertEqual(owner_availability_snapshot()[0]["status"],"withdrawn")

    def test_customer_decline_reopens_request_and_stale_offer_is_rejected(self):
        self.owner_login()
        csrf=self.signin(self.customer,self.customer_id)
        self.assertEqual(self.customer.post("/customer/availability",
                         data=self.payload(csrf)).status_code,303)
        ref=owner_availability_snapshot()[0]["id"]
        proposed={"csrf":"availability-owner-csrf","request_id":ref,
                  "revision":"0","decision":"offered",
                  "date":self.day,"time":"11:00"}
        self.assertEqual(self.owner.post("/hq/availability-requests",data=proposed).status_code,303)
        self.assertEqual(self.owner.post("/hq/availability-requests",
                         data={**proposed,"revision":"1","date":self.next_day}).status_code,303)
        response={"csrf":csrf,"action":"respond","request_id":ref,
                  "revision":"1","decision":"declined"}
        self.assertEqual(self.customer.post("/customer/availability",data=response).status_code,409)
        self.assertEqual(self.customer.post("/customer/availability",
                         data={**response,"revision":"2","decision":"unknown"}).status_code,409)
        self.assertEqual(self.customer.post("/customer/availability",
                         data={**response,"revision":"2"}).status_code,303)
        self.assertIn(b"You declined this offer",self.customer.get("/customer/availability").data)
        # A delayed withdrawal from the preceding offer page must not rewrite
        # the already-declined response, even when its revision matches.
        self.assertEqual(self.customer.post("/customer/availability",data={
            "csrf":csrf,"action":"withdraw","request_id":ref,"revision":"2",
        }).status_code,409)
        historical=next(r for r in owner_availability_snapshot() if r["id"]==ref)
        self.assertEqual((historical["status"],historical["revision"],
                          historical["customer_decision"],historical["booking_status"]),
                         ("offered",2,"declined",None))
        self.assertIn(b"You declined this offer",self.customer.get("/customer/availability").data)
        with connect() as db:
            self.assertEqual(db.execute("""SELECT COUNT(*) FROM hq_portal_availability_events
                WHERE request_id=? AND action='withdrawn'""",(ref,)).fetchone()[0],0)
        self.assertEqual(self.customer.post("/customer/availability",
                         data=self.payload(csrf)).status_code,303)
        self.assertEqual(len(owner_availability_snapshot()),2)
        with connect() as db:
            self.assertEqual(db.execute("""SELECT COUNT(*) FROM
                hq_portal_availability_offer_responses""").fetchone()[0],1)



    def assert_replay_cards(self, html, terminal_text, old_ref, fresh_ref):
        # Test the actual rendered form controls per request, not just redirects.
        cards = [part.split(b"</article>", 1)[0]
                 for part in html.split(b'<article class="card">')[1:]]
        self.assertEqual(len(cards), 2)
        old = [c for c in cards if b"Older synthetic appointment preference" in c]
        fresh = [c for c in cards if b"New synthetic appointment preference" in c]
        self.assertEqual((len(old), len(fresh)), (1, 1))
        old, fresh = old[0], fresh[0]
        self.assertIn(terminal_text, old)
        for action in (b'value="withdraw"', b'value="respond"', b'value="request_cancellation"'):
            self.assertNotIn(b'name="action" ' + action, old)
        self.assertNotIn(old_ref.encode(), fresh)
        self.assertIn(b'name="action" value="withdraw"', fresh)
        self.assertIn(b'name="request_id" value="' + fresh_ref.encode() + b'"', fresh)
        self.assertIn(b"Requested: " + self.next_day.encode() + b" at 15:00", fresh)
        self.assertIn(b"<strong>Requested</strong>", fresh)
        self.assertNotIn(b"Your appointment is confirmed in Tommy Tints HQ", html)
        self.assertNotIn(b"Your response has been saved", html)
        self.assertIn(b"This does <strong>not</strong> reserve an appointment", html)

    def exercise_delayed_old_action_after_fresh_request(self, terminal):
        self.owner_login()
        csrf = self.signin(self.customer, self.customer_id)
        customer_url = "/customer/availability"
        owner_url = "/hq/availability-requests"
        original = self.payload(csrf, note="Older synthetic appointment preference")
        self.assertEqual(self.customer.post(customer_url, data=original).status_code, 303)
        old_ref = owner_availability_snapshot()[0]["id"]
        offered = {"csrf": "availability-owner-csrf", "request_id": old_ref,
                   "revision": "0", "decision": "offered", "date": self.day, "time": "11:00"}
        self.assertEqual(self.owner.post(owner_url, data=offered).status_code, 303)
        decision = {"csrf": csrf, "action": "respond", "request_id": old_ref,
                    "revision": "1", "decision": "declined" if terminal == "declined" else "accepted"}
        self.assertEqual(self.customer.post(customer_url, data=decision).status_code, 303)
        if terminal == "cancelled":
            confirm = {"csrf": "availability-owner-csrf", "request_id": old_ref,
                       "revision": "1", "decision": "confirm", "duration_hours": "2",
                       "external_checked": "yes"}
            self.assertEqual(self.owner.post(owner_url, data=confirm).status_code, 303)
            self.assertIn(b"Your appointment is confirmed in Tommy Tints HQ",
                          self.customer.get(customer_url).data)
            cancel = {"csrf": "availability-owner-csrf", "request_id": old_ref,
                      "booking_revision": "0", "decision": "cancel",
                      "cancel_reason": "Synthetic workshop unavailable"}
            self.assertEqual(self.owner.post(owner_url, data=cancel).status_code, 303)
            terminal_text = b"Your HQ appointment was cancelled."
        else:
            terminal_text = b"You declined this offer."
        fresh = self.payload(csrf, date=self.next_day, time="15:00",
                             note="New synthetic appointment preference")
        self.assertNotEqual(original["operation_id"], fresh["operation_id"])
        self.assertEqual(self.customer.post(customer_url, data=fresh).status_code, 303)
        before = owner_availability_snapshot()
        self.assertEqual(len(before), 2)
        fresh_ref = next(r["id"] for r in before if r["id"] != old_ref)
        old_row = next(r for r in before if r["id"] == old_ref)
        new_row = next(r for r in before if r["id"] == fresh_ref)
        self.assertEqual(old_row["status"], "offered")
        if terminal == "cancelled":
            self.assertEqual(old_row["booking_status"], "cancelled")
        else:
            self.assertEqual(old_row["customer_decision"], "declined")
        self.assertEqual((new_row["status"], new_row["revision"],
                          new_row["booking_status"]), ("requested", 0, None))
        def history():
            with connect() as db:
                # Full event rows prove both references and owner decisions survive.
                def rows(sql):
                    return [tuple(r) for r in db.execute(sql)]
                return (rows("SELECT * FROM hq_portal_availability_events ORDER BY id"),
                        rows("SELECT * FROM hq_portal_booking_events ORDER BY id"),
                        rows("SELECT * FROM hq_portal_availability_offer_responses"),
                        rows("SELECT * FROM hq_portal_booking_confirmations"),
                        rows("SELECT * FROM hq_portal_availability_requests ORDER BY id"))
        events = history()
        self.assert_replay_cards(self.customer.get(customer_url).data, terminal_text,
                                 old_ref, fresh_ref)
        replay = self.customer.post(customer_url, data=original, follow_redirects=True)
        self.assertEqual(replay.status_code, 200)
        self.assertIn(b"Showing your current request records below", replay.data)
        self.assert_replay_cards(replay.data, terminal_text, old_ref, fresh_ref)
        self.assertEqual(owner_availability_snapshot(), before)
        self.assertEqual(history(), events)
        # A retry of the fresh submit must also be a no-op.
        self.assertEqual(self.customer.post(customer_url, data=fresh).status_code, 303)
        self.assertEqual(history(), events)
        delayed = self.customer.post(customer_url, data={
            "csrf": csrf, "action": "withdraw", "request_id": old_ref,
            "revision": str(old_row["revision"])})
        after = {r["id"]: r for r in owner_availability_snapshot()}
        self.assertEqual((after[old_ref]["status"], after[old_ref]["revision"]),
                         (old_row["status"], old_row["revision"]),
                         "The old withdrawal must preserve the actual terminal history row")
        self.assertEqual((after[fresh_ref]["status"], after[fresh_ref]["revision"]),
                         ("requested", 0),
                         "The genuinely new request must remain pending")
        self.assertEqual(delayed.status_code, 409,
                         "An old withdrawal must not change the original terminal decision")
        self.assert_replay_cards(delayed.data, terminal_text, old_ref, fresh_ref)
        self.assertEqual(owner_availability_snapshot(), before)
        self.assertEqual(history(), events)
        with connect() as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM hq_portal_booking_confirmations "
                                        "WHERE status='confirmed'").fetchone()[0], 0)
            self.assertEqual(db.execute("SELECT COUNT(*) FROM hq_portal_availability_requests").fetchone()[0], 2)
        owner_page = self.owner.get(owner_url)
        self.assertEqual(owner_page.status_code, 200)
        self.assertIn(b"Older synthetic appointment preference", owner_page.data)
        self.assertIn(b"New synthetic appointment preference", owner_page.data)

    def test_old_submit_and_withdrawal_after_decline_preserve_new_pending_request(self):
        self.exercise_delayed_old_action_after_fresh_request("declined")

    def test_old_submit_and_withdrawal_after_cancellation_preserve_new_pending_request(self):
        self.exercise_delayed_old_action_after_fresh_request("cancelled")

    def test_pending_withdrawal_retry_still_creates_only_one_withdrawal(self):
        self.owner_login()
        csrf = self.signin(self.customer, self.customer_id)
        url = "/customer/availability"
        original = self.payload(csrf, note="Legitimate pending withdrawal")
        self.assertEqual(self.customer.post(url, data=original).status_code, 303)
        ref = owner_availability_snapshot()[0]["id"]
        pending = self.customer.get(url).data
        self.assertIn(b'name="action" value="withdraw"', pending)
        withdraw = {"csrf": csrf, "action": "withdraw", "request_id": ref, "revision": "0"}
        self.assertEqual(self.customer.post(url, data=withdraw).status_code, 303)
        self.assertEqual(self.customer.post(url, data=withdraw).status_code, 303)
        self.assertEqual(self.customer.post(url, data=original).status_code, 303)
        rows = owner_availability_snapshot()
        self.assertEqual((len(rows), rows[0]["id"], rows[0]["status"], rows[0]["revision"]),
                         (1, ref, "withdrawn", 1))
        state = self.customer.get(url).data
        self.assertIn(b"<strong>Withdrawn</strong>", state)
        self.assertNotIn(b'name="action" value="withdraw"', state)
        self.assertNotIn(b"Your appointment is confirmed in Tommy Tints HQ", state)
        with connect() as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM hq_portal_availability_events "
                                        "WHERE request_id=? AND action='withdrawn'", (ref,)).fetchone()[0], 1)
            self.assertEqual(db.execute("SELECT COUNT(*) FROM hq_portal_booking_confirmations").fetchone()[0], 0)


    def test_owner_confirms_accepted_offer_and_customer_sees_only_their_booking(self):
        self.owner_login()
        customer_csrf=self.signin(self.customer,self.customer_id)
        other_csrf=self.signin(self.other,self.other_id)
        self.assertEqual(self.customer.post("/customer/availability",
                         data=self.payload(customer_csrf)).status_code,303)
        ref=owner_availability_snapshot()[0]["id"]
        offered={"csrf":"availability-owner-csrf","request_id":ref,"revision":"0",
                 "decision":"offered","date":self.next_day,"time":"13:00"}
        self.assertEqual(self.owner.post("/hq/availability-requests",data=offered).status_code,303)
        confirm={"csrf":"availability-owner-csrf","request_id":ref,"revision":"1",
                 "decision":"confirm","duration_hours":"2","external_checked":"yes",
                 "message":"Arrive at reception"}
        self.assertEqual(self.owner.post("/hq/availability-requests",data=confirm).status_code,409)
        self.assertEqual(self.owner.post("/hq/availability-requests",
                         data={**confirm,"external_checked":""}).status_code,409)
        self.assertEqual(self.customer.post("/customer/availability",data={
            "csrf":customer_csrf,"action":"respond","request_id":ref,
            "revision":"1","decision":"accepted",
        }).status_code,303)
        self.assertIn(b"Confirm appointment in HQ",self.owner.get("/hq/availability-requests").data)
        self.assertEqual(self.owner.post("/hq/availability-requests",
                         data={**confirm,"duration_hours":"5"}).status_code,409)
        self.assertEqual(self.owner.post("/hq/availability-requests",data=confirm).status_code,303)
        self.assertEqual(self.owner.post("/hq/availability-requests",data=confirm).status_code,303)
        customer_page=self.customer.get("/customer/availability")
        self.assertIn(b"Your appointment is confirmed in Tommy Tints HQ",customer_page.data)
        self.assertIn(b"Arrive at reception",customer_page.data)
        self.assertNotIn(b"PRIVATE COST DATA",customer_page.data)
        self.assertNotIn(b"confirmed in Tommy Tints HQ",self.other.get("/customer/availability").data)
        self.assertEqual(self.customer.post("/customer/availability",data={
            "csrf":customer_csrf,"action":"withdraw","request_id":ref,"revision":"1",
        }).status_code,409)
        self.assertEqual(self.customer.post("/customer/availability",
                         data=self.payload(customer_csrf)).status_code,409)
        with connect() as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM hq_portal_booking_confirmations").fetchone()[0],1)
            self.assertEqual(db.execute("SELECT COUNT(*) FROM hq_portal_booking_events").fetchone()[0],1)
            self.assertEqual(db.execute("SELECT external_calendar_attested FROM hq_portal_booking_confirmations").fetchone()[0],1)

        # Another customer's approved work cannot reserve an overlapping HQ interval.
        self.approve(self.other_work)
        self.assertEqual(self.other.post("/customer/availability",data=self.payload(
                         other_csrf,work_id=self.other_work)).status_code,303)
        other_ref=[r["id"] for r in owner_availability_snapshot() if r["work_id"]==self.other_work][0]
        self.assertEqual(self.owner.post("/hq/availability-requests",data={
            **offered,"request_id":other_ref,"date":self.next_day,"time":"14:00"
        }).status_code,303)
        self.assertEqual(self.other.post("/customer/availability",data={
            "csrf":other_csrf,"action":"respond","request_id":other_ref,
            "revision":"1","decision":"accepted",
        }).status_code,303)
        conflict={**confirm,"request_id":other_ref,"duration_hours":"1","message":""}
        self.assertEqual(self.owner.post("/hq/availability-requests",data=conflict).status_code,409)
        self.assertEqual(self.owner.post("/hq/availability-requests",data={
            **confirm,"request_id":other_ref,"revision":"0"
        }).status_code,409)

        # Owner cancellation is versioned; does not cancel calendar/provider appointments.
        cancel={"csrf":"availability-owner-csrf","request_id":ref,"decision":"cancel",
                "booking_revision":"0","cancel_reason":"Workshop unavailable"}
        self.assertEqual(self.owner.post("/hq/availability-requests",data=cancel).status_code,303)
        self.assertEqual(self.owner.post("/hq/availability-requests",data=cancel).status_code,303)
        self.assertEqual(self.owner.post("/hq/availability-requests",data={
            **cancel,"cancel_reason":"Different reason"
        }).status_code,409)
        self.assertIn(b"Your HQ appointment was cancelled",self.customer.get("/customer/availability").data)
        # A delayed withdrawal or confirmation must not rewrite a cancelled booking's history.
        self.assertEqual(self.customer.post("/customer/availability",data={
            "csrf":customer_csrf,"action":"withdraw","request_id":ref,"revision":"1",
        }).status_code,409)
        self.assertEqual(self.owner.post("/hq/availability-requests",data=confirm).status_code,409)
        historical=next(r for r in owner_availability_snapshot() if r["id"]==ref)
        self.assertEqual((historical["status"],historical["revision"],historical["booking_status"]),
                         ("offered",1,"cancelled"))
        with connect() as db:
            self.assertEqual(db.execute("""SELECT COUNT(*) FROM hq_portal_availability_events
                WHERE request_id=? AND action='withdrawn'""",(ref,)).fetchone()[0],0)
        self.assertEqual(self.customer.post("/customer/availability",
                         data=self.payload(customer_csrf)).status_code,303)
        self.assertEqual(self.owner.post("/hq/availability-requests",data=conflict).status_code,303)
        with connect() as db:
            events=[tuple(r) for r in db.execute(
                "SELECT action,revision FROM hq_portal_booking_events WHERE request_id=? ORDER BY id",(ref,))]
            self.assertEqual(events,[("confirmed",0),("cancelled",1)])
            self.assertEqual(db.execute("SELECT COUNT(*) FROM hq_portal_booking_confirmations").fetchone()[0],2)

    def test_owner_releases_unconfirmable_accepted_offer_and_customer_can_rebook(self):
        self.owner_login()
        csrf=self.signin(self.customer,self.customer_id)
        other_csrf=self.signin(self.other,self.other_id)
        customer_url="/customer/availability"
        owner_url="/hq/availability-requests"
        self.assertEqual(self.customer.post(customer_url,data=self.payload(csrf)).status_code,303)
        ref=owner_availability_snapshot()[0]["id"]
        owner_base={"csrf":"availability-owner-csrf","request_id":ref,"revision":"0"}
        self.assertEqual(self.owner.post(owner_url,data={
            **owner_base,"decision":"offered","date":self.next_day,"time":"13:00",
            "message":"Original tentative offer"}).status_code,303)
        release={**owner_base,"revision":"1","decision":"release_offer",
                 "release_reason":"Fixture slot is no longer available"}
        self.assertEqual(self.owner.post(owner_url,data=release).status_code,409)
        self.assertEqual(self.customer.post(customer_url,data={
            "csrf":csrf,"action":"respond","request_id":ref,"revision":"1","decision":"accepted"}).status_code,303)
        self.assertIn(b"Release accepted tentative offer",self.owner.get(owner_url).data)
        self.assertEqual(self.customer.post(owner_url,data={**release,"csrf":csrf}).status_code,302)
        self.assertEqual(self.owner.post(owner_url,data={**release,"csrf":"wrong"}).status_code,403)
        self.assertEqual(self.owner.post(owner_url,data={**release,"revision":"0"}).status_code,409)
        self.assertEqual(self.owner.post(owner_url,data={**release,"release_reason":""}).status_code,409)
        self.assertEqual(self.owner.post(owner_url,data=release).status_code,303)
        self.assertEqual(self.owner.post(owner_url,data=release).status_code,303)
        self.assertEqual(self.owner.post(owner_url,data={**release,"release_reason":"Different"}).status_code,409)
        self.assertEqual(self.owner.post(owner_url,data={
            **owner_base,"revision":"1","decision":"confirm","duration_hours":"1",
            "external_checked":"yes"}).status_code,409)
        self.assertIn(b"could not confirm your accepted tentative offer",self.customer.get(customer_url).data)
        self.assertNotIn(b"Fixture slot is no longer available",self.other.get(customer_url).data)
        old=owner_availability_snapshot()[0]
        self.assertEqual((old["status"],old["revision"],old["customer_decision"],old["offered_time"],
                          old["owner_message"]),("declined",2,"accepted","13:00","Original tentative offer"))
        self.assertEqual(self.customer.post(customer_url,data=self.payload(csrf)).status_code,303)
        new=next(x for x in owner_availability_snapshot() if x["id"]!=ref)
        fresh={"csrf":"availability-owner-csrf","request_id":new["id"],"revision":"0"}
        self.assertEqual(self.owner.post(owner_url,data={
            **fresh,"decision":"offered","date":self.next_day,"time":"14:00"}).status_code,303)
        self.assertEqual(self.customer.post(customer_url,data={
            "csrf":csrf,"action":"respond","request_id":new["id"],"revision":"1","decision":"accepted"}).status_code,303)
        self.assertEqual(self.owner.post(owner_url,data={
            **fresh,"revision":"1","decision":"confirm","duration_hours":"1","external_checked":"yes"}).status_code,303)
        self.assertEqual(self.owner.post(owner_url,data={
            **release,"request_id":new["id"]}).status_code,409)
        with connect() as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM hq_portal_offer_releases").fetchone()[0],1)
            self.assertEqual(db.execute("SELECT COUNT(*) FROM hq_portal_availability_offer_responses").fetchone()[0],2)
            self.assertEqual(db.execute("SELECT COUNT(*) FROM hq_portal_booking_confirmations").fetchone()[0],1)
            self.assertEqual(db.execute("SELECT COUNT(*) FROM hq_portal_booking_events").fetchone()[0],1)

    def test_customer_cancellation_request_owner_review_and_isolation(self):
        self.owner_login()
        csrf=self.signin(self.customer,self.customer_id)
        other_csrf=self.signin(self.other,self.other_id)
        customer_url="/customer/availability"
        owner_url="/hq/availability-requests"
        self.assertEqual(self.customer.post(customer_url,data=self.payload(csrf)).status_code,303)
        ref=owner_availability_snapshot()[0]["id"]
        owner_base={"csrf":"availability-owner-csrf","request_id":ref,"revision":"0"}
        self.assertEqual(self.owner.post(owner_url,data={
            **owner_base,"decision":"offered","date":self.next_day,"time":"13:00"}).status_code,303)
        self.assertEqual(self.customer.post(customer_url,data={
            "csrf":csrf,"action":"respond","request_id":ref,"revision":"1","decision":"accepted"}).status_code,303)
        self.assertEqual(self.owner.post(owner_url,data={
            **owner_base,"revision":"1","decision":"confirm","duration_hours":"2",
            "external_checked":"yes"}).status_code,303)
        op=uuid.uuid4().hex
        cancel={"csrf":csrf,"action":"request_cancellation","request_id":ref,
                "booking_revision":"0","operation_id":op,"reason":"Fixture cancellation reason"}
        self.assertIn(b"Request cancellation",self.customer.get(customer_url).data)
        self.assertEqual(self.other.post(customer_url,data={**cancel,"csrf":other_csrf}).status_code,404)
        self.assertEqual(self.customer.post(customer_url,data={**cancel,"csrf":"wrong"}).status_code,403)
        self.assertEqual(self.customer.post(customer_url,data={**cancel,"booking_revision":"1"}).status_code,409)
        self.assertEqual(self.customer.post(customer_url,data=cancel).status_code,303)
        self.assertEqual(self.customer.post(customer_url,data=cancel).status_code,303)
        self.assertEqual(self.customer.post(customer_url,data={**cancel,"reason":"Changed reason"}).status_code,409)
        self.assertEqual(self.customer.post(customer_url,data={**cancel,"operation_id":uuid.uuid4().hex}).status_code,409)
        self.assertEqual(owner_availability_snapshot()[0]["booking_status"],"confirmed")
        self.assertIn(b"Cancellation requested",self.customer.get(customer_url).data)
        self.assertNotIn(b"Fixture cancellation reason",self.other.get(customer_url).data)
        self.assertIn(b"Fixture cancellation reason",self.owner.get(owner_url).data)
        review={**owner_base,"booking_revision":"0","cancellation_id":op,
                "decision":"decline_cancellation","cancel_reason":"Please contact us first"}
        self.assertEqual(self.customer.post(owner_url,data=review).status_code,302)
        self.assertEqual(self.owner.post(owner_url,data={**review,"decision":"cancel"}).status_code,409)
        self.assertEqual(self.owner.post(owner_url,data=review).status_code,303)
        self.assertEqual(self.owner.post(owner_url,data=review).status_code,303)
        self.assertEqual(self.owner.post(owner_url,data={**review,"decision":"accept_cancellation"}).status_code,409)
        self.assertIn(b"Previous cancellation request declined",self.customer.get(customer_url).data)
        self.assertEqual(owner_availability_snapshot()[0]["booking_status"],"confirmed")
        next_op=uuid.uuid4().hex
        self.assertEqual(self.customer.post(customer_url,data={**cancel,"operation_id":next_op}).status_code,303)
        accept={**review,"cancellation_id":next_op,"decision":"accept_cancellation","cancel_reason":"Request accepted"}
        self.assertEqual(self.owner.post(owner_url,data=accept).status_code,303)
        self.assertEqual(self.owner.post(owner_url,data=accept).status_code,303)
        self.assertIn(b"Your HQ appointment was cancelled",self.customer.get(customer_url).data)
        with connect() as db:
            rows=db.execute("SELECT decision FROM hq_portal_booking_cancel_requests ORDER BY rowid").fetchall()
            self.assertEqual([row[0] for row in rows],["declined","accepted"])
            self.assertEqual(db.execute("SELECT COUNT(*) FROM hq_portal_booking_events").fetchone()[0],2)
            self.assertEqual(db.execute("SELECT status FROM hq_portal_booking_confirmations").fetchone()[0],"cancelled")
        self.assertEqual(self.customer.post(customer_url,data={**cancel,"operation_id":uuid.uuid4().hex}).status_code,409)

    def test_owner_confirmation_requires_owner_session_and_prevents_invalid_saves(self):
        self.owner_login()
        csrf=self.signin(self.customer,self.customer_id)
        self.assertEqual(self.customer.post("/customer/availability",
                         data=self.payload(csrf)).status_code,303)
        ref=owner_availability_snapshot()[0]["id"]
        self.assertEqual(self.owner.post("/hq/availability-requests",data={
            "csrf":"availability-owner-csrf","request_id":ref,"revision":"0",
            "decision":"offered","date":self.next_day,"time":"15:00",
        }).status_code,303)
        self.assertEqual(self.customer.post("/customer/availability",data={
            "csrf":csrf,"action":"respond","request_id":ref,
            "revision":"1","decision":"accepted",
        }).status_code,303)
        form={"csrf":"availability-owner-csrf","request_id":ref,"revision":"1",
              "decision":"confirm","duration_hours":"3","external_checked":"yes"}
        self.assertEqual(self.owner.post("/hq/availability-requests",data=form).status_code,409)
        self.assertEqual(self.owner.post("/hq/availability-requests",
                         data={**form,"duration_hours":"0"}).status_code,409)
        self.assertEqual(self.owner.post("/hq/availability-requests",
                         data={**form,"revision":"2","duration_hours":"1"}).status_code,409)
        self.assertEqual(self.owner.post("/hq/availability-requests",
                         data={**form,"csrf":"wrong","duration_hours":"1"}).status_code,403)
        self.assertEqual(self.other.post("/hq/availability-requests",
                         data={**form,"duration_hours":"1"}).status_code,302)
        with connect() as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM hq_portal_booking_confirmations").fetchone()[0],0)


    def test_live_primary_calendar_blocks_conflicts_then_records_auditable_clear_check(self):
        self.owner_login()
        csrf = self.signin(self.customer, self.customer_id)
        self.assertEqual(self.customer.post("/customer/availability", data=self.payload(csrf)).status_code, 303)
        ref = owner_availability_snapshot()[0]["id"]
        offer = {"csrf":"availability-owner-csrf","request_id":ref,"revision":"0",
                 "decision":"offered","date":self.next_day,"time":"12:00"}
        self.assertEqual(self.owner.post("/hq/availability-requests", data=offer).status_code, 303)
        self.assertEqual(self.customer.post("/customer/availability", data={
            "csrf":csrf,"action":"respond","request_id":ref,"revision":"1",
            "decision":"accepted"}).status_code, 303)
        confirm = {"csrf":"availability-owner-csrf","request_id":ref,"revision":"1",
                   "decision":"confirm","duration_hours":"2","external_checked":"yes"}
        with patch.dict(app.extensions, {"hq_calendar_connection":lambda:("synthetic",float("inf"))}):
            with patch("hq_appointment_requests.live_conflicts",
                       return_value={"available":False,"conflicts":[{"id":"private"}]}) as check:
                response = self.owner.post("/hq/availability-requests", data=confirm)
                self.assertEqual(response.status_code,409)
                self.assertNotIn(b"private", response.data)
                self.assertEqual(check.call_count,1)
            with connect() as db:
                self.assertEqual(db.execute("SELECT count(*) FROM hq_portal_booking_confirmations").fetchone()[0],0)
            with patch("hq_appointment_requests.live_conflicts",
                       return_value={"available":True,"conflicts":[]}) as check:
                self.assertEqual(self.owner.post("/hq/availability-requests", data=confirm).status_code,303)
                self.assertEqual(check.call_count,1)
                self.assertEqual(check.call_args.args[0],"synthetic")
        with connect() as db:
            evidence = db.execute("""SELECT provider,checked_at,slot_start,slot_end
                FROM hq_portal_booking_calendar_evidence WHERE request_id=?""",(ref,)).fetchone()
            self.assertEqual(evidence["provider"],"google_calendar_primary")
            self.assertIn(self.next_day,evidence["slot_start"])
            self.assertIn("14:00",evidence["slot_end"])
            self.assertTrue(evidence["checked_at"])
        self.assertIsNotNone(owner_availability_snapshot()[0]["primary_calendar_checked_at"])
        self.assertEqual(self.owner.post("/hq/availability-requests",data=confirm).status_code,303)
        with connect() as db:
            self.assertEqual(db.execute("SELECT count(*) FROM hq_portal_booking_calendar_evidence").fetchone()[0],1)

    def test_connected_calendar_failure_or_expired_grant_cannot_silently_fall_back_to_manual(self):
        self.owner_login()
        csrf=self.signin(self.customer,self.customer_id)
        self.customer.post("/customer/availability",data=self.payload(csrf))
        ref=owner_availability_snapshot()[0]["id"]
        self.owner.post("/hq/availability-requests",data={
            "csrf":"availability-owner-csrf","request_id":ref,"revision":"0",
            "decision":"offered","date":self.next_day,"time":"11:00"})
        self.customer.post("/customer/availability",data={
            "csrf":csrf,"action":"respond","request_id":ref,"revision":"1","decision":"accepted"})
        confirm={"csrf":"availability-owner-csrf","request_id":ref,"revision":"1",
                 "decision":"confirm","duration_hours":"1","external_checked":"yes"}
        with patch.dict(app.extensions,{"hq_calendar_connection":lambda:("synthetic",float("inf"))}):
            with patch("hq_appointment_requests.live_conflicts",side_effect=RuntimeError("down")):
                response=self.owner.post("/hq/availability-requests",data=confirm)
                self.assertEqual(response.status_code,409)
                self.assertIn(b"could not be verified",response.data)
        with patch.dict(app.extensions,{"hq_calendar_connection":lambda:None}):
            with patch("hq_appointment_requests.stored_grant_present",return_value=True):
                self.assertEqual(self.owner.post("/hq/availability-requests",data=confirm).status_code,409)
        with connect() as db:
            self.assertEqual(db.execute("SELECT count(*) FROM hq_portal_booking_confirmations").fetchone()[0],0)


if __name__=="__main__":
    unittest.main()
