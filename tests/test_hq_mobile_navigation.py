import os
import tempfile
import unittest
from html.parser import HTMLParser
from unittest.mock import patch

from app import app
from hq_auth import issue_session
from hq_auth_store import auth_db


class Page(HTMLParser):
    def __init__(self, response):
        super().__init__()
        self.ids = []
        self.sections = {}
        self.primary = {}
        self.links = []
        self.feed(response.get_data(as_text=True))

    def handle_starttag(self, tag, attributes):
        values = dict(attributes)
        if values.get("id"):
            self.ids.append(values["id"])
        if tag == "section" and values.get("id"):
            self.sections[values["id"]] = values.get("class", "").split()
        if "data-hq-section" in values:
            self.primary[values["data-hq-section"]] = values
        if tag == "a":
            self.links.append(values.get("href"))


class MobileNavigationTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        config = patch.dict(os.environ, HQ_DATA_DIR=directory.name, HQ_SESSION_SECRET="test",
                            GOOGLE_CLIENT_ID="test", GOOGLE_CLIENT_SECRET="test",
                            HQ_ALLOWED_GOOGLE_EMAIL="owner@example.invalid")
        config.start()
        self.addCleanup(config.stop)
        self.client = app.test_client()

    def sign_in(self):
        with self.client.session_transaction() as session, auth_db() as db:
            session.update(hq_sid=issue_session(db, "owner"), google_sub="owner", csrf="test")

    def test_authenticated_shell_and_more_links_work_without_script(self):
        self.assertFalse(Page(self.client.get("/")).primary)
        self.sign_in()
        for pane in ("overview", "jobs", "calculator", "materials", "maintenance",
                     "customer-requests", "settings", "assistant", "integrations"):
            with self.subTest(pane=pane):
                page = Page(self.client.get("/", query_string={"page": pane}))
                self.assertEqual([key for key, classes in page.sections.items()
                                  if "page" in classes and "hidden" not in classes], [pane])
                self.assertEqual(len(page.ids), len(set(page.ids)))
                active = {"overview": "home", "jobs": "jobs"}.get(pane, "more")
                self.assertEqual(page.primary[active]["aria-current"], "page")
                self.assertIn("/?page=settings", page.links)
                self.assertIn("/hq/service-enquiries", page.links)
                self.assertIn("/hq/services", page.links)
                self.assertIn("/hq/cost-library", page.links)

    def test_primary_destinations_and_sections(self):
        self.sign_in()
        destinations = {"home": "/", "jobs": "/hq/jobs", "timer": "/hq/timer", "money": "/hq/finance/visual"}
        for section, endpoint in [("home", "/"), ("timer", "/hq/timer"), ("jobs", "/hq/jobs"),
                                  ("money", "/hq/finance/visual"), ("money", "/hq/finance/spending-reader"),
                                  ("jobs", "/hq/jobs/breakdown"), ("more", "/hq/customers")]:
            with self.subTest(endpoint=endpoint):
                response = self.client.get(endpoint)
                self.assertEqual(response.status_code, 200)
                page = Page(response)
                self.assertEqual({name: tab.get("href") for name, tab in page.primary.items()
                                  if name != "more"}, destinations)
                self.assertEqual([name for name, tab in page.primary.items()
                                  if tab.get("aria-current") == "page"], [section])
