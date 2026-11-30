"""Gross debit reconciliation and owner-approved report classification on synthetic data."""
from contextlib import closing
from copy import deepcopy
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from app import app
from customer_request_store import connect
from hq_assistant_local import _saved_finance_source
from hq_auth import issue_session
from hq_auth_store import auth_db
from hq_expense_calibration import expense_report, set_report_use
from hq_finance_live_source import tables
from hq_monzo_sheet_classifications import Conflict, save
from hq_spending_labels import RULE_RANGE, TITLE, attach_spending_labels, parse_rules
from hq_spending_reader import build_spending_report


START, END = '2024-10-01', '2024-10-31'


def payment(ref, amount, category='General', **fields):
    defaults = dict(day=START, name='Example vendor', kind='Card payment',
                    evidence='1' * 64, legacy_evidence='2' * 64, legacy_category=None)
    return {**defaults, 'ref': ref, 'pence': amount, 'category': category, **fields}


class ExpenseCalibrationTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(dir=Path(__file__).resolve().parents[1])
        self.addCleanup(folder.cleanup)
        context = patch.dict(os.environ, HQ_DATA_DIR=folder.name, HQ_SESSION_SECRET='synthetic',
                             GOOGLE_CLIENT_ID='test', GOOGLE_CLIENT_SECRET='test',
                             HQ_ALLOWED_GOOGLE_EMAIL='owner@example.invalid')
        context.start()
        self.addCleanup(context.stop)
        self.enterContext(app.app_context())

    def report(self, rows, page=1):
        with closing(connect()) as db:
            entries, report = expense_report(db, rows, START, END, page)
        self.assertEqual(sum(group['pence'] for group in report['groups']), report['total'])
        return entries, report, {group['key']: group['pence'] for group in report['groups']}

    def use(self, entry, proposal=1, expected=0, enable=True):
        with closing(connect()) as db, db:
            return set_report_use(db, entry, proposal, expected, enable, 'owner')

    def propose(self, entry, category, lines=None, revision=0):
        return save(entry, entry['evidence'], revision, category, 'owner', entry['legacy_evidence'], lines)

    def test_rule_details_respect_unknowns_and_tie_to_cash(self):
        rows = [
            payment('fuel', -1234, 'Travel', bill_detail='Fuel'),
            payment('water', -123, 'Bills', bill_detail='Valeting Water'),
            payment('rent', -30000, 'Invoice', bill_detail='Rent/Unit'),
            payment('finance', -5599, 'Invoice', bill_detail='Finance'),
            payment('travel', -100, 'Travel'),
            payment('mixed', -45, 'Software', name='Example mixed'),
            payment('mixed_again', -45, 'Software', name='Example mixed', day=END),
            payment('conflict', -450, 'General', name='Example conflict'),
            payment('owner', -355, 'Director pay/loan'),
            payment('old_override', -321, 'Travel', legacy_category='Materials', bill_detail='Fuel'),
            payment('transfer', -800, legacy_category='internal_transfer', bill_detail='Fuel'),
            payment('pot', -8999, kind='Pot transfer'),
            payment('positive', 1999), payment('zero', 0),
            payment('lastmonth', -50, day='2024-09-30'),
        ]
        rules = parse_rules(dict(range=RULE_RANGE, values=[[TITLE], ['example mixed', 'Review'],
            ['example conflict', 'Paint'], ['example conflict', 'Equipment']]))
        attach_spending_labels(rows, rules)
        original = deepcopy(rows)
        view, report, amounts = self.report(rows)
        self.assertEqual(rows, original)
        self.assertEqual(report['count'], 11)
        self.assertEqual(amounts, dict(confirmed=0, suggested=31678, other=800, review=6594))
        self.assertEqual((view[0]['reader_category'], view[9].get('bill_detail')), ('Fuel', None))
        self.assertNotIn('reader_category', view[1])  # Bills stays discoverable by payee.
        queue = {row['ref']: row for row in report['queue']}
        self.assertEqual(queue['water']['purpose'], 'Valeting water')
        self.assertEqual(queue['rent']['purpose'], 'Workshop rent')
        self.assertEqual(queue['finance']['purpose'], 'Finance')
        self.assertEqual(queue['mixed']['basis'], 'Payee rule needs review')
        self.assertEqual(queue['conflict']['basis'], 'Conflicting payee rules')
        self.assertEqual(queue['travel']['purpose'], 'Travel')
        self.assertEqual(build_spending_report(view, START, END)['review_items'], [])

    def test_consent_splits_staleness_and_withdrawal(self):
        entry = payment('tx_mixed', -1107, 'Travel', bill_detail='Fuel')
        lines = [dict(category='materials', pence=-300), dict(category='materials', pence=-100),
                 dict(category='director_drawings', pence=-700), dict(category='unclassified', pence=-7)]
        self.propose(entry, 'split', lines)
        self.assertEqual(self.report([entry])[2]['suggested'], 1107)
        self.assertEqual(self.use(entry), 1)
        self.assertEqual(self.use(entry), 1)
        view, report, amounts = self.report([entry])
        self.assertEqual(amounts, dict(confirmed=400, other=700, review=7, suggested=0))
        self.assertEqual([(r['count'], r['pence']) for r in report['groups'] if r['key'] == 'confirmed'], [(1, 400)])
        self.assertEqual((report['count'], report['calibrated'], report['queue'][0]['unresolved_share']), (1, 1, 7))
        gross = build_spending_report(view, START, END)
        self.assertEqual((gross['categories'][0]['name'], gross['count'], gross['total_pence']),
                         ('Split payment', 1, 1107))
        for changed in (dict(entry, evidence='4' * 64), dict(entry, legacy_evidence='3' * 64),
                        dict(entry, legacy_evidence=None)):
            view, report, amounts = self.report([changed])
            self.assertEqual((amounts['review'], report['stale_count'], report['calibrated']), (1107, 1, 0))
            self.assertTrue(view[0]['hold_review'])
        self.propose(entry, 'insurance', revision=1)
        self.assertEqual(self.report([entry])[2]['review'], 1107)
        with self.assertRaises(Conflict):
            self.use(entry, proposal=1, expected=1)
        self.assertEqual(self.use(entry, proposal=2, expected=1), 2)
        self.assertEqual(self.report([entry])[2]['confirmed'], 1107)
        self.assertEqual(self.use(entry, proposal=2, expected=2, enable=False), 3)
        self.assertEqual(self.report([entry])[2]['suggested'], 1107)

    def test_unverified_prior_payment_cannot_establish_a_repeat_charge(self):
        current = payment("upcoming", -1050, "Software")
        previous = payment("previous", -1050, "Software", day="2024-09-15", rule_issue="conflict")
        view, _, _ = self.report([current, previous])
        self.assertEqual(build_spending_report(view, START, END)["review_items"], [])

    def test_reject_ineligible_entries(self):
        for entry, category in ((payment('pot', -55, kind='Pot transfer'), 'fuel'),
                                (payment('credit', 10), 'fuel'), (payment('unsorted', -66), 'unclassified')):
            self.propose(entry, category)
            with self.assertRaises(ValueError):
                self.use(entry)

    def test_money_reader_and_readonly_chat_snapshot_use_the_same_categories(self):
        entry = payment('tx_payment', -1001, 'Travel', bill_detail='Fuel')
        source = dict(refreshed='2024-10-31T12:00:00+00:00', entries=[entry], spending_labels_available=True)
        self.propose(entry, 'materials')
        self.use(entry)
        with closing(connect()) as db, db:
            tables(db)
            db.execute('INSERT INTO finance_live_source_snapshot VALUES(1,?,?)',
                       (json.dumps(source), source['refreshed']))
        chat = _saved_finance_source(START, END)
        self.assertEqual(chat['entries'][0]['reader_category'], 'Materials')
        with closing(connect()) as db:
            saved = json.loads(db.execute('SELECT data FROM finance_live_source_snapshot').fetchone()[0])
            self.assertEqual(saved, source)
        client = app.test_client()
        with client.session_transaction() as session, auth_db() as db:
            session.update(hq_sid=issue_session(db, 'owner'), csrf='test', google_sub='owner')
        query = dict(period='custom', start=START, end=END)
        with patch('hq_finance_live_source.get_source', return_value=source):
            for route in ('visual', 'spending-reader'):
                response = client.get('/hq/finance/' + route, query_string=query)
                self.assertEqual(response.status_code, 200)
                body = response.get_data(as_text=True)
                self.assertIn('Owner-confirmed operating spend</span><strong>£10.01', body)
                self.assertIn('Materials</dt><dd>£10.01', body)
            source['entries'] = [dict(entry, pence=200, ref='credit')]
            zero = client.get('/hq/finance/spending-reader', query_string=query)
            self.assertIn('£0.00 paid out across 0 non-pot payments', zero.get_data(as_text=True))
            source['entries'] = []
            missing = client.get('/hq/finance/spending-reader', query_string=query)
            self.assertIn('expense total is unknown', missing.get_data(as_text=True))

    def test_bill_remains_visible_after_approval_without_increasing_money_out(self):
        from datetime import date
        from hq_assistant_local import _spending_reply

        bill = payment("tx_water", -7001, "Bills", name="Workshop water")
        self.propose(bill, "rent_utilities")
        self.use(bill)
        entries = [bill, payment("tx_refund", 100, "Bills"), payment("tx_pot", -1000, "Bills", kind="Pot transfer"),
                   payment("tx_fuel", -1999, "Fuel"), payment("tx_earlier", -999, "Bills", day="2026-09-30")]
        source = dict(refreshed="2026-10-31T12:00:00+00:00", entries=entries)
        view, expenses, amounts = self.report(entries)
        report = build_spending_report(view, START, END)
        self.assertEqual(report["total_pence"], expenses["total"])
        self.assertEqual(report["total_pence"], 9000)
        self.assertEqual(amounts["confirmed"], 7001)
        self.assertEqual(report["source_bills"]["pence"], 7001)
        self.assertEqual(report["source_bills"]["count"], 1)
        self.assertEqual(report["source_bills"]["payees"][0]["purpose"], "Rent and utilities")
        self.assertNotIn("Bills", [group["name"] for group in report["categories"]])
        with closing(connect()) as db, db:
            tables(db)
            db.execute("INSERT INTO finance_live_source_snapshot VALUES(1,?,?)",
                       (json.dumps(source), source["refreshed"]))
        answer = _spending_reply("bills", date.fromisoformat(START), date.fromisoformat(END))
        self.assertIn("Workshop water (Rent and utilities, HQ category) — £70.01", answer)
        client = app.test_client()
        with client.session_transaction() as session, auth_db() as db:
            session.update(hq_sid=issue_session(db, "owner"), csrf="test", google_sub="owner")
        with patch("hq_finance_live_source.get_source", return_value=source):
            response = client.get("/hq/finance/spending-reader", query_string={"period":"custom","start":START,
                                                                              "end":END,"bill_page":1})
        self.assertEqual(response.status_code, 200)
        html = response.get_data(as_text=True)
        self.assertIn('id="sr-source-bills" open', html)
        self.assertIn('Payments originally labelled Bills · £70.01', html)
        self.assertIn('Rent and utilities · HQ category', html)
        self.assertIn('class="sr-total">£90.00', html)
