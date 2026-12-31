import os,tempfile,unittest,uuid
from unittest.mock import patch
from app import app
from hq_job_price_room import calculate, calculate_for_work
from hq_core_records import create_test_job
from hq_auth import issue_session
from hq_auth_store import auth_db
from customer_request_store import connect

class PriceRoomTests(unittest.TestCase):
 def data(self,**kw):
  d=dict(hours='6.5',materials='54',other='0',monthly='6100',growth='0',debt='0',drawings='0',capacity='100',rate='70',offer='550');d.update(kw);return d
 def test_no_double_count_and_floor(self):
  r=calculate(self.data());self.assertEqual(r['floor'],509);self.assertEqual(r['room'],41)
  r=calculate(self.data(debt='1500',growth='1000'));self.assertEqual(r['floor'],613);self.assertEqual(r['shortfall'],63)
 def test_known_job_costs_and_time_are_lower_bounds_not_profit_proof(self):
  cost=dict(labour_minutes=390,material_known_pence=5400,expense_known_pence=1500,partial_known_three_ledger_pence=30000)
  self.assertEqual(calculate_for_work(self.data(other='15'),cost)['floor'],524)
  for changes in ({'hours':'6'},{'materials':'53.99'},{'other':'14.99'}):
   with self.assertRaises(ValueError):calculate_for_work(self.data(**(dict(other='15') | changes)),cost)
  with self.assertRaises(ValueError):calculate_for_work(self.data(other='15'),dict(cost,partial_known_three_ledger_pence=60000))
  missing=dict(labour_minutes=0,material_known_pence=None,expense_known_pence=None,partial_known_three_ledger_pence=None)
  self.assertEqual(calculate_for_work(self.data(),missing)['floor'],509)
 def test_planned_direct_costs_cannot_hide_recorded_labour_shortfall(self):
  from decimal import Decimal
  cost=dict(labour_minutes=60,labour_known_pence=10000,material_known_pence=0,expense_known_pence=0,partial_known_three_ledger_pence=10000)
  values=self.data(hours='1',materials='100',other='20',monthly='0',rate='1',offer='121')
  for changes in ({},{'rate':'99.99','offer':'219.99'},{'rate':'0','materials':'100.004'}):
   with self.assertRaisesRegex(ValueError,'recorded labour plus all expected direct costs'):
    calculate_for_work(dict(values,**changes),cost)
  for changes,expected in (({'rate':'100','offer':'220'},'220.00'),({'rate':'100','materials':'100.004','offer':'220.01'},'220.01'),({'monthly':'10000','offer':'220'},'220.00'),({'rate':'120','offer':'250'},'240.00')):
   self.assertEqual(calculate_for_work(dict(values,**changes),cost)['floor'],Decimal(expected))
  self.assertEqual(calculate_for_work(values,dict(cost,labour_known_pence=None))['floor'],121)
 def test_invalid_missing_and_capacity(self):
  for kw in ({'other':''},{'capacity':'0'},{'hours':'0'},{'offer':'NaN'},{'materials':'-1'}):
   with self.assertRaises(ValueError):calculate(self.data(**kw))
 def test_price_zero_and_long_job(self):
  self.assertEqual(calculate(self.data(offer='0'))['room'],0)
  self.assertEqual(calculate(self.data(hours='10'))['floor'],754)
 def test_owner_csrf_and_read_only_job(self):
  with tempfile.TemporaryDirectory() as d,patch.dict(os.environ,HQ_DATA_DIR=d,HQ_SESSION_SECRET='test',GOOGLE_CLIENT_ID='test',GOOGLE_CLIENT_SECRET='test',HQ_ALLOWED_GOOGLE_EMAIL='owner@example.invalid'),app.app_context():
   job=create_test_job();c=app.test_client();path='/hq/work/'+job+'/price-room'
   self.assertEqual(c.get(path).status_code,302)
   with c.session_transaction() as s,auth_db() as db:s.update(hq_sid=issue_session(db,'owner'),csrf='test',google_sub='owner')
   page=c.get(path);self.assertEqual(page.status_code,200);self.assertIn('no-store',page.headers['Cache-Control'])
   self.assertEqual(c.post(path,data=self.data()).status_code,403)
   r=c.post(path,data=dict(self.data(),csrf='test',revision='0',confirm='yes'));self.assertEqual(r.status_code,200);self.assertIn(b'41.00',r.data)
   with connect() as db:self.assertEqual(db.execute('SELECT revision,price_pence FROM hq_work_records WHERE id=?',(job,)).fetchone()['revision'],0)

 def test_sheet_assumptions_numeric_only_and_read_only(self):
  from unittest.mock import patch,Mock
  import time
  from hq_job_price_room import sheet_assumptions
  with app.app_context(),patch.dict(app.extensions,hq_sheets_connection=lambda:('synthetic-token',time.time()+60)),patch('requests.get') as get:
   response=Mock();response.json.return_value={'values':[['Monthly Overheads',6100],['Monthly Productive Hours',132]]};get.return_value=response
   self.assertEqual(sheet_assumptions(),{'monthly':'6100','capacity':'132'})
   self.assertEqual(get.call_count,1)
   response.json.return_value={'values':[['Monthly Overheads','unknown'],['Monthly Productive Hours',132]]}
   with self.assertRaises(ValueError):sheet_assumptions()

 def test_refresh_preserves_reviewed_inputs_and_missing_job_rate_is_not_guessed(self):
  from hq_job_price_room import defaults
  with tempfile.TemporaryDirectory() as d,patch.dict(os.environ,HQ_DATA_DIR=d,HQ_SESSION_SECRET='test',GOOGLE_CLIENT_ID='test',GOOGLE_CLIENT_SECRET='test',HQ_ALLOWED_GOOGLE_EMAIL='owner@example.invalid'),app.app_context():
   base=dict(labour_minutes=0,material_recorded_total_pence=None,price_pence=None)
   self.assertEqual(defaults(base)[0]['rate'],'')
   for rate in (0,8500,7000):
    self.assertEqual(defaults(dict(base,workshop_plan_comparison={'planned_sale_rate_pence':rate}))[0]['rate'],str(rate//100))
   job=create_test_job();c=app.test_client();path='/hq/work/'+job+'/price-room'
   with c.session_transaction() as s,auth_db() as db:s.update(hq_sid=issue_session(db,'owner'),csrf='test',google_sub='owner')
   self.assertIn(b'formnovalidate',c.get(path).data)
   form=dict(self.data(rate='85',offer='590',other='17'),csrf='test',revision='0',action='refresh')
   with patch('hq_job_price_room.sheet_assumptions',return_value={'monthly':'6200','capacity':'110'}) as refresh:
    result=c.post(path,data=form)
    self.assertEqual(result.status_code,200);refresh.assert_called_once()
    self.assertIn(b'name="hours" type="number" min="0" step="any" value="6.5"',result.data)
    self.assertIn(b'name="rate" type="number" min="0" step="any" value="85"',result.data)
    self.assertIn(b'name="other" type="number" min="0" step="any" value="17"',result.data)
    self.assertIn(b'name="offer" type="number" min="0" step=".01" value="590"',result.data)
    self.assertIn(b'name="monthly" type="number" min="0" step="any" value="6200"',result.data)
    self.assertIn(b'name="capacity" type="number" min="0" step="any" value="110"',result.data)
    self.assertNotIn(b'Within your entered planning floor',result.data)
    stale=c.post(path,data=dict(form,revision='9'))
    self.assertIn(b'This job changed',stale.data)
    refresh.assert_called_once()
   with patch('hq_job_price_room.sheet_assumptions',side_effect=ValueError('Reconnect read-only Sheets')):
    failed=c.post(path,data=form)
    self.assertIn(b'Reconnect read-only Sheets',failed.data)
    self.assertIn(b'name="rate" type="number" min="0" step="any" value="85"',failed.data)
   with connect() as db:
    self.assertEqual(db.execute('SELECT revision FROM hq_work_records WHERE id=?',(job,)).fetchone()['revision'],0)

 def test_locked_price_route_has_exact_job_floor_and_does_not_write(self):
  from hq_work_time import append_work_time
  with tempfile.TemporaryDirectory() as d,patch.dict(os.environ,HQ_DATA_DIR=d,HQ_SESSION_SECRET='test',GOOGLE_CLIENT_ID='test',GOOGLE_CLIENT_SECRET='test',HQ_ALLOWED_GOOGLE_EMAIL='owner@example.invalid'),app.app_context():
   job=create_test_job();c=app.test_client();path='/hq/work/'+job+'/price-room'
   with connect() as db:db.execute("UPDATE hq_work_records SET status='in_progress',price_pence=20000 WHERE id=?",(job,))
   append_work_time(job,dict(operation_id=uuid.uuid4().hex,minutes='60',stage='repair',hourly_cost_pence='9876'),0,'owner')
   with c.session_transaction() as s,auth_db() as db:s.update(hq_sid=issue_session(db,'owner'),csrf='test',google_sub='owner')
   data=dict(csrf='test',revision='1',action='protected_floor',actual_complete='yes',vat_percent='20')
   page=c.post(path,data=data);self.assertIn(b'min="11852" max="20000"',page.data)
   self.assertIn('£118.52'.encode(),page.data)
   self.assertNotIn(b'id="hardFloorSlider"',c.post(path,data=data|{'revision':'0'}).data)
   self.assertNotIn(b'id="hardFloorSlider"',c.post(path,data=data|{'vat_percent':''}).data)
   self.assertNotIn(b'id="hardFloorSlider"',c.post(path,data=data|{'reviewed_total':'98.75'}).data)
   self.assertNotIn(b'id="hardFloorSlider"',c.post(path,data=data|{'actual_complete':''}).data)
   self.assertIn(b'min="13000" max="20000"',c.post(path,data=data|{'reviewed_total':'130','vat_percent':'0'}).data)
   with connect() as db:self.assertEqual(tuple(db.execute('SELECT revision,price_pence FROM hq_work_records WHERE id=?',(job,)).fetchone()),(1,20000))


 def test_private_cash_hourly_scenarios_are_separate_and_fail_closed(self):
  from datetime import date
  from hq_cash_hourly_floor import cash_hours_snapshot
  payload={'valueRanges':[
   {'values':[['Observed 90-day business cash out before pay',4101.656041666667]]},
   {'values':[['Personal cash minimum / month',1500],['Minimum collected cash / month',5601.656041666667]]},
   {'values':[['Latest Bank Date','2026-12-19','','','','','','CURRENT'],['Effective Days',90,'','','','','',81]]}]}
  today=date(2026,12,19)
  cash=cash_hours_snapshot(payload,today)
  self.assertEqual([(h,str(v)) for h,v in cash['scenarios']],[(60,'93.37'),(80,'70.03'),(100,'56.02')])
  self.assertEqual(cash['unreviewed'],81)
  with self.assertRaises(ValueError):cash_hours_snapshot(payload,date(2026,12,28))
  with tempfile.TemporaryDirectory() as d,patch.dict(os.environ,HQ_DATA_DIR=d,HQ_SESSION_SECRET='test',GOOGLE_CLIENT_ID='test',GOOGLE_CLIENT_SECRET='test',HQ_ALLOWED_GOOGLE_EMAIL='owner@example.invalid'),app.app_context():
   job=create_test_job();c=app.test_client();path='/hq/work/'+job+'/price-room'
   with c.session_transaction() as s,auth_db() as db:s.update(hq_sid=issue_session(db,'owner'),csrf='test',google_sub='owner')
   post=dict(csrf='test',revision='0',action='cash_hours')
   with patch('hq_job_price_room.load_cash_hours',return_value=cash) as load:
    self.assertEqual(c.get(path).status_code,200);load.assert_not_called()
    rendered=c.post(path,data=post).get_data(as_text=True);load.assert_called_once()
    self.assertIn('70.03',rendered);self.assertIn('Paid hours haven',rendered)
    self.assertNotIn('id="hardFloorSlider"',rendered)
    self.assertNotIn('<details open><summary>Advanced planning scenarios',rendered)
    selected=c.post(path,data=post|{'planning_paid_hours':'90'}).get_data(as_text=True)
    self.assertIn('62.25',selected);self.assertIn('Your planning estimate',selected)
    self.assertNotIn('Your planning estimate',c.post(path,data=post|{'planning_paid_hours':'0'}).get_data(as_text=True))
   with patch('hq_job_price_room.load_cash_hours',side_effect=ValueError('Connect Google Sheets')):
    rendered=c.post(path,data=post).get_data(as_text=True)
    self.assertIn('Connect Google Sheets',rendered);self.assertNotIn('70.03',rendered)
   with connect() as db:self.assertEqual(db.execute('SELECT revision FROM hq_work_records WHERE id=?',(job,)).fetchone()[0],0)

 def test_planning_route_rejects_labour_under_recovery_and_preserves_native_record(self):
  from hq_work_time import append_work_time
  from hq_work_cost_overview import cost_overview_snapshot
  with tempfile.TemporaryDirectory() as d,patch.dict(os.environ,HQ_DATA_DIR=d,HQ_SESSION_SECRET='test',GOOGLE_CLIENT_ID='test',GOOGLE_CLIENT_SECRET='test',HQ_ALLOWED_GOOGLE_EMAIL='owner@example.invalid'),app.app_context():
   job=create_test_job();c=app.test_client();path='/hq/work/'+job+'/price-room'
   with connect() as db:db.execute("UPDATE hq_work_records SET status='in_progress',price_pence=25000 WHERE id=?",(job,))
   append_work_time(job,dict(operation_id=uuid.uuid4().hex,minutes='60',stage='repair',hourly_cost_pence='10000'),0,'owner')
   before=cost_overview_snapshot(job)
   self.assertEqual(before['labour_known_pence'],10000)
   self.assertEqual(before['labour_minutes'],60)
   self.assertEqual(before['revision'],1)
   self.assertEqual(c.get(path).status_code,302)
   with c.session_transaction() as s,auth_db() as db:s.update(hq_sid=issue_session(db,'owner'),csrf='test',google_sub='owner')
   form=dict(self.data(hours='1',materials='100',other='20',monthly='0',rate='1',offer='121'),csrf='test',revision='1',confirm='yes')
   denied=c.post(path,data=form)
   self.assertEqual(denied.status_code,200)
   self.assertIn('no-store',denied.headers['Cache-Control'])
   self.assertIn(b'recorded labour plus all expected direct costs',denied.data)
   self.assertNotIn(b'Within your entered planning floor',denied.data)
   self.assertNotIn(b'Below your entered planning floor',denied.data)
   self.assertNotIn(b'id="hardFloorSlider"',denied.data)
   self.assertIn(b'name="materials" type="number" min="0" step="any" value="100"',denied.data)
   self.assertIn(b'name="other" type="number" min="0" step="any" value="20"',denied.data)
   self.assertIn(b'name="rate" type="number" min="0" step="any" value="1"',denied.data)
   accepted=c.post(path,data=form|{'rate':'100','offer':'220'})
   self.assertEqual(accepted.status_code,200)
   self.assertIn(b'Within your entered planning floor',accepted.data)
   self.assertIn('£220.00'.encode(),accepted.data)
   self.assertNotIn(b'id="hardFloorSlider"',accepted.data)
   rounded=c.post(path,data=form|{'rate':'100','materials':'100.004','offer':'220.01'})
   self.assertIn('£220.01'.encode(),rounded.data)
   protected=c.post(path,data=dict(csrf='test',revision='1',action='protected_floor',actual_complete='yes',vat_percent='0',reviewed_total='100'))
   self.assertIn(b'id="hardFloorSlider" type="range" min="10000" max="25000"',protected.data)
   after=cost_overview_snapshot(job)
   for key in ('revision','price_pence','labour_minutes','labour_known_pence','material_known_pence','expense_known_pence','partial_known_three_ledger_pence'):
    self.assertEqual(before[key],after[key],key)
