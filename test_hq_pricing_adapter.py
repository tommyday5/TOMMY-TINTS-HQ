import unittest
from hq_pricing_adapter import settings_from_values,library_from_values,jobs_for_timer
class AdapterTests(unittest.TestCase):
    def test_rates_from_settings(self):
        rows=[["Setting","Value"],["Retail Labour Rate","£85.00"],["Trader Labour Rate","£70.00"]]
        self.assertEqual(str(settings_from_values(rows)["retail"]),"85.00")
    def test_library(self):
        rows=[["Service","Default Hours","Material £","Consumables £","Retail Mult.","Trader Mult."],
              ["Door Repair & Paint","3.5","£14.00","£6.00","1.40","1.05"]]
        x=library_from_values(rows)["Door Repair & Paint"]
        self.assertEqual(str(x["hours"]),"3.5")
        self.assertEqual(str(x["retail_multiplier"]),"1.40")
    def test_duplicate_service_rejected(self):
        rows=[["Service","Default Hours"],["Tinting","1"],["Tinting","2"]]
        with self.assertRaises(ValueError): library_from_values(rows)
    def test_job_hours(self):
        rows=[["Job ID","Status","Service 1","Quoted Hours","Total Hours"],
              ["J0012","Booked","Front Bumper Repair & Paint","4.5","5"]]
        self.assertEqual(jobs_for_timer(rows)["J0012"]["estimated_hours"],"4.5")
    def test_duplicate_job_ids_preserve_both_rows(self):
        rows=[["Job ID","Status","Quoted Hours"],["J0057","Booked","3"],["J0057","Complete","4"]]
        jobs=jobs_for_timer(rows)
        self.assertEqual(len(jobs),2)
        self.assertEqual(jobs["J0057"]["estimated_hours"],"3")
        self.assertTrue(jobs["J0057 (sheet row 6)"]["duplicate_reference"])
        self.assertEqual(jobs["J0057 (sheet row 6)"]["estimated_hours"],"4")
    def test_job_labels_are_opt_in_for_the_owner_sheet_browser(self):
        rows = [["Job ID", "Customer", "Vehicle/Reg", "Email", "Status"],
                ["J0057", "  Sam  ", "Golf / AB12 XXX", "private@example.test", "Booked"],
                ["J0057", "", "", "hidden@example.test", "Complete"]]
        self.assertNotIn("customer_label", jobs_for_timer(rows)["J0057"])
        self.assertNotIn("vehicle_label", jobs_for_timer(rows)["J0057"])
        jobs = jobs_for_timer(rows, include_job_labels=True)
        self.assertEqual(jobs["J0057"]["customer_label"], "Sam")
        self.assertEqual(jobs["J0057"]["vehicle_label"], "Golf / AB12 XXX")
        self.assertEqual(jobs["J0057 (sheet row 6)"]["customer_label"], "")
        self.assertNotIn("example.test", repr(jobs))
        changed_headers = [["Job ID", "Owner Name", "Unrelated"], ["J0001", "Sam", "Golf"]]
        self.assertEqual(jobs_for_timer(changed_headers, include_job_labels=True)["J0001"]["customer_label"], "")

    def test_missing_rates(self):
        with self.assertRaises(ValueError):settings_from_values([["Setting","Value"]])
if __name__=="__main__":
    unittest.main()
