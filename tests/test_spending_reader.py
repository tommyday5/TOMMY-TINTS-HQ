import json
import unittest

from hq_spending_reader import build_spending_report


def entry(day, name, pence, category="Bills", kind="Card payment", **extra):
    return dict(day=day, name=name, pence=pence, category=category, kind=kind, **extra)


def november(rows):
    return build_spending_report(rows, "2026-11-01", "2026-11-30")


class SpendingReaderTests(unittest.TestCase):
    def test_bills_show_payees_reconciled_gross_amounts_and_actual_evidence(self):
        rows = [
            entry("2026-11-05", "Utility A", -1010, "General", legacy_category="Bills", bill_detail="Water"),
            entry("2026-11-07", "  utility   A ", -1050, bill_detail="Water"),
            entry("2026-11-05", "Utility B", -100, bill_detail="Water"),
            entry("2026-11-06", "Utility B", -500),
            entry("2026-11-08", "Supplier", -7200, category="Repayments", kind="Faster payment"),
            entry("2026-11-30", "Separate credit", 8900),
            entry("2026-11-02", "Pot", -8000, kind="Pot transfer"),
            entry("2026-11-02", "Pot", 8000, kind="Pot transfer"),
            entry("2026-12-01", "Utility A", -999),
        ]
        report = november(rows)
        self.assertEqual(report["total_pence"], 9860)
        self.assertEqual(report["count"], 5)
        self.assertEqual(report["excluded"], dict(credit_count=1, credit_pence=8900, pot_count=2))
        bills = next(group for group in report["categories"] if group["name"] == "Bills")
        self.assertEqual((bills["pence"], bills["count"]), (2660, 4))
        water, other = bills["payees"]
        self.assertEqual((water["pence"], water["count"], water["bill_detail"]), (2060, 2, "Water"))
        self.assertIsNone(other["bill_detail"])
        self.assertEqual(water["transactions"][0], dict(day="2026-11-07", pence=1050, kind="Card payment"))
        self.assertEqual(report["review_items"], [])
        self.assertEqual(november(reversed(rows)), report)

    def test_monthly_observation_survives_category_changes_without_guessing_contracts(self):
        rows = []
        for month, category in [("09", "Vehicle"), ("10", "General"), ("11", "Bills")]:
            rows.append(entry(f"2026-{month}-04", "Authority", -900, category, kind="Direct Debit"))
        rows.extend([entry("2026-11-13", "Supplier", -260), entry("2026-11-13", "Supplier", -140),
                     entry("2026-10-13", "Supplier", -340), entry("2026-12-13", "Supplier", -140)])
        groups = november(rows)["categories"]
        authority, supplier = groups[0]["payees"]
        self.assertEqual(authority["months_seen"], 3)
        self.assertIn("One equal debit", authority["pattern"])
        self.assertEqual(supplier["months_seen"], 2)
        self.assertIn("2 of the last three", supplier["pattern"])
        self.assertIsNone(supplier["review"])

    def test_comparison_handles_previous_month_partial_and_incomplete_feed(self):
        rows = [entry("2026-10-01", "Imported start", 10), entry("2026-10-31", "A", -100),
                entry("2026-10-07", "B", -300), entry("2026-11-05", "B", -250),
                entry("2026-11-06", "C", -150), entry("2026-11-30", "Imported end", 20)]
        report = november(rows)
        self.assertEqual(report["comparison"], dict(start="2026-10-01", end="2026-10-31", available=True))
        self.assertEqual(report["previous_pence"], 400)
        self.assertEqual(report["categories"][0]["delta_pence"], 0)
        self.assertEqual([p["delta_pence"] for p in report["categories"][0]["payees"]], [-50, 150])
        partial = build_spending_report(rows, "2026-11-01", "2026-11-10")
        self.assertEqual(partial["comparison"]["end"], "2026-10-10")
        self.assertEqual(partial["previous_pence"], 300)
        rolling = build_spending_report(rows, "2026-11-03", "2026-11-10")
        self.assertEqual(rolling["comparison"], dict(start="2026-10-26", end="2026-11-02", available=True))
        gap = [entry("2026-09-30", "Earlier", 10), entry("2026-11-12", "A", -150),
               entry("2026-11-30", "Later", 20)]
        self.assertFalse(november(gap)["comparison"]["available"])
        for missing_edge in (rows[1:], rows[:-1]):
            insufficient = november(missing_edge)
            self.assertFalse(insufficient["comparison"]["available"])
            self.assertIsNone(insufficient["categories"][0]["previous_pence"])
            self.assertIsNone(insufficient["categories"][0]["payees"][0]["delta_pence"])

    def test_credits_are_separate_without_duplicate_allocations_across_categories(self):
        rows = [entry("2026-11-01", "A", -500, "Software"), entry("2026-11-02", "A", -700, "Bills"),
                entry("2026-11-05", "A", 200, "Bills"), entry("2026-11-07", "A", 250, "Income"),
                entry("2026-11-08", "B", -900, "General"), entry("2026-11-09", "B", 900, "Income")]
        report = november(rows)
        groups = {r["name"]: r for r in report["categories"]}
        self.assertEqual(report["total_pence"], 2100)
        self.assertEqual(report["excluded"]["credit_pence"], 1350)
        self.assertEqual(groups["Software"]["payees"][0]["related_credit_pence"], 0)
        self.assertEqual(groups["Bills"]["payees"][0]["related_credit_pence"], 200)
        self.assertEqual(groups["General"]["payees"][0]["related_credit_pence"], 900)

    def test_review_uses_observed_repetition_only_and_excludes_obligations_and_transfers(self):
        rows = [entry("2026-10-08", "Private vendor", -500, "Software"),
                entry("2026-11-08", "Private vendor", -1200, "Software", bill_detail="Secret plan"),
                entry("2026-11-09", "Private vendor", 25, "General"),
                entry("2026-11-10", "Processor", -160, "Processing Fees", kind="Fee")]
        for name, category, method in (
            ("Agency", "Bills", "Direct Debit"), ("Example Finance Ltd", "Meals", "Card payment"),
            ("Owner", "Software", "Faster payment"), ("Supplier", "Equipment", "Card payment"),
            ("High Street Bank", "Travel", "Card payment"),
        ):
            rows.extend(entry(day, name, -50000, category, method) for day in ("2026-11-10", "2026-11-11"))
        rows.append(entry("2026-11-09", "One-off", -90000, "Software"))
        report = november(rows)
        self.assertEqual([i["payee"] for i in report["review_items"]], ["Private vendor", "Processor"])
        self.assertIn("credits", report["review_items"][0]["reason"])
        self.assertEqual([i["id"] for i in report["ai_facts"]], ["R1", "R2"])
        facts = json.dumps(report["ai_facts"])
        self.assertNotIn("Private vendor", facts)
        self.assertNotIn("Secret plan", facts)
        self.assertNotIn("2026", facts)
        self.assertTrue(all(set(item) == {"id", "kind", "pence", "count", "months_seen", "previous_pence",
                                         "unusual_increase", "baseline_months"}
                            for item in report["ai_facts"]))

    def test_evidence_bounds_preserve_gross_totals_and_missing_payee(self):
        rows = [entry(f"2026-11-{day:02d}", f"Vendor {i}", -100, "Software")
                for i in range(10) for day in range(1, 16)]
        rows.extend([entry("2026-11-10", "", -200, category=None), entry("2026-11-11", "", 5)])
        report = november(rows)
        self.assertEqual(report["total_pence"], 15200)
        self.assertEqual(len(report["ai_facts"]), 8)
        vendor = report["categories"][0]["payees"][0]
        self.assertEqual((len(vendor["transactions"]), vendor["omitted_count"]), (12, 3))
        self.assertEqual(report["categories"][1]["payees"][0]["related_credit_count"], 0)
        earliest = build_spending_report([], "0001-01-01", "0001-01-01")
        self.assertFalse(earliest["comparison"]["available"])
        self.assertIsNone(earliest["coverage"]["first_day"])
        json.dumps(earliest)

    def test_baseline_prioritises_material_spikes_and_tolerates_normal_variation(self):
        rows = [entry("2026-07-02", "Window starts", 1), entry("2026-11-30", "Window ends", 1)]
        for month, varying in (("08", 8000), ("09", 13000), ("10", 18000)):
            rows.extend([entry(f"2026-{month}-08", "Unusual", -1000, "Software"),
                         entry(f"2026-{month}-08", "Variable", -varying, "Software"),
                         entry(f"2026-{month}-08", "Steady", -3512, "Software"),
                         entry(f"2026-{month}-12", "Small", -200, "Software")])
        rows += [entry("2026-11-08", "Unusual", -2430, "Software"),
                 entry("2026-11-08", "Variable", -20000, "Software"),
                 entry("2026-11-09", "Steady", -3512, "Software"),
                 entry("2026-11-09", "Small", -900, "Software")]
        result = november(rows)
        named = {p["name"]: p for p in result["categories"][0]["payees"]}
        baseline = named["Unusual"]["baseline"]
        self.assertEqual(baseline, dict(months=3, first_month="2026-08", last_month="2026-10",
                                        median_pence=1000, median_count=1, delta_pence=1430,
                                        unusual_increase=True))
        self.assertFalse(named["Variable"]["baseline"]["unusual_increase"])
        self.assertFalse(named["Steady"]["baseline"]["unusual_increase"])
        self.assertFalse(named["Small"]["baseline"]["unusual_increase"])
        self.assertEqual(result["review_items"][0]["payee"], "Unusual")
        self.assertIn("£14.30", result["review_items"][0]["reason"])
        self.assertEqual(result["ai_facts"][0]["baseline_months"], 3)
        self.assertTrue(result["ai_facts"][0]["unusual_increase"])

    def test_baseline_month_to_date_and_gap_guards(self):
        rows = [entry("2026-07-31", "Beginning", 30), entry("2026-11-12", "Latest", 1)]
        for month in ("08", "09", "10"):
            rows += [entry(f"2026-{month}-05", "Regular", -500, "Software"),
                     entry(f"2026-{month}-22", "Regular", -8000, "Software")]
        rows += [entry("2026-11-06", "Regular", -600, "Software"),
                 entry("2026-11-05", "One-off", -10000, "Software")]
        partial = build_spending_report(rows, "2026-11-01", "2026-11-10")
        payees = {p["name"]: p for p in partial["categories"][0]["payees"]}
        self.assertEqual(payees["Regular"]["baseline"]["median_pence"], 500)
        self.assertIsNone(payees["One-off"]["baseline"])
        self.assertIsNone(november(rows)["categories"][0]["payees"][1]["baseline"])
        missing = [r for r in rows if r["day"] != "2026-09-05"]
        result = build_spending_report(missing, "2026-11-01", "2026-11-10")
        self.assertIsNone(result["categories"][0]["payees"][1]["baseline"])
        rolling = build_spending_report(rows, "2026-11-03", "2026-11-10")
        self.assertIsNone(rolling["categories"][0]["payees"][1]["baseline"])

    def test_rolling_selection_with_calendar_aligned_dates_remains_equal_length(self):
        rows = [entry("2026-07-31", "First", 100), entry("2026-11-30", "Last", 100)]
        rows += [entry(f"2026-{month}-10", "Regular", -1000) for month in ("08", "09", "10", "11")]
        report = build_spending_report(rows, "2026-11-01", "2026-11-30", mode="30")
        self.assertEqual(report["comparison"], dict(start="2026-10-02", end="2026-10-31", available=True))
        self.assertIsNone(report["categories"][0]["payees"][0]["baseline"])

    def test_reclassification_does_not_suggest_that_a_payee_became_more_expensive(self):
        rows = [entry("2026-07-31", "First", 100), entry("2026-11-30", "Last", 100)]
        for month in ("08", "09", "10"):
            rows += [entry(f"2026-{month}-10", "Same vendor", -2400, "Software"),
                     entry(f"2026-{month}-11", "Same vendor", -4200, "Bills")]
        rows += [entry("2026-11-07", "Same vendor", -6600, "Software")]
        report = november(rows)
        baseline = report["review_items"][0]["baseline"]
        self.assertEqual(baseline["delta_pence"], 4200)
        self.assertFalse(baseline["unusual_increase"])
        self.assertNotIn("above", report["review_items"][0]["reason"])
        rows.append(entry("2026-11-09", "Same vendor", -3300, "Software"))
        self.assertTrue(november(rows)["review_items"][0]["baseline"]["unusual_increase"])

    def test_source_coverage_distinguishes_missing_partial_and_real_zero_debit_intervals(self):
        rows = [entry("2026-10-22", "Pot", -500, kind="Pot transfer"),
                entry("2026-11-10", "Customer", 500), entry("2026-12-03", "Supplier", -500)]
        empty = build_spending_report(rows, "2026-09-01", "2026-09-30")
        self.assertEqual(empty["coverage"]["observed_in_period"], 0)
        self.assertFalse(empty["coverage"]["partial"])
        self.assertEqual(november(rows)["coverage"], dict(
            first_day="2026-10-22", last_day="2026-12-03", observed_in_period=1, partial=False))
        self.assertEqual(november(rows)["total_pence"], 0)
        partial = build_spending_report(rows, "2026-10-01", "2026-10-31")
        self.assertEqual(partial["total_pence"], 0)
        self.assertEqual(partial["coverage"]["observed_in_period"], 1)
        self.assertTrue(partial["coverage"]["partial"])
        tail = build_spending_report(rows, "2026-12-01", "2026-12-31")
        self.assertTrue(tail["coverage"]["partial"])
        self.assertEqual(november([])["coverage"]["observed_in_period"], 0)
