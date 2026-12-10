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


class CashPositionPresentationTests(unittest.TestCase):
    def render(self, result):
        from pathlib import Path
        from jinja2 import Environment, FileSystemLoader, select_autoescape
        env = Environment(loader=FileSystemLoader(str(Path(__file__).parent / "templates")),
                          autoescape=select_autoescape(["html"]))
        return env.get_template("_finance_cash_position.html").render(cash_position=result)

    def test_incomplete_checked_figures_without_spendable_or_shortfall_claim(self):
        result = position(NOW, OPENING, (BILL,), (), coverage_complete=False)
        html = self.render(result)
        self.assertIn('data-cash-field="opening">£500.00', html)
        self.assertIn('data-cash-field="checked">£100.00', html)
        self.assertIn("bank-synthetic-1", html)
        self.assertIn("synthetic-bill", html)
        self.assertIn("today + 13 dates", html)
        self.assertIn("2026-07-23", html)
        self.assertIn("Checked commitments are not all bills", html)
        self.assertNotIn("£400.00", html)
        self.assertNotIn('data-cash-field="scenario"', html)
        short = position(NOW, OPENING, (dict(BILL, pence=60000),), ())
        self.assertEqual(short["first_shortfall_day"], "2026-07-11")
        short_html = self.render(short)
        self.assertNotIn("First scenario shortfall:", short_html)
        self.assertNotIn("−£100.00", short_html)

    def test_complete_scenario_not_spendable_and_exact_pence(self):
        html = self.render(position(NOW, OPENING, (BILL,), (), coverage_complete=True))
        self.assertIn('data-cash-field="scenario">£400.00', html)
        self.assertIn("not spendable cash", html)
        self.assertIn("not a payment recommendation", html)
        html = self.render(position(NOW, dict(OPENING, pence=1), (BILL,), (),
                                    coverage_complete=True))
        self.assertIn('data-cash-field="scenario">−£99.99', html)
        self.assertIn("First scenario shortfall: 2026-07-11", html)

    def test_unavailable_and_historical_distinguish_unknown_from_zero(self):
        missing = self.render(position(NOW, None, (), ()))
        self.assertIn('data-cash-field="opening">Unavailable', missing)
        self.assertIn('data-cash-field="checked">Unavailable', missing)
        self.assertNotIn("£0.00", missing)
        historical = self.render(position(NOW, dict(OPENING, at="2026-07-09T10:00:00+01:00"), (), ()))
        self.assertIn('data-cash-field="opening">£500.00', historical)
        self.assertIn("2026-07-09T10:00:00+01:00", historical)
        self.assertNotIn('data-cash-field="scenario"', historical)
        zero = self.render(position(NOW, dict(OPENING, pence=0), (), (),
                                    coverage_complete=True))
        self.assertIn('data-cash-field="checked">£0.00', zero)

    def test_owner_route_unavailable_without_adapter_and_no_store(self):
        from pathlib import Path
        from unittest.mock import patch
        from flask import Flask
        from hq_native_finance import finance
        app = Flask(__name__, template_folder=str(Path(__file__).parent / "templates"))
        app.secret_key = "synthetic-test-only"
        app.register_blueprint(finance)
        client = app.test_client()
        with patch("hq_auth.configured", return_value=True), patch("hq_auth.active_session", return_value=None):
            self.assertEqual(client.get("/hq/finance/command").status_code, 302)
        with patch("hq_auth.configured", return_value=True), patch("hq_auth.active_session", return_value={"id": "synthetic-owner"}):
            response = client.get("/hq/finance/command")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.headers["Cache-Control"], "no-store")
        self.assertIn(b"14-day cash evidence", response.data)
        self.assertIn(b'data-cash-field="opening">Unavailable', response.data)
        self.assertNotIn(b'data-cash-field="scenario"', response.data)


if __name__ == "__main__":
    unittest.main()
