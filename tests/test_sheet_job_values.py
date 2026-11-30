import unittest
from unittest.mock import patch

from hq_historical_job_full_evidence import HEADERS
from hq_pricing_adapter import jobs_for_timer
from hq_sheets_live import SPREADSHEET_ID, read_job_comparison_source, read_workbook_with_access_token


def sheet_row(**columns):
    return [columns.get(heading, "") for heading in HEADERS[:41]]


def job(ref, **values):
    return sheet_row(**{"Job ID": ref}, **values)


def source(rows, refs):
    return {
        "spreadsheetId": SPREADSHEET_ID,
        "valueRanges": [
            {"range": "Jobs!A4:AO600", "values": [list(HEADERS[:41]), *rows]},
            {"range": "Jobs!A4:A1000", "values": [["Job ID"], *refs]},
        ],
    }


class JobWorksheetDetailTests(unittest.TestCase):
    def test_report_uses_sheet_results_and_explicit_zero_before_estimated_costs(self):
        row = job(" j0999 ", **{"Date": 46100, "Customer": "Demo", "Quoted Price": 170,
            "Quoted Hours": 2.5, "Actual Hours": 3, "Materials £": 12, "Actual Materials £": 0,
            "Consumables £": 4.20, "Job Contribution £ (actual costs where entered)": 160.8,
            "Realised £/hr": 53.615, "Realised Rate Status": "Review", "Pricing Lesson": "Check repair scope"})
        data = jobs_for_timer([list(HEADERS[:41]), row], include_job_labels=True)["J0999"]["worksheet"]
        self.assertEqual((data["job_date"], data["quoted_hours"], data["actual_hours"]), ("2026-03-19", "2.5", "3"))
        self.assertEqual((data["quoted_price_pence"], data["contribution_pence"], data["realised_hourly_pence"]), (17000, 16080, 5362))
        self.assertEqual((data["actual_materials_pence"], data["materials_basis"], data["consumables_basis"]), (0, "actual", "estimate"))
        self.assertIsNone(data["actual_extra_costs_pence"])
        self.assertEqual(data["pricing_lesson"], "Check repair scope")
        self.assertNotIn("worksheet", jobs_for_timer([list(HEADERS[:41]), row])["J0999"])

    def test_blank_and_invalid_are_not_zero_and_negative_formula_results_survive(self):
        rows = [list(HEADERS[:41]), job("J1", **{"Date": "10/27/2026", "Actual Hours": 0, "Quoted Hours": "#REF!",
              "Materials £": 18, "Actual Materials £": "#N/A", "Quoted Price": True,
              "Realised £/hr": -12.333, "Pricing Lesson": "#DIV/0!"}), ["J2"]]
        jobs = jobs_for_timer(rows, include_job_labels=True)
        a = jobs["J1"]["worksheet"]
        self.assertEqual((a["job_date"], a["actual_hours"], a["realised_hourly_pence"], a["materials_basis"]), ("10/27/2026", "0", -1233, "unavailable"))
        for field in ("quoted_hours", "actual_materials_pence", "quoted_price_pence", "pricing_lesson"):
            self.assertIsNone(a[field])
            self.assertIn(field, a["unavailable_fields"])
        b = jobs["J2"]["worksheet"]
        self.assertTrue(b["reference_only"])
        self.assertIsNone(b["actual_hours"])
        self.assertEqual(b["unavailable_fields"], [])
        self.assertIsNone(jobs["J2"]["estimated_hours"])

    def test_exact_headers_missing_renamed_and_duplicate_fields_are_not_guessed(self):
        rows = [["Job ID", "Owner", "Revised time", "Materials £"], ["J1", "Demo", 10, 0]]
        data = jobs_for_timer(rows, include_job_labels=True)["J1"]
        self.assertEqual(data["customer_label"], "")
        self.assertIn("actual_hours", data["worksheet"]["unavailable_fields"])
        self.assertIsNone(data["worksheet"]["actual_hours"])
        self.assertEqual(data["worksheet"]["materials_basis"], "unavailable")
        with self.assertRaisesRegex(ValueError, "headings"):
            jobs_for_timer([["Job ID", "Actual Hours", "Actual Hours"], ["J1", 1, 2]], include_job_labels=True)

    @patch("hq_sheets_live.requests.get")
    def test_jobs_only_read_checks_complete_column_and_ordinary_read_shape_is_preserved(self, get):
        refs = [[" j1 "], *([[]] * 595), ["J1"]]
        payload = source([job("J1", Customer="Demo")], refs)
        get.return_value.json.return_value = payload
        jobs, counts = read_job_comparison_source("test")
        self.assertEqual(counts, {"J1": 2})
        self.assertTrue(jobs["J1"]["duplicate_reference"])
        self.assertEqual([v for k, v in get.call_args.kwargs["params"] if k == "ranges"], ["'Jobs'!A4:AO600", "'Jobs'!A4:A"])
        self.assertIn(("valueRenderOption", "UNFORMATTED_VALUE"), get.call_args.kwargs["params"])
        self.assertIn(("dateTimeRenderOption", "SERIAL_NUMBER"), get.call_args.kwargs["params"])
        get.assert_called_once()

        payload["valueRanges"][:0] = [
            {"values": [["Setting", "Value"], ["Retail Labour Rate", 85], ["Trader Labour Rate", 70]]},
            {"values": [["Service", "Default Hours"], ["Tinting", 2]]},
        ]
        complete = read_workbook_with_access_token("test", include_job_labels=True)
        self.assertEqual(complete["reference_counts"], counts)
        self.assertEqual(complete["jobs"], jobs)
        payload["valueRanges"].pop()
        ordinary = read_workbook_with_access_token("test")
        self.assertNotIn("reference_counts", ordinary)
        self.assertNotIn("worksheet", ordinary["jobs"]["J1"])

    @patch("hq_sheets_live.requests.get")
    def test_inconsistent_or_partial_ref_source_disables_matching_not_browsing(self, get):
        payload = source([job("J1", Customer="Demo")], [["J1"], ["J2"]])
        get.return_value.json.return_value = payload
        self.assertIsNone(read_job_comparison_source("test")[1])
        payload["valueRanges"].pop()
        jobs, counts = read_job_comparison_source("test")
        self.assertIn("J1", jobs)
        self.assertIsNone(counts)
        payload["spreadsheetId"] = "another"
        with self.assertRaisesRegex(ValueError, "identity"):
            read_job_comparison_source("test")
        payload["spreadsheetId"] = SPREADSHEET_ID
        payload["valueRanges"][0]["range"] = "Other!A4:AO600"
        with self.assertRaisesRegex(ValueError, "source"):
            read_job_comparison_source("test")

    @patch("hq_sheets_live.requests.get")
    def test_short_or_transposed_reference_range_never_confirms_uniqueness(self, get):
        payload = source([job("J1", Customer="Demo")], [["J1"]])
        get.return_value.json.return_value = payload
        references = payload["valueRanges"][1]
        for address, dimension in (("Jobs!A4:A5", "ROWS"), ("Jobs!A4:A1000", "COLUMNS")):
            references.update(range=address, majorDimension=dimension)
            jobs, counts = read_job_comparison_source("test")
            self.assertIsNone(counts)
            self.assertIn("J1", jobs)
        for malformed in (None, []):
            get.return_value.json.return_value = malformed
            with self.assertRaisesRegex(ValueError, "source"):
                read_job_comparison_source("test")
