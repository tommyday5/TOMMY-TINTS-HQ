"""Regression checks: internal HQ job cards must search all pages, owner only."""
import os
import tempfile
import unittest
from unittest.mock import patch

from app import app
from customer_request_store import create_request, create_review_draft
from hq_auth import issue_session
from hq_auth_store import auth_db
from hq_core_records import create_internal_work_record, create_test_job


class JobCardPaginationTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        env=patch.dict(os.environ,{
            "HQ_DATA_DIR":tmp.name, "HQ_SESSION_SECRET":"job-card-tests",
            "GOOGLE_CLIENT_ID":"test", "GOOGLE_CLIENT_SECRET":"test",
            "HQ_ALLOWED_GOOGLE_EMAIL":"owner@example.invalid",
        })
        env.start()
        self.addCleanup(env.stop)
        self.client=app.test_client()

    def sign_in(self):
        with self.client.session_transaction() as session, auth_db() as db:
            session.update(hq_sid=issue_session(db,"test-owner"),csrf="test")

    def test_job_card_ui_uses_owner_only_filtered_paginated_search(self):
        self.assertEqual(self.client.get("/api/hq/work-records/search").status_code,302)
        self.sign_in()
        html=self.client.get("/").get_data(as_text=True)
        for field in ('id="jobCardSearch"','id="jobCardFilter"',
                      'id="jobCardPrev"','id="jobCardNext"','id="hqJobCards"'):
            self.assertIn(field,html)
        self.assertIn('kind:"job"',html)
        self.assertIn('jobCardLimit=25',html)
        self.assertIn('"/api/hq/work-records/search?"+filters',html)
        self.assertNotIn('const {records}=await assistantTaskApi("/api/hq/work-records")',html)
        self.assertIn('expected_revision:job.revision',html)

    def test_open_one_job_uses_exact_id_and_keeps_all_other_jobs_out(self):
        selected = create_test_job()
        create_test_job()
        self.sign_in()
        url = "/api/hq/work-records/search"
        result = self.client.get(url, query_string={"kind": "job", "record_id": selected})
        self.assertEqual(result.status_code, 200)
        self.assertEqual([row["id"] for row in result.json["records"]], [selected])
        for malformed in ("", selected[:8], selected + "%"):
            self.assertEqual(self.client.get(url, query_string={"record_id": malformed}).status_code, 400)
        missing = self.client.get(url, query_string={"kind": "job", "record_id": "f"*32})
        self.assertEqual(missing.json["records"], [])

    def test_focused_card_returns_to_its_original_filtered_group(self):
        from flask import url_for
        from html import escape
        from urllib.parse import urlencode

        job = create_test_job()
        self.sign_in()
        record = self.client.get("/api/hq/work-records/search", query_string={"record_id": job}).json["records"][0]
        group = "/hq/jobs?" + urlencode({"group_by": "customer", "q": "TEST-ONLY",
                                          "selected": record["customer_id"], "from_page": "1"})
        directory = self.client.get(group)
        with app.test_request_context():
            card = url_for("home", page="jobs", job_id=job, return_to=group)
        self.assertIn(escape(card), directory.get_data(as_text=True))
        page = self.client.get(card).get_data(as_text=True)
        self.assertIn('href="' + escape(group) + '">‹ Back to job group', page)
        bad = self.client.get("/", query_string={"page": "jobs", "job_id": job,
                                                  "return_to": "https://example.invalid"}).get_data(as_text=True)
        self.assertIn('href="/hq/jobs">‹ Back to grouped jobs', bad)

    def test_job_cards_can_page_past_100_and_exclude_quotes(self):
        for _ in range(27):
            create_test_job()
        quote_request=create_request({
            "kind":"quote","name":"Quote Only","email":"quote@example.invalid",
            "phone":"07123456789","service":"Wheel Refurbishment",
            "make":"Ford","model":"Fiesta","year":"2019",
            "registration":"AB19 XYZ","date":"","time":"",
            "notes":"","privacy_acknowledged":True,
        },"quote-fingerprint")
        create_review_draft(quote_request,"quote")
        create_internal_work_record(quote_request)
        self.sign_in()
        first=self.client.get("/api/hq/work-records/search",query_string={
            "kind":"job","limit":"25","offset":"0"})
        second=self.client.get("/api/hq/work-records/search",query_string={
            "kind":"job","limit":"25","offset":"25"})
        self.assertEqual(first.status_code,200)
        self.assertEqual(second.status_code,200)
        self.assertEqual((first.json["total"],len(first.json["records"]),first.json["has_more"]),(27,25,True))
        self.assertEqual((second.json["total"],len(second.json["records"]),second.json["has_more"]),(27,2,False))
        self.assertEqual({r["id"] for r in first.json["records"]}.intersection(
            {r["id"] for r in second.json["records"]}),set())
        self.assertTrue(all(row["kind"]=="job" for row in first.json["records"]+second.json["records"]))
        searched=self.client.get("/api/hq/work-records/search",query_string={
            "kind":"job","q":"TEST-ONLY","status":"draft"})
        self.assertEqual(searched.json["total"],27)

if __name__=="__main__":
    unittest.main()
