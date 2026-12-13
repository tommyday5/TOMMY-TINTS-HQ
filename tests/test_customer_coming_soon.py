from html.parser import HTMLParser
import unittest
from unittest.mock import patch

from app import app
from customer_request_store import SERVICES, create_request

TITLE = "Dashcams & Ghost Immobilisers"


class UpcomingCard(HTMLParser):
    def __init__(self):
        super().__init__()
        self.inside = False
        self.elements = []
        self.copy = []

    def handle_starttag(self, tag, attrs):
        if tag == "aside" and dict(attrs).get("aria-labelledby") == "upcoming-dashcam-ghost":
            self.inside = True
        if self.inside:
            self.elements.append((tag, dict(attrs)))

    def handle_endtag(self, tag):
        if tag == "aside" and self.inside:
            self.inside = False

    def handle_data(self, content):
        if self.inside:
            self.copy.append(content)


class ComingSoonTests(unittest.TestCase):
    def test_public_card_is_display_only(self):
        with app.test_client() as client:
            page = client.get("/book", follow_redirects=True)
            self.assertEqual(page.status_code, 200)
            html = page.get_data(as_text=True)
            page.close()
            card = UpcomingCard()
            card.feed(html)
        copy = " ".join(card.copy)
        for part in (TITLE, "Coming soon", "external specialist", "Not available to book yet"):
            self.assertIn(part, copy)
        for tag, attrs in card.elements:
            self.assertNotIn(tag, ("a", "button", "form", "input", "select"))
            self.assertTrue({"href", "tabindex", "data-service", "data-action"}.isdisjoint(attrs))
        self.assertIn('id="begin"', html)
        self.assertIn('id="quote"', html)

    def test_coming_soon_does_not_enter_request_catalogue(self):
        self.assertNotIn(TITLE, SERVICES)
        self.assertIn("Window Tinting", SERVICES)
        with patch("customer_request_store.connect") as database:
            for kind in ("booking", "quote"):
                with self.subTest(kind=kind):
                    with self.assertRaisesRegex(ValueError, "Invalid request type or service"):
                        create_request({"kind": kind, "service": TITLE}, "test-only")
            database.assert_not_called()
