const test = require('node:test');
const assert = require('node:assert/strict');
const {otherPence} = require('../static/hq-quote-kits.js');

test('other materials must be separate explicit sterling with whole pence', () => {
  for (const [value, expected] of [['0',0], ['12.34',1234], ['.01',1], ['3.2',320], ['1000000',100000000]]) {
    assert.equal(otherPence(value),expected);
  }
  for (const value of ['', '-1', '17.001', '10e2', '1000000.01', '£12']) {
    assert.throws(() => otherPence(value));
  }
});

test('using a kit replaces the materials total once and ignores an obsolete preview', async () => {
  const {mount} = require('../static/hq-quote-kits.js');
  class Field {
    value = '';
    listeners = {};
    addEventListener(event, callback) { this.listeners[event] = callback; }
    dispatchEvent(event) { return this.listeners[event.type]?.(event); }
    replaceChildren() {}
    append() {}
  }
  const fields = new Map();
  const get = id => {
    if (!fields.has(id)) fields.set(id,new Field());
    return fields.get(id);
  };
  const document = {getElementById:get, createElement:() => new Field(), querySelector:() => ({content:'csrf'})};
  get('quoteKit').open = true;
  get('service').value = 'Door paint';
  get('quoteMaterials').value = '38.00';
  const response = value => ({ok:true,json:async () => value});
  let release;
  mount(document, async (url, options) => {
    const data = options.body && JSON.parse(options.body);
    if (!data) return response({kits:[{id:'kit',name:'Clear',revision:1,basis:{clear_ml:'5000',hardener_ml:'2500',purchase_price:'100'}}]});
    if (data.used === '100') return new Promise(resolve => {release = () => resolve(response({cost_pence:133}));});
    return response({cost_pence:400});
  }, () => '1234');
  await new Promise(resolve => setImmediate(resolve));
  get('qKitUsed').value = '100';
  const previous = get('qKitPreview').dispatchEvent(new Event('click'));
  get('qKitUsed').value = '300';
  get('qKitUsed').dispatchEvent(new Event('input'));
  await get('qKitPreview').dispatchEvent(new Event('click'));
  release();
  await previous;
  assert.match(get('qKitResult').textContent, /£4\.00/);
  assert.equal(get('quoteMaterials').value,'38.00');
  get('qKitApply').dispatchEvent(new Event('click'));
  assert.equal(get('quoteMaterials').value,'38.00');
  get('qKitOther').value = '12.40';
  get('qKitApply').dispatchEvent(new Event('click'));
  get('qKitApply').dispatchEvent(new Event('click'));
  assert.equal(get('quoteUseJobFigures').checked,true);
  assert.equal(get('quoteMaterials').value,'16.40');
});


test('mixed kit range is private, revision-checked and never adds to the existing allowance', async () => {
  const {mount,replacementMaterials} = require('../static/hq-quote-kits.js');
  assert.deepEqual(replacementMaterials(400,800,'26.51'),[3051,3451]);
  assert.throws(()=>replacementMaterials(400,800,''),/other materials/);
  assert.throws(()=>replacementMaterials(800,400,'0'),/unavailable/);
  class Field {
    value=''; listeners={};
    addEventListener(event,callback){this.listeners[event]=callback;}
    dispatchEvent(event){return this.listeners[event.type]?.(event);}
    replaceChildren(){} append(){}
  }
  const fields=new Map(), get=id=>{if(!fields.has(id))fields.set(id,new Field());return fields.get(id);};
  const doc={getElementById:get,createElement:()=>new Field(),querySelector:()=>({content:'csrf'})};
  get('quoteKit').open=true; get('quoteMaterials').value='38.51';
  const response=value=>({ok:true,json:async()=>value});
  let pending, last;
  mount(doc,async (_url,options)=>{
    if(!options.body)return response({kits:[{id:'kit',name:'Synthetic',revision:1,basis:{clear_ml:'5000',hardener_ml:'2500',purchase_price:'100'}}]});
    last=JSON.parse(options.body);
    if(last.low==='200')return new Promise(resolve=>{pending=()=>resolve(response({low_pence:267,high_pence:800}));});
    return response({low_pence:400,high_pence:800});
  },()=> 'synthetic');
  await new Promise(resolve=>setImmediate(resolve));
  get('qKitRangeLow').value='300'; get('qKitRangeHigh').value='600';
  await get('qKitRangePreview').dispatchEvent(new Event('click'));
  assert.deepEqual(last,{action:'estimate_range',product:'kit',revision:1,low:'300',high:'600'});
  assert.match(get('qKitRangeResult').textContent,/Partial materials range.*£4\.00–£8\.00/);
  get('qKitRangeOther').value='26.51';
  await get('qKitRangePreview').dispatchEvent(new Event('click'));
  assert.match(get('qKitRangeResult').textContent,/Replacement materials range.*£30\.51–£34\.51/);
  assert.equal(get('quoteMaterials').value,'38.51');
  get('qKitRangeLow').value='200';
  const old=get('qKitRangePreview').dispatchEvent(new Event('click'));
  get('qKitRangeLow').value='300'; get('qKitRangeLow').dispatchEvent(new Event('input'));
  pending(); await old;
  assert.equal(get('qKitRangeResult').textContent,'');
  assert.equal(get('quoteMaterials').value,'38.51');
});


test('combined private preview reads raw stages and saved revision and rejects obsolete responses', async () => {
  const {mountPrivateRange} = require('../static/hq-quote-kits.js');
  class Field {
    value=''; checked=false; textContent=''; listeners={};
    addEventListener(name,fn){ this.listeners[name]=fn; }
    emit(name,target=this){ return this.listeners[name]?.({type:name,target}); }
  }
  const fields=new Map(), get=id=>{if(!fields.has(id))fields.set(id,new Field());return fields.get(id);};
  const view=new Field(), doc=new Field();
  Object.assign(doc,{getElementById:get,defaultView:view,hidden:false});
  const set=(id,value)=>{get(id).value=value;};
  const edit=(id,value)=>{set(id,value);get('calculator').emit('input',get(id));};
  set('service','Synthetic repair');set('tier','trade');set('bqScope','panel');
  for (const [name,lo,hi] of [['Repair','1','1.5'],['Lines','0','0'],['Match','.5','.5'],['Paint','.5','1'],['Reserve','0','0']]) {
    set('bq'+name+'Low',lo);set('bq'+name+'High',hi);
  }
  set('qKitRangeLow','300');set('qKitRangeHigh','600');set('qKitRangeOther','26.51');
  set('qPrivateConsumables','10');set('qPrivateOverhead','5');
  set('quoteMaterials','38.51');set('hours','8');
  let kit={id:'kit',revision:1}, requests=[], pending=[], stale=0;
  const result={snapshot_only:true, product:'kit',product_revision:1,service:'Synthetic repair',
    tier:'trade',scope:'panel',offer_comparison_available:false,hourly_rate_pence:7000,
    minimum_pence:[19000,26000],replacement_material_pence:[3051,3451]};
  mountPrivateRange(doc,(url,options)=>{
    requests.push({url,options,data:JSON.parse(options.body)});
    return new Promise(resolve=>pending.push(resolve));
  },'csrf',()=>kit,()=>{stale++;kit=null;});
  const click=()=>get('qPrivatePreview').emit('click');
  const review=()=>{get('qPrivateReviewed').checked=true;get('calculator').emit('change',get('qPrivateReviewed'));};
  const finish=(value=result,status=200)=>pending.shift()({ok:status===200,status,json:async()=>value});
  await click();assert.equal(requests.length,0);
  review();
  const first=click();
  assert.equal(requests[0].url,'/api/hq/quote/private-bodywork-range');
  assert.equal(requests[0].options.headers['X-HQ-CSRF'],'csrf');
  assert.deepEqual(requests[0].data,{service:'Synthetic repair',tier:'trade',scope:'panel',
    stages:{repair:['1','1.5'],lines:['0','0'],match:['.5','.5'],paint:['.5','1'],reserve:['0','0']},
    product:'kit',revision:1,low:'300',high:'600',other:'26.51',materials_reviewed:true,consumables:'10',overhead:'5'});
  edit('bqRepairHigh','2');finish();await first;
  assert.equal(get('qPrivateResult').textContent,'');
  assert.equal(get('qPrivateReviewed').checked,false);
  review();const second=click();finish();await second;
  assert.match(get('qPrivateResult').textContent,/£190\.00–£260\.00/);
  assert.match(get('qPrivateResult').textContent,/£30\.51–£34\.51/);
  assert.match(get('qPrivateResult').textContent,/VAT basis unverified/);
  assert.equal(get('quoteMaterials').value,'38.51');assert.equal(get('hours').value,'8');
  view.emit('hq-kit-price-saved');assert.equal(get('qPrivateResult').textContent,'');
  review();const third=click();view.emit('pagehide');finish();await third;
  assert.equal(get('qPrivateResult').textContent,'');
  edit('bqLinesLow','');review();await click();assert.equal(requests.length,3);
  assert.match(get('qPrivateResult').textContent,/blank is not zero/);
  edit('bqLinesLow','0');review();const fourth=click();finish({},409);await fourth;
  assert.equal(stale,1);assert.match(get('qPrivateResult').textContent,/Saved kit changed/);
  assert.equal(get('qPrivateReviewed').checked,false);
  await click();assert.equal(requests.length,4);
  kit={id:'kit',revision:1};review();const fifth=click();
  doc.hidden=true;doc.emit('visibilitychange');
  finish();await fifth;doc.hidden=false;
  assert.equal(get('qPrivateResult').textContent,'');
  assert.equal(get('qPrivateReviewed').checked,false);
  review();const sixth=click();finish();await sixth;
  assert.match(get('qPrivateResult').textContent,/£190/);
  get('qPrivateRange').open=false;get('qPrivateRange').emit('toggle');
  assert.equal(get('qPrivateResult').textContent,'');
  get('qPrivateRange').open=true;
  review();const seventh=click();view.emit('pageshow',{persisted:true});
  // The stub emit supplies only target/type; dispatch the persisted browser event directly.
  view.listeners.pageshow({persisted:true});finish();await seventh;
  assert.equal(get('qPrivateResult').textContent,'');
});


test('backgrounding and closing quote sections invalidate reviewed and in-flight kit amounts', async () => {
  const {mount} = require('../static/hq-quote-kits.js');
  class Field {
    value=''; checked=false; open=true; textContent=''; listeners={};
    addEventListener(name,fn){ (this.listeners[name] ||= []).push(fn); }
    emit(name,extra={}){return Promise.all((this.listeners[name] || []).map(fn=>fn({type:name,target:this,...extra})));}
    replaceChildren(){} append(){}
  }
  const fields=new Map(), get=id=>{if(!fields.has(id))fields.set(id,new Field());return fields.get(id);};
  const view=new Field(), doc=new Field();
  Object.assign(doc,{getElementById:get,defaultView:view,hidden:false,createElement:()=>new Field(),querySelector:()=>({content:'csrf'})});
  get('quoteMaterials').value='38.51';get('qKitOther').value='26.51';
  const response=value=>({ok:true,json:async()=>value});
  let pending;
  mount(doc,async (_url,options)=>{
    if(!options.body)return response({kits:[{id:'kit',name:'Synthetic',revision:1,basis:{clear_ml:'5000',hardener_ml:'2500',purchase_price:'100'}}]});
    const data=JSON.parse(options.body);
    if(data.action==='estimate_range')return new Promise(resolve=>{pending=()=>resolve(response({low_pence:400,high_pence:800}));});
    return response({cost_pence:800});
  },()=> 'synthetic');
  await new Promise(resolve=>setImmediate(resolve));
  get('qKitUsed').value='600';await get('qKitPreview').emit('click');
  assert.match(get('qKitResult').textContent,/£8\.00/);
  doc.hidden=true;await doc.emit('visibilitychange');
  doc.hidden=false;await doc.emit('visibilitychange');
  assert.equal(get('qKitResult').textContent,'');
  assert.equal(get('qKitApplyFields').hidden,true);
  await get('qKitApply').emit('click');
  assert.equal(get('quoteMaterials').value,'38.51');
  get('qKitRangeLow').value='300';get('qKitRangeHigh').value='600';
  const range=get('qKitRangePreview').emit('click');
  doc.hidden=true;await doc.emit('visibilitychange');doc.hidden=false;
  pending();await range;
  assert.equal(get('qKitRangeResult').textContent,'');
  await get('qKitPreview').emit('click');
  get('quoteKit').open=false;await get('quoteKit').emit('toggle');
  assert.equal(get('qKitResult').textContent,'');
  await get('qKitApply').emit('click');
  assert.equal(get('quoteMaterials').value,'38.51');
});


test('clearcoat Apply requires the same visible repair, quantity and saved kit revision', async () => {
  const {mount} = require('../static/hq-quote-kits.js');
  class Field {
    value=''; checked=false; open=true; textContent=''; listeners={};
    addEventListener(name,fn){(this.listeners[name] ||= []).push(fn);}
    emit(name,extra={}){return Promise.all((this.listeners[name]||[]).map(fn=>fn({type:name,target:this,...extra})));}
    dispatchEvent(event){return this.emit(event.type);}
    replaceChildren(){} append(){}
  }
  const fields=new Map(), get=id=>{if(!fields.has(id))fields.set(id,new Field());return fields.get(id);};
  const view=new Field(), doc=new Field(), observers=[];
  let hidden=false;
  get('calculator').classList={contains:()=>hidden};
  view.MutationObserver=class {constructor(fn){observers.push(fn);} observe(){}};
  Object.assign(doc,{getElementById:get,defaultView:view,hidden:false,createElement:()=>new Field(),querySelector:()=>({content:'csrf'})});
  get('service').value='Synthetic repair';get('tier').value='trade';get('bqScope').value='panel';
  get('quoteMaterials').value='38.51';get('qKitOther').value='26.51';
  const response=value=>({ok:true,json:async()=>value});
  let pending;
  mount(doc,async (_url,options)=>{
    if(!options.body)return response({kits:[
      {id:'kit',name:'Synthetic',revision:1,basis:{clear_ml:'5000',hardener_ml:'2500',purchase_price:'100'}},
      {id:'other',name:'Other synthetic',revision:2,basis:{clear_ml:'5000',hardener_ml:'2500',purchase_price:'150'}}]});
    const data=JSON.parse(options.body);
    if(data.used==='400') return new Promise(resolve=>{pending=()=>resolve(response({cost_pence:533}));});
    return response({cost_pence:Number(data.used)===600?800:400});
  },()=> 'synthetic');
  await new Promise(resolve=>setImmediate(resolve));
  get('qKitProduct').value='kit';await get('qKitProduct').emit('change');
  const calc=async()=>{get('qKitUsed').value='300';await get('qKitPreview').emit('click');assert.match(get('qKitResult').textContent,/£4\.00/);};
  const noApply=async()=>{await get('qKitApply').emit('click');assert.equal(get('quoteMaterials').value,'38.51');assert.equal(get('qKitApplyFields').hidden,true);};
  await calc();get('tier').value='retail';await get('tier').emit('change');await noApply();
  await calc();get('service').value='Other repair';await get('service').emit('change');await noApply();
  await calc();get('bqScope').value='blend';await get('bqScope').emit('change');await noApply();
  await calc();get('bqPanels').value='wing';await get('bqPanels').emit('input');await noApply();
  await calc();get('qKitUsed').value='600';await noApply(); // silent input update
  await calc();get('qKitProduct').value='other';await noApply(); // silent kit change
  get('qKitProduct').value='kit';await calc();
  hidden=true;for(const fn of observers)fn();hidden=false;for(const fn of observers)fn();await noApply();
  get('qKitUsed').value='400';const old=get('qKitPreview').emit('click');
  get('qKitUsed').value='600';pending();await old;await noApply();
  await calc();await get('qKitApply').emit('click');
  assert.equal(get('quoteMaterials').value,'30.51');
  await get('qKitApply').emit('click');assert.equal(get('quoteMaterials').value,'30.51');
});
