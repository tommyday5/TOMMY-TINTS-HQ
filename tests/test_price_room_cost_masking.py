import io, json, os, re, shutil, subprocess, tempfile, threading, unittest, uuid
from pathlib import Path
from werkzeug.serving import make_server
from unittest.mock import patch
from app import app
from customer_request_store import connect
from hq_auth import issue_session
from hq_auth_store import auth_db
from hq_core_records import create_test_job
from hq_work_time import append_work_time
from hq_work_materials import append_work_material
from hq_work_expenses import append_work_expense
from hq_work_cost_overview import cost_overview_snapshot
from pypdf import PdfReader

class PriceMaskingWitness(unittest.TestCase):
    def test_actual_ledger_masking_and_no_double_count(self):
        with tempfile.TemporaryDirectory() as d, patch.dict(os.environ,HQ_DATA_DIR=d,HQ_SESSION_SECRET='synthetic',GOOGLE_CLIENT_ID='test',GOOGLE_CLIENT_SECRET='test',HQ_ALLOWED_GOOGLE_EMAIL='owner@example.invalid'), app.app_context():
            job=create_test_job()
            path='/hq/work/'+job+'/price-room'
            with connect() as db:
                db.execute("UPDATE hq_work_records SET status='in_progress',price_pence=40000 WHERE id=?",(job,))
            append_work_time(job,dict(operation_id=uuid.uuid4().hex,minutes='60',stage='repair',hourly_cost_pence='10000',note='PRIVATE-LABOUR-WITNESS'),0,'owner')
            append_work_material(job,dict(operation_id=uuid.uuid4().hex,material_name='Paint',quantity='1',unit='ml',actual_cost_pence='100',source_note='PRIVATE-MATERIAL-WITNESS'),1,'owner')
            append_work_expense(job,dict(operation_id=uuid.uuid4().hex,expense_type='other',description='PRIVATE-EXPENSE-WITNESS',allocated_cost_pounds='20'),2,'owner')
            before=cost_overview_snapshot(job)
            self.assertEqual(tuple(before[k] for k in ('labour_minutes','labour_known_pence','material_known_pence','expense_known_pence','partial_known_three_ledger_pence','revision')),(60,10000,100,2000,12100,3))
            c=app.test_client()
            self.assertEqual(c.get(path).status_code,302)
            with c.session_transaction() as s,auth_db() as db:
                s.update(hq_sid=issue_session(db,'owner'),csrf='test',google_sub='owner')
            form=dict(hours='1',materials='200',other='20',monthly='0',growth='0',debt='0',drawings='0',capacity='100',rate='1',offer='221',csrf='test',revision='3',confirm='yes')
            denied=c.post(path,data=form)
            self.assertEqual(denied.status_code,200)
            self.assertIn('no-store',denied.headers['Cache-Control'])
            # Baseline incorrectly accepts £221. Candidate must reject, not silently show an acceptable floor.
            self.assertIn(b'recorded labour plus all expected direct costs',denied.data)
            self.assertNotIn(b'Within your entered planning floor',denied.data)
            for value in ('200','221','1','20'):
                self.assertIn(('value="'+value+'"').encode(),denied.data)
            for rate,offer,floor in [('100','320','320.00'),('130','350','350.00')]:
                page=c.post(path,data=form|{'rate':rate,'offer':offer})
                self.assertEqual(page.status_code,200)
                self.assertIn(b'Within your entered planning floor',page.data)
                self.assertRegex(page.get_data(as_text=True),r'Entered planning floor<br><strong>£'+re.escape(floor)+r'</strong>')
                self.assertNotIn(b'id="hardFloorSlider"',page.data)
            protected=c.post(path,data=dict(csrf='test',revision='3',action='protected_floor',actual_complete='yes',reviewed_total='121',vat_percent='20'))
            self.assertIn(b'id="hardFloorSlider" type="range" min="14520" max="40000"',protected.data)
            # Default customer PDF must not surface the private planning recommendations or notes.
            review=c.get('/hq/jobs/breakdown?job_id='+job+'&review=1')
            self.assertEqual(review.status_code,200)
            link=re.search(rb'href="([^"]+/preview/[^"]+\?download=1)"',review.data)
            self.assertIsNotNone(link)
            pdf=c.get(link[1].decode())
            self.assertEqual(pdf.mimetype,'application/pdf')
            extracted=' '.join(p.extract_text() for p in PdfReader(io.BytesIO(pdf.data)).pages)
            for marker in ('PRIVATE-LABOUR-WITNESS','PRIVATE-MATERIAL-WITNESS','PRIVATE-EXPENSE-WITNESS','320.00','350.00','221.00','Entered planning floor'):
                self.assertNotIn(marker,extracted)
            after=cost_overview_snapshot(job)
            for k in ('revision','price_pence','labour_minutes','labour_known_pence','material_known_pence','expense_known_pence','partial_known_three_ledger_pence'):
                self.assertEqual(before[k],after[k],k)


# Same preinstalled Chrome/Node and real synthetic owner session pattern as
# test_case_review_native_browser. Never connect to an account or external provider.
BROWSER = r"""
const assert = require('node:assert/strict');
const fs = require('node:fs');
const {spawn} = require('node:child_process');
const cfg = JSON.parse(fs.readFileSync(0,'utf8'));
async function wait(fn,label) {
  for (let i=0;i<240;i++) {
    try { if (await fn()) return; } catch (_) {}
    await new Promise(r=>setTimeout(r,100));
  }
  throw Error('Timed out: '+label);
}
async function main() {
  const chrome=spawn(cfg.chrome,['--headless=new','--no-sandbox','--disable-dev-shm-usage',
    '--disable-background-networking','--no-first-run','--no-default-browser-check',
    '--remote-debugging-port=0','--user-data-dir='+cfg.profile,'about:blank'],{stdio:'ignore'});
  let ws;
  try {
    const portFile=cfg.profile+'/DevToolsActivePort';
    await wait(()=>fs.existsSync(portFile),'browser startup');
    const port=fs.readFileSync(portFile,'utf8').split('\n')[0];
    let tab;
    await wait(async()=>{
      const res=await fetch('http://127.0.0.1:'+port+'/json/list');
      tab=(await res.json()).find(t=>t.type==='page'&&t.webSocketDebuggerUrl);
      return !!tab;
    },'isolated browser page');
    ws=new WebSocket(tab.webSocketDebuggerUrl);
    await new Promise((resolve,reject)=>{
      ws.addEventListener('open',resolve,{once:true});ws.addEventListener('error',reject,{once:true});
    });
    let seq=0;const calls=new Map();
    ws.addEventListener('message',ev=>{
      const msg=JSON.parse(ev.data);if(!calls.has(msg.id))return;
      const [resolve,reject]=calls.get(msg.id);calls.delete(msg.id);
      if(msg.error)reject(Error(msg.error.message));else resolve(msg.result);
    });
    const cdp=(method,params={})=>new Promise((resolve,reject)=>{
      const id=++seq;calls.set(id,[resolve,reject]);ws.send(JSON.stringify({id,method,params}));
    });
    const js=async expression=>{
      const r=await cdp('Runtime.evaluate',{expression,returnByValue:true,awaitPromise:true});
      if(r.exceptionDetails)throw Error('Browser evaluation failed');
      return r.result.value;
    };
    await cdp('Page.enable');await cdp('Network.enable');
    await cdp('Network.setBlockedURLs',{urls:['https://*']});
    await cdp('Emulation.setDeviceMetricsOverride',{width:390,height:844,deviceScaleFactor:1,mobile:true});
    const cookie=await cdp('Network.setCookie',{name:cfg.cookie_name,value:cfg.cookie,url:cfg.origin});
    assert.equal(cookie.success,true);
    await cdp('Page.navigate',{url:cfg.url});
    const form="document.querySelector('form.panel')";
    const ready="document.readyState==='complete' && !!"+form;
    await wait(()=>js(ready),'authenticated Price Room');
    const fill=async values=>js("(()=>{const f="+form+";f.closest('details').open=true;"+
      "f.querySelector(':scope > details').open=true;for(const [k,v] of Object.entries("+JSON.stringify(values)+")){"+
      "const field=f.elements.namedItem(k);field.value=v;field.dispatchEvent(new Event('input',{bubbles:true}));}"+
      "f.elements.namedItem('confirm').checked=true;return f.checkValidity();})()");
    // Use the actual calculation submit button and wait for newly rendered server content.
    const submit=()=>js("(()=>{const f="+form+";f.querySelector(':scope > button:last-child').click();return true;})()");
    assert.ok(await fill({hours:'1',materials:'200',other:'20',monthly:'0',growth:'0',debt:'0',
      drawings:'0',capacity:'100',rate:'1',offer:'221'}));
    await submit();
    await wait(()=>js(ready+" && document.querySelector('[role=alert]')?.innerText.includes('recorded labour plus all expected direct costs')"),'masked labour floor rejected');
    assert.equal(await js("document.body.innerText.includes('Within your entered planning floor')"),false);
    assert.equal(await js(form+".elements.namedItem('materials').value"),'200');
    assert.equal(await js(form+".elements.namedItem('rate').value"),'1');
    for(const [rate,offer] of [['100','320'],['130','350']]){
      assert.ok(await fill({rate,offer}));await submit();
      await wait(()=>js(ready+" && [...document.querySelectorAll('p')].some(p=>p.textContent.replace(/\\s+/g,' ').includes('Entered planning floor£"+offer+".00') || (p.textContent.includes('Entered planning floor')&&p.textContent.includes('£"+offer+".00')))"),'accepted floor '+offer);
      assert.equal(await js("document.body.innerText.includes('Within your entered planning floor')"),true);
      assert.equal(await js("!!document.getElementById('hardFloorSlider')"),false);
    }
    await js("(()=>{const f=document.querySelector('#protected-floor form');f.elements.namedItem('reviewed_total').value='121';f.elements.namedItem('vat_percent').value='20';f.elements.namedItem('actual_complete').checked=true;f.querySelector('button').click();return true})()");
    await wait(()=>js("document.readyState==='complete' && document.getElementById('hardFloorSlider')?.min==='14520'"),'separate VAT floor');
    assert.equal(await js("document.getElementById('hardFloorSlider').max"),'40000');
    assert.equal(await js("document.body.innerText.includes('Within your entered planning floor')"),false);
    console.log('PASS real authenticated mobile-width Price Room, masked floor rejection, £320/£350 accepted without double count, separate £145.20 VAT slider');
  } finally { if(ws)ws.close();chrome.kill(); }
}
main().catch(e=>{console.error(e.message);process.exitCode=1});
"""

class PriceRoomBrowserGate(unittest.TestCase):
    def test_real_authenticated_mobile_price_room(self):
        chrome=shutil.which('google-chrome') or shutil.which('chromium') or shutil.which('chromium-browser')
        node=shutil.which('node')
        if not chrome or not node:
            if os.environ.get('GITHUB_ACTIONS')=='true':
                self.fail('Expected existing CI Chrome and Node are unavailable.')
            self.skipTest('Existing local Chrome or Node unavailable.')
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ,
            HQ_DATA_DIR=tmp,HQ_SESSION_SECRET='synthetic-price-browser',
            GOOGLE_CLIENT_ID='test',GOOGLE_CLIENT_SECRET='test',
            HQ_ALLOWED_GOOGLE_EMAIL='owner@example.invalid'),app.app_context():
            job=create_test_job()
            path='/hq/work/'+job+'/price-room'
            with connect() as db:
                db.execute("UPDATE hq_work_records SET status='in_progress',price_pence=40000 WHERE id=?",(job,))
            append_work_time(job,dict(operation_id=uuid.uuid4().hex,minutes='60',stage='repair',hourly_cost_pence='10000'),0,'owner')
            append_work_material(job,dict(operation_id=uuid.uuid4().hex,material_name='Paint',quantity='1',unit='ml',actual_cost_pence='100'),1,'owner')
            append_work_expense(job,dict(operation_id=uuid.uuid4().hex,expense_type='other',description='Synthetic expense',allocated_cost_pounds='20'),2,'owner')
            client=app.test_client()
            with client.session_transaction() as s,auth_db() as db:
                s.update(hq_sid=issue_session(db,'owner'),csrf='test',google_sub='owner')
            name=app.config['SESSION_COOKIE_NAME']
            cookie=client.get_cookie(name).value
            before=cost_overview_snapshot(job)
            def fixture(environ,start_response):
                # Only the real Price Room route + local static assets; block all other fixture traffic.
                p=environ.get('PATH_INFO','')
                if p!=path and not p.startswith('/static/'):
                    start_response('404 Not Found',[('Content-Type','text/plain')]);return [b'Offline synthetic fixture']
                return app(environ,start_response)
            server=make_server('127.0.0.1',0,fixture,threaded=True)
            thread=threading.Thread(target=server.serve_forever,daemon=True)
            thread.start()
            try:
                origin='http://127.0.0.1:'+str(server.server_port)
                config=dict(chrome=chrome,profile=str(Path(tmp)/'browser'),origin=origin,url=origin+path,cookie_name=name,cookie=cookie)
                # Even if a POST unexpectedly selected a provider action, never issue the request.
                with patch('requests.sessions.Session.send',side_effect=AssertionError('External request prohibited')) as external:
                    result=subprocess.run([node,'-e',BROWSER],input=json.dumps(config),text=True,capture_output=True,timeout=115)
                    self.assertEqual(result.returncode,0,result.stdout+'\n'+result.stderr)
                    self.assertIn('PASS real authenticated mobile-width Price Room',result.stdout)
                    external.assert_not_called()
            finally:
                server.shutdown();thread.join(timeout=5);server.server_close()
            after=cost_overview_snapshot(job)
            for key in ('revision','price_pence','labour_minutes','labour_known_pence','material_known_pence','expense_known_pence','partial_known_three_ledger_pence'):
                self.assertEqual(before[key],after[key],key)

if __name__=='__main__':unittest.main()
