import unittest
from datetime import date, datetime, timezone
from hq_native_finance import planning_forecast, planning_today


class ForecastFreshnessTests(unittest.TestCase):
    today = date(2026, 12, 6)
    bill = dict(status='planned', archived=False, due='2026-12-08', amount=20000, remaining=20000)

    def forecast(self, stamp, bills=None, balance=30000):
        return planning_forecast(dict(balance=balance, balance_date=stamp),
                                 [self.bill] if bills is None else bills, self.today)

    def test_same_day_and_old_preserve_math_but_not_cash_claim(self):
        for stamp, age, status in [('2026-12-06', 0, 'same_day'),
                                   ('2026-12-05', 1, 'historical'),
                                   ('2026-11-30', 6, 'historical'),
                                   ('2026-11-29', 7, 'outside_week'),
                                   ('2026-11-06', 30, 'outside_week')]:
            with self.subTest(stamp=stamp):
                result = self.forecast(stamp)
                self.assertEqual(result['balance_date'], stamp)
                self.assertEqual(result['balance_age_days'], age)
                self.assertEqual(result['balance_freshness'], status)
                self.assertEqual(result['estimate_pence'], 10000)
                self.assertEqual(result['planned_pence'], 20000)
                self.assertFalse(result['bank_verified'])
                if age:
                    self.assertIn('not available cash', result['scenario_label'])
                    self.assertIn('seven-day action list', result['freshness_note'])

    def test_uk_date_boundary(self):
        self.assertEqual(planning_today(datetime(2026, 7, 1, 22, 59, tzinfo=timezone.utc)), date(2026, 7, 1))
        self.assertEqual(planning_today(datetime(2026, 7, 1, 23, 0, tzinfo=timezone.utc)), date(2026, 7, 2))
        self.assertEqual(planning_today(datetime(2026, 12, 5, 23, 59, tzinfo=timezone.utc)), date(2026, 12, 5))
        self.assertEqual(planning_today(datetime(2026, 12, 6, 0, 0, tzinfo=timezone.utc)), self.today)

    def test_missing_future_and_invalid(self):
        for stamp in (None, '', '2026-12-07', '2026-02-30'):
            with self.subTest(stamp=stamp):
                result = self.forecast(stamp)
                self.assertIsNone(result['estimate_pence'])
                self.assertIsNone(result['balance_age_days'])
                self.assertEqual(result['balance_freshness'], 'unavailable')
                self.assertEqual(result['planned_pence'], 20000)
        self.assertIsNone(self.forecast('2026-12-06', balance=None)['estimate_pence'])

    def test_recorded_payments_still_block(self):
        for stamp in ('2026-12-06', '2026-11-06'):
            for bill in (dict(self.bill, status='reported_paid', status_date='2026-12-06'),
                         dict(self.bill, status='reported_paid', status_date=None),
                         dict(self.bill, allocation_last_date='2026-12-06', remaining=15000)):
                result = self.forecast(stamp, [bill])
                self.assertIsNone(result['estimate_pence'])
                self.assertIn('update the balance snapshot', result['reason'])
        self.assertIsNone(self.forecast('2026-12-06', [])['estimate_pence'])
