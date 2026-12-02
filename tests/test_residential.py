import os,tempfile,unittest,uuid,re
from unittest.mock import patch
from app import app
from customer_request_store import connect,create_request
from hq_core_records import create_test_job,read_work_record
from hq_auth import issue_session
from hq_auth_store import auth_db
from hq_residential import calculate
P={'Retail Labour Rate':'85','Trader Labour Rate':'70','Mobile Free One-Way Miles':'10','Dynamic Mileage Rate':'0.56'}
class ResidentialTests(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory(dir=os.path.dirname(os.path.dirname(__file__)));self.addCleanup(self.tmp.cleanup)
  env=patch.dict(os.environ,HQ_DATA_DIR=self.tmp.name,HQ_SESSION_SECRET='test',GOOGLE_CLIENT_ID='test',GOOGLE_CLIENT_SECRET='test',HQ_ALLOWED_GOOGLE_EMAIL='owner@example.invalid');env.start();self.addCleanup(env.stop)
  ctx=app.app_context();ctx.push();self.addCleanup(ctx.pop)
  wid=create_test_job()
  with connect() as db:self.cid=db.execute('SELECT customer_id FROM hq_work_records WHERE id=?',(wid,)).fetchone()[0]
  self.c=app.test_client()
  with self.c.session_transaction() as s,auth_db() as db:s.update(hq_sid=issue_session(db,'owner'),google_sub='owner',csrf='test')
  self.form={'csrf':'test','action':'preview','operation':uuid.uuid4().hex,'customer_id':self.cid,'address':'Synthetic property','film_description':'Synthetic film','hours':'2','metres':'3.5','film_rate':'12','tier':'retail','mobile':'yes','one_way_miles':'15'}
 def test_new_customer_property_job_from_jobs_and_retry(self):
  op=uuid.uuid4().hex
  first=dict(csrf='test', operation_id=op, service='Residential Window Tinting', kind='job',
             customer_name='Synthetic Homeowner', phone='07700 999981', notes='Three upstairs windows')
  page=self.c.post('/hq/work/new',data=first)
  self.assertEqual(page.status_code,200)
  self.assertIn(b'Save residential job card',page.data)
  self.assertIn(b'value="Synthetic Homeowner"',page.data)
  data=dict(csrf='test', operation=op, action='save_job', customer_id='new', customer_name=first['customer_name'],
            phone=first['phone'], notes=first['notes'],address='Example house 42')
  with patch('hq_residential.rules', side_effect=AssertionError):
   saved=self.c.post('/hq/residential-tinting',data=data)
   self.assertEqual(saved.status_code,303)
   self.assertEqual(self.c.post('/hq/residential-tinting',data=data).location,saved.location)
   conflict=self.c.post('/hq/residential-tinting',data=dict(data,address='Different house'))
   self.assertEqual(conflict.status_code,409)
  with connect() as db:
   rows=db.execute('SELECT * FROM hq_customers WHERE phone=?',(first['phone'],)).fetchall()
   self.assertEqual(len(rows),1)
   cid=rows[0]['id']
   self.assertEqual(db.execute('SELECT count(*) FROM hq_vehicles WHERE customer_id=?',(cid,)).fetchone()[0],0)
   self.assertEqual(db.execute('SELECT count(*) FROM hq_property_jobs WHERE customer_id=?',(cid,)).fetchone()[0],1)
  self.assertIn(first['notes'].encode(),self.c.get(saved.location).data)
  for path in ['/hq/jobs?q=Homeowner','/hq/customers/'+cid,'/hq/jobs/history?q=Homeowner']:
   self.assertIn(saved.location.encode(),self.c.get(path).data)
  self.assertEqual(app.test_client().get(saved.location).status_code,302)

 def test_edit_saved_property_draft_is_revisioned_and_private(self):
  data=dict(self.form, action='save_job',notes='Initial scope')
  with patch('hq_residential.rules',side_effect=AssertionError):
   saved=self.c.post('/hq/residential-tinting',data=data)
  self.assertEqual(saved.status_code,303)
  path=saved.location
  edit=dict(csrf='test',operation=uuid.uuid4().hex,revision='0',confirm='yes',
            reason='Customer confirmed scope',address='Revised property',notes='Revised scope',
            film_description='Revised film')
  self.assertEqual(app.test_client().post(path,data=edit).status_code,302)
  self.assertEqual(self.c.post(path,data=dict(edit,csrf='bad')).status_code,403)
  self.assertEqual(self.c.post(path,data=dict(edit,confirm='no')).status_code,400)
  self.assertEqual(self.c.post(path,data=dict(edit,address='')).status_code,400)
  self.assertEqual(self.c.post(path,data=edit).status_code,303)
  self.assertEqual(self.c.post(path,data=edit).status_code,303)
  self.assertEqual(self.c.post(path,data=dict(edit,notes='Different scope')).status_code,409)
  self.assertEqual(self.c.post(path,data=dict(edit,operation=uuid.uuid4().hex)).status_code,409)
  page=self.c.get(path)
  self.assertIn(b'Revised scope',page.data)
  self.assertIn(b'Revised property',page.data)
  self.assertIn(b'Customer confirmed scope',page.data)
  with connect() as db:
   card=db.execute('SELECT * FROM hq_property_jobs WHERE id=?',(data['operation'],)).fetchone()
   self.assertEqual(card['customer_id'],self.cid)
   self.assertEqual(card['address'],'Revised property')
   event=db.execute('SELECT * FROM hq_property_job_edits WHERE job_id=?',(data['operation'],)).fetchall()
   self.assertEqual(len(event),1)
   self.assertIn('Initial scope',event[0]['before_details'])
   self.assertIn('Revised scope',event[0]['after_details'])
   self.assertEqual(db.execute('SELECT count(*) FROM hq_residential_quotes').fetchone()[0],0)
  self.assertEqual(self.c.post('/hq/residential-tinting',data=data).location,path)
  self.assertIn(b'Revised scope',self.c.get(path).data)

 def test_property_draft_estimate_association_is_private_reversible_and_revision_bound(self):
  url='/hq/residential-tinting'
  with patch('hq_residential.rules',return_value=P):
   preview=self.c.post(url,data=self.form)
   signature=re.search(rb'name="stamp" value="([a-f0-9]+)"',preview.data)[1].decode()
   estimate=self.c.post(url,data=dict(self.form,action='save',confirm='yes',stamp=signature))
  self.assertEqual(estimate.status_code,303)
  qid=estimate.location.split('quote=')[1]
  def draft(address):
   return self.c.post(url,data=dict(self.form,operation=uuid.uuid4().hex,action='save_job',address=address)).location
  card=draft(self.form['address'])
  duplicate=draft(self.form['address'])
  mismatch=draft('Different property')
  self.assertIn(qid.encode(),self.c.get(card).data)
  self.assertNotIn(qid.encode(),self.c.get(mismatch).data)
  op=dict(csrf='test',operation=uuid.uuid4().hex,revision='0',job_revision='0',action='link',quote_id=qid,
          reason='Reviewed exact property estimate',confirm='yes')
  link=card+'/estimate'
  self.assertEqual(app.test_client().post(link,data=op).status_code,302)
  self.assertEqual(self.c.post(link,data=dict(op,csrf='bad')).status_code,403)
  self.assertEqual(self.c.post(mismatch+'/estimate',data=op).status_code,409)
  self.assertEqual(self.c.post(link,data=op).status_code,303)
  self.assertEqual(self.c.post(link,data=op).status_code,303)
  self.assertEqual(self.c.post(duplicate+'/estimate',data=dict(op,operation=uuid.uuid4().hex)).status_code,409)
  self.assertIn(b'Matches reviewed draft revision',self.c.get(card).data)
  edit=dict(csrf='test',operation=uuid.uuid4().hex,revision='0',confirm='yes',reason='Scope changed',
            address=self.form['address'],notes='New scope',film_description='New film')
  self.assertEqual(self.c.post(card,data=edit).status_code,303)
  self.assertIn(b'Draft changed',self.c.get(card).data)
  withdraw=dict(op,operation=uuid.uuid4().hex,revision='1',action='unlink',quote_id='',reason='Withdraw stale estimate')
  self.assertEqual(self.c.post(link,data=withdraw).status_code,409)
  withdraw['job_revision']='1'
  self.assertEqual(self.c.post(link,data=withdraw).status_code,303)
  self.assertEqual(self.c.post(link,data=withdraw).status_code,303)
  self.assertEqual(self.c.post(duplicate+'/estimate',data=dict(op,operation=uuid.uuid4().hex)).status_code,303)
  with connect() as db:
   self.assertEqual(db.execute('SELECT count(*) FROM hq_property_quote_events').fetchone()[0],3)
   self.assertEqual(db.execute('SELECT count(*) FROM hq_residential_quotes').fetchone()[0],1)
   self.assertEqual(db.execute('SELECT count(*) FROM hq_work_records').fetchone()[0],1)
  self.assertEqual(app.test_client().get(card).status_code,302)

 def test_inline_new_customer_estimate_creates_contact_only_on_confirm(self):
  data=dict(self.form,customer_id='new',customer_name='New homeowner',email='residential@example.invalid')
  with patch('hq_residential.rules',return_value=P):
   preview=self.c.post('/hq/residential-tinting',data=data)
   self.assertEqual(preview.status_code,200)
   with connect() as db:
    self.assertFalse(db.execute('SELECT id FROM hq_customers WHERE email=?',(data['email'],)).fetchone())
   signature=re.search(rb'name="stamp" value="([a-f0-9]+)"',preview.data)[1].decode()
   final=dict(data,action='save',confirm='yes',stamp=signature)
   saved=self.c.post('/hq/residential-tinting',data=final)
   self.assertEqual(saved.status_code,303)
   self.assertEqual(self.c.post('/hq/residential-tinting',data=final).location,saved.location)
   self.assertIn(b'New homeowner',self.c.get(saved.location).data)

 def test_price_and_mobile_boundary_no_overhead_added(self):
  r=calculate(self.form,P);self.assertEqual((r['labour'],r['film'],r['travel'],r['total']),('170.00','42.00','5.60','217.60'))
  self.assertEqual(calculate({**self.form,'tier':'trade'},P)['labour'],'140.00')
  self.assertEqual(calculate({**self.form,'one_way_miles':'10'},P)['travel'],'0.00')
  for key in ('hours','metres','film_rate','one_way_miles'):
   with self.assertRaises(ValueError):calculate({**self.form,key:''},P)
 def test_preview_save_replay_pdf_and_owner_isolation(self):
  url='/hq/residential-tinting'
  self.assertEqual(app.test_client().get(url).status_code,302)
  self.assertEqual(self.c.post(url,data={**self.form,'csrf':'bad'}).status_code,403)
  with patch('hq_residential.rules',return_value=P):
   preview=self.c.post(url,data=self.form);self.assertEqual(preview.status_code,200)
   stamp=re.search(rb'name="stamp" value="([a-f0-9]+)"',preview.data)[1].decode()
   saved=self.c.post(url,data={**self.form,'action':'save','confirm':'yes','stamp':stamp});self.assertEqual(saved.status_code,303)
   self.assertEqual(self.c.post(url,data={**self.form,'action':'save','confirm':'yes','stamp':stamp}).status_code,303)
  with connect() as db:self.assertEqual(db.execute('SELECT count(*) FROM hq_residential_quotes').fetchone()[0],1)
  page=self.c.get(saved.location);self.assertIn(b'217.60',page.data);self.assertIn('no-store',page.headers['Cache-Control'])
  pdf=self.c.get(saved.location+'&format=pdf');self.assertEqual(pdf.status_code,200);self.assertTrue(pdf.data.startswith(b'%PDF-'))
 def test_changed_rules_block_approval_and_residential_enquiry_needs_no_vehicle(self):
  with patch('hq_residential.rules',return_value=P):
   page=self.c.post('/hq/residential-tinting',data=self.form);stamp=re.search(rb'name="stamp" value="([a-f0-9]+)"',page.data)[1].decode()
  with patch('hq_residential.rules',return_value={**P,'Dynamic Mileage Rate':'0.60'}):
   self.assertEqual(self.c.post('/hq/residential-tinting',data={**self.form,'action':'save','confirm':'yes','stamp':stamp}).status_code,409)
  rid=create_request({'kind':'quote','service':'Residential Window Tinting','name':'Synthetic Owner','email':'home@example.invalid','phone':'07700900111','notes':'House windows and address to review','privacy_acknowledged':True},'synthetic')
  with connect() as db:self.assertEqual(db.execute('SELECT vehicle_make FROM customer_requests WHERE id=?',(rid,)).fetchone()[0],'')
  public=self.c.get('/static/customer-booking-preview.html');self.assertIn(b'Residential window tinting',public.data)

 def test_saved_estimate_exact_enquiry_link_and_reversible_history(self):
  url='/hq/residential-tinting'
  with patch('hq_residential.rules',return_value=P):
   preview=self.c.post(url,data=self.form); stamp=re.search(rb'name="stamp" value="([a-f0-9]+)"',preview.data)[1].decode()
   saved=self.c.post(url,data={**self.form,'action':'save','confirm':'yes','stamp':stamp})
  self.assertEqual(saved.status_code,303)
  quote_id=saved.location.split('quote=')[1]
  with connect() as db:
   person=dict(db.execute('SELECT name,email,phone FROM hq_customers WHERE id=?',(self.cid,)).fetchone())
   counts=lambda: tuple(db.execute('SELECT count(*) FROM '+t).fetchone()[0] for t in ('hq_customers','hq_vehicles','hq_work_records','hq_residential_quotes'))
   before=counts()
  data={'kind':'quote','service':'Residential Window Tinting',**person,'notes':'Synthetic property windows','privacy_acknowledged':True}
  rid=create_request(data,'link-test')
  other=create_request({**data,'name':'Different customer'},'other-test')
  page=self.c.get(saved.location)
  self.assertIn(rid.encode(),page.data); self.assertNotIn(other.encode(),page.data)
  token=re.search(rb'<option value="('+rid.encode()+rb':[a-f0-9]{64})"',page.data)[1].decode()
  op={'csrf':'test','operation':uuid.uuid4().hex,'revision':'0','action':'link','source':token,'basis':'Reviewed synthetic enquiry','confirm':'yes'}
  path=url+'/'+quote_id+'/source'
  self.assertEqual(app.test_client().post(path,data=op).status_code,302)
  self.assertEqual(self.c.post(path,data={**op,'csrf':'bad'}).status_code,403)
  self.assertEqual(self.c.post(path,data={**op,'source':other+':'+token.split(':')[1]}).status_code,409)
  with connect() as db: db.execute('UPDATE customer_requests SET notes=? WHERE id=?',('Changed windows',rid))
  self.assertEqual(self.c.post(path,data=op).status_code,409)
  page=self.c.get(saved.location)
  op['source']=re.search(rb'<option value="('+rid.encode()+rb':[a-f0-9]{64})"',page.data)[1].decode()
  self.assertEqual(self.c.post(path,data=op).status_code,303)
  self.assertEqual(self.c.post(path,data=op).status_code,303)
  self.assertEqual(self.c.post(path,data={**op,'operation':uuid.uuid4().hex}).status_code,409)
  self.assertIn(b'Source still matches',self.c.get(saved.location).data)
  with connect() as db: db.execute('UPDATE customer_requests SET status=? WHERE id=?',('closed',rid))
  self.assertIn(b'Source changed',self.c.get(saved.location).data)
  withdraw={**op,'operation':uuid.uuid4().hex,'revision':'1','action':'unlink','source':'','basis':'Withdraw obsolete match'}
  self.assertEqual(self.c.post(path,data=withdraw).status_code,303)
  self.assertEqual(self.c.post(path,data=withdraw).status_code,303)
  self.assertIn(b'No active enquiry link',self.c.get(saved.location).data)
  with connect() as db:
   self.assertEqual(db.execute('SELECT count(*) FROM hq_residential_source_events').fetchone()[0],2)
   after=tuple(db.execute('SELECT count(*) FROM '+t).fetchone()[0] for t in ('hq_customers','hq_vehicles','hq_work_records','hq_residential_quotes'))
   self.assertEqual(before,after)
   self.assertEqual(db.execute('SELECT status FROM customer_requests WHERE id=?',(rid,)).fetchone()[0],'closed')
  self.assertTrue(self.c.get(saved.location+'&format=pdf').data.startswith(b'%PDF-'))


 def test_publication_owner_review_and_scoped_customer_response(self):
  from hq_native_work import create_native_work, native_work_record
  url='/hq/residential-tinting'
  with patch('hq_residential.rules',return_value=P):
   preview=self.c.post(url,data=self.form)
   stamp=re.search(rb'name="stamp" value="([a-f0-9]+)"',preview.data)[1].decode()
   saved=self.c.post(url,data={**self.form,'action':'save','confirm':'yes','stamp':stamp})
  quote_id=saved.location.split('quote=')[1]
  path=url+'/'+quote_id+'/publication'
  customer_path='/customer/residential-estimates'
  self.assertEqual(app.test_client().get(path).status_code,302)
  self.assertEqual(app.test_client().get(customer_path).status_code,302)
  self.assertNotIn(b'Publish to customer account',self.c.get(path).data)
  with connect() as db:
   person=dict(db.execute('SELECT name,email,phone FROM hq_customers WHERE id=?',(self.cid,)).fetchone())
  rid=create_request({'kind':'quote','service':'Residential Window Tinting',**person,'notes':'PRIVATE ENQUIRY DETAILS','privacy_acknowledged':True},'publication-test')
  token=re.search(rb'<option value="('+rid.encode()+rb':[a-f0-9]{64})"',self.c.get(saved.location).data)[1].decode()
  link={'csrf':'test','operation':uuid.uuid4().hex,'revision':'0','action':'link','source':token,'basis':'Reviewed exact property','confirm':'yes'}
  self.assertEqual(self.c.post(url+'/'+quote_id+'/source',data=link).status_code,303)
  def signin(cid):
   response=self.c.post('/hq/customers/'+cid+'/portal-access',data={'csrf':'test','action':'issue','operation_id':uuid.uuid4().hex})
   self.assertEqual(response.status_code,200,response.get_data(as_text=True))
   code=re.search(rb'<code id="access-code">([A-Za-z0-9_-]+)</code>',response.data)[1].decode()
   client=app.test_client()
   client.get('/customer/login')
   with client.session_transaction() as s: csrf=s['customer_portal_login_csrf']
   self.assertEqual(client.post('/customer/login',data={'csrf':csrf,'code':code}).status_code,303)
   return client
  customer=signin(self.cid)
  other_work=create_native_work({'operation_id':uuid.uuid4().hex,'customer_id':'','vehicle_id':'','customer_name':'Other Synthetic','email':'other@example.invalid','phone':'07700900112','make':'Ford','model':'Focus','model_year':'2021','registration':'AB21 ABC','kind':'quote','service':'Bodywork & Paint','customer_tier':'retail','notes':'','preferred_date':'','preferred_time':''})
  other=signin(native_work_record(other_work)['customer_id'])
  self.assertNotIn(b'Synthetic property',customer.get(customer_path).data)
  self.assertIn(customer_path.encode(),customer.get('/customer/account').data)
  pid=re.search(rb'name="publication" value="([a-f0-9]+)"',self.c.get(path).data)[1].decode()
  op={'csrf':'test','action':'publish','publication':pid,'revision':'1','confirm':'yes','scope':'Two front windows; rear excluded <reviewed>'}
  self.assertEqual(self.c.post(path,data={**op,'scope':''}).status_code,400)
  self.assertEqual(self.c.post(path,data={**op,'scope':'x'*1001}).status_code,400)
  self.assertEqual(self.c.post(path,data={**op,'csrf':'bad'}).status_code,403)
  self.assertEqual(self.c.post(path,data={**op,'revision':'2'}).status_code,409)
  self.assertEqual(self.c.post(path,data=op).status_code,303)
  self.assertEqual(self.c.post(path,data=op).status_code,303)
  self.assertEqual(self.c.post(path,data={**op,'publication':uuid.uuid4().hex}).status_code,409)
  self.assertEqual(self.c.post(path,data={**op,'scope':'Different scope'}).status_code,409)
  pdf_path=customer_path+'?document='+pid
  owner_pdf=path+'?document='+pid
  self.assertEqual(app.test_client().get(pdf_path).status_code,302)
  self.assertEqual(other.get(pdf_path).status_code,404)
  self.assertEqual(app.test_client().get(owner_pdf).status_code,302)
  self.assertEqual(self.c.get(path+'?document='+uuid.uuid4().hex).status_code,404)
  pdf=customer.get(pdf_path)
  self.assertEqual(pdf.status_code,200)
  self.assertTrue(pdf.data.startswith(b'%PDF-'))
  self.assertIn('no-store',pdf.headers['Cache-Control'])
  self.assertIn('attachment',pdf.headers['Content-Disposition'])
  page=customer.get(customer_path)
  self.assertIn(b'Synthetic property',page.data)
  self.assertIn(b'217.60',page.data)
  self.assertIn(b'Two front windows; rear excluded &lt;reviewed&gt;',page.data)
  self.assertIn('no-store',page.headers['Cache-Control'])
  self.assertNotIn(b'PRIVATE ENQUIRY DETAILS',page.data)
  self.assertNotIn(b'170.00',page.data)
  self.assertNotIn(b'Synthetic property',other.get(customer_path).data)
  with customer.session_transaction() as s: csrf=s['customer_portal_csrf']
  with other.session_transaction() as s: other_csrf=s['customer_portal_csrf']
  reply={'csrf':csrf,'publication':pid,'operation':uuid.uuid4().hex,'decision':'accepted','confirm':'yes'}
  self.assertEqual(other.post(customer_path,data={**reply,'csrf':other_csrf}).status_code,404)
  self.assertEqual(customer.post(customer_path,data={**reply,'csrf':'bad'}).status_code,403)
  with connect() as db:
   before=tuple(db.execute('SELECT count(*) FROM '+t).fetchone()[0] for t in ('hq_work_records','hq_vehicles','hq_residential_quotes'))
  draft=self.c.post(url,data=dict(self.form,operation=uuid.uuid4().hex,action='save_job')).location
  association=dict(csrf='test',operation=uuid.uuid4().hex,revision='0',job_revision='0',action='link',
                   quote_id=quote_id,reason='Reviewed property and scope',confirm='yes')
  self.assertEqual(self.c.post(draft+'/estimate',data=association).status_code,303)
  authorise=dict(csrf='test',operation=uuid.uuid4().hex,revision='0',job_revision='0',link_revision='1',
                 publication=pid,action='authorise',reason='Reviewed accepted installation scope',confirm='yes')
  authpath=draft+'/authorisation'
  self.assertEqual(self.c.post(authpath,data=authorise).status_code,409)
  self.assertEqual(customer.post(customer_path,data=reply).status_code,303)
  self.assertEqual(customer.post(customer_path,data=reply).status_code,303)
  self.assertIn(b'Authorise accepted work',self.c.get(draft).data)
  self.assertNotIn(b'Owner-authorised work',self.c.get(draft).data)
  self.assertEqual(customer.post(authpath,data=authorise).status_code,302)
  self.assertEqual(self.c.post(authpath,data=dict(authorise,csrf='bad')).status_code,403)
  self.assertEqual(self.c.post(authpath,data=dict(authorise,publication=uuid.uuid4().hex)).status_code,409)
  self.assertEqual(self.c.post(authpath,data=dict(authorise,link_revision='0')).status_code,409)
  self.assertEqual(self.c.post(authpath,data=authorise).status_code,303)
  self.assertEqual(self.c.post(authpath,data=authorise).status_code,303)
  self.assertIn(b'Owner-authorised work',self.c.get(draft).data)
  self.assertEqual(self.c.post(authpath,data=dict(authorise,reason='Different reason')).status_code,409)
  self.assertNotIn(b'Reviewed accepted installation scope',customer.get(customer_path).data)
  with connect() as db:
   self.assertEqual(db.execute('SELECT count(*) FROM hq_property_authorisations').fetchone()[0],1)
  self.assertEqual(customer.post(customer_path,data={**reply,'decision':'declined'}).status_code,409)
  self.assertIn(b'accepted',self.c.get(path).data)
  self.assertTrue(customer.get(pdf_path).data.startswith(b'%PDF-'))
  from hq_residential_publications import public_document_lines
  with connect() as db:
   p=dict(db.execute('SELECT * FROM hq_residential_publications WHERE id=?',(pid,)).fetchone())
   lines=' '.join(public_document_lines(p))
   self.assertIn('Two front windows; rear excluded <reviewed>',lines)
   self.assertIn('Response: accepted',lines)
   self.assertNotIn('PRIVATE ENQUIRY DETAILS',lines)
   self.assertNotIn('170.00',lines)
   self.assertNotIn(p['source_id'],lines)
   self.assertNotIn(p['published_by'],lines)
   self.assertIn('Not separately recorded', ' '.join(public_document_lines({**p,'public_scope':None})))
  with connect() as db: db.execute('UPDATE customer_requests SET notes=? WHERE id=?',('Revised scope',rid))
  self.assertNotIn(b'Synthetic property',customer.get(customer_path).data)
  self.assertIn(b'Authorisation stale',self.c.get(draft).data)
  withdrawal=dict(authorise,operation=uuid.uuid4().hex,revision='1',action='withdraw',reason='Source scope changed')
  self.assertEqual(self.c.post(authpath,data=withdrawal).status_code,303)
  self.assertEqual(self.c.post(authpath,data=withdrawal).status_code,303)
  self.assertNotIn(b'Owner-authorised work',self.c.get(draft).data)
  self.assertEqual(self.c.post(authpath,data=dict(authorise,operation=uuid.uuid4().hex,revision='2')).status_code,409)
  self.assertEqual(customer.post(customer_path,data=reply).status_code,404)
  self.assertEqual(customer.get(pdf_path).status_code,404)
  self.assertTrue(self.c.get(owner_pdf).data.startswith(b'%PDF-'))
  self.assertIn(b'Source changed',self.c.get(path).data)
  self.assertEqual(self.c.post(path,data={**op,'action':'withdraw'}).status_code,303)
  self.assertIn(b'previous response retained',self.c.get(path).data)
  self.assertEqual(customer.get(pdf_path).status_code,404)
  self.assertTrue(self.c.get(owner_pdf).data.startswith(b'%PDF-'))
  with connect() as db:
   row=db.execute('SELECT decision,withdrawn_at FROM hq_residential_publications WHERE id=?',(pid,)).fetchone()
   self.assertEqual(row['decision'],'accepted');self.assertTrue(row['withdrawn_at'])
   after=tuple(db.execute('SELECT count(*) FROM '+t).fetchone()[0] for t in ('hq_work_records','hq_vehicles','hq_residential_quotes'))
   self.assertEqual(before,after)
   self.assertEqual(db.execute('SELECT count(*) FROM hq_residential_publications').fetchone()[0],1)


 def test_legacy_publication_scope_migration_keeps_accepted_record(self):
  import sqlite3
  from hq_residential_publications import setup
  with sqlite3.connect(':memory:') as db:
   db.row_factory=sqlite3.Row
   db.execute("""CREATE TABLE hq_residential_publications(
     id TEXT PRIMARY KEY, quote_id TEXT NOT NULL, customer_id TEXT NOT NULL,
     source_id TEXT NOT NULL, source_revision INTEGER NOT NULL, source_digest TEXT NOT NULL,
     address TEXT NOT NULL, film_description TEXT NOT NULL, total TEXT NOT NULL,
     published_by TEXT NOT NULL, published_at TEXT NOT NULL, withdrawn_at TEXT, withdrawn_by TEXT,
     decision TEXT, decided_at TEXT, decision_operation TEXT UNIQUE)""")
   db.execute("INSERT INTO hq_residential_publications VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
     ('p','q','c','s',1,'digest','Synthetic property','Film','100.00','actor','2026-11-29',
      None,None,'accepted','2026-11-30','op'))
   setup(db)
   setup(db)
   row=db.execute('SELECT * FROM hq_residential_publications WHERE id=?',('p',)).fetchone()
   self.assertEqual((row['decision'],row['total'],row['decision_operation']),('accepted','100.00','op'))
   self.assertIsNone(row['public_scope'])
