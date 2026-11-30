import os,tempfile,unittest,uuid
from datetime import date
from unittest.mock import patch
from app import app
from customer_request_store import connect
from hq_native_finance import schema
from hq_money_visual import period,report
from hq_finance_live_source import JOB_COVERAGE_VERSION
from hq_auth import issue_session
from hq_auth_store import auth_db
class MoneyVisualTests(unittest.TestCase):
 def test_period(self):
  self.assertEqual(period('30',date(2026,11,30)),('2026-11-01','2026-11-30'))
  self.assertEqual(period('month',date(2026,11,4)),('2026-11-01','2026-11-04'))
  for mode in ['bad','custom']:
   with self.assertRaises(ValueError):period(mode,date(2026,11,30))
 def test_classification_cash_and_security(self):
  with tempfile.TemporaryDirectory() as d,patch.dict(os.environ,HQ_DATA_DIR=d,HQ_SESSION_SECRET='test',GOOGLE_CLIENT_ID='test',GOOGLE_CLIENT_SECRET='test',HQ_ALLOWED_GOOGLE_EMAIL='owner@example.invalid'),app.app_context():
   with connect() as db:
    schema(db)
    for category,amount,reviewed in [('customer_income',10000,1),('loan',20000,1),('director_drawings',-2000,1),('materials',-3000,1),('customer_income',5000,0)]:
     db.execute('INSERT INTO finance_transactions VALUES(?,?,?,?,?,?,0)',(uuid.uuid4().hex,'2026-11-29','synthetic',amount,category,reviewed))
   r=report('2026-11-01','2026-11-30');self.assertEqual(r['income'],10000);self.assertEqual(r['drawings'],2000);self.assertEqual(r['pending'],1);self.assertFalse(r['coverage'])
   c=app.test_client();self.assertEqual(c.get('/hq/finance/visual').status_code,302)
   with c.session_transaction() as s,auth_db() as db:s.update(hq_sid=issue_session(db,'owner'),csrf='test',google_sub='owner')
   page=c.get('/hq/finance/visual');self.assertEqual(page.status_code,200);self.assertIn('no-store',page.headers['Cache-Control']);self.assertIn(b'not live banking',page.data)
   self.assertEqual(c.get('/hq/finance/visual?period=custom&start=2030-01-01&end=2030-02-01').status_code,400)
 def test_statement_movements_remain_separate_from_native_entries(self):
  from hq_statement_evidence import prepare,save,withdraw
  with tempfile.TemporaryDirectory() as d,patch.dict(os.environ,HQ_DATA_DIR=d,HQ_SESSION_SECRET='test'),app.app_context():
   csv='id,pence,ccy,date\na,500,GBP,2026-11-01T12:00:00Z\nb,-100,GBP,2026-11-02T12:00:00Z\n'
   mapping=dict(transaction_id='id',amount_pence='pence',currency='ccy',booked_at='date')
   p=prepare(csv,mapping,'synthetic','2026-11-01','2026-11-30',1000,1400);batch=save(p,p['stamp'],'owner')
   r=report('2026-11-01','2026-11-30');self.assertEqual(r['bank_in'],500);self.assertEqual(r['bank_out'],100);self.assertEqual(r['income'],0);self.assertEqual(r['balances'][0]['balance'],1400)
   withdraw(batch,'synthetic','owner');r=report('2026-11-01','2026-11-30');self.assertFalse(r['coverage']);self.assertEqual(r['bank_in'],0)


class ConnectedMoneyVisualTests(unittest.TestCase):
    def test_feed_cards_and_categories_appear_once_and_zero_value_job_renders(self):
        day = '2024-11-15'
        entry = dict(day=day, kind='Bank transfer', name='Synthetic supplier')
        source = dict(
            refreshed=day, latest=day, error=None, job_coverage_version=JOB_COVERAGE_VERSION,
            finance=dict(metrics=[dict(key='bank', source='Test workbook', pence=10320)],
                         bank_data_date=day, stale=False, bank_status='Available'),
            entries=[
                dict(entry, category='Income', pence=10050),
                dict(entry, category='Materials', pence=-10232),
                dict(entry, name='Tommy Day', category='Transfers', pence=-2113),
                dict(entry, kind='Pot transfer', category='Savings', pence=-3000),
            ],
            jobs=[dict(ref='TEST-ZERO', day=day, tier='Trade', service='Test repair', pence=0)],
        )
        with tempfile.TemporaryDirectory() as directory, patch.dict(
            os.environ, HQ_DATA_DIR=directory, HQ_SESSION_SECRET='test',
            GOOGLE_CLIENT_ID='test', GOOGLE_CLIENT_SECRET='test',
            HQ_ALLOWED_GOOGLE_EMAIL='owner@example.invalid',
        ), app.app_context(), patch('hq_finance_live_source.get_source', return_value=source):
            client = app.test_client()
            with client.session_transaction() as session, auth_db() as db:
                session.update(hq_sid=issue_session(db, 'owner'), csrf='test', google_sub='owner')
            page = client.get('/hq/finance/visual?period=custom&start=2024-11-01&end=2024-11-30')

        self.assertEqual(page.status_code, 200)
        html = page.get_data(as_text=True)
        for amount in ('£103.20', '£100.50', '£123.45', '−£22.95', '£21.13'):
            with self.subTest(amount=amount):
                self.assertEqual(html.count(f'<div class="value">{amount}</div>'), 1)
        self.assertEqual(html.count('<span class="sr-category-name">Materials</span>'), 1)
        self.assertIn('Synthetic supplier', html)
        self.assertEqual(html.count('<h3>Transfers labelled Tommy Day</h3>'), 1)
        self.assertIn('1 source job included in this period', html)
        self.assertIn('<p>Test repair · £0.00</p>', html)
        self.assertIn('<p>Trade · £0.00</p>', html)
        self.assertIn('class="fill gold" style="--width:0%"', html)
        self.assertIn('href="/hq/finance/monzo-invoice-match"', html)
        self.assertIn('href="/hq/finance/receipt-statement-links"', html)
