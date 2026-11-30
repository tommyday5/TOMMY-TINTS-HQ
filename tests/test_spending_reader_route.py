import os
import tempfile
import unittest
from unittest.mock import patch

from app import app
from hq_auth import issue_session
from hq_auth_store import auth_db


class SpendingReaderRouteTests(unittest.TestCase):
    url = '/hq/finance/spending-reader?period=custom&start=2024-11-01&end=2024-11-30'

    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        env = patch.dict(os.environ, HQ_DATA_DIR=directory.name, HQ_SESSION_SECRET='test',
            GOOGLE_CLIENT_ID='test', GOOGLE_CLIENT_SECRET='test',
            HQ_ALLOWED_GOOGLE_EMAIL='owner@example.invalid')
        env.start()
        self.addCleanup(env.stop)
        self.client = app.test_client()
        source = {
            'error': None, 'refreshed': '2024-11-30T15:00:00+00:00',
            'spending_labels_available': True,
            'entries': [
                dict(day='2024-11-20', name='Workshop & Utility', kind='Direct Debit',
                     pence=-4505, category='Bills', bill_detail='Workshop water'),
                dict(day='2024-11-10', name='Synthetic software', kind='Card payment',
                     pence=-990, category='Software'),
                dict(day='2024-11-12', name='Synthetic software', kind='Card payment',
                     pence=-990, category='Software'),
            ],
        }
        self.source = patch('hq_finance_live_source.get_source', return_value=source)
        self.get_source = self.source.start()
        self.addCleanup(self.source.stop)

    def sign_in(self):
        with self.client.session_transaction() as session, auth_db() as db:
            session.update(hq_sid=issue_session(db, 'owner'), csrf='test', google_sub='owner')

    def test_owner_get_shows_private_payees_and_never_calls_model(self):
        with patch('hq_spending_ai.review_spending') as review:
            self.assertEqual(self.client.get(self.url).status_code, 302)
            self.get_source.assert_not_called()
            self.sign_in()
            response = self.client.get(self.url)
            self.assertEqual(response.status_code, 200)
            self.assertTrue(response.cache_control.no_store)
            self.assertEqual(response.headers['Referrer-Policy'], 'no-referrer')
            html = response.get_data(as_text=True)
            for expected in ('Workshop &amp; Utility', 'Workshop water', '£45.05', '£64.85',
                             'Direct Debit', 'Synthetic software'):
                self.assertIn(expected, html)
            review.assert_not_called()

    def test_invalid_requests_do_not_read_source_or_call_model(self):
        self.sign_in()
        with patch('hq_spending_ai.review_spending') as review:
            self.assertEqual(self.client.post(self.url, data={'csrf': 'wrong'}).status_code, 403)
            self.assertEqual(self.client.get('/hq/finance/spending-reader?period=invalid').status_code, 400)
            self.get_source.assert_not_called()
            review.assert_not_called()

    def test_large_period_paginates_payees_without_changing_category_totals(self):
        self.sign_in()
        self.get_source.return_value['entries'] = [
            dict(day='2024-11-20', name=f'Shop {index:03d}', kind='Card payment',
                 pence=-100, category='Bills') for index in range(105)]
        first = self.client.get(self.url)
        second = self.client.get(self.url + '&payee_page=2')
        for response in (first, second):
            self.assertEqual(response.status_code, 200)
            self.assertIn('£105.00', response.get_data(as_text=True))
        self.assertIn(b'Shop 099', first.data)
        self.assertNotIn(b'Shop 100', first.data)
        self.assertIn(b'Shop 104', second.data)
        self.assertNotIn(b'Shop 099', second.data)
        self.assertEqual(self.client.get(self.url + '&payee_page=3').status_code, 404)

    def test_review_uses_server_report_and_falls_back_when_source_is_stale(self):
        self.sign_in()
        with patch('hq_openai.configured', return_value=True), patch('hq_spending_ai.review_spending') as review:
            review.return_value = dict(status='ready', items=[
                dict(payee='Synthetic software', pence=1980, question='Check the monthly plan.')])
            data = dict(csrf='test', merchant='Do not forward invented records')
            response = self.client.post(self.url, data=data)
            self.assertEqual(response.status_code, 200)
            self.assertIn(b'Check the monthly plan.', response.data)
            report, = review.call_args.args
            self.assertEqual(report['total_pence'], 6485)
            self.assertNotIn(data['merchant'], str(report))
            self.get_source.return_value = dict(self.get_source.return_value, error='Retained snapshot')
            response = self.client.post(self.url, data=data)
            self.assertIn(b'Refresh the connected transactions', response.data)
            self.assertIn(b'Retained snapshot', response.data)
            review.assert_called_once()

    def test_current_transactions_can_be_reviewed_during_jobs_source_outage(self):
        from hq_finance_live_source import source_statuses
        self.sign_in()
        source = self.get_source.return_value
        statuses = source_statuses(source)
        statuses['jobs'] = dict(state='unavailable', refreshed=None, error='Jobs unavailable')
        self.get_source.return_value = dict(source, statuses=statuses, error='Jobs unavailable')
        with patch('hq_openai.configured',return_value=True), patch('hq_spending_ai.review_spending') as review:
            review.return_value = dict(status='ready', items=[])
            response = self.client.post(self.url, data={'csrf':'test'})
            self.assertEqual(response.status_code,200)
            review.assert_called_once()
            self.assertNotIn(b'Jobs unavailable',response.data)

    def test_unavailable_report_evidence_preserves_cash_and_withholds_cutbacks(self):
        from contextlib import nullcontext
        import sqlite3
        from hq_finance_live_source import source_statuses
        self.sign_in()
        source = self.get_source.return_value
        for outage in ('overrides', 'local'):
            with self.subTest(outage=outage):
                statuses = source_statuses(source)
                unavailable = nullcontext()
                if outage == 'overrides':
                    statuses['overrides'] = dict(state='unavailable', refreshed=None, error='Unavailable')
                else:
                    unavailable = patch('hq_money_visual.expense_report', side_effect=sqlite3.OperationalError('offline'))
                self.get_source.return_value = dict(source, statuses=statuses)
                with unavailable, patch('hq_openai.configured',return_value=True), patch('hq_spending_ai.review_spending') as model:
                    result = self.client.post(self.url, data={'csrf':'test'})
                    self.assertEqual(result.status_code, 200)
                    self.assertIn('£64.85', result.get_data(as_text=True))
                    self.assertIn(b'Refresh the expense classifications', result.data)
                    self.assertNotIn(b'Repeated payments under', result.data)
                    model.assert_not_called()
