const test = require('node:test');
const assert = require('node:assert/strict');
const vm = require('node:vm');
const fs = require('node:fs');
const {File} = require('node:buffer');
const source = fs.readFileSync('static/hq-document-print.js', 'utf8');

function fixture({ ios = false, unsupported = false, error, file = '%PDF-example',
  mime = 'application/pdf', ok = true, form = true, stayInHq = false } = {}) {
  let prints = 0, shares = 0;
  const requests = [];
  const node = (href = '/hq/preview/private.pdf') => ({
    href, textContent: 'Share PDF…', target: '_blank', rel: 'noopener noreferrer',
    attrs: new Set(), addEventListener(_, click) {this.run = click;},
    hasAttribute(name) {return this.attrs.has(name);}, setAttribute(name) {this.attrs.add(name);}, removeAttribute(name) {this.attrs.delete(name);},
    async tap() {let stopped = false; await this.run?.({preventDefault(){stopped = true;}});return stopped;}
  });
  const nodes = {open:node(), print:node(), share:node(), download:node('/hq/preview/private.pdf?download=1')};
  const status = {};
  const shared = [];
  if (stayInHq) nodes.print.attrs.add('data-pdf-print-in-place');
  nodes.download.attrs.add('download');
  let pagehide;
  const actions = {
    dataset:{statusId:'status'},
    querySelector(s){return nodes[s.match(/data-pdf-(\w+)/)[1]];},
    closest(s){return s === 'form' && form ? {action:{name:'action'},getAttribute:()=> '/hq/jobs/breakdown'} : null;}
  };
  const window = {print(){prints++;},addEventListener(_, listener){pagehide = listener;}};
  const navigator = {userAgent:ios ? 'iPhone' : '', canShare:()=>!unsupported,
    async share(data){assert.equal(data.files[0].type, 'application/pdf'); shares++; shared.push(await data.files[0].text()); if(error) throw error;}};
  vm.runInNewContext(source, {document:{querySelectorAll(s){return s === '[data-hq-pdf-actions]' ? [actions] : [];}, getElementById:()=>status},
    navigator, window, File, FormData: class {}, fetch: async (url, options) => {
      requests.push({url, options});
      return {ok, headers:{get:()=>mime}, blob:async()=>new Blob([file])};
    }});
  return {nodes, status, pagehide, requests, shared, prints:()=>prints, shares:()=>shares};
}

test('iPhone Print and Download keep a directly usable PDF link with action instructions', async () => {
  const t=fixture({ios:true});
  assert.equal(await t.nodes.print.tap(),false);
  assert.equal(t.prints(),0);
  assert.match(t.status.textContent,/then Print/);
  assert.equal(t.nodes.download.href,t.nodes.open.href);
  assert.equal(t.nodes.download.attrs.has('download'),false);
  assert.equal(await t.nodes.download.tap(),false);
  assert.match(t.status.textContent,/Save to Files/);
});
test('desktop Print uses browser print, Download remains an attachment',async () => {
  const t=fixture();
  assert.equal(await t.nodes.print.tap(),true);
  assert.equal(t.prints(),1);
  assert.equal(t.nodes.download.attrs.has('download'),true);
  assert.match(t.nodes.download.href,/download=1/);
});
test('share uses a validated PDF, then opens the native sheet on a fresh tap',async () => {
  const t=fixture();
  assert.equal(await t.nodes.share.tap(),true);
  assert.equal(t.shares(),0);
  assert.equal(t.requests[0].options.method,'POST');
  assert.equal(t.requests[0].url,'/hq/jobs/breakdown');
  assert.equal(t.requests[0].options.redirect,'error');
  assert.match(t.nodes.share.textContent,/Open share sheet/);
  await t.nodes.share.tap();
  assert.equal(t.shares(),1);
  assert.equal(t.requests.length,1);
  assert.match(t.status.textContent,/cannot verify delivery/);
});
test('single-job share uses inline GET; page restore cannot share a prepared old PDF',async () => {
  const t=fixture({form:false});
  await t.nodes.share.tap();
  assert.equal(t.requests[0].url,t.nodes.open.href);
  assert.equal(t.requests[0].options.method,undefined);
  t.pagehide();
  await t.nodes.share.tap();
  assert.equal(t.requests.length,2);
  assert.equal(t.shares(),0);
});
test('missing native support falls back to PDF viewer; cancellation is explicit',async () => {
  const no=fixture({unsupported:true});
  assert.equal(await no.nodes.share.tap(),false);
  assert.equal(no.requests.length,0);
  assert.match(no.status.textContent,/PDF viewer/);
  const t=fixture({error:{name:'AbortError'}});
  await t.nodes.share.tap();await t.nodes.share.tap();
  assert.match(t.status.textContent,/cancelled/);
});
test('failed, non-PDF, and falsely labelled responses cannot be shared', async () => {
  for(const options of [{ok:false},{mime:'text/html'},{file:'<html>'}]){
    const t=fixture(options);
    await t.nodes.share.tap();
    assert.equal(t.shares(),0);
    assert.match(t.status.textContent,/Open PDF/);
    assert.equal(t.nodes.share.attrs.has('aria-busy'),false);
  }
});

test('grouped iPhone Print never navigates and shares the exact reviewed PDF on second tap', async () => {
  for (const file of ['%PDF-plain','%PDF-with-evidence']) {
    const t=fixture({ios:true,stayInHq:true,file});
    assert.equal(await t.nodes.print.tap(),true);
    assert.equal(t.shares(),0);
    assert.equal(t.requests[0].options.method,'POST');
    assert.match(t.nodes.print.textContent,/Open print options/);
    assert.equal(await t.nodes.print.tap(),true);
    assert.deepEqual(t.shared,[file]);
    assert.equal(t.prints(),0);
    assert.match(t.status.textContent,/cannot confirm printing/);
  }
});
test('grouped iPhone Print without native share prints in place instead of opening the PDF', async () => {
  const t=fixture({ios:true,stayInHq:true,unsupported:true});
  assert.equal(await t.nodes.print.tap(),true);
  assert.equal(t.prints(),1);
  assert.equal(t.requests.length,0);
});