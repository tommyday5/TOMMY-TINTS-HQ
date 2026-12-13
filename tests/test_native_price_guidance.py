import json
import os
import re
import tempfile
import time
import unittest
from unittest.mock import patch
from uuid import uuid4

from app import app
from hq_auth import issue_session
from hq_auth_store import auth_db
from hq_native_work import create_native_work, native_work_record, save_workshop_plan
from hq_native_price_guidance import native_price_guidance
from hq_core_records import set_draft_financials
from hq_price_resolution import tables as scenario_tables, save as save_scenario
from hq_sheets_live import RANGES, SPREADSHEET_ID
from customer_request_store import connect
from job_material_store import write_log


class NativePriceGuidanceTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        env = patch.dict(os.environ, HQ_DATA_DIR=folder.name, HQ_SESSION_SECRET="local-price-test",
                         GOOGLE_CLIENT_ID="demo", GOOGLE_CLIENT_SECRET="demo", HQ_ALLOWED_GOOGLE_EMAIL="owner@example.invalid")
        env.start()
        self.addCleanup(env.stop)
        self.enterContext(app.app_context())
        self.client = app.test_client()
        self.work_id = create_native_work(dict(
            operation_id=uuid4().hex, customer_id="", vehicle_id="", customer_name="Demo Garage",
            email="", phone="07700 900001", make="Kia", model="Ceed", model_year="2020",
            registration="AB20 TST", kind="quote", service="Bodywork & Paint", customer_tier="trade",
            notes="Fixture", preferred_date="", preferred_time=""))
        self.url = f"/api/hq/work/{self.work_id}/service-price-guide"
        self.reads = []

    def login(self):
        with self.client.session_transaction() as active, auth_db() as db:
            active.update(hq_sid=issue_session(db, "owner"), csrf="fixture", google_sub="owner")

    def source(self, names, discounts):
        def get(url, params, **_):
            headers = [["Service", "Default Hours", "Material £", "Consumables £", "Retail Mult.", "Trader Mult.", "Maintenance Mult."],
                       ["Window Tint demo", 2, 20, 0, 1.4, 1.8, 1.3],
                       ["Deep clean", 4, 15, 3, 1.4, 1.8, 1.3],
                       ["Machine polish", 2, 12, 2, 1.4, 1.8, 1.3],
                       ["Unknown materials", 1, "", 2, 1.4, 1.8, 1.3]]
            values = {RANGES["settings"]: [["Setting", "Value"], ["Retail Labour Rate", 85], ["Trader Labour Rate", 70],
                                            ["Maintenance Labour Rate", 45], ["Default Consumables %", .02]],
                      RANGES["library"]: headers,
                      "'Settings'!E26:F30": [["Tint Retail Labour Rate £", 70], ["Tint Trader Labour Rate £", 65],
                                            ["Service Uplift Strength", .25], ["Retail Premium Uplift", .10], ["Trader Premium Uplift", .08]],
                      "'Customers'!A4:A200": [["Customer"]] + names, "'Customers'!H4:H200": [["Loyalty Discount"]] + discounts}
            ranges = [v for k, v in params if k == "ranges"]
            self.reads.append(ranges)
            class Response:
                def raise_for_status(self): pass
                def json(self):
                    return {"spreadsheetId": SPREADSHEET_ID, "valueRanges": [
                        {"range": name, "values": values[name]} for name in ranges]}
            return Response()
        return get

    def request(self, data, names=None, discounts=None):
        with patch.dict(app.extensions, hq_sheets_connection=lambda: ("fixture", time.time()+60)), patch(
                "hq_sheets_live.requests.get", self.source(names if names is not None else [["Demo Garage"]],
                                                          discounts if discounts is not None else [[.05]])):
            return self.client.post(self.url, json=data)

    def test_selection_travel_customer_loyalty_overrides_and_no_mutation(self):
        self.assertNotEqual(self.request({}).status_code, 200)
        self.login()
        before = native_work_record(self.work_id)
        self.assertEqual(self.request({}).json, {"services": ["Deep clean", "Machine polish", "Unknown materials", "Window Tint demo"]})
        self.assertFalse(any("Customers" in v or "Jobs" in v for v in self.reads[-1]))
        data = dict(service="Window Tint demo", tier="trade", travel="10")
        guide = self.request(data).json["bands"]
        # 2h × £65 + £20 + £2.60 consumables + £10 = £162.60 -> £165.
        # 165 × 1.2 × .95 -> 190, 190 × 1.08 -> 210.
        self.assertEqual([guide[k] for k in ("minimum_pence", "recommended_pence", "premium_pence")], [16500, 19000, 21000])
        self.assertTrue(any("Customer loyalty" in s for s in guide["assumptions"]))
        self.assertEqual(len(self.reads[-1]), 5)
        manual = self.request(dict(data, hours="3", materials="0", consumables="0", travel="0", loyalty_percent="0")).json["bands"]
        self.assertEqual([manual[k] for k in ("minimum_pence", "recommended_pence", "premium_pence")], [19500, 23500, 25500])
        self.assertFalse(any("Customers" in v for v in self.reads[-1]))
        for names, discounts in (([], []), ([["Demo Garage"], ["demo garage"]], [[.05],[.1]]), ([["Demo Garage"]], [])):
            unknown = self.request(data, names, discounts).json["bands"]
            self.assertEqual((unknown["minimum_pence"], unknown["recommended_pence"]), (16500, None))
        maintenance = self.request(dict(data, tier="maintenance")).json["bands"]
        self.assertEqual((maintenance["minimum_pence"], maintenance["recommended_pence"], maintenance["premium_pence"]), (12500, 13500, 15000))
        # Forty minutes at £45 is exactly £30; 0.666667 displayed hours would incorrectly ceil to £35.
        minutes = self.request(dict(data, tier="maintenance", hours="0.666667", minutes="40", materials="0",
                                    consumables="0", travel="0")).json["bands"]
        self.assertEqual(minutes["minimum_pence"], 3000)
        for invalid in (dict(data, travel=""), dict(data, service="unknown"), dict(data, loyalty_percent="101")):
            self.assertEqual(self.request(invalid).status_code, 400)
        self.assertEqual(native_work_record(self.work_id), before)

    def test_combined_compare_itemises_and_only_charges_shared_travel_once(self):
        self.login()
        before = native_work_record(self.work_id)
        selected = ["Deep clean", "Machine polish", "Window Tint demo"]
        data = dict(services=selected, tier="retail", travel="12.50")
        combined = self.request(data).json["bands"]
        self.assertEqual([row["service"] for row in combined["lines"]], selected)
        self.assertEqual(combined["travel_pence"], 1250)
        for key in ("minimum_pence", "recommended_pence", "premium_pence"):
            self.assertEqual(combined[key], 1250 + sum(row[key] for row in combined["lines"]))
        self.assertEqual([row["calculation"]["rate_pence"] for row in combined["lines"]], [8500, 8500, 7000])
        self.assertTrue(all(row["calculation"]["travel_pence"] == 0 for row in combined["lines"]))
        incomplete = self.request(dict(data, services=["Deep clean", "Unknown materials"])).json["bands"]
        self.assertIsNone(incomplete["recommended_pence"])
        self.assertIsNone(incomplete["minimum_pence"])
        for invalid in (dict(data, hours="3"), dict(data, services=selected[:1]),
                        dict(data, services=selected * 2), dict(data, services=["Deep clean", "invalid"]),
                        dict(data, travel="1.001")):
            self.assertEqual(self.request(invalid).status_code, 400)
        self.assertEqual(native_work_record(self.work_id), before)

    def test_saved_job_guide_reacts_to_revisions_and_keeps_private_log_separate(self):
        self.login()
        save_workshop_plan(self.work_id, dict(planned_minutes="120", planned_material="20", planned_sale_rate="65"), 0)
        current = native_work_record(self.work_id)
        for page, field in (("review", "price"), ("price-room", "offer")):
            body = self.client.get(f"/hq/work/{self.work_id}/{page}").get_data(as_text=True)
            self.assertIn(f'data-offer-id="{field}"', body)
            bands = json.loads(re.search(r'data-price-bands>(.*?)</script>', body)[1])
            self.assertEqual((bands["minimum_pence"], bands["premium_pence"]), (15000, None))
        overrun = native_price_guidance(dict(current, labour_entry_count=1, labour_minutes=180))
        self.assertEqual((overrun["bands"]["minimum_pence"], overrun["hours"]), (21500, "3"))
        set_draft_financials(self.work_id, 20000, 0, current["revision"])
        current = native_work_record(self.work_id)
        data = dict(operation=uuid4().hex, revision="0", work_revision=str(current["revision"]), confirm="yes",
                    hours="2", materials="20", consumables="0", extra="0", vehicle_cost="0", travel_time="10",
                    preferred_rate="75", floor_rate="60", rounding="5", travel_separately_approved="no", basis="Fixture")
        with connect() as db:
            scenario_tables(db)
            save_scenario(db, self.work_id, data, "fixture")
        cost_log = dict(sale="200", labour="1", actual_labour_rate="35", overhead="10", other_costs="5", lines=[],
                        minimum_margin_percent="20")
        write_log("owner", self.work_id, cost_log, 0)
        guide = native_price_guidance(current, "owner")
        self.assertEqual((guide["bands"]["minimum_pence"], guide["bands"]["recommended_pence"]), (14000, 17000))
        self.assertEqual(guide["private_floor"]["minimum_pence"], 6250)
        self.assertIsNone(native_price_guidance(current, "somebody-else")["private_floor"])
        write_log("owner", self.work_id, dict(cost_log, overhead=None), 1)
        self.assertIsNone(native_price_guidance(current, "owner")["private_floor"])
        set_draft_financials(self.work_id, 22000, 0, current["revision"])
        stale = native_price_guidance(native_work_record(self.work_id))["bands"]
        self.assertEqual((stale["minimum_pence"], stale["recommended_pence"]), (15000, None))


    def test_legacy_or_unavailable_optional_sources_do_not_block_saved_job_forms(self):
        self.login()
        with connect() as db:
            db.execute("CREATE TABLE hq_price_resolution_scenarios(work_id TEXT)")
        for view in ("review", "price-room"):
            page = self.client.get(f"/hq/work/{self.work_id}/{view}")
            self.assertEqual(page.status_code, 200)
            self.assertIn(b"Saved pricing evidence is unavailable", page.data)
        with connect() as db:
            db.execute("DROP TABLE hq_price_resolution_scenarios")
        with patch("hq_sheet_job_bridge.sheet_comparison_candidate", side_effect=LookupError("legacy")):
            guide = native_price_guidance(dict(native_work_record(self.work_id), kind="job"))
            self.assertFalse(guide["linked"])

    def test_partial_plan_unknown_and_explicit_zero(self):
        self.login()
        for expected_revision, material, expected_floor in ((0, "", None), (1, "0", 13000)):
            save_workshop_plan(self.work_id, dict(planned_minutes="120", planned_material=material,
                                                  planned_sale_rate="65"), expected_revision)
            guide = native_price_guidance(native_work_record(self.work_id))
            self.assertEqual(guide["bands"]["minimum_pence"], expected_floor)
            self.assertEqual(guide["materials"], material)
            self.assertEqual(guide["consumables"], "")
            self.assertEqual(guide["minutes"], 120)
