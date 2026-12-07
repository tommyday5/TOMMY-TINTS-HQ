import copy
import unittest

from hq_price_guidance import private_bodywork_price_range, quick_quote_guidance


class PrivateBodyworkPriceRangeTests(unittest.TestCase):
    def setUp(self):
        self.workbook = {
            "services": {"Synthetic panel repair": {"guidance_inputs": {
                "hours": "10", "materials": "200", "consumables": "99",
                "retail_multiplier": "1.2", "trade_multiplier": "1.1",
            }}},
            "price_settings": {
                "retail_rate": "85", "trade_rate": "70", "consumable_fraction": "0.1",
                "uplift_strength": "1", "retail_premium": "0.1", "trade_premium": "0.1",
            },
        }

    def estimate(self, **changes):
        fields = dict(workbook=self.workbook, service="Synthetic panel repair",
                      tier="trade", scope="panel", complete=True,
                      hours_bounds=("2", "3"), replacement_material_pence=(3051, 3451),
                      consumables="10", overhead="5")
        fields.update(changes)
        return private_bodywork_price_range(**fields)

    def test_matches_existing_custom_guidance_at_both_ends_without_double_charge(self):
        original = copy.deepcopy(self.workbook)
        result = self.estimate()
        self.assertEqual(result["minimum_pence"], [19000, 26000])
        self.assertEqual(result["hourly_rate_pence"], 7000)
        for i, (hours, materials) in enumerate((("2", "30.51"), ("3", "34.51"))):
            expected = quick_quote_guidance(
                dict(service="Synthetic panel repair", tier="trade", use_job_figures=True,
                     hours=hours, materials=materials, consumables="10", overhead="5"),
                {}, workbook=self.workbook)
            for key in ("minimum_pence", "recommended_pence", "premium_pence"):
                self.assertEqual(result[key][i], expected[key])
        self.assertEqual(self.workbook, original)
        self.assertEqual(result["vat_basis"], "unverified")
        self.assertFalse(result["offer_comparison_available"])
        self.assertTrue(result["requires_owner_approval"])
        self.assertTrue(result["estimate_subject_to_inspection"])

    def test_uses_selected_live_tier_and_keeps_missing_optional_bands_unknown(self):
        self.assertEqual(self.estimate(tier="retail")["minimum_pence"], [22000, 30500])
        self.workbook["price_settings"]["trade_rate"] = "72"
        self.assertEqual(self.estimate()["hourly_rate_pence"], 7200)
        del self.workbook["price_settings"]["uplift_strength"]
        result = self.estimate()
        self.assertIsNone(result["recommended_pence"])
        self.assertIsNone(result["premium_pence"])
        self.assertIsNotNone(result["minimum_pence"])
        del self.workbook["price_settings"]["trade_rate"]
        with self.assertRaisesRegex(ValueError, "rate or minimum"):
            self.estimate()

    def test_missing_scope_or_costs_never_become_zero(self):
        for changes in (
            {"complete": False}, {"complete": 1}, {"scope": "check"},
            {"service": "Missing"}, {"tier": "maintenance"},
            {"hours_bounds": ("", "3")}, {"hours_bounds": ("3", "2")},
            {"hours_bounds": ("2.001", "3")}, {"hours_bounds": ("0", "0")},
            {"hours_bounds": ("0", "501")}, {"replacement_material_pence": (None, 3451)},
            {"replacement_material_pence": (3451, 3051)}, {"replacement_material_pence": (True, 3451)},
            {"consumables": ""}, {"overhead": None}, {"overhead": "-1"},
        ):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                self.estimate(**changes)
        self.assertEqual(self.estimate(consumables="0", overhead="0",
                                       replacement_material_pence=(0, 0))["minimum_pence"], [14000, 21000])


if __name__ == "__main__":
    unittest.main()
