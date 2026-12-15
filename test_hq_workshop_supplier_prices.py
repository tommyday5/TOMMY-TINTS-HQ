import unittest
from hq_workshop_supplier_prices import decorate, load_prices, paint_total, price_label, with_vat

FIXTURE = '{"month":"2026-11","rows":[["B00",3500,12345],["B12",3500,null],["BW78",110,3214]]}'

def row(label="Octobase B00 White", size=3500000, packs=2, unit="ml", archived=0):
    return dict(label=label, pack_size=size, packs=packs, unit=unit, archived=archived)

class SupplierPriceTests(unittest.TestCase):
    def setUp(self):
        self.month, self.data = load_prices(FIXTURE)

    def test_exact_units_codes_and_line_vat(self):
        r = row()
        decorate([r], self.data)
        self.assertIn("£148.14", r["supplier_options"][0])
        self.assertEqual(r["supplier_line"], "Estimated line total: £296.28 incl. VAT.")
        self.assertEqual(with_vat(3214), 3857)
        self.assertIn("110 ml", price_label("BW78", 110, 3214))

    def test_no_linear_pack_guess_or_false_family_matches(self):
        small, each, ambiguous, prefix, other, archived = [
            row(size=1000000), row(unit="each"), row(label="Octobase B00 B12"),
            row(label="Octobase B001"), row(label="Masking B00"), row(archived=1)]
        decorate([small, each, ambiguous, prefix, other, archived], self.data)
        self.assertIn("No supplier price", small["supplier_line"])
        for r in (each, ambiguous, prefix, other, archived):
            self.assertNotIn("supplier_options", r)

    def test_blank_and_no_plan_are_not_zero(self):
        blank, no_plan = row(label="Octoral B12"), row(size=None,packs=None)
        decorate([blank,no_plan],self.data)
        self.assertIn("did not list",blank["supplier_line"])
        self.assertIn("price not supplied",blank["supplier_options"][0])
        self.assertIn("supplier_options",no_plan)
        self.assertNotIn("supplier_line",no_plan)

    def test_total_adds_vat_includes_ticks_and_flags_incomplete_lists(self):
        paint = dict(row(), active=1, checked=1)
        effect = dict(row(label="Octobase BW78", size=110000, packs=3), active=1)
        blank = dict(row(label="Octobase B12"), active=1)
        other = dict(row(label="Sanding discs"), active=1)
        inactive = dict(row(), active=0)
        archived = dict(row(archived=1), active=1)
        items = [paint, effect, other, inactive, archived]
        decorate(items+[blank], self.data)
        self.assertEqual(paint_total(items), dict(priced=2, missing=0,
            net="£343.32", vat="£68.66", gross="£411.98"))
        self.assertEqual(paint_total(items + [blank])["missing"], 1)
        self.assertEqual(paint_total([blank]), dict(priced=0, missing=1))
        self.assertIsNone(paint_total([other, inactive, archived]))

    def test_invalid_and_duplicate_configuration_fail_closed(self):
        for raw in ("", "null", "[]", '{"month":"2026-11","rows":[["B00",1,2],["B00",1,3]]}'):
            self.assertEqual(load_prices(raw), (None, {}))

if __name__ == "__main__":
    unittest.main()
