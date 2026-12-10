import unittest
from datetime import datetime

from hq_cash_position import position


NOW = datetime.fromisoformat("2026-07-10T12:00:00+01:00")
OPENING = dict(id="bank-synthetic-1", account="synthetic-business",
               scope="business", currency="GBP", cleared_verified=True,
               at="2026-07-10T10:00:00+01:00", pence=50000)
BILL = dict(id="synthetic-bill", account="synthetic-business",
            scope="business", currency="GBP", state="confirmed",
            due="2026-07-11", pence=10000)
PAYMENT = dict(id="synthetic-cleared-debit", account="synthetic-business",
               currency="GBP", state="cleared_exact_match",
               commitment_id="synthetic-bill", included_in_opening=True,
               posted_at="2026-07-10T09:00:00+01:00", pence=10000)


class CashPositionTests(unittest.TestCase):
    def run_position(self, opening=OPENING, bills=(BILL,), allocations=(), **kw):
        return position(NOW, opening, bills, allocations,
                        coverage_complete=kw.get("complete", True))

    def test_exact_payment_does_not_reduce_cash_twice(self):
        before = self.run_position()
        self.assertEqual(before["no_new_income_pence"], 40000)
        after = self.run_position(dict(OPENING, pence=40000),
                                  allocations=(PAYMENT, PAYMENT))
        self.assertEqual(after["checked_unpaid_pence"], 0)
        self.assertEqual(after["no_new_income_pence"], 40000)

    def test_duplicate_commitment_and_partial_payment(self):
        result = self.run_position(dict(OPENING, pence=46000),
                                   bills=(BILL, BILL),
                                   allocations=(dict(PAYMENT, pence=4000),))
        self.assertEqual(result["checked_unpaid_pence"], 6000)
        self.assertEqual(result["no_new_income_pence"], 40000)

    def test_conflicting_identity_withholds(self):
        for bills, allocations in [
            ((BILL, dict(BILL, pence=11000)), ()),
            ((BILL,), (PAYMENT, dict(PAYMENT, pence=9000))),
            ((BILL,), (PAYMENT, dict(PAYMENT, id="second", pence=1))),
        ]:
            self.assertIsNone(self.run_position(bills=bills, allocations=allocations)
                              ["no_new_income_pence"])

    def test_stale_missing_scope_currency_or_future_opening(self):
        for snapshot in [None, dict(OPENING, at="2026-07-09T10:00:00+01:00"),
                         dict(OPENING, at="2026-07-10T13:00:00+01:00"),
                         dict(OPENING, at="2026-07-10T10:00:00"),
                         dict(OPENING, scope="personal"),
                         dict(OPENING, currency="USD"),
                         dict(OPENING, cleared_verified=False),
                         dict(OPENING, pence=True)]:
            self.assertIsNone(self.run_position(snapshot)["no_new_income_pence"])
        historical = self.run_position(dict(OPENING, at="2026-07-09T10:00:00+01:00"))
        self.assertEqual(historical["opening_pence"], 50000)

    def test_unmatched_or_pending_payments_cannot_reduce_bill(self):
        for row in [dict(PAYMENT, state="pending_payout"),
                    dict(PAYMENT, account="wrong"),
                    dict(PAYMENT, currency="USD"),
                    dict(PAYMENT, commitment_id="unknown"),
                    dict(PAYMENT, included_in_opening=False),
                    dict(PAYMENT, posted_at="2026-07-10T11:00:00+01:00")]:
            self.assertIsNone(self.run_position(allocations=(row,))
                              ["no_new_income_pence"])

    def test_disputed_and_uncertain_not_counted_and_incomplete(self):
        result = self.run_position(bills=(BILL,
                                          dict(BILL, id="dispute", state="disputed"),
                                          dict(BILL, id="hold", state="uncertain")))
        self.assertEqual(result["no_new_income_pence"], 40000)
        self.assertFalse(result["complete"])
        self.assertEqual(len(result["excluded"]), 2)
        self.assertFalse(self.run_position(complete=False)["complete"])

    def test_invoice_reminder_is_not_cash_or_payment(self):
        # No receipts are an input to the cash contract. A reminder offered
        # as a payment cannot increase cash or reduce the commitment.
        reminder = dict(PAYMENT, id="invoice-reminder", state="invoice_reminder",
                        pence=16000)
        self.assertIsNone(self.run_position(allocations=(reminder,))
                          ["no_new_income_pence"])
        self.assertEqual(self.run_position()["opening_pence"], 50000)

    def test_horizon_and_first_shortfall_in_london(self):
        bills = (dict(BILL, due="2026-07-09", pence=20000),
                 dict(BILL, id="last-day", due="2026-07-23", pence=40000),
                 dict(BILL, id="outside", due="2026-07-24", pence=50000))
        result = self.run_position(bills=bills)
        self.assertEqual(result["through"], "2026-07-23")
        self.assertEqual(result["first_shortfall_day"], "2026-07-23")
        self.assertEqual(result["no_new_income_pence"], -10000)
        midnight = position(datetime.fromisoformat("2026-07-09T23:30:00+00:00"),
                            dict(OPENING, at="2026-07-09T23:15:00+00:00"), (), (),
                            coverage_complete=True)
        self.assertEqual(midnight["as_of"], "2026-07-10")
        self.assertEqual(midnight["no_new_income_pence"], 50000)

    def test_default_coverage_is_incomplete(self):
        self.assertFalse(position(NOW, OPENING, (), ())["complete"])


if __name__ == "__main__":
    unittest.main()
