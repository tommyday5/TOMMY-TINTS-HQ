"""The live read bridge honours exact source provenance from a real synthetic import."""
import copy
from html import unescape
import os
from pathlib import Path
import re
import sqlite3
import tempfile
import unittest
import uuid
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

import requests

from app import app
from customer_request_store import connect
from hq_auth import issue_session
from hq_auth_store import auth_db
from hq_historical_customer_creation import review as create_customer
from hq_historical_vehicle_links import review as link_vehicle
from hq_historical_work_creation import _tables, review as create_historical_work
from hq_private_recovery import create_snapshot
from hq_sheet_job_bridge import compare_sheet_job, enrich_sheet_jobs, sheet_comparison_candidate


class SheetJobBridgeTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(dir=Path(__file__).resolve().parents[1])
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)
        env = patch.dict(os.environ, HQ_DATA_DIR=temp.name, HQ_SESSION_SECRET="bridge-fixture",
                         GOOGLE_CLIENT_ID="test", GOOGLE_CLIENT_SECRET="test",
                         HQ_ALLOWED_GOOGLE_EMAIL="owner@example.invalid")
        env.start()
        self.addCleanup(env.stop)
        ctx = app.app_context()
        ctx.push()
        self.addCleanup(ctx.pop)
        header = ["Job ID","Date","Customer","Customer Type","Vehicle/Reg","Service 1"] + [""]*10 + ["Quoted Price","Status"]
        row = ["J0432","","Example Garage","Retail","blue Kia","Tint front"] + [""]*10 + [125,"Booked"]
        raw = {"valueRanges": [
            {"range":"Jobs!A4:AZ1000", "values":[header,row]},
            {"range":"Customers!A4:AF1000","values":[["Customer","Type","Postcode"],["Example Garage","Retail",""]]},
        ]}
        source = raw, copy.deepcopy(raw)
        self.row = {"job_id":"J0432","sheet_row":5,"customer_label":"Example Garage",
                    "vehicle_label":"blue Kia","services":["Tint front"],
                    "worksheet":{"actual_hours":"3.5","quoted_price_pence":12500}}
        self.jobs = {"J0432":self.row}
        self.counts = {"J0432":1}
        actor = "test-owner"
        with connect() as db:
            _tables(db)
        def key():
            return uuid.uuid4().hex
        batch, snapshot = key(), create_snapshot(key())
        args = [5], snapshot, batch, source, actor
        manifest, approval = create_customer(*args)
        create_customer(*args, approval)
        customer = manifest["entries"][0]["customer_id"]
        vehicle = key()
        with connect() as db:
            db.execute("INSERT INTO hq_vehicles VALUES(?,?,?,?,?,?,?)",
                       (vehicle,customer,"Kia","Example","","XX32 TEST","2026-01-01"))
        self.link = key()
        args = source, 5, "J0432", 5, customer, vehicle, create_snapshot(key()), self.link, actor
        _, stamp = link_vehicle(*args)
        link_vehicle(*args, stamp)
        args = source, self.link, create_snapshot(key()), key(), "Window Tinting", actor
        created, approval = create_historical_work(*args)
        create_historical_work(*args, approval)
        self.work = created["work_id"]

    def test_reviewed_identity_links_both_directions_and_respects_independent_cost_changes(self):
        self.assertTrue(sheet_comparison_candidate(self.work))
        for price in (0, 1234, None):
            self.row["worksheet"]["quoted_price_pence"] = price
            self.assertEqual(enrich_sheet_jobs(self.jobs, self.counts)["J0432"]["native_link"],
                             {"state":"verified","work_id":self.work})
            result = compare_sheet_job(self.work, self.jobs, self.counts)
            self.assertEqual(result, {"state":"verified","sheet_job":self.row})
        self.assertNotIn("native_link", self.row)

    def test_reused_id_and_row_cannot_match_unrelated_vehicle_customer_or_services(self):
        for change in ({"customer_label":"Unrelated"}, {"vehicle_label":"other Kia"},
                       {"services":["Different work"]}, {"services":[]}):
            rows = {"J0432":dict(self.row, **change)}
            self.assertEqual(compare_sheet_job(self.work, rows, self.counts),
                             {"state":"identity_changed","sheet_job":None})
            self.assertNotIn("work_id", enrich_sheet_jobs(rows, self.counts)["J0432"]["native_link"])

    def test_bounds_coverage_duplicates_and_moved_rows_withhold_values_and_links(self):
        moved = {"J0432":dict(self.row,sheet_row=6)}
        for jobs, counts, state in ((self.jobs,None,"unverified"),(self.jobs,{},"unverified"),
                                   (self.jobs,{"J0432":2},"duplicate"),(moved,self.counts,"moved"),
                                   ({},self.counts,"moved"),({},{},"missing")):
            self.assertEqual(compare_sheet_job(self.work,jobs,counts), {"state":state,"sheet_job":None})
            for row in enrich_sheet_jobs(jobs,counts).values():
                self.assertNotIn("work_id", row["native_link"])

    def test_withdrawn_mapping_or_archived_job_cannot_appear_in_the_sheet(self):
        with connect() as db:
            db.execute("UPDATE hq_historical_j_candidates SET withdrawn_at='2026' WHERE work_id=?", (self.work,))
        self.assertFalse(sheet_comparison_candidate(self.work))
        self.assertEqual(compare_sheet_job(self.work,self.jobs,self.counts), {"state":"unlinked","sheet_job":None})
        with connect() as db:
            db.execute("UPDATE hq_historical_j_candidates SET withdrawn_at=NULL WHERE work_id=?", (self.work,))
            db.execute("INSERT INTO hq_work_archive_state VALUES(?,1,'2026',NULL)",(self.work,))
        self.assertEqual(enrich_sheet_jobs(self.jobs,self.counts)["J0432"]["native_link"]["state"],"unlinked")
        for method in (sheet_comparison_candidate, lambda key: compare_sheet_job(key,self.jobs,self.counts)):
            with self.assertRaises(LookupError):
                method(self.work)
            with self.assertRaises(LookupError):
                method("f"*32)
            with self.assertRaises(ValueError):
                method("J0432")

    def test_unlinked_work_on_identical_customer_vehicle_and_service_never_inherits_link(self):
        second = uuid.uuid4().hex
        with connect() as db:
            db.execute("""INSERT INTO hq_work_records
                (id,source_request_id,customer_id,vehicle_id,kind,service,notes,
                 preferred_date,preferred_time,status,created_at)
                SELECT ?,?,customer_id,vehicle_id,kind,service,notes,
                       preferred_date,preferred_time,status,created_at FROM hq_work_records WHERE id=?""",
                       (second,"HQ-"+second,self.work))
        self.assertFalse(sheet_comparison_candidate(second))
        self.assertEqual(compare_sheet_job(second,self.jobs,self.counts), {"state":"unlinked","sheet_job":None})
        self.assertEqual(enrich_sheet_jobs(self.jobs,self.counts)["J0432"]["native_link"]["work_id"], self.work)

    def test_no_local_database_is_created_for_sheet_only(self):
        fresh = self.folder / "not-provisioned"
        with patch.dict(os.environ, HQ_DATA_DIR=str(fresh)):
            data = enrich_sheet_jobs(self.jobs,self.counts)
            self.assertEqual(data["J0432"]["native_link"], {"state":"unlinked"})
            self.assertFalse(fresh.exists())

    def owner_client(self):
        client = app.test_client()
        with client.session_transaction() as session, auth_db() as db:
            session.update(hq_sid=issue_session(db, "owner"), google_sub="owner", csrf="test")
        return client

    def test_routes_require_owner_and_current_sheets_grant(self):
        routes = ["/api/hq/sheet-jobs", f"/api/hq/work-records/{self.work}/sheet-comparison"]
        with patch("app._google_connection") as connection, patch("app.read_job_comparison_source") as read:
            for route in routes:
                self.assertEqual(app.test_client().get(route).status_code, 302)
            connection.assert_not_called()
            client = self.owner_client()
            for entry in (None, ("expired", 0)):
                connection.return_value = entry
                for route in routes:
                    response = client.get(route)
                    self.assertEqual(response.status_code, 401)
                    self.assertEqual(response.json["connect_url"], "/auth/sheets/connect")
                    self.assertIn("no-store", response.headers["Cache-Control"])
            read.assert_not_called()

    def test_authenticated_routes_provide_same_verified_source_and_current_actuals(self):
        client = self.owner_client()
        with patch("app._google_connection", return_value=("fixture", float("inf"))), \
             patch("app.read_job_comparison_source", return_value=(self.jobs, self.counts)) as read:
            listing = client.get("/api/hq/sheet-jobs")
            self.assertEqual(listing.status_code, 200)
            self.assertEqual(listing.json, {"jobs":{"J0432":dict(self.row, native_link={
                "state":"verified","work_id":self.work})}})
            comparison = client.get(f"/api/hq/work-records/{self.work}/sheet-comparison")
            self.assertEqual(comparison.status_code, 200)
            self.assertEqual(comparison.json["state"], "verified")
            self.assertEqual(comparison.json["sheet_job"], self.row)
            self.assertEqual(set(comparison.json["hq"]), {"saved_minutes","expected_minutes","approved_price_pence"})
            self.assertIn("no-store", comparison.headers["Cache-Control"])
            self.assertEqual(read.call_count, 2)
            read.assert_called_with("fixture")

    def test_bodywork_reference_counts_only_exact_linked_review_candidates(self):
        from hq_work_cost_estimates import _tables as estimate_tables
        from hq_cost_library import _tables as library_tables
        from hq_sheet_job_bridge import bodywork_link_review
        service = "Tint front"
        self.row["status"] = "Completed"
        with connect() as db:
            library_tables(db)
            estimate_tables(db)
            item_id = uuid.uuid4().hex
            db.execute("""INSERT INTO hq_cost_library_items
                (id,service_name,service_key,default_hours_hundredths,material_pence,consumables_pence,
                 retail_basis_points,trade_basis_points,maintenance_basis_points,insurance_basis_points,
                 notes,pricing_method,approval_rule,breakdown_note,created_at,updated_at)
                 VALUES(?,?,?,200,0,0,10000,10000,10000,10000,'','','','','2026-01-01','2026-01-01')""",
                (item_id,service,service.casefold()))
            db.execute("UPDATE hq_work_records SET status='completed' WHERE id=?", (self.work,))
            db.execute("""INSERT INTO hq_work_cost_estimates
                (work_id,source_item_id,source_item_revision,service_snapshot,hours_hundredths,
                 material_pence,consumables_pence,note,created_at,updated_at)
                 VALUES(?,?,0,?,200,0,0,'','2026-01-01','2026-01-01')""",
                (self.work,item_id,service))
        self.assertEqual(bodywork_link_review(self.jobs,self.counts,service),1)
        self.assertEqual(bodywork_link_review(self.jobs,{"J0432":2},service),0)
        self.assertEqual(bodywork_link_review(self.jobs,self.counts,"Different work"),0)
        # A saved label is not an exact current catalogue identity if the
        # original item was archived or renamed, even when a new item reuses it.
        with connect() as db:
            db.execute("UPDATE hq_cost_library_items SET is_archived=1 WHERE id=?", (item_id,))
        self.assertEqual(bodywork_link_review(self.jobs,self.counts,service),0)
        with connect() as db:
            db.execute("""UPDATE hq_cost_library_items
                SET is_archived=0,service_name='Renamed service',service_key='renamed service',revision=1
                WHERE id=?""", (item_id,))
            db.execute("""INSERT INTO hq_cost_library_items
                SELECT ?,?, ?,default_hours_hundredths,material_pence,consumables_pence,
                retail_basis_points,trade_basis_points,maintenance_basis_points,insurance_basis_points,
                notes,pricing_method,approval_rule,breakdown_note,0,0,created_at,updated_at
                FROM hq_cost_library_items WHERE id=?""",
                (uuid.uuid4().hex,service,service.casefold(),item_id))
        self.assertEqual(bodywork_link_review(self.jobs,self.counts,service),0)
        with connect() as db:
            db.execute("DELETE FROM hq_cost_library_items WHERE service_key=?", (service.casefold(),))
            db.execute("""UPDATE hq_cost_library_items
                SET service_name=?,service_key=?,revision=2 WHERE id=?""",
                (service,service.casefold(),item_id))
        self.assertEqual(bodywork_link_review(self.jobs,self.counts,service),1)
        self.assertEqual(bodywork_link_review(
            {"J0432":dict(self.row,sheet_row=6)},self.counts,service),0)
        self.assertEqual(bodywork_link_review(
            {"J0432":dict(self.row,vehicle_label="Different vehicle")},self.counts,service),0)
        client = self.owner_client()
        with (patch("app._google_connection", return_value=("fixture",float("inf"))),
              patch("app.read_job_comparison_source",return_value=(self.jobs,self.counts))):
            url = "/api/quote/bodywork-reference?service=Tint+front"
            self.assertEqual(app.test_client().get(url).status_code,302)
            response = client.get(url)
            self.assertEqual(response.status_code,200)
            self.assertEqual(response.json,dict(sample_count=1,median_hours=None,upper_hours=None,
                source="worksheet_service_only",native_linked_review_candidates=1,
                native_direct_saved_timer_candidates=0))
            self.assertIn("no-store",response.headers["Cache-Control"])
            with patch("app.bodywork_link_review",side_effect=sqlite3.OperationalError()):
                unavailable = client.get(url).json
                self.assertIsNone(unavailable["native_linked_review_candidates"])
                self.assertIsNone(unavailable["native_direct_saved_timer_candidates"])
            # Synthetic linked record only: use the real timer and labour
            # posting functions before marking the fixture completed again.
            from hq_work_timer import transition
            from hq_work_time import append_work_time, void_work_time
            def status(value):
                with connect() as db:
                    db.execute("UPDATE hq_work_records SET status=? WHERE id=?", (value,self.work))
                    return db.execute("SELECT revision FROM hq_work_records WHERE id=?", (self.work,)).fetchone()[0]
            revision = status("in_progress")
            with patch("hq_work_timer.now",side_effect=[100,1900,2500,4300]):
                transition(self.work,"start",-1,uuid.uuid4().hex)
                with connect() as db:
                    timer = db.execute("SELECT id,revision FROM hq_timer_sessions WHERE work_id=?", (self.work,)).fetchone()
                transition(self.work,"pause",timer["revision"],uuid.uuid4().hex,timer["id"])
                transition(self.work,"resume",timer["revision"]+1,uuid.uuid4().hex,timer["id"])
                transition(self.work,"finish",timer["revision"]+2,uuid.uuid4().hex,timer["id"])
            payload = dict(operation_id=timer["id"],minutes="60",stage="repair")
            measured = append_work_time(self.work,payload,revision,"owner")
            status("completed")
            verified = client.get(url).json
            self.assertEqual(verified["native_direct_saved_timer_candidates"],1)
            self.assertEqual(verified["sample_count"],1)
            self.assertIsNone(verified["median_hours"])
            # A saved session missing its exact ledger entry must not be
            # silently hidden by the forward join. A competing claim on the
            # same entry is also ambiguous even though minutes are unchanged.
            orphan = uuid.uuid4().hex
            with connect() as db:
                db.execute("""INSERT INTO hq_timer_sessions
                    (id,work_id,state,active_seconds,break_seconds,changed_at,
                     revision,entry_id,allowance_minutes)
                    SELECT ?,work_id,state,active_seconds,break_seconds,changed_at,
                           revision,entry_id,allowance_minutes
                    FROM hq_timer_sessions WHERE id=?""", (orphan,timer["id"]))
            self.assertEqual(client.get(url).json["native_direct_saved_timer_candidates"],0)
            with connect() as db:
                db.execute("UPDATE hq_timer_sessions SET entry_id=NULL WHERE id=?", (orphan,))
            self.assertEqual(client.get(url).json["native_direct_saved_timer_candidates"],0)
            with connect() as db:
                db.execute("DELETE FROM hq_timer_sessions WHERE id=?", (orphan,))
            self.assertEqual(client.get(url).json["native_direct_saved_timer_candidates"],1)
            # Orphan events cannot vanish from the replay of the surviving
            # saved entries. No actual production timer is involved.
            orphan_event = uuid.uuid4().hex
            with connect() as db:
                db.execute("""INSERT INTO hq_timer_events
                    (operation_id,session_id,work_id,action,expected_revision,occurred_at,detail)
                    VALUES(?,?,?,'start',-1,50,'')""",
                    (orphan_event,uuid.uuid4().hex,self.work))
            self.assertEqual(client.get(url).json["native_direct_saved_timer_candidates"],0)
            with connect() as db:
                db.execute("DELETE FROM hq_timer_events WHERE operation_id=?", (orphan_event,))
                # An unrelated unknown session must not disappear merely
                # because it has no saved ledger entry.
                unknown = uuid.uuid4().hex
                db.execute("""INSERT INTO hq_timer_sessions
                    (id,work_id,state,active_seconds,break_seconds,changed_at,
                     revision,entry_id,allowance_minutes)
                    VALUES(?,?,'unknown_fixture',0,0,50,0,NULL,NULL)""",
                    (unknown,self.work))
            self.assertEqual(client.get(url).json["native_direct_saved_timer_candidates"],0)
            with connect() as db:
                db.execute("UPDATE hq_timer_sessions SET state='discarded' WHERE id=?", (unknown,))
            self.assertEqual(client.get(url).json["native_direct_saved_timer_candidates"],1)
            with connect() as db:
                db.execute("DELETE FROM hq_timer_sessions WHERE id=?", (unknown,))
            # The saved total and start/finish remain unchanged, but a shifted
            # pause changes measured active vs break time. Do not trust totals alone.
            with connect() as db:
                db.execute("UPDATE hq_timer_events SET occurred_at=1960 WHERE session_id=? AND action='pause'", (timer["id"],))
            self.assertEqual(client.get(url).json["native_direct_saved_timer_candidates"],0)
            with connect() as db:
                db.execute("UPDATE hq_timer_events SET occurred_at=1900 WHERE session_id=? AND action='pause'", (timer["id"],))
                db.execute("UPDATE hq_timer_events SET expected_revision=9 WHERE session_id=? AND action='resume'", (timer["id"],))
            self.assertEqual(client.get(url).json["native_direct_saved_timer_candidates"],0)
            with connect() as db:
                db.execute("UPDATE hq_timer_events SET expected_revision=1 WHERE session_id=? AND action='resume'", (timer["id"],))
            self.assertEqual(client.get(url).json["native_direct_saved_timer_candidates"],1)
            # Duplicate finish evidence is ambiguous, even with a saved entry.
            duplicate = uuid.uuid4().hex
            with connect() as db:
                db.execute("""INSERT INTO hq_timer_events
                    SELECT ?,session_id,work_id,action,expected_revision,occurred_at,detail
                    FROM hq_timer_events WHERE session_id=? AND action='finish'""",(duplicate,timer["id"]))
            self.assertEqual(client.get(url).json["native_direct_saved_timer_candidates"],0)
            with connect() as db:
                db.execute("DELETE FROM hq_timer_events WHERE operation_id=?", (duplicate,))
            revision = status("in_progress")
            manual = append_work_time(self.work,dict(payload,operation_id=uuid.uuid4().hex),revision,"owner")
            status("completed")
            self.assertEqual(client.get(url).json["native_direct_saved_timer_candidates"],0)
            revision = status("in_progress")
            void_work_time(self.work,manual,revision,"owner")
            status("completed")
            self.assertEqual(client.get(url).json["native_direct_saved_timer_candidates"],1)
            revision = status("in_progress")
            void_work_time(self.work,measured,revision,"owner")
            status("completed")
            self.assertEqual(client.get(url).json["native_direct_saved_timer_candidates"],0)
        with connect() as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM hq_work_cost_estimates").fetchone()[0],1)
            db.execute("UPDATE hq_work_cost_estimates SET is_archived=1 WHERE work_id=?", (self.work,))
        self.assertEqual(bodywork_link_review(self.jobs,self.counts,service),0)

    def test_ambiguous_native_join_withholds_focused_and_listing_links(self):
        # Start with an actual reviewed synthetic import; inject competing
        # read-side join rows rather than bypassing production write guards.
        from hq_sheet_job_bridge import _approved, _snapshot
        with _snapshot() as (db, tables):
            original = dict(_approved(db, tables)[0])
        other = "f" * 32
        collisions = (
            [original, original],
            [original, dict(original, work_id=other, sheet_row=6)],
            [original, dict(original, work_id=other, job_ref="J0433")],
            [original, dict(original, job_ref="J0433", sheet_row=6)],
            [original] * 601,
        )
        client = self.owner_client()
        focus = f"/api/hq/work-records/{self.work}/sheet-comparison"
        with (patch("app._google_connection", return_value=("fixture", float("inf"))),
              patch("app.read_job_comparison_source", return_value=(self.jobs, self.counts))):
            for rows in collisions:
                with self.subTest(rows=len(rows), collision=rows[1]["job_ref"]), patch(
                        "hq_sheet_job_bridge._approved", return_value=rows):
                    listing = client.get("/api/hq/sheet-jobs")
                    self.assertEqual(listing.status_code, 200)
                    self.assertEqual(listing.json["jobs"]["J0432"]["native_link"],
                                     {"state": "unverified"})
                    result = client.get(focus)
                    self.assertEqual(result.status_code, 200)
                    self.assertEqual(result.json, {"state": "unverified", "sheet_job": None})
                    self.assertIn("no-store", result.headers["Cache-Control"])
            # Unrelated links must not suppress the exact valid match.
            with patch("hq_sheet_job_bridge._approved", return_value=[
                    original, dict(original, work_id=other, job_ref="J0433", sheet_row=6)]):
                self.assertEqual(client.get(focus).json["state"], "verified")
                self.assertEqual(client.get("/api/hq/sheet-jobs").json["jobs"]["J0432"]["native_link"],
                                 {"state": "verified", "work_id": self.work})

    def test_source_failures_withhold_links_and_leave_job_unchanged(self):
        client = self.owner_client()
        focus = f"/api/hq/work-records/{self.work}/sheet-comparison"
        def records():
            with connect() as db:
                return [tuple(row) for row in db.execute(
                    "SELECT * FROM hq_work_records WHERE id=?", (self.work,))]
        before = records()
        with patch("app._google_connection", return_value=("fixture", float("inf"))), \
             patch("app.read_job_comparison_source") as read:
            read.side_effect = requests.ReadTimeout()
            for route in ["/api/hq/sheet-jobs", focus]:
                response = client.get(route)
                self.assertEqual(response.status_code, 502)
                self.assertEqual(set(response.json), {"error"})
            read.side_effect = None
            for source, state in (((self.jobs, {"J0432":2}), "duplicate"),
                                  ((self.jobs, None), "unverified"),
                                  (({"J0432":dict(self.row, vehicle_label="Other Kia")}, self.counts),
                                   "identity_changed")):
                read.return_value = source
                self.assertEqual(client.get(focus).json, {"state":state, "sheet_job":None})
            read.return_value = self.jobs, self.counts
            with patch("app.enrich_sheet_jobs", side_effect=sqlite3.OperationalError()):
                self.assertEqual(client.get("/api/hq/sheet-jobs").json, {"jobs":self.jobs})
        self.assertEqual(records(), before)

    def test_missing_or_unlinked_work_does_not_contact_google(self):
        client = self.owner_client()
        with connect() as db:
            db.execute("UPDATE hq_historical_j_candidates SET withdrawn_at='2026' WHERE work_id=?", (self.work,))
        with patch("app._google_connection") as connection, patch("app.read_job_comparison_source") as read:
            response = client.get(f"/api/hq/work-records/{self.work}/sheet-comparison")
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.json, {"state":"unlinked","sheet_job":None})
            for value, status in (("J0432", 400), ("f"*32, 404)):
                self.assertEqual(client.get(f"/api/hq/work-records/{value}/sheet-comparison").status_code, status)
            connection.assert_not_called()
            read.assert_not_called()

    def test_jobs_directory_search_reaches_sheet_browser_with_query_preserved(self):
        client = self.owner_client()
        terms = "Kia & trim"
        with patch("app.read_job_comparison_source") as read:
            directory = client.get("/hq/jobs", query_string={"q":terms})
            self.assertEqual(directory.status_code, 200)
            anchor = re.search(r'<a class="jobs-sheets" href="([^"]+)"', directory.get_data(as_text=True))
            self.assertIsNotNone(anchor)
            target = unescape(anchor[1])
            self.assertEqual(parse_qs(urlsplit(target).query), {"page":["jobs"],"source":["sheets"],"sheet_q":[terms]})
            shell = client.get(target)
            self.assertEqual(shell.status_code, 200)
            self.assertIn(b"/static/sheet-job-browser.js", shell.data)
            read.assert_not_called()
