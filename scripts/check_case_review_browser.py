"""Optional local Chromium fixture; requires existing Playwright and /usr/bin/chromium.
No Flask, real navigation, provider calls or real case data. Storage, response
ordering and persisted pageshow are simulated, not end-to-end acceptance.
"""
from pathlib import Path
from playwright.sync_api import sync_playwright
js=(Path(__file__).resolve().parents[1] / 'static' / 'case-assistant-review.js').read_text()
base='''<form id="case-figures" data-creditor-review method="post"><input type="hidden" name="kind" value="creditor"><input type="hidden" name="record" value="dummy"><input name="claimed_total" value="TOTAL"><textarea name="item_amounts">Invoice A | 25</textarea><input type="hidden" name="review_request_id" value="TOKEN"><button name="action" value="reconcile" formnovalidate>Check</button></form><p id="case-review-stale" hidden>Stale</p><div id="case-checked-snapshot" hidden>Claimed TOTAL</div><div id="case-checked-inclusion" hidden><input name="include_amounts" form="case-figures" type="checkbox" value="yes"></div><input name="review_context" form="case-figures" value="rev" type="hidden"><input name="clause_page" form="case-figures"><input name="court" form="case-figures" type="checkbox"><input name="reviewed" form="case-figures" type="checkbox" value="yes"><button form="case-figures" name="action" value="draft">Draft</button><div id="case-prepared-reply" hidden><textarea id="draftText">Dummy reply</textarea></div>'''
with sync_playwright() as p:
 b=p.chromium.launch(executable_path='/usr/bin/chromium',args=['--no-sandbox'])
 def mount(token='new',pending='new',total='120'):
  # New isolated document, with simulated per-tab storage and native submit events;
  # no browser network access or real Flask server.
  pg= b.new_page(viewport={'width':390,'height':844},is_mobile=True,has_touch=True)
  pg.set_content(base.replace('TOTAL',total).replace('TOKEN',token))
  pg.evaluate('v => {const store = new Map([["hq.case-review.pending.v1",v]]); Object.defineProperty(window,"sessionStorage",{value:{getItem:k=>store.get(k)??null,setItem:(k,v)=>store.set(k,v),removeItem:k=>store.delete(k)}}); document.addEventListener("submit", e=>e.preventDefault());}',pending)
  pg.add_script_tag(content=js)
  return pg
 pg=mount();assert pg.locator('#case-checked-snapshot').is_visible();print('PASS matching response revealed')
 pg=mount('old','new','100');assert not pg.locator('#case-checked-snapshot').is_visible() and pg.locator('#draftText').input_value()=='';print('PASS mismatched/late response suppressed')
 pg=mount();pg.locator('[name=include_amounts]').check();pg.locator('[name=reviewed]').check();pg.locator('[name=claimed_total]').fill('100');pg.locator('[name=claimed_total]').fill('120');assert not pg.locator('#case-checked-snapshot').is_visible() and pg.locator('[name=include_amounts]').is_disabled();print('PASS edit and revert')
 pg=mount();pg.locator('[name=item_amounts]').fill('');assert not pg.locator('#case-checked-snapshot').is_visible();print('PASS clear')
 pg=mount();pg.locator('[name=include_amounts]').check();pg.locator('[name=reviewed]').check();pg.locator('[value=draft]').click();nonce=pg.locator('[name=review_request_id]').input_value();assert len(nonce)==32;pg.locator('[name=item_amounts]').fill('Invoice B | 25');assert pg.evaluate('sessionStorage.getItem("hq.case-review.pending.v1")') is None;print('PASS pending draft invalidated by same-amount reference edit')
 pg=mount(nonce,'');assert not pg.locator('#case-prepared-reply').is_visible();print('PASS stale draft response rejected')
 pg=mount();pg.evaluate("window.dispatchEvent(new PageTransitionEvent('pageshow',{persisted:true}))");assert not pg.locator('#case-checked-snapshot').is_visible() and pg.locator('[name=claimed_total]').input_value()=='120' and pg.locator('#draftText').input_value()=='';print('PASS simulated persisted pageshow')
 pg=mount();pg.locator('[value=reconcile]').click();old=pg.locator('[name=review_request_id]').input_value();pg.locator('[name=claimed_total]').fill('130');pg.locator('[value=reconcile]').click();new=pg.locator('[name=review_request_id]').input_value();assert old!=new;print('PASS successive submissions have distinct nonces')
 pg=mount();pg.locator('[name=clause_page]').fill('page 1');assert not pg.locator('#case-checked-snapshot').is_visible();print('PASS associated input invalidation')
 pg=mount();pg.locator('[name=record]').evaluate('(x)=>{x.value="other";x.dispatchEvent(new Event("change",{bubbles:true}));}');assert not pg.locator('#case-checked-snapshot').is_visible();print('PASS case identity invalidation')
 b.close()
