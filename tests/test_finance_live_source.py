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
   stamp=datetime.now(timezone.utc).isoformat();data=dict(entries=[],jobs=[],finance={'metrics':[]},refreshed=stamp,latest='2026-11-30')
   with connect() as db:
    tables(db);db.execute('INSERT INTO finance_live_source_snapshot VALUES(1,?,?)',(json.dumps(data),stamp))
   with patch.dict(app.extensions,hq_sheets_connection=lambda:None):
    self.assertIsNone(get_source()['error'])
    failed=get_source(force=True);self.assertIsNotNone(failed['error']);self.assertEqual(failed['latest'],'2026-11-30');self.assertEqual(failed['refreshed'],stamp)
