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
