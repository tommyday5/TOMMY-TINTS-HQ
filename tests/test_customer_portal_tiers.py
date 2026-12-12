import sqlite3
import unittest
from pathlib import Path
from unittest.mock import patch

from jinja2 import Environment, FileSystemLoader

from hq_service_quotes import customer_quote_tier, visible_service_prices


class CustomerPortalTierTests(unittest.TestCase):
    def test_public_and_unreviewed_accounts_are_retail(self):
        self.assertEqual(customer_quote_tier(None), "retail")
        with patch("hq_customer_account_types.account_status",
                   return_value={"tier": "trade", "basis": "unreviewed", "reviewed": False}):
            self.assertEqual(customer_quote_tier("synthetic-retail"), "retail")

    def test_only_owner_reviewed_classifications_change_the_tier(self):
        with patch("hq_customer_account_types.account_status",
                   return_value={"tier": "trade", "basis": "trade_evidence_reviewed", "reviewed": True}):
            self.assertEqual(customer_quote_tier("synthetic-trade"), "trade")
        with patch("hq_customer_account_types.account_status",
                   return_value={"tier": "trade", "basis": "owner_review", "reviewed": True}):
            self.assertEqual(customer_quote_tier("synthetic-retail"), "retail")

    def test_only_the_allowed_price_crosses_the_template_boundary(self):
        db = sqlite3.connect(":memory:")
        self.addCleanup(db.close)
        db.row_factory = sqlite3.Row
        db.executescript("""
            CREATE TABLE hq_service_prices (service TEXT, published INTEGER,
                retail_pence INTEGER, trade_pence INTEGER, maintenance_pence INTEGER);
            INSERT INTO hq_service_prices VALUES ('Tint',1,12000,8000,9000);
            INSERT INTO hq_service_prices VALUES ('Paint',1,35000,NULL,NULL);
            INSERT INTO hq_service_prices VALUES ('Private',0,100,200,300);
        """)
        with patch("hq_service_quotes._db", return_value=db):
            for tier, expected in (("retail", 12000), ("trade", 8000), ("maintenance", 9000)):
                prices = {r["service"]: r for r in visible_service_prices(tier)}
                self.assertEqual(prices["Tint"], {"service": "Tint", "customer_price_pence": expected})
                self.assertNotIn("Private", prices)
            self.assertIsNone(visible_service_prices("trade")[0]["customer_price_pence"])

    def test_customer_forms_have_no_pricing_tier_selector(self):
        env = Environment(loader=FileSystemLoader(str(Path(__file__).resolve().parents[1] / "templates")))
        for path in ("customer_services.html", "customer_combined_basket.html"):
            with self.subTest(path=path):
                rendered = env.get_template(path).render(
                    customer_active=True, vehicles=[{"id": "test"}],
                    products=[], services=[{"service": "Tint", "customer_price_pence": 12000}],
                    show_retail_products=True, operation_id="test", csrf="test",
                )
                self.assertNotIn('name="requested_tier"', rendered)
                self.assertNotIn("Trade", rendered)
                self.assertIn("120.00", rendered)
