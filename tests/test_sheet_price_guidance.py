import unittest
from unittest.mock import patch

from hq_price_guidance import classify_price_offer, quick_quote_guidance
from hq_sheets_live import RANGES, SPREADSHEET_ID, read_workbook_with_access_token


class PriceGuidanceTests(unittest.TestCase):
    def test_exact_thresholds_and_incomplete_basis(self):
        bands = (15000, 17000, 18000)
        for offer, expected in [(None, "no_offer"), (0, "below_minimum"), (14999, "below_minimum"),
                                (15000, "below_recommended"), (16999, "below_recommended"),
                                (17000, "on_target"), (18000, "on_target"), (18001, "above_premium")]:
            with self.subTest(offer=offer):
                data = classify_price_offer(offer, *bands)
                self.assertEqual(data["state"], expected)
        self.assertEqual(classify_price_offer(18001, *bands)["over_premium_pence"], 1)
        self.assertEqual(classify_price_offer(14999, *bands)["to_minimum_pence"], 1)
        self.assertEqual(classify_price_offer(16000, *bands)["to_recommended_pence"], 1000)
        self.assertEqual(classify_price_offer(15000, 15000)["state"], "meets_minimum")
        for minimum, recommended, premium in [(0, 200, 300), (None, 200, 300), (100, 90, 200), (100, None, 120)]:
            self.assertEqual(classify_price_offer(None, minimum, recommended, premium)["state"], "insufficient_basis")

    def test_provider_one_get_live_tint_specific_rate_five_pound_rounding_and_overrides(self):
        settings_rows = [["Setting","Value"], ["Retail Labour Rate",85], ["Trader Labour Rate",70], ["Default Consumables %",.02]]
        special_rows = [["Tint Retail Labour Rate £", 70], ["Tint Trader Labour Rate £", 65], ["Service Uplift Strength", .25],
                        ["Retail Premium Uplift", .10], ["Trader Premium Uplift", .08]]
        library_rows = [["Service", "Default Hours", "Material £", "Consumables £", "Retail Mult.", "Trader Mult."],
                        ["Window Tint demo", 2, 20, 0, 1.4, 1.2]]
        service = "Window Tint demo"
        ranges = [{"range": name, "values": rows} for name, rows in [
            (RANGES["settings"], settings_rows), (RANGES["library"], library_rows), ("'Settings'!E26:F30", special_rows)]]
        with patch("hq_sheets_live.requests.get") as get:
            get.return_value.json.return_value = {"spreadsheetId":SPREADSHEET_ID, "valueRanges":ranges}
            book = read_workbook_with_access_token("fixture", include_price_guidance=True)
            get.assert_called_once()
            self.assertFalse(any("Jobs" in str(param) for param in get.call_args.kwargs["params"]))
        data = dict(service=service, tier="trade", quoted_price="165")
        result = quick_quote_guidance(data, {}, book)
        # 2×65 + 20 + max(0, 2×85×.02) = 153.40 → 155; 155×1.05 →165; 165×1.08 →180.
        self.assertEqual([result[k] for k in ("minimum_pence","recommended_pence","premium_pence","state","hourly_rate_pence")],
                         [15500,16500,18000,"on_target",6500])
        self.assertEqual(result["source"], "quick_quote_sheet")
        overridden = quick_quote_guidance(dict(data, use_job_figures=True, hours="2", materials="0", consumables="0", overhead="0"), {}, book)
        self.assertEqual([overridden[k] for k in ("source", "minimum_pence", "recommended_pence", "premium_pence")],
                         ["adjusted_service_estimate", 13000, 14000, 15500])
        del book["price_settings"]["uplift_strength"]
        missing = quick_quote_guidance(data, {}, book)
        self.assertEqual((missing["state"], missing["minimum_pence"], missing["recommended_pence"]), ("meets_minimum", 15500, None))

    def test_manual_guidance_uses_supplied_scenario_and_has_no_premium_or_market_ceiling(self):
        data = dict(tier="retail", hours="2", materials="10", consumables="2", overhead="5", quoted_price="300")
        guided = quick_quote_guidance(data, {"cost_based_target":"187.00"})
        self.assertEqual((guided["source"], guided["state"], guided["minimum_pence"], guided["premium_pence"]),
                         ("manual_estimate", "meets_minimum", 18700, None))
        del data["materials"]
        self.assertEqual(quick_quote_guidance(data, {"cost_based_target":"177"})["state"], "insufficient_basis")
