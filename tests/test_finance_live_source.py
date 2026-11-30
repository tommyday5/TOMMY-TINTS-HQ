import unittest
from unittest.mock import patch,Mock
from flask import Flask
from hq_finance_live_source import summarise,jobs
class FinanceLiveTests(unittest.TestCase):
 def test_pots_loans_owner_and_job_value_are_separate(self):
  entries=[dict(ref=str(i),day='2026-11-30',kind=kind,name=name,category='Income',pence=p) for i,(kind,name,p) in enumerate([('Faster payment','Loan',10000),('Card payment','Supplier',-2500),('Bank transfer','Tommy Day',-1000),('Pot transfer','Rent',-5000),('Pot transfer','Rent',5000)])]
  r=summarise(dict(entries=entries,jobs=[dict(day='2026-11-30',service='Paint',tier='Trader',pence=55000)]),'2026-11-01','2026-11-30')
  self.assertEqual(r['incoming'],10000);self.assertEqual(r['outgoing'],3500);self.assertEqual(r['owner'],1000);self.assertEqual(r['pots'],2);self.assertEqual(r['services'],[('Paint',55000)])
  self.assertEqual(summarise(dict(entries=entries),'2026-10-01','2026-10-31')['external'],0)
 def test_jobs_header_duplicate_and_status(self):
  header=['Job ID','Date','Customer','Customer Type','Vehicle/Reg','Service 1']+['']*10+['Quoted Price','Status']
  row=['J1',46356,'Test','Trader','Car','Paint']+['']*10+[550,'Paid']
  with patch('hq_finance_live_source.requests.get') as get:
   get.return_value.json.return_value={'values':[header,row]}
   self.assertEqual(jobs('synthetic')[0]['pence'],55000)
   get.return_value.json.return_value={'values':[header,row,row]}
   with self.assertRaises(ValueError):jobs('synthetic')
   row[-1]='Quoted';get.return_value.json.return_value={'values':[header,row]};self.assertEqual(jobs('synthetic'),[])
 def test_private_cache_refresh_failure_retains_dated_snapshot(self):
  import tempfile,os,json
  from datetime import datetime,timezone
  from unittest.mock import patch
  from app import app
  from customer_request_store import connect
  from hq_finance_live_source import tables,get_source
  with tempfile.TemporaryDirectory() as d,patch.dict(os.environ,HQ_DATA_DIR=d),app.app_context():
   stamp=datetime.now(timezone.utc).isoformat();data=dict(entries=[],jobs=[],job_coverage_version=1,finance={'metrics':[]},refreshed=stamp,latest='2026-11-30')
   with connect() as db:
    tables(db);db.execute('INSERT INTO finance_live_source_snapshot VALUES(1,?,?)',(json.dumps(data),stamp))
   with patch.dict(app.extensions,hq_sheets_connection=lambda:None):
    self.assertIsNone(get_source()['error'])
    failed=get_source(force=True);self.assertIsNotNone(failed['error']);self.assertEqual(failed['latest'],'2026-11-30');self.assertEqual(failed['refreshed'],stamp)

 def test_uk_text_dates_and_excluded_job_coverage(self):
  from hq_finance_live_source import source_job_day
  self.assertEqual(source_job_day('25/06/2026'),'2026-06-25')
  self.assertEqual(source_job_day('2026-06-25'),'2026-06-25')
  self.assertIsNone(source_job_day('26/062026'))
  self.assertIsNone(source_job_day('31/02/2026'))
  self.assertIsNone(source_job_day(float('nan')))
  header=['Job ID','Date','Customer','Customer Type','Vehicle/Reg','Service 1']+['']*10+['Quoted Price','Status']
  def row(ref,day,price,status='Completed'):
   return [ref,day,'Synthetic','Trade','Car','Paint']+['']*10+[price,status]
  with patch('hq_finance_live_source.requests.get') as get:
   get.return_value.json.return_value={'values':[header,row('TEST-1','25/06/2026',120),row('TEST-2','26/062026',100),row('TEST-3','26/06/2026',''),row('TEST-4','27/05/2026',''),row('TEST-5','26/06/2026',50,'Quoted'),row('TEST-6','26/06/2026',0)]}
   records=jobs('synthetic')
  result=summarise(dict(jobs=records,job_coverage_version=1),'2026-06-01','2026-06-30')
  self.assertTrue(result['job_coverage_known'])
  self.assertEqual(result['job_included'],2)
  self.assertEqual(result['job_undated'],1)
  self.assertEqual(result['job_invalid_period'],1)
  self.assertEqual(result['services'],[('Paint',12000)])
  self.assertEqual(result['tiers'],[('Trade',12000)])
  self.assertEqual([j['ref'] for j in result['job_excluded']],['TEST-2','TEST-3'])
  self.assertFalse(summarise(dict(jobs=[]),'2026-06-01','2026-06-30')['job_coverage_known'])

 def test_old_cache_requires_refresh_and_is_explicitly_unverified_on_failure(self):
  import tempfile,os,json
  from datetime import datetime,timezone
  from app import app
  from customer_request_store import connect
  from hq_finance_live_source import tables,get_source
  with tempfile.TemporaryDirectory() as d,patch.dict(os.environ,HQ_DATA_DIR=d),app.app_context():
   stamp=datetime.now(timezone.utc).isoformat()
   data=dict(entries=[],jobs=[],finance={},refreshed=stamp,latest=None)
   with connect() as db:
    tables(db);db.execute('INSERT INTO finance_live_source_snapshot VALUES(1,?,?)',(json.dumps(data),stamp))
   with patch.dict(app.extensions,hq_sheets_connection=lambda:None):
    failed=get_source()
    self.assertIsNotNone(failed['error'])
    self.assertEqual(failed['refreshed'],stamp)
    self.assertFalse(summarise(failed,'2026-06-01','2026-06-30')['job_coverage_known'])
