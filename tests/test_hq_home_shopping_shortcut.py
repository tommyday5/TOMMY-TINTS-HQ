import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from app import app
from hq_auth import issue_session
from hq_auth_store import auth_db


class ShoppingShortcutTests(unittest.TestCase):
    path = "/hq/workshop-stock/shopping"

    def test_home_card_opens_existing_owner_shopping_list(self):
        with TemporaryDirectory(dir=Path(__file__).resolve().parents[1]) as data, patch.dict(
            os.environ, HQ_DATA_DIR=data, HQ_SESSION_SECRET="synthetic",
            GOOGLE_CLIENT_ID="test", GOOGLE_CLIENT_SECRET="test",
            HQ_ALLOWED_GOOGLE_EMAIL="owner@example.invalid",
        ):
            visitor = app.test_client()
            self.assertNotIn(self.path, visitor.get("/").get_data(as_text=True))
            blocked = visitor.get(self.path)
            self.assertEqual(blocked.status_code, 302)
            self.assertEqual(blocked.headers["Location"], "/")

            owner = app.test_client()
            with owner.session_transaction() as session, auth_db() as db:
                session.update(hq_sid=issue_session(db, "fixture-owner"),
                               csrf="fixture-token", google_sub="fixture-owner")
            home = owner.get("/")
            self.assertEqual(home.status_code, 200)
            overview = home.get_data(as_text=True).split('<section id="overview"', 1)[1].split("</section>", 1)[0]
            self.assertIn(f'class="card metric hq-shopping-shortcut" href="{self.path}"', overview)
            self.assertIn("Shopping list", overview)
            listing = owner.get(self.path)
            self.assertEqual(listing.status_code, 200)
            self.assertIn("no-store", listing.headers["Cache-Control"])
            self.assertIn("Workshop shopping list", listing.get_data(as_text=True))
            self.assertIn(f'{self.path}?view=flag', listing.get_data(as_text=True))
