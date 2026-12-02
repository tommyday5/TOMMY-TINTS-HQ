"""Customer identity, group pagination and provenance for the phone jobs directory."""
import os
import tempfile
import unittest
from unittest.mock import patch

from app import app
from customer_request_store import connect
from hq_auth import issue_session
from hq_auth_store import auth_db
from hq_core_records import _schema, search_work_records
from hq_job_directory import job_directory_data


def ident(number):
    return f"{number:032x}"


class JobDirectoryTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        env = patch.dict(os.environ, {
            "HQ_DATA_DIR": tmp.name, "HQ_SESSION_SECRET": "directory-test",
            "GOOGLE_CLIENT_ID": "test", "GOOGLE_CLIENT_SECRET": "test",
            "HQ_ALLOWED_GOOGLE_EMAIL": "owner@example.invalid",
        })
        env.start()
        self.addCleanup(env.stop)
        self.client = app.test_client()
        with connect() as db:
            _schema(db)
            for customer in range(1, 16):
                name = "A Motors" if customer <= 2 else f"Workshop {customer:02}"
                db.execute("INSERT INTO hq_customers VALUES(?,NULL,?,'','','2026-01-01')",
                           (ident(customer), name))
            # Tie timestamps deliberately; ordering must also use immutable job ID.
            for i in range(1, 121):
                customer = 1 if i <= 106 else i - 105
                self.add_job(db, i, customer, "in_progress" if i % 2 == 0 else "completed")
            self.add_job(db, 121, 1, "draft", kind="quote")
            self.add_job(db, 122, 1, "approved", archived=True)
            self.add_job(db, 123, 1, "cancelled")
            db.execute("CREATE TABLE hq_historical_created_work(work_id TEXT UNIQUE, job_ref TEXT UNIQUE, reversed_at TEXT)")
            db.executemany("INSERT INTO hq_historical_created_work VALUES(?,?,?)",
                           [(ident(2), "J4620", None), (ident(3), "J4621", "2026-01-10")])
            db.execute("UPDATE hq_work_records SET notes=? WHERE id IN (?, ?)",
                       ("Historical J4620 in old notes", ident(3), ident(5)))

    def add_job(self, db, number, customer, status, kind="job", archived=False):
        job_id = ident(number)
        db.execute("INSERT INTO hq_vehicles VALUES(?,?,'Ford','Fiesta','','REG ' || ?,'2026-01-01')",
                   (job_id, ident(customer), str(number)))
        db.execute("""INSERT INTO hq_work_records
            (id,source_request_id,customer_id,vehicle_id,kind,service,notes,
             preferred_date,preferred_time,status,created_at)
            VALUES(?,?,?,?,?,'Window tint','','','',?,'2026-01-01')""",
                   (job_id, "HQ-" + job_id, ident(customer), job_id, kind, status))
        if archived:
            db.execute("INSERT INTO hq_work_archive_state VALUES(?,1,'2026-01-02',NULL)", (job_id,))

    def test_groups_count_jobs_before_paging_and_keep_namesakes_separate(self):
        first = job_directory_data()
        second = job_directory_data(page=2)
        self.assertEqual((first["total_groups"], first["total_jobs"]), (15, 121))
        self.assertEqual((len(first["groups"]), len(second["groups"])), (12, 3))
        groups = first["groups"] + second["groups"]
        self.assertEqual([group["key"] for group in groups], [ident(i) for i in range(1, 16)])
        a, b = first["groups"][:2]
        self.assertEqual((a["label"], a["count"], b["label"], b["count"]), ("A Motors", 107, "A Motors", 1))
        self.assertEqual([r["id"] for r in a["preview"]], [ident(123), ident(106)])
        self.assertEqual(b["preview"][0]["id"], ident(107))
        self.assertEqual(b["preview"][0]["registration"], "REG 107")

    def test_drill_shows_every_matching_job_and_vehicle_with_stable_order(self):
        rows = []
        for page in range(1, 6):
            data = job_directory_data(selected=ident(1), page=page)
            self.assertEqual((data["group_label"], data["total_jobs"], data["pages"]),
                             ("A Motors", 107, 5))
            rows.extend(data["jobs"])
        self.assertEqual([row["id"] for row in rows], [ident(123)] + [ident(i) for i in range(106, 0, -1)])
        self.assertEqual({row["customer_id"] for row in rows}, {ident(1)})
        self.assertEqual(len(set(row["registration"] for row in rows)), 107)
        self.assertEqual(job_directory_data(selected=ident(2), q="no matches")["jobs"], [])
        later = job_directory_data(selected=ident(2), page=100)
        self.assertEqual(later["page"], 1)
        self.assertEqual(later["jobs"][0]["id"], ident(107))

    def test_vehicle_identity_groups_repeat_visits_and_disambiguates_registrations(self):
        with connect() as db:
            db.execute("UPDATE hq_work_records SET vehicle_id=? WHERE id IN (?, ?, ?, ?)",
                       (ident(1), ident(3), ident(4), ident(121), ident(122)))
            db.execute("UPDATE hq_vehicles SET registration='SAME REG' WHERE id IN (?, ?, ?)",
                       (ident(1), ident(2), ident(108)))
            # This orphaned work/vehicle relationship must not show another customer's vehicle.
            db.execute("UPDATE hq_work_records SET vehicle_id=? WHERE id=?", (ident(108), ident(5)))
        data = job_directory_data(group_by="vehicle", q="SAMEREG")
        self.assertEqual((data["total_groups"], data["total_jobs"]), (3, 5))
        groups = {g["key"]: g for g in data["groups"]}
        self.assertEqual(groups[ident(1)]["label"], "Ford Fiesta · SAME REG · A Motors")
        self.assertEqual(groups[ident(108)]["label"], "Ford Fiesta · SAME REG · Workshop 03")
        self.assertEqual(groups[ident(1)]["count"], 3)
        self.assertEqual(groups[ident(2)]["count"], 1)
        self.assertEqual([r["id"] for r in groups[ident(1)]["preview"]], [ident(4), ident(3)])
        rows = job_directory_data(group_by="vehicle", selected=ident(1))["jobs"]
        self.assertEqual([r["id"] for r in rows], [ident(4), ident(3), ident(1)])
        with self.assertRaises(LookupError):
            job_directory_data(group_by="vehicle", selected=ident(999))

    def test_shared_search_preserves_j_shaped_names_services_and_plates(self):
        with connect() as db:
            db.execute("UPDATE hq_vehicles SET registration='J9876' WHERE id=?", (ident(6),))
            db.execute("UPDATE hq_customers SET name='J9876 Motors' WHERE id=?", (ident(3),))
            db.execute("UPDATE hq_work_records SET service='J9876 parts' WHERE id=?", (ident(8),))
        for match_all in (False, True):
            rows = search_work_records(query="j9876", match_all_terms=match_all)["records"]
            self.assertEqual({r["id"] for r in rows}, {ident(6), ident(8), ident(108)})

    def test_search_matches_filters_same_record_and_provenance_only(self):
        for q in ("j4620", "Ford J4620", "J4620 A Motors", "HQ-" + ident(2)):
            data = job_directory_data(q=q)
            self.assertEqual((data["total_jobs"], data["groups"][0]["preview"][0]["job_ref"]), (1, "J4620"))
        for q in ("J4621", "J46200", "%", "a' OR 1=1 --"):
            self.assertEqual(job_directory_data(q=q)["total_jobs"], 0)
        self.assertEqual(job_directory_data(q="Fiesta REG107")["groups"][0]["key"], ident(2))
        status_rows = job_directory_data(group_by="status")
        self.assertEqual([g["label"] for g in status_rows["groups"]], ["In progress", "Completed", "Cancelled"])
        self.assertEqual([g["count"] for g in status_rows["groups"]], [60, 60, 1])
        data = job_directory_data(group_by="status", selected="completed", q="A Motors", status="completed")
        self.assertEqual(data["total_jobs"], 54)
        self.assertTrue(all(r["status"] == "completed" for r in data["jobs"]))
        self.assertEqual(job_directory_data(group_by="status", selected="completed", status="draft")["total_jobs"], 0)

    def test_shared_exact_filters_apply_before_count_and_page(self):
        self.assertEqual(search_work_records(kind="job", customer_id=ident(1), exclude_cancelled=True,
                                             limit=1, offset=105)["records"][0]["id"], ident(1))
        self.assertEqual(search_work_records(record_id=ident(2))["records"][0]["job_ref"], "J4620")
        self.assertEqual(search_work_records(customer_id=ident(2), record_id=ident(2))["total"], 0)
        for kwargs in ({"customer_id": "%"}, {"record_id": "bad"}, {"exclude_cancelled": 1}):
            with self.subTest(kwargs=kwargs), self.assertRaises(ValueError):
                search_work_records(**kwargs)

    def sign_in(self):
        with self.client.session_transaction() as session, auth_db() as db:
            session.update(hq_sid=issue_session(db, "directory-owner"), csrf="test")

    def test_http_access_invalid_params_and_navigation(self):
        self.assertEqual(self.client.get("/hq/jobs").status_code, 302)
        self.sign_in()
        for query in ({"selected": "bad"}, {"group_by": "name"}, {"page": "-1"},
                      {"page": "1e3"}, {"from_page": "0"}, {"q": "x" * 81},
                      {"status": "paid"}, {"group_by": "status", "selected": "unknown"}):
            with self.subTest(query=query):
                self.assertEqual(self.client.get("/hq/jobs", query_string=query).status_code, 400)
        self.assertEqual(self.client.get("/hq/jobs", query_string={"selected": ident(888)}).status_code, 404)
        self.assertEqual(self.client.post("/hq/jobs").status_code, 405)
        from flask import template_rendered
        contexts = []
        def capture(sender, template, context, **extra):
            contexts.append(context)
        with template_rendered.connected_to(capture, app):
            response = self.client.get("/hq/jobs?page=2")
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.headers["Cache-Control"], "no-store")
            self.assertEqual(response.headers["Referrer-Policy"], "no-referrer")
            group = contexts[-1]["groups"][0]
            self.assertEqual(self.client.get(group["url"]).status_code, 200)
            self.assertEqual(contexts[-1]["selected"], group["key"])
            self.client.get(contexts[-1]["back_url"])
            self.assertEqual(contexts[-1]["page"], 2)
            self.client.get("/hq/jobs", query_string={"q": "A Motors", "status": "completed"})
            self.client.get(contexts[-1]["groups"][0]["url"])
            self.client.get(contexts[-1]["next_url"])
            self.assertEqual((contexts[-1]["page"], contexts[-1]["q"], contexts[-1]["status_filter"]),
                             (2, "A Motors", "completed"))


    def test_private_assistant_reads_the_same_job_cards(self):
        from assistant_memory import history
        endpoint = "/api/hq/assistant/chat"
        def ask(prompt):
            return self.client.post(endpoint, json={"message": prompt}, headers={"X-HQ-CSRF": "csrf"})
        with patch("app.openai_chat") as provider, patch("hq_assistant_local.storage_ready", return_value=True):
            self.assertEqual(ask("Show me the Ford jobs").status_code, 302)
            with self.client.session_transaction() as session, auth_db() as db:
                session.update(hq_sid=issue_session(db, "owner"), csrf="csrf", google_sub="owner")
            self.assertIn("108 matching HQ job cards", ask("Show me jobs for A Motors").get_json()["reply"])
            reply = ask("Pull up J4620").get_json()["reply"]
            self.assertIn("REG 2 · Window tint", reply)
            self.assertIn("Saved labour time: not recorded", reply)
            self.assertIn("Recorded materials cost: not recorded", reply)
            self.assertIn("REG 2", ask("How many hours did it take?").get_json()["reply"])
            self.assertIn("No matching", ask("Pull up the Kia job card").get_json()["reply"])
            self.assertEqual(history(provider_visible_only=True), [])
            provider.assert_not_called()


if __name__ == "__main__":
    unittest.main()
