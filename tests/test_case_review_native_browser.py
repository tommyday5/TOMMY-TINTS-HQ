"""Real loopback Flask + Chromium regression; no provider or production data.
Runs in existing free CI with Node 22 and preinstalled Chrome, no new packages.
"""
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import threading
import unittest
from unittest.mock import patch
from urllib.parse import parse_qs
import uuid

from werkzeug.serving import make_server
from app import app
from hq_auth import issue_session
from hq_auth_store import auth_db
from hq_creditor_cases import save_case

BROWSER = r"""
const assert = require('node:assert/strict');
const fs = require('node:fs');
const {spawn} = require('node:child_process');
const cfg = JSON.parse(fs.readFileSync(0, 'utf8'));
const sleep = ms => new Promise(resolve => setTimeout(resolve, ms));
async function wait(fn, label) {
  for (let i = 0; i < 160; i++) {
    try { if (await fn()) return; } catch (_) {}
    await sleep(50);
  }
  throw Error('Timed out: ' + label);
}
async function browserPage(chrome, profile, timeoutMs = 20000) {
  let startupError = false;
  let stage = 'port file';
  let stderrTail = '';
  const onError = () => { startupError = true; };
  const onStderr = data => { stderrTail = (stderrTail + data.toString()).slice(-4000); };
  chrome.on('error', onError);
  chrome.stderr.on('data', onStderr);
  const deadline = performance.now() + timeoutMs;
  const stopped = () => {
    if (startupError) throw Error('Browser spawn failed');
    if (chrome.exitCode !== null || chrome.signalCode !== null)
      throw Error('Browser exited before startup: ' + (chrome.signalCode || chrome.exitCode));
  };
  try {
    while (performance.now() < deadline) {
      stopped();
      let raw;
      try { raw = fs.readFileSync(profile + '/DevToolsActivePort', 'utf8'); }
      catch (error) { if (error.code !== 'ENOENT') throw Error('Browser port file unreadable'); }
      if (raw) {
        const [port, endpoint] = raw.split('\n');
        if (/^\d{1,5}$/.test(port) && Number(port) > 0 && Number(port) <= 65535 &&
            /^\/devtools\/browser\/[a-zA-Z0-9-]+$/.test(endpoint || '')) {
          stage = 'initial page target';
          let tabs;
          try {
            const response = await fetch('http://127.0.0.1:' + port + '/json/list', {
              signal: AbortSignal.timeout(Math.max(1, Math.min(500, Math.ceil(deadline - performance.now())))),
              redirect: 'error'
            });
            if (response.ok) tabs = await response.json();
          } catch (_) { /* endpoint may not be ready yet */ }
          stopped();
          const tab = Array.isArray(tabs) && tabs.find(t => t && t.type === 'page' &&
            typeof t.webSocketDebuggerUrl === 'string' &&
            t.webSocketDebuggerUrl.startsWith('ws://127.0.0.1:' + port + '/devtools/page/') &&
            /^[a-zA-Z0-9-]+$/.test(t.webSocketDebuggerUrl.split('/').pop()));
          if (tab && performance.now() < deadline) return tab;
        } else stage = 'valid port file';
      }
      await sleep(Math.max(1, Math.min(50, Math.ceil(deadline - performance.now()))));
    }
    throw Error('Timed out: browser startup at ' + stage + ' (' + timeoutMs + 'ms)');
  } catch (error) {
    // Only emit fixed labels, never raw stderr, paths, URLs or environment data.
    const categories = [
      ['sandbox', /sandbox/i], ['shared memory', /shm|shared memory/i],
      ['display', /display|x11|wayland/i], ['DBus', /dbus|d-bus/i],
      ['permissions', /permission denied|access denied/i],
      ['DevTools', /DevTools listening/i], ['fatal', /fatal|check failed/i]
    ].filter(([, pattern]) => pattern.test(stderrTail)).map(([label]) => label);
    throw Error(error.message + '; stderr categories: ' +
      (categories.join(', ') || (stderrTail ? 'unclassified output' : 'none')));
  } finally {
    chrome.stderr.off('data', onStderr);
    chrome.stderr.resume();
  }
}
async function main() {
  const chrome = spawn(cfg.chrome, ['--headless=new', '--no-sandbox',
    '--disable-dev-shm-usage', '--disable-background-networking',
    '--no-first-run', '--no-default-browser-check', '--remote-debugging-port=0',
    '--user-data-dir=' + cfg.profile, 'about:blank'], {stdio:['ignore','ignore','pipe']});
  let ws;
  try {
    const tab = await browserPage(chrome, cfg.profile);
    assert.ok(tab);
    ws = new WebSocket(tab.webSocketDebuggerUrl);
    await new Promise((resolve, reject) => {
      ws.addEventListener('open', resolve, {once:true});
      ws.addEventListener('error', reject, {once:true});
    });
    const calls = new Map();
    let seq = 0;
    ws.addEventListener('message', event => {
      const msg = JSON.parse(event.data);
      if (!calls.has(msg.id)) return;
      const [resolve,reject] = calls.get(msg.id);
      calls.delete(msg.id);
      if (msg.error) reject(Error(msg.error.message)); else resolve(msg.result);
    });
    const cdp = (method, params = {}) => new Promise((resolve,reject) => {
      const id = ++seq;
      calls.set(id,[resolve,reject]);
      ws.send(JSON.stringify({id,method,params}));
    });
    const js = async expression => {
      const response = await cdp('Runtime.evaluate', {expression,returnByValue:true,awaitPromise:true});
      if (response.exceptionDetails) throw Error('Browser evaluation failed');
      return response.result.value;
    };
    const visible = id => "!!document.getElementById('" + id + "') && !document.getElementById('" + id + "').hidden && document.getElementById('" + id + "').getClientRects().length > 0";
    const snapshot = visible('case-checked-snapshot');
    const reply = visible('case-prepared-reply');
    const ready = "document.readyState === 'complete' && !!document.querySelector('#case-figures[data-creditor-review]')";
    const field = (name,value) => js("(()=>{const x=document.querySelector('#case-figures').elements.namedItem(" + JSON.stringify(name) + "); x.value=" + JSON.stringify(value) + ";x.dispatchEvent(new Event('input',{bubbles:true}));return true})()");
    const click = value => js("document.querySelector('button[value=" + value + "]').click(); true");
    const check = async (amount, items) => {
      await field('claimed_total',amount);
      await field('item_amounts',items);
      await click('reconcile');
      await wait(() => js(ready + ' && ' + snapshot + " && document.getElementById('case-checked-snapshot').textContent.includes('£" + amount + ".00')"),'current calculation ' + amount);
    };
    const include = () => js("(()=>{const f=document.querySelector('#case-figures');f.elements.namedItem('include_amounts').click();f.elements.namedItem('reviewed').click();return true})()");
    const gate = async name => (await (await fetch(cfg.origin + '/__case_test_gate')).json())[name];
    const release = name => fetch(cfg.origin + '/__case_test_release/' + name, {method:'POST'});
    // Queue the edit in the still-displayed browser document before triggering
    // native navigation. A CDP evaluation issued during navigation can wait for
    // the response to commit, which is not evidence of an in-flight edit.
    const queueEdit = (gateName, name, value, submitAgain) => js(
      "(()=>{const f=document.querySelector('#case-figures');" +
      "const poll=async()=>{try{const g=await(await fetch('/__case_test_gate',{cache:'no-store'})).json();" +
      "if(!g[" + JSON.stringify(gateName) + "]){setTimeout(poll,25);return;}" +
      "const x=f.elements.namedItem(" + JSON.stringify(name) + ");x.value=" + JSON.stringify(value) + ";" +
      "x.dispatchEvent(new Event('input',{bubbles:true}));" +
      "if(sessionStorage.getItem('hq.case-review.pending.v1')!==null)throw Error('pending review not invalidated');" +
      "const mark=await fetch('/__case_test_mark/" + gateName + "',{method:'POST'});" +
      "if(!mark.ok)throw Error('edit did not precede response');" +
      (submitAgain ? "f.querySelector('button[value=reconcile]').click();" : "") +
      "}catch(e){console.error(e);}};setTimeout(poll,25);return true})()");

    await cdp('Page.enable');
    await cdp('Network.enable');
    await cdp('Emulation.setDeviceMetricsOverride',{width:390,height:844,deviceScaleFactor:1,mobile:true});
    const cookie = await cdp('Network.setCookie',{name:cfg.cookie_name,value:cfg.cookie,url:cfg.origin});
    assert.equal(cookie.success,true);
    await cdp('Page.navigate',{url:cfg.url});
    await wait(() => js(ready),'authenticated real route');
    const items = 'Invoice A p1 line 1 | 25';
    await check('120',items);
    await include();
    await field('claimed_total','110');
    await field('claimed_total','120');
    assert.equal(await js(snapshot),false);
    assert.equal(await js("document.querySelector('#case-figures').elements.namedItem('include_amounts').disabled"),true);
    assert.equal(await js("document.querySelector('#case-figures').elements.namedItem('reviewed').checked"),false);
    await check('120',items);
    await field('item_amounts','');
    assert.equal(await js(snapshot),false);
    await check('120',items);
    await include();
    await click('draft');
    await wait(() => js(ready + ' && ' + reply + " && document.getElementById('draftText').value.includes('£95.00 difference')"),'fresh draft');
    // Exercise the actual response DOM and event handler, not actual BFCache.
    await js("window.dispatchEvent(new PageTransitionEvent('pageshow',{persisted:true}));true");
    assert.equal(await js(reply),false);
    assert.equal(await js("document.getElementById('draftText').value"),'');
    assert.equal(await js("document.getElementById('claimed').value"),'120');
    await cdp('Page.navigate',{url:cfg.url});
    await wait(() => js(ready + " && !document.getElementById('case-checked-snapshot')"),'reopen');
    // A real older HTTP calculation stays blocked until the newer one returns.
    await field('claimed_total','100');
    await field('item_amounts',items);
    await queueEdit('old_waiting','claimed_total','120',true);
    await click('reconcile');
    await wait(() => gate('old_waiting'),'older request held');
    await wait(() => gate('old_waiting_edited'),'in-flight calculation edit actually observed');
    await wait(() => gate('new_finished_while_old_held'),'new calculation completed before release of old request');
    assert.equal(await gate('old_finished'),false);
    assert.equal(await gate('old_timed_out'),false);
    await wait(() => js(ready + ' && ' + snapshot + " && document.getElementById('case-checked-snapshot').textContent.includes('£120.00')"),'new request first');
    await release('old');
    await wait(() => gate('old_finished'),'older server request released');
    await sleep(250);
    assert.equal(await js(snapshot + " && document.getElementById('case-checked-snapshot').textContent.includes('£120.00')"),true);
    // A late server receipt may require a fresh check; never reuse old approval.
    await check('120','Invoice HOLD p1 line 1 | 25');
    await include();
    await queueEdit('draft_waiting','item_amounts','Invoice B p1 line 1 | 25',false);
    await click('draft');
    await wait(() => gate('draft_waiting'),'draft request held');
    await wait(() => gate('draft_waiting_edited'),'same-amount reference edit actually observed before response');
    assert.equal(await gate('draft_finished'),false);
    assert.equal(await gate('draft_timed_out'),false);
    await release('draft');
    await wait(() => gate('draft_finished'),'held draft response completed');
    await wait(() => js(ready + " && !!document.getElementById('case-prepared-reply') && document.getElementById('case-prepared-reply').hidden && document.getElementById('draftText').value === ''"),'stale draft suppressed');
    assert.equal(await js(reply),false);
    // Separate cache-eligible, synthetic GET fixture: actual browser history
    // traversal with the exact application script. Never weaken the real route's
    // no-store response or claim that Safari restores that route from BFCache.
    for (const direction of ['back','forward']) {
      const away = cfg.origin + '/__case_test_history_away';
      const fixtureUrl = cfg.origin + '/__case_test_history_' + direction;
      await cdp('Page.navigate',{url:away});
      await wait(() => js("document.readyState === 'complete' && !!document.getElementById('case-test-away')"),'history away page');
      await cdp('Page.navigate',{url:fixtureUrl});
      await wait(() => js("document.readyState === 'complete' && " + snapshot + ' && ' + reply),'history fixture initially current');
      assert.equal(await js("document.getElementById('draftText').value"),'Synthetic reply');
      await js("window.__caseHistoryMarker='same-document';sessionStorage.setItem('hq.case-review.pending.v1','synthetic-outstanding');true");
      const before = await cdp('Page.getNavigationHistory');
      const fixtureEntry = before.entries[before.currentIndex].id;
      if (direction === 'back') {
        await cdp('Page.navigate',{url:away});
      } else {
        await cdp('Page.navigateToHistoryEntry',{entryId:before.entries[before.currentIndex-1].id});
      }
      await wait(() => js("document.readyState === 'complete' && !!document.getElementById('case-test-away')"),'left fixture');
      await cdp('Page.navigateToHistoryEntry',{entryId:fixtureEntry});
      await wait(() => js("window.__caseHistoryMarker === 'same-document' && window.__caseHistoryPersisted === true"),'genuine cached ' + direction + ' restoration');
      assert.equal(await gate('history_' + direction + '_reloaded'),false);
      assert.equal(await js(snapshot),false);
      assert.equal(await js(reply),false);
      assert.equal(await js("document.getElementById('draftText').value"),'');
      assert.equal(await js("document.querySelector('[name=claimed_total]').value"),'120');
      assert.equal(await js("document.querySelector('[name=item_amounts]').value"),'Invoice A | 25');
      assert.equal(await js("document.querySelector('[name=include_amounts]').disabled"),true);
      assert.equal(await js("document.querySelector('[name=reviewed]').checked"),false);
      assert.equal(await js("sessionStorage.getItem('hq.case-review.pending.v1')"),null);
    }
    console.log('PASS genuine back and forward BFCache restore with no fixture refetch; exact application script, cache-eligible synthetic GET only');
    console.log('PASS real Flask route and native mobile-width Chromium form navigation, edit/revert/clear/reopen, reordered calculation, changed-source draft and simulated pageshow');
  } finally {
    if (ws) ws.close();
    chrome.kill();
  }
}
main().catch(error=>{console.error(error.message);process.exitCode=1;});
"""


class CaseBrowserGateTests(unittest.TestCase):
    def test_real_route_mobile_native_navigation(self):
        chrome = shutil.which("google-chrome") or shutil.which("chromium") or shutil.which("chromium-browser")
        node = shutil.which("node")
        if not chrome or not node:
            if os.environ.get("GITHUB_ACTIONS") == "true":
                self.fail("Expected existing CI Chrome and Node browser tools are unavailable.")
            self.skipTest("Existing local Chrome or Node unavailable.")
        states = {key: threading.Event() for key in
                  ("old_waiting", "old_release", "old_finished", "old_timed_out",
                   "old_waiting_edited", "new_finished_while_old_held",
                   "draft_waiting", "draft_release", "draft_finished", "draft_timed_out",
                   "draft_waiting_edited", "history_back_seen", "history_back_reloaded",
                   "history_forward_seen", "history_forward_reloaded")}
        def fixture(environ, start_response):
            path = environ.get("PATH_INFO")
            if path == "/__case_test_history_away":
                start_response("200 OK", [("Content-Type", "text/html")])
                return [b'<!doctype html><p id="case-test-away">Synthetic history away</p>']
            if path in ("/__case_test_history_back", "/__case_test_history_forward"):
                direction = path.rsplit("_", 1)[1]
                seen = states["history_" + direction + "_seen"]
                if seen.is_set():
                    states["history_" + direction + "_reloaded"].set()
                seen.set()
                body = """<!doctype html><html><head><script>
                sessionStorage.setItem('hq.case-review.pending.v1','fixture-current');
                window.__caseHistoryPersisted=false;
                window.addEventListener('pageshow',e=>{window.__caseHistoryPersisted=e.persisted;});
                </script><script src="/static/case-assistant-review.js" defer></script></head>
                <body><form id="case-figures" data-creditor-review>
                <input name="kind" value="creditor" type="hidden">
                <input name="record" value="synthetic" type="hidden">
                <input name="claimed_total" value="120">
                <textarea name="item_amounts">Invoice A | 25</textarea>
                <input name="review_request_id" value="fixture-current" type="hidden">
                <input name="review_context" value="synthetic" type="hidden">
                <button name="action" value="reconcile">Check</button></form>
                <p id="case-review-stale" hidden>Check again</p>
                <div id="case-checked-snapshot" hidden>Checked 120</div>
                <div id="case-checked-inclusion" hidden><input name="include_amounts" form="case-figures" type="checkbox" checked></div>
                <input name="reviewed" form="case-figures" type="checkbox" checked>
                <div id="case-prepared-reply" hidden><textarea id="draftText">Synthetic reply</textarea></div>
                </body></html>"""
                start_response("200 OK", [("Content-Type", "text/html"), ("Cache-Control", "private, max-age=60")])
                return [body.encode()]
            if path == "/__case_test_gate":
                body = json.dumps({k:v.is_set() for k,v in states.items()}).encode()
                start_response("200 OK", [("Content-Type","application/json")])
                return [body]
            if path in ("/__case_test_release/old", "/__case_test_release/draft") and environ.get("REQUEST_METHOD") == "POST":
                states[path.rsplit("/",1)[1] + "_release"].set()
                start_response("200 OK", [("Content-Type","text/plain")])
                return [b"released"]
            if path in ("/__case_test_mark/old_waiting", "/__case_test_mark/draft_waiting") and environ.get("REQUEST_METHOD") == "POST":
                prefix = path.rsplit("/",1)[1].split("_")[0]
                if states[prefix + "_waiting"].is_set() and not states[prefix + "_release"].is_set() and not states[prefix + "_timed_out"].is_set():
                    states[prefix + "_waiting_edited"].set()
                    start_response("200 OK", [("Content-Type","text/plain")])
                    return [b"edit observed"]
                start_response("409 Conflict", [("Content-Type","text/plain")])
                return [b"request no longer held"]
            old = hold_draft = new = False
            if path == "/hq/case-assistant" and environ.get("REQUEST_METHOD") == "POST":
                raw = environ["wsgi.input"].read(int(environ.get("CONTENT_LENGTH") or 0))
                environ["wsgi.input"] = io.BytesIO(raw)
                data = parse_qs(raw.decode(), keep_blank_values=True)
                old = data.get("action") == ["reconcile"] and data.get("claimed_total") == ["100"]
                hold_draft = data.get("action") == ["draft"] and data.get("item_amounts") == ["Invoice HOLD p1 line 1 | 25"]
                new = data.get("action") == ["reconcile"] and data.get("claimed_total") == ["120"] and states["old_waiting"].is_set() and not states["old_release"].is_set()
                if old or hold_draft:
                    prefix = "old" if old else "draft"
                    states[prefix + "_waiting"].set()
                    if not states[prefix + "_release"].wait(30):
                        states[prefix + "_timed_out"].set()
                        start_response("504 Gateway Timeout", [("Content-Type","text/plain")])
                        return [b"test gate timed out, not an accepted response"]
            response = app(environ, start_response)
            if new and not states["old_release"].is_set() and not states["old_timed_out"].is_set():
                states["new_finished_while_old_held"].set()
            if old:
                states["old_finished"].set()
            if hold_draft:
                states["draft_finished"].set()
            return response
        with tempfile.TemporaryDirectory(dir=Path(__file__).resolve().parents[1]) as tmp, patch.dict(
            os.environ, HQ_DATA_DIR=tmp, HQ_SESSION_SECRET="synthetic-case-browser",
            GOOGLE_CLIENT_ID="test", GOOGLE_CLIENT_SECRET="test",
            HQ_ALLOWED_GOOGLE_EMAIL="owner@example.invalid"), app.app_context():
            identifier = uuid.uuid4().hex
            client = app.test_client()
            with client.session_transaction() as sess, auth_db() as db:
                sess.update(hq_sid=issue_session(db,"case-owner"),csrf="test-csrf",google_sub="case-owner")
            save_case(identifier,uuid.uuid4().hex,0,dict(creditor="Synthetic Supplier",
                reference="CASE-1234",scope="business",status="disputed",inclusion="exclude",
                claimed_balance="120"),"case-owner")
            cookie_name = app.config["SESSION_COOKIE_NAME"]
            cookie = client.get_cookie(cookie_name).value
            server = make_server("127.0.0.1",0,fixture,threaded=True)
            thread = threading.Thread(target=server.serve_forever,daemon=True)
            thread.start()
            try:
                origin = "http://127.0.0.1:" + str(server.server_port)
                cfg = dict(chrome=chrome,profile=str(Path(tmp)/"browser"),origin=origin,
                           url=origin+"/hq/case-assistant?kind=creditor&record="+identifier,
                           cookie_name=cookie_name,cookie=cookie)
                with patch("hq_case_assistant.gmail._get") as provider:
                    result = subprocess.run([node,"-e",BROWSER],input=json.dumps(cfg),
                        text=True,capture_output=True,timeout=92)
                    self.assertEqual(result.returncode,0,result.stdout+"\n"+result.stderr)
                    self.assertIn("PASS real Flask route",result.stdout)
                    provider.assert_not_called()
            finally:
                states["old_release"].set()
                states["draft_release"].set()
                server.shutdown()
                thread.join(timeout=5)
                server.server_close()
