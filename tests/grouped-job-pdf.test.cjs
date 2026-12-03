const test=require('node:test'),assert=require('node:assert/strict'),vm=require('node:vm'),fs=require('node:fs');
const src=fs.readFileSync('static/grouped-job-pdf.js','utf8');
function setup({supported=true,error=null,ok=true,type='application/pdf',activation={isActive:true}}={}){let fetches=0,shares=0;const button={hidden:true,addEventListener(_,fn){this.click=fn}},status={},form={action:'/hq/jobs/breakdown'};const nodes={pdfShareForm:form,sharePdf:button,sharePdfStatus:status};const nav=supported?{userActivation:activation,canShare:()=>true,share:async()=>{shares++;if(error)throw error}}:{};vm.runInNewContext(src,{document:{getElementById:id=>nodes[id]},navigator:nav,File:class{},FormData:class{},fetch:async()=>{fetches++;return{ok,headers:{get:()=>type},blob:async()=>({})}}});return{button,status,fetches:()=>fetches,shares:()=>shares}}
test('share only after an explicit click; uses PDF and never claims verified delivery',async()=>{const t=setup();assert.equal(t.button.hidden,false);assert.equal(t.fetches(),0);assert.equal(t.shares(),0);await t.button.click();assert.equal(t.fetches(),1);assert.equal(t.shares(),1);assert.match(t.status.textContent,/cannot verify delivery/);assert.equal(t.button.disabled,false)});
test('unsupported sharing retains download, cancellation is clear',async()=>{const no=setup({supported:false});assert.equal(no.button.hidden,true);assert.equal(no.fetches(),0);const t=setup({error:{name:'AbortError'}});await t.button.click();assert.match(t.status.textContent,/cancelled/)});
test('expired session, changed records or non-PDF responses cannot be shared',async()=>{for(const opts of [{ok:false},{type:'text/html'}]){const t=setup(opts);await t.button.click();assert.equal(t.shares(),0);assert.match(t.status.textContent,/Download/);assert.equal(t.button.disabled,false)}});

test('job limit counts choices carried from earlier pages and allows deselection', () => {
  const choices = [{checked: true}, {checked: false}];
  let update;
  const picker = {
    querySelectorAll(selector) {
      return selector.includes('checkbox') ? choices : Array(19);
    },
    addEventListener(event, handler) {
      if (event === 'change') update = handler;
    }
  };
  const nodes = {jobPicker: picker, selectionCount: {}, clearSelected: {}};
  vm.runInNewContext(src, {document: {getElementById: id => nodes[id]}});
  assert.equal(nodes.selectionCount.textContent, '20 of 20 jobs selected.');
  assert.equal(nodes.clearSelected.hidden, false);
  assert.equal(choices[0].disabled, false);
  assert.equal(choices[1].disabled, true);
  choices[0].checked = false;
  update();
  assert.equal(nodes.selectionCount.textContent, '19 of 20 jobs selected.');
  assert.equal(choices[1].disabled, false);
});

test('mobile share waits for a fresh tap if rendering used up the first tap', async () => {
  const activation = {isActive:false};
  const t = setup({activation});
  await t.button.click();
  assert.equal(t.fetches(), 1);
  assert.equal(t.shares(), 0);
  assert.match(t.button.textContent, /Open share sheet/);
  activation.isActive = true;
  await t.button.click();
  assert.equal(t.shares(), 1);
  assert.equal(t.fetches(), 1);
});
