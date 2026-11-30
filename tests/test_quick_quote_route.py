import os
import tempfile
import time
import unittest
from unittest.mock import patch

from app import app
from hq_auth import issue_session
from hq_auth_store import auth_db
from hq_sheets_live import RANGES, SPREADSHEET_ID


class QuickQuoteRouteTests(unittest.TestCase):
    def setUp(self):
        directory = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.dict(os.environ, {
            "HQ_DATA_DIR": directory, "HQ_SESSION_SECRET": "qa-service-estimate",
            "GOOGLE_CLIENT_ID": "synthetic", "GOOGLE_CLIENT_SECRET": "synthetic",
            "HQ_ALLOWED_GOOGLE_EMAIL": "owner@example.invalid",
        }))
        self.client = app.test_client()
        with self.client.session_transaction() as session, auth_db() as db:
            session.update(hq_sid=issue_session(db, "quote-owner"), google_sub="quote-owner", csrf="qa-csrf")
        self.enterContext(patch("app._google_connection", return_value=("fixture", time.time() + 300)))
        self.sheet = self.enterContext(patch("hq_sheets_live.requests.get"))
        self.settings = [["Setting", "Value"], ["Retail Labour Rate", 85], ["Trader Labour Rate", 70],
                         ["Default Consumables %", .02]]
        self.special = [["Tint Retail Labour Rate £", 62.555], ["Tint Trader Labour Rate £", 65],
                        ["Service Uplift Strength", .25], ["Retail Premium Uplift", .10], ["Trader Premium Uplift", .08]]
        self.library = [["Service", "Default Hours", "Material £", "Consumables £", "Retail Mult.", "Trader Mult.", "Pricing Method"],
                        ["Window Tint demo", 2, 20, 0, 1.4, 1.2, "Time"], ["Paint prep demo", 2, 20, 0, 1.4, 1.2, "Time"]]

    def post(self, **data):
        ranges = [(RANGES["settings"], self.settings), (RANGES["library"], self.library), ("'Settings'!E26:F30", self.special)]
        self.sheet.return_value.json.return_value = {"spreadsheetId": SPREADSHEET_ID,
                                                     "valueRanges": [{"range": key, "values": rows} for key, rows in ranges]}
        self.sheet.reset_mock()
        return self.client.post("/api/quote/estimate", json={"tier": "trade", "service": "Window Tint demo", "quoted_price": 165, **data})

    def estimate(self, **data):
        response = self.post(**data)
        self.assertEqual(response.status_code, 200, response.get_data(as_text=True))
        self.sheet.assert_called_once()
        return response.get_json()

    def test_confirmed_service_rate_drives_breakdown_and_band(self):
        for service, tier, rate, allowance, target, difference, minimum in [
                ("Window Tint demo", "trade", "65", "130.00", "150.00", "15.00", 15500),
                ("Window Tint demo", "retail", "62.555", "125.11", "145.11", "19.89", 15000),
                ("Paint prep demo", "retail", "85", "170.00", "190.00", "-25.00", 19500),
                ("Paint prep demo", "trade", "70", "140.00", "160.00", "5.00", 16500)]:
            with self.subTest(service=service, tier=tier):
                result = self.estimate(service=service, tier=tier, hours=99, materials=99, consumables=99)
                self.assertEqual([result[k] for k in ("labour_rate", "labour_allowance", "cost_based_target", "difference_to_target")],
                                 [rate, allowance, target, difference])
                self.assertEqual(result["pricing_guidance"]["hourly_rate"], rate)
                self.assertEqual(result["pricing_guidance"]["minimum_pence"], minimum)
        result = self.estimate(use_job_figures=True, hours=3, materials=5, consumables=2, overhead=4)
        self.assertEqual([result[k] for k in ("labour_hours", "labour_rate", "labour_allowance", "cost_based_target", "difference_to_target")],
                         ["3", "65", "195.00", "206.00", "-41.00"])
        self.assertEqual(result["pricing_guidance"]["minimum_pence"], 21000)

    def test_missing_service_figures_remain_unknown_and_do_not_use_the_general_rate(self):
        self.special[1][1] = ""
        result = self.estimate()
        for field in ("labour_rate", "labour_allowance", "cost_based_target", "difference_to_target"):
            self.assertIsNone(result[field], field)
        self.assertEqual(result["materials"], "20")
        self.assertIsNone(result["pricing_guidance"]["minimum_pence"])
        self.assertEqual(self.estimate(service="Paint prep demo")["labour_rate"], "70")
        self.special[1][1] = 65
        self.library[1][2] = ""
        result = self.estimate()
        self.assertEqual(result["labour_allowance"], "130.00")
        for field in ("materials", "cost_based_target", "difference_to_target"):
            self.assertIsNone(result[field], field)
        result = self.estimate(use_job_figures=True, hours=2, materials=0, consumables=0)
        self.assertEqual([result["materials"], result["cost_based_target"], result["difference_to_target"]], ["0", "130.00", "35.00"])
        self.assertEqual(result["pricing_guidance"]["minimum_pence"], 13000)
        for invalid in ({"hours": 2, "materials": 0}, {"hours": "", "materials": 0, "consumables": 0}):
            self.assertEqual(self.post(use_job_figures=True, **invalid).status_code, 400)
            self.sheet.assert_not_called()
