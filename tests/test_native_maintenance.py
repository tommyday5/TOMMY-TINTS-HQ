"""Synthetic-only coverage of native maintenance visits and customer visibility."""
import os
import tempfile
import unittest
import uuid
from pathlib import Path
from unittest.mock import patch

from app import app
from customer_request_store import connect
from hq_auth import issue_session
from hq_auth_store import auth_db
from hq_core_records import _schema
from hq_native_maintenance import (save_visit, archive_visit, visit_snapshot,
                                   visit_index)

ROOT = Path(__file__).resolve().parents[1]


class NativeMaintenanceTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(dir=ROOT)
        self.addCleanup(temp.cleanup)
        env = patch.dict(os.environ, {
            "HQ_DATA_DIR": temp.name, "HQ_SESSION_SECRET": "synthetic-maintenance",
            "GOOGLE_CLIENT_ID": "fixture", "GOOGLE_CLIENT_SECRET": "fixture",
            "HQ_ALLOWED_GOOGLE_EMAIL": "owner@example.invalid",
        })
        env.start()
        self.addCleanup(env.stop)
        self.owner = app.test_client()
        self.public = app.test_client()
        self.customer_a, self.vehicle_a = uuid.uuid4().hex, uuid.uuid4().hex
        self.customer_b, self.vehicle_b = uuid.uuid4().hex, uuid.uuid4().hex
        with connect() as db:
            _schema(db)
            now = "2026-11-22T00:00:00+00:00"
            for customer, vehicle, name in (
                (self.customer_a, self.vehicle_a, "Synthetic One"),
                (self.customer_b, self.vehicle_b, "Synthetic Two"),
            ):
                db.execute("INSERT INTO hq_customers VALUES(?,?,?,?,?,?)",
                           (customer, None, name, "fixture@example.invalid", "07700 900000", now))
                db.execute("INSERT INTO hq_vehicles VALUES(?,?,?,?,?,?,?)",
                           (vehicle, customer, "Ford", "Fiesta", "2020", "TEST ONLY", now))

    def login(self):
        with self.owner.session_transaction() as sess, auth_db() as db:
            sess.update(hq_sid=issue_session(db, "synthetic-owner"),
                        csrf="fixture-csrf", google_sub="synthetic-owner")

    def details(self, **updates):
        value = {
            "operation_id": uuid.uuid4().hex,
            "customer_id": self.customer_a, "vehicle_id": self.vehicle_a,
            "service": "Synthetic maintenance valet", "visit_day": "2026-12-10",
            "visit_time": "11:00", "status": "planned", "planned_price": "",
            "actual_minutes": "", "internal_notes": "PRIVATE MARGIN 99",
        }
        value.update(updates)
        return value

    def test_owner_visits_show_separate_square_source_without_import_or_payment(self):
        import hq_square_bookings as square
        from unittest.mock import Mock
        self.login()
        ref = save_visit(self.details(visit_day="2099-07-10", visit_time="09:00",
                                      planned_price="80.00", portal_visible="1"))
        before = visit_snapshot(ref)
        from hq_receivables import save as save_invoice
        invoice_id = uuid.uuid4().hex
        save_invoice(dict(id=invoice_id, operation_id=uuid.uuid4().hex,
                          customer_id=self.customer_a, work_id=None, revision=0,
                          invoice_ref="FIXTURE-UNRELATED", issue_date="2099-07-10",
                          due_date="2099-07-10", amount_pence=12345,
                          status="issued", archived=False))
        booking = dict(id="synthetic-square-one", version=3, status="ACCEPTED",
                       location_id="synthetic-location", start_at="2099-07-10T09:00:00Z",
                       appointment_segments=[
                           dict(service_variation_id="wash", service_variation_version=11,
                                duration_minutes=40),
                           dict(service_variation_id="interior", service_variation_version=12,
                                duration_minutes=20)])
        with patch.dict(os.environ, {"HQ_SQUARE_READ_TOKEN": "fixture",
                                    "HQ_SQUARE_LOCATION_ID": "synthetic-location"}):
            with patch.object(square.requests, "get", return_value=Mock(
                    json=Mock(return_value={"bookings": [booking]}))):
                self.assertEqual(square.refresh_bookings(), 1)
                self.assertEqual(square.refresh_bookings(), 0)
            with patch.object(square.requests, "get", side_effect=AssertionError("GET must not refresh")):
                page = self.owner.get("/hq/maintenance/visits")
                self.assertEqual(page.status_code, 200)
                self.assertEqual(page.data.count(b"synthetic-square-one"), 1)
                self.assertIn(b"2 scheduled service segment(s)", page.data)
                self.assertIn("Scheduled — Square accepted".encode(), page.data)
                self.assertIn(b"Completion: Not established", page.data)
                self.assertIn(b"Payment: Not established", page.data)
                self.assertNotIn(b"FIXTURE-UNRELATED", page.data)
                self.assertIn(b"40 scheduled minutes", page.data)
                self.assertIn(b"20 scheduled minutes", page.data)
                self.assertIn(b"Native visit not matched here. Completion and payment not established.", page.data)
                self.assertIn(b"/hq/square-payment-evidence", page.data)
                self.assertIn(ref.encode(), page.data)
                self.assertEqual(self.public.get("/hq/maintenance/visits").status_code, 302)
                with patch("hq_native_maintenance.active_customer", return_value=self.customer_a):
                    portal = self.public.get("/customer/maintenance")
                self.assertNotIn(b"synthetic-square-one", portal.data)
                self.assertNotIn(b"Square scheduled booking evidence", portal.data)
            with patch.object(square, "upcoming_booking_evidence", side_effect=OSError("fixture")):
                page = self.owner.get("/hq/maintenance/visits")
                self.assertEqual(page.status_code, 200)
                self.assertIn(b"Square source evidence unavailable", page.data)
                self.assertIn(ref.encode(), page.data)
        self.assertEqual(visit_snapshot(ref), before)
        with connect() as db:
            invoice = db.execute("SELECT work_id,amount_pence,status FROM hq_receivables WHERE id=?", (invoice_id,)).fetchone()
            self.assertEqual(tuple(invoice), (None, 12345, "issued"))
        self.assertEqual(len(visit_index()), 1)
        with connect() as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM hq_work_records").fetchone()[0], 0)

    def test_square_presence_requires_complete_matching_refresh_and_keeps_status(self):
        import hq_square_bookings as square
        from datetime import datetime, timedelta, timezone
        from unittest.mock import Mock
        self.login()
        now = datetime(2090, 1, 1, 9, tzinfo=timezone.utc)
        location = "fixture-location"
        def booking(ref, day, scope=location, version=3):
            return dict(id=ref, version=version, status="ACCEPTED",
                        location_id=scope,
                        start_at=(now + timedelta(days=day)).isoformat())
        retained = booking("fixture-retained", 5)
        outside = booking("fixture-outside", 27)
        other = booking("fixture-other", 6, "fixture-other-location")
        seen = booking("fixture-seen", 7)
        def response(items, cursor=None):
            payload = {"bookings": items}
            if cursor is not None:
                payload["cursor"] = cursor
            return Mock(json=Mock(return_value=payload))
        def refresh(*pages):
            with patch.object(square.requests, "get", side_effect=pages) as get:
                result = square.refresh_bookings()
                return result, get.call_count
        with patch.dict(os.environ, {"HQ_SQUARE_READ_TOKEN": "fixture",
                                    "HQ_SQUARE_LOCATION_ID": location}), \
                patch.object(square, "datetime", wraps=datetime) as clock:
            clock.now.return_value = now
            self.assertEqual(refresh(response([retained, outside], "next"),
                                     response([seen])), (3, 2))
            original = {x["id"]: x for x in square.upcoming_booking_evidence()}
            self.assertEqual(original["fixture-retained"]["last_seen_at"], now.isoformat())
            self.assertIsNone(original["fixture-retained"]["missing_at"])
            with patch.dict(os.environ, {"HQ_SQUARE_LOCATION_ID": "fixture-other-location"}):
                self.assertEqual(refresh(response([other])), (1, 1))
            clock.now.return_value = now + timedelta(days=1)
            with self.assertRaises(RuntimeError):
                refresh(response([seen], "next"), RuntimeError("fixture failed page"))
            self.assertEqual({x["id"]: x for x in square.upcoming_booking_evidence()}, original)
            with self.assertRaises(RuntimeError):
                refresh(response([seen], "repeat"), response([], "repeat"))
            self.assertEqual({x["id"]: x for x in square.upcoming_booking_evidence()}, original)
            # A missing list or out-of-window evidence does not prove absence.
            refresh(Mock(json=Mock(return_value={})))
            self.assertEqual({x["id"]: x for x in square.upcoming_booking_evidence()}, original)
            # Out-of-window row disables coverage, even when all pages return.
            far = booking("fixture-far", 45)
            refresh(response([far]))
            unscoped = {x["id"]: x for x in square.upcoming_booking_evidence()}
            self.assertEqual(unscoped["fixture-retained"], original["fixture-retained"])
            self.assertIsNone(unscoped["fixture-far"]["missing_at"])
            self.assertEqual(refresh(response([seen], "next"), response([outside])), (0, 2))
            after = {x["id"]: x for x in square.upcoming_booking_evidence()}
            self.assertEqual(after["fixture-retained"]["status"], "ACCEPTED")
            self.assertEqual(after["fixture-retained"]["version"], 3)
            self.assertEqual(after["fixture-retained"]["start_at"], retained["start_at"])
            self.assertEqual(after["fixture-retained"]["last_seen_at"], now.isoformat())
            self.assertEqual(after["fixture-retained"]["missing_at"], clock.now.return_value.isoformat())
            self.assertIsNone(after["fixture-far"]["missing_at"])
            self.assertIsNone(after["fixture-seen"]["missing_at"])
            self.assertEqual(after["fixture-seen"]["last_seen_at"], clock.now.return_value.isoformat())
            with patch.dict(os.environ, {"HQ_SQUARE_LOCATION_ID": "fixture-other-location"}):
                self.assertIsNone(square.upcoming_booking_evidence()[0]["missing_at"])
            self.assertIn("fixture-retained", [x["id"] for x in square.upcoming_bookings()])
            page = self.owner.get("/hq/maintenance/visits")
            self.assertEqual(page.status_code, 200)
            self.assertIn(b"Not seen in latest refresh", page.data)
            self.assertIn(b"Last seen:", page.data)
            self.assertIn(b"not a cancellation or evidence of free diary time", page.data)
            self.assertEqual(self.public.get("/hq/maintenance/visits").status_code, 302)
            with patch("hq_native_maintenance.active_customer", return_value=self.customer_a):
                self.assertNotIn(b"Not seen in latest refresh",
                                 self.public.get("/customer/maintenance").data)
            # An older version cannot clear the observation; exact reappearance can.
            clock.now.return_value = now + timedelta(days=2)
            refresh(response([dict(retained, version=2), seen, outside]))
            stale = {x["id"]: x for x in square.upcoming_booking_evidence()}
            self.assertEqual(stale["fixture-retained"], after["fixture-retained"])
            refresh(response([retained, seen, outside]))
            final = {x["id"]: x for x in square.upcoming_booking_evidence()}
            self.assertIsNone(final["fixture-retained"]["missing_at"])
            self.assertEqual(final["fixture-retained"]["last_seen_at"], clock.now.return_value.isoformat())
        self.assertEqual(len(visit_index()), 0)

    def test_occurrence_review_deduplicates_verified_calendar_mirrors_only(self):
        from hq_square_bookings import review_booking_occurrences
        booking = dict(id="fixture-booking", version=7, status="ACCEPTED",
                       start_at="2099-07-10T09:00:00Z",
                       service_lines=[dict(service_variation_id="wash", version=1,
                                           scheduled_minutes=40),
                                      dict(service_variation_id="interior", version=2,
                                           scheduled_minutes=20)])
        mirror = dict(square_booking_id="fixture-booking", square_version=7,
                      square_location="fixture-location",
                      occurrence_start="2099-07-10T10:00:00+01:00")
        copies = [dict(mirror, calendar_id=cal, event_id=event)
                  for cal, event in (("a", "one"), ("a", "two"), ("b", "one"))]
        later = dict(mirror, calendar_id="b", event_id="later",
                     occurrence_start="2099-07-24T10:00:00+01:00")
        stale = dict(mirror, calendar_id="b", event_id="stale", square_version=6)
        unrelated = dict(mirror, calendar_id="c", event_id="foreign",
                         square_location="foreign-location")
        review = review_booking_occurrences(
            [booking], copies + [copies[0], later, stale, unrelated,
                                 {"event_id": "unverified"}],
            location="fixture-location")
        row, = review["bookings"]
        self.assertEqual(row["mirror_count"], 3)
        self.assertEqual(len(row["service_lines"]), 2)
        self.assertEqual(review["unmatched_occurrences"], 2)
        self.assertEqual(review["unresolved_mirrors"], 2)
        self.assertEqual(row["schedule_label"], "Scheduled — Square accepted")
        self.assertEqual(row["completion_label"], "Not established")
        self.assertEqual(row["payment_label"], "Not established")
        self.assertNotIn("mirror_count", booking)
        cancelled = dict(booking, status="CANCELLED_BY_SELLER")
        result = review_booking_occurrences([cancelled], copies,
                                            location="fixture-location")
        self.assertEqual(result["bookings"][0]["schedule_label"],
                         "Not established as scheduled")
        with self.assertRaisesRegex(ValueError, "Conflicting calendar"):
            review_booking_occurrences(
                [booking], [copies[0], dict(copies[0], square_version=8)],
                location="fixture-location")

    def test_native_timing_and_location_scope_never_infer_from_mirrors(self):
        from hq_square_bookings import review_native_timing, review_booking_occurrences
        source = dict(id="fixture-booking", version=7, status="ACCEPTED",
                      location_id="fixture-location", start_at="2099-01-02T09:30:00Z",
                      transition_time_minutes=30,
                      appointment_segments=[
                          dict(service_variation_id="wash", service_variation_version=1,
                               duration_minutes=40, intermission_minutes=0),
                          dict(service_variation_id="interior", service_variation_version=2,
                               duration_minutes=30)])
        timing = review_native_timing(source)
        self.assertEqual(timing["service_minutes"], 70)
        self.assertEqual(timing["transition_minutes"], 30)
        self.assertEqual(timing["diary_minutes"], 100)
        self.assertEqual(timing["diary_end"], "2099-01-02T11:10:00+00:00")
        mirror = dict(square_booking_id="fixture-booking", square_version=7,
                      square_location="fixture-location", calendar_id="a", event_id="one",
                      occurrence_start="2099-01-02T09:30:00Z",
                      end_at="2099-01-02T10:40:00Z")
        later = dict(mirror, event_id="later", occurrence_start="2099-01-16T09:30:00Z")
        review = review_booking_occurrences([source], [mirror, later],
                                            location="fixture-location")
        self.assertEqual(review["bookings"][0]["mirror_count"], 1)
        self.assertEqual(review["unmatched_occurrences"], 1)
        self.assertEqual(review["bookings"][0]["payment_label"], "Not established")
        self.assertEqual(review_native_timing(source), timing)
        no_transition = dict(source)
        del no_transition["transition_time_minutes"]
        unknown = review_native_timing(no_transition)
        self.assertEqual(unknown["service_minutes"], 70)
        self.assertIsNone(unknown["transition_minutes"])
        self.assertIsNone(unknown["diary_end"])
        zero = review_native_timing(dict(source, transition_time_minutes=0))
        self.assertEqual(zero["diary_end"], "2099-01-02T10:40:00+00:00")
        for invalid in (dict(source, location_id="foreign"),
                        dict(source, location="foreign"),
                        dict(source, location_id=None),
                        dict(source, location="fixture-location", location_id="foreign")):
            with self.assertRaisesRegex(ValueError, "Unverified booking identity"):
                review_booking_occurrences([invalid], [mirror], location="fixture-location")

    def test_prepare_provisional_visit_from_current_plan(self):
        from hq_maintenance_packages import save_plan, plan_snapshot, _entitlement_view
        from hq_maintenance_entitlements import change_link
        import json
        self.login()
        terms = dict(customer_id=self.customer_a, vehicle_id=self.vehicle_a,
                     plan_name="Synthetic plan", service="Synthetic maintenance valet",
                     frequency="fortnightly", next_due="2026-12-10", status="active",
                     visit_price="80.00", visits_included="1",
                     internal_notes="PRIVATE PLAN NOTE", portal_visible="1",
                     operation_id=uuid.uuid4().hex)
        plan = save_plan(terms)
        url = "/hq/maintenance/visits/new"
        self.assertEqual(self.public.get(url + "?plan_id=" + plan).status_code, 302)
        page = self.owner.get("/hq/maintenance/plans/" + plan)
        self.assertIn(b"Prepare provisional visit from plan", page.data)
        page = self.owner.get(url + "?plan_id=" + plan)
        self.assertEqual(page.status_code, 200)
        for fragment in (plan.encode(), b"2026-12-10", b"80.00", b"Synthetic maintenance valet"):
            self.assertIn(fragment, page.data)
        self.assertNotIn(b"PRIVATE PLAN NOTE", page.data)
        self.assertEqual(visit_index(), [])
        data = self.details(source_plan_id=plan, source_plan_revision="0",
                            planned_price="80.00", portal_visible="1", csrf="fixture-csrf")
        self.assertEqual(self.owner.post(url, data=dict(data, csrf="bad")).status_code, 403)
        for invalid in (dict(customer_id=self.customer_b, vehicle_id=self.vehicle_b),
                        dict(planned_price="1.00"), dict(status="completed"),
                        dict(actual_minutes="20")):
            self.assertEqual(self.owner.post(url, data=dict(data, **invalid)).status_code, 400)
        save_plan(dict(terms, next_due="2026-12-11"), plan_id=plan, expected_revision=0)
        self.assertEqual(self.owner.post(url, data=data).status_code, 400)
        self.assertEqual(visit_index(), [])
        data.update(source_plan_revision="1", visit_day="2026-12-11")
        saved = self.owner.post(url, data=data)
        self.assertEqual(saved.status_code, 303)
        self.assertEqual(self.owner.post(url, data=data).location, saved.location)
        visit = saved.location.split("?")[0].rsplit("/", 1)[-1]
        self.assertEqual(visit_snapshot(visit)["status"], "planned")
        self.assertEqual(visit_snapshot(visit)["planned_price_pence"], 8000)
        self.assertEqual(_entitlement_view(plan)["entitlement"]["used"], 0)
        self.assertEqual(plan_snapshot(plan)["revision"], 1)
        self.assertIn(b"Prepared from", self.owner.get(saved.location).data)
        with connect() as db:
            original = db.execute("SELECT after_json FROM hq_maintenance_visit_audit WHERE visit_id=? AND revision=0", (visit,)).fetchone()
            self.assertEqual(json.loads(original[0])["source_plan"], {"plan_id": plan, "revision": 1})
            self.assertEqual(db.execute("SELECT COUNT(*) FROM hq_work_records").fetchone()[0], 0)
        with patch("hq_native_maintenance.active_customer", return_value=self.customer_a):
            own = self.public.get("/customer/maintenance")
        self.assertIn(b"2026-12-11", own.data)
        self.assertNotIn(b"PRIVATE MARGIN 99", own.data)
        self.assertNotIn(plan.encode(), own.data)
        with patch("hq_native_maintenance.active_customer", return_value=self.customer_b):
            self.assertNotIn(b"2026-12-11", self.public.get("/customer/maintenance").data)
        # The existing completed-visit entitlement flow is explicit and separate.
        save_visit(self.details(visit_day="2026-12-11", status="completed", planned_price="80.00",
                               portal_visible="1"), visit_id=visit, expected_revision=0)
        change_link(plan, visit, action="link", operation_id=uuid.uuid4().hex, plan_revision=1)
        self.assertEqual(_entitlement_view(plan)["entitlement"]["used"], 1)
        self.assertEqual(self.owner.get(url + "?plan_id=" + plan).status_code, 400)

    def test_plan_due_rollforward_requires_current_completed_visit_and_owner_confirmation(self):
        from hq_maintenance_packages import save_plan, plan_snapshot, _entitlement_view
        from hq_maintenance_entitlements import change_link
        self.login()
        plan = save_plan(dict(customer_id=self.customer_a, vehicle_id=self.vehicle_a,
            plan_name="Synthetic recurring plan", service="Synthetic maintenance valet",
            frequency="monthly", next_due="2020-01-31", status="active",
            visits_included="3", portal_visible="1", operation_id=uuid.uuid4().hex))
        details = self.details(visit_day="2020-01-31", status="completed")
        visit = save_visit(details)
        url = "/hq/maintenance/plans/" + plan
        self.assertIsNone(_entitlement_view(plan)["due_preview"])
        change_link(plan, visit, action="link", operation_id=uuid.uuid4().hex, plan_revision=0)
        preview = _entitlement_view(plan)["due_preview"]
        self.assertEqual(preview["next_due"], "2020-02-29")
        self.assertIn(b"Save suggested next due", self.owner.get(url).data)
        post = dict(action="advance_due", revision="0", due_digest=preview["digest"],
                    csrf="fixture-csrf", confirm_due="1")
        self.assertEqual(self.public.post(url, data=post).status_code, 302)
        self.assertEqual(self.owner.post(url, data=dict(post, csrf="bad")).status_code, 403)
        self.assertEqual(self.owner.post(url, data=dict(post, confirm_due="")).status_code, 409)
        # Correction of the linked visit invalidates an already displayed preview.
        save_visit(dict(details, visit_day="2020-01-30"), visit_id=visit, expected_revision=0)
        self.assertEqual(self.owner.post(url, data=post).status_code, 409)
        self.assertEqual(plan_snapshot(plan)["next_due"], "2020-01-31")
        current = _entitlement_view(plan)["due_preview"]
        self.assertEqual(current["next_due"], "2020-02-29")
        post["due_digest"] = current["digest"]
        self.assertEqual(self.owner.post(url, data=post).status_code, 303)
        self.assertEqual(self.owner.post(url, data=post).status_code, 303)
        self.assertEqual(plan_snapshot(plan)["revision"], 1)
        self.assertEqual(plan_snapshot(plan)["next_due"], "2020-02-29")
        self.assertIsNone(_entitlement_view(plan)["due_preview"])
        with connect() as db:
            import json
            audit = db.execute("SELECT after_json FROM hq_maintenance_plan_audit WHERE plan_id=? AND revision=1", (plan,)).fetchone()
            self.assertEqual(json.loads(audit[0])["due_date_basis"]["visit_id"], visit)
            self.assertEqual(db.execute("SELECT COUNT(*) FROM hq_maintenance_visits").fetchone()[0], 1)
            self.assertEqual(db.execute("SELECT COUNT(*) FROM hq_work_records").fetchone()[0], 0)
        with patch("hq_maintenance_packages.active_customer", return_value=self.customer_a):
            page = self.public.get("/customer/maintenance/plans")
        self.assertEqual(page.status_code, 200)
        self.assertIn(b"2020-02-29", page.data)
        with patch("hq_maintenance_packages.active_customer", return_value=self.customer_b):
            page = self.public.get("/customer/maintenance/plans")
        self.assertNotIn(b"2020-02-29", page.data)

    def test_owner_create_edit_save_reload_and_audit_with_no_receipt(self):
        self.assertEqual(self.owner.get("/hq/maintenance/visits").status_code, 302)
        self.login()
        self.assertIn(b"Create maintenance visit",
                      self.owner.get("/hq/maintenance/visits").data)
        value = self.details()
        created = self.owner.post("/hq/maintenance/visits/new", data={
            **value, "csrf": "fixture-csrf",
        })
        self.assertEqual(created.status_code, 303, created.get_data(as_text=True))
        ref = created.headers["Location"].split("/")[-1].split("?")[0]
        self.assertEqual(len(ref), 32)
        self.assertEqual(visit_snapshot(ref)["revision"], 0)
        self.assertIsNone(visit_snapshot(ref)["planned_price_pence"])
        self.assertEqual(save_visit(value), ref)  # safe network replay
        self.assertIn(b"Synthetic maintenance valet",
                      self.owner.get("/hq/maintenance/visits/" + ref).data)
        self.assertEqual(self.owner.post("/hq/maintenance/visits/new", data={
            **self.details(), "csrf": "fixture-csrf",
        }).status_code, 400)  # same active customer/vehicle/time collision
        edit = self.owner.post("/hq/maintenance/visits/" + ref, data={
            **self.details(status="completed", planned_price="80.00",
                           actual_minutes="62", portal_visible="1"),
            "csrf": "fixture-csrf", "revision": "0",
        })
        self.assertEqual(edit.status_code, 303, edit.get_data(as_text=True))
        updated = visit_snapshot(ref)
        self.assertEqual(updated["revision"], 1)
        self.assertEqual(updated["planned_price_pence"], 8000)
        self.assertEqual(updated["actual_minutes"], 62)
        self.assertEqual(updated["portal_visible"], 1)
        self.assertEqual(self.owner.post("/hq/maintenance/visits/" + ref, data={
            **self.details(status="cancelled"), "csrf": "fixture-csrf", "revision": "0",
        }).status_code, 409)
        with connect() as db:
            self.assertEqual(db.execute(
                "SELECT COUNT(*) FROM hq_maintenance_visit_audit WHERE visit_id=?", (ref,)
            ).fetchone()[0], 2)
            self.assertEqual(db.execute("SELECT COUNT(*) FROM hq_work_records").fetchone()[0], 0)
        self.assertEqual(visit_snapshot(ref)["status"], "completed")
        self.assertEqual(len(visit_index()), 1)

    def test_invalid_link_csrf_and_concurrent_archive_restore_collision(self):
        self.login()
        value = self.details(vehicle_id=self.vehicle_b)
        self.assertEqual(self.owner.post("/hq/maintenance/visits/new", data={
            **value, "csrf": "fixture-csrf",
        }).status_code, 400)
        self.assertEqual(self.owner.post("/hq/maintenance/visits/new", data={
            **self.details(), "csrf": "bad",
        }).status_code, 403)
        ref = save_visit(self.details(), actor="fixture-owner")
        self.assertEqual(self.owner.post("/hq/maintenance/visits/" + ref, data={
            "csrf": "fixture-csrf", "action": "archive", "revision": "0",
        }).status_code, 303)
        self.assertEqual(visit_snapshot(ref)["archived"], 1)
        second = save_visit(self.details(), actor="fixture-owner")
        self.assertNotEqual(ref, second)
        self.assertEqual(self.owner.post("/hq/maintenance/visits/" + ref, data={
            "csrf": "fixture-csrf", "action": "restore", "revision": "1",
        }).status_code, 409)
        self.assertEqual(visit_snapshot(ref)["archived"], 1)
        self.assertEqual(self.owner.get("/hq/maintenance/visits?archived=1").status_code, 200)

    def test_customer_only_sees_explicitly_shared_own_fields(self):
        one = save_visit(self.details(portal_visible="1", planned_price="150.00"))
        two = save_visit(self.details(customer_id=self.customer_b, vehicle_id=self.vehicle_b,
                                      visit_time="12:00", portal_visible="1",
                                      internal_notes="SECOND CUSTOMER SECRET"))
        hidden = save_visit(self.details(visit_time="13:00"))
        self.assertEqual(self.public.get("/customer/maintenance").status_code, 302)
        with patch("hq_native_maintenance.active_customer", return_value=self.customer_a):
            page = self.public.get("/customer/maintenance")
        self.assertEqual(page.status_code, 200)
        self.assertIn(one.encode(), page.data)
        self.assertNotIn(two.encode(), page.data)
        self.assertNotIn(hidden.encode(), page.data)
        self.assertNotIn(b"PRIVATE MARGIN", page.data)
        self.assertNotIn(b"150.00", page.data)
        self.assertIn(b"provisional", page.data)
        self.assertIn("no-store", page.headers["Cache-Control"])
        with patch("hq_native_maintenance.active_customer", return_value=self.customer_b):
            other = self.public.get("/customer/maintenance")
        self.assertIn(two.encode(), other.data)
        self.assertNotIn(one.encode(), other.data)

    def test_price_precision_and_fields_are_validated(self):
        for bad in ("3.001", "-1", "NaN", "1e900", "100001"):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                save_visit(self.details(planned_price=bad))
        for bad in ("09:60", "25:00", ""):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                save_visit(self.details(visit_time=bad))
        with self.assertRaises(ValueError):
            save_visit(self.details(actual_minutes="1441"))


    def test_customer_change_request_owner_approval_and_isolation(self):
        self.login()
        visit = save_visit(self.details(visit_day="2099-12-10", portal_visible="1"))
        hidden = save_visit(self.details(visit_day="2099-12-11"))
        other = save_visit(self.details(customer_id=self.customer_b, vehicle_id=self.vehicle_b,
                                        visit_day="2099-12-12", portal_visible="1"))
        with self.public.session_transaction() as sess:
            sess["customer_portal_csrf"] = "customer-fixture"
        url = "/customer/maintenance/reschedule"
        owner_url = "/hq/maintenance/reschedule"
        data = dict(action="request", csrf="customer-fixture", visit_id=visit,
                    revision="0", date="2099-12-15", time="10:00",
                    operation_id=uuid.uuid4().hex)
        self.assertEqual(self.public.get(url).status_code, 302)
        self.assertEqual(self.public.get(owner_url).status_code, 302)
        with patch("hq_native_maintenance.active_customer", return_value=self.customer_a):
            page = self.public.get(url)
            self.assertEqual(page.status_code, 200)
            self.assertIn(visit.encode(), page.data)
            self.assertNotIn(other.encode(), page.data)
            self.assertNotIn(hidden.encode(), page.data)
            self.assertNotIn(b"PRIVATE MARGIN", page.data)
            self.assertEqual(self.public.post(url, data={**data, "csrf":"bad"}).status_code, 403)
            self.assertEqual(self.public.post(url, data={**data, "visit_id":other}).status_code, 404)
            self.assertEqual(self.public.post(url, data={**data, "visit_id":hidden}).status_code, 404)
            self.assertEqual(self.public.post(url, data=data).status_code, 303)
            self.assertEqual(self.public.post(url, data=data).status_code, 303)
            self.assertEqual(self.public.post(url, data={**data, "operation_id":uuid.uuid4().hex}).status_code, 409)
        with connect() as db:
            rows = db.execute("SELECT * FROM hq_maintenance_reschedule_requests").fetchall()
            self.assertEqual(len(rows), 1)
            ref = rows[0]["id"]
        self.assertEqual(visit_snapshot(visit)["visit_day"], "2099-12-10")
        review = self.owner.get(owner_url)
        self.assertIn(ref.encode(), review.data)
        self.assertIn(b"Synthetic One", review.data)
        decision = dict(csrf="fixture-csrf", request_id=ref, decision="approved", confirm="yes")
        self.assertEqual(self.owner.post(owner_url, data={**decision,"confirm":""}).status_code, 409)
        self.assertEqual(self.owner.post(owner_url, data=decision).status_code, 303)
        self.assertEqual(self.owner.post(owner_url, data=decision).status_code, 303)
        changed = visit_snapshot(visit)
        self.assertEqual((changed["visit_day"],changed["visit_time"],changed["revision"],changed["status"]),
                         ("2099-12-15","10:00",1,"planned"))
        self.assertIsNone(changed["planned_price_pence"])
        with patch("hq_native_maintenance.active_customer", return_value=self.customer_a):
            page = self.public.get(url)
            self.assertIn(b"Approved", page.data)
            self.assertIn(b"2099-12-15", self.public.get("/customer/maintenance").data)
            self.assertIn("no-store",page.headers["Cache-Control"])
        with patch("hq_native_maintenance.active_customer", return_value=self.customer_b):
            page = self.public.get(url)
            self.assertNotIn(b"2099-12-15",page.data)
            self.assertEqual(self.public.post(url,data={"csrf":"customer-fixture",
                "action":"withdraw","request_id":ref}).status_code,404)
        with connect() as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM hq_maintenance_visit_audit WHERE visit_id=?",
                                        (visit,)).fetchone()[0], 2)
            self.assertEqual(db.execute("SELECT COUNT(*) FROM hq_work_records").fetchone()[0],0)

    def test_reschedule_conflict_stale_revision_and_withdrawal(self):
        from hq_native_maintenance import submit_reschedule, decide_reschedule
        first = self.details(visit_day="2099-11-01", portal_visible="1")
        visit = save_visit(first)
        blocked = save_visit(self.details(customer_id=self.customer_b,vehicle_id=self.vehicle_b,
                            visit_day="2099-11-02",visit_time="10:00"))
        ref = submit_reschedule(self.customer_a,visit,0,"2099-11-02","10:00",uuid.uuid4().hex)
        with self.assertRaisesRegex(ValueError,"start time"):
            decide_reschedule(ref,"approved",actor="synthetic-owner")
        self.assertEqual(visit_snapshot(visit)["revision"],0)
        archive_visit(blocked,0,archive=True)
        save_visit({**first,"visit_time":"12:00"},visit_id=visit,expected_revision=0)
        with self.assertRaisesRegex(ValueError,"Visit changed"):
            decide_reschedule(ref,"approved",actor="synthetic-owner")
        decide_reschedule(ref,"declined",actor="synthetic-owner")
        next_ref = submit_reschedule(self.customer_a,visit,1,"2099-11-03","11:00",uuid.uuid4().hex)
        decide_reschedule(next_ref,"withdrawn",actor=self.customer_a,customer_id=self.customer_a)
        with self.assertRaisesRegex(ValueError,"already been decided"):
            decide_reschedule(next_ref,"approved",actor="synthetic-owner")
        self.assertEqual(visit_snapshot(visit)["visit_time"],"12:00")



if __name__ == "__main__":
    unittest.main()
