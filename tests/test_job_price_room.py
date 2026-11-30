import os,tempfile,unittest,uuid
from unittest.mock import patch
from app import app
from hq_job_price_room import calculate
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
