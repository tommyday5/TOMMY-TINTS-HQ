'use strict';
const {test}=require('node:test');
const assert=require('node:assert/strict');
const {mount}=require('../static/hq-receipt-quote.js');

function fixture(amount='750') {
  class Stub extends EventTarget {}
  const fields = {};
  for (const id of ['receipt-quote-handoff','useReceiptQuoteEstimate','quoteMaterials','receiptQuoteStatus','service','quoteUseJobFigures']) {
    fields[id] = new Stub();
  }
  const field=fields.quoteMaterials, button=fields.useReceiptQuoteEstimate, status=fields.receiptQuoteStatus;
  fields['receipt-quote-handoff'].dataset={amountPence:amount};
  field.value=''; field.validity={badInput:false};
  let events=0;
  field.addEventListener('input',()=>{ events++; });
  mount({getElementById:id=>fields[id]||null},()=>new Event('input'));
  return {fields, field, status, click:()=>button.dispatchEvent(new Event('click')), events:()=>events};
}

test('receipt only fills an empty editable amount on owner click and emits normal invalidation event',()=>{
  const f=fixture();
  assert.equal(f.field.value,'');
  assert.equal(f.events(),0);
  f.click();
  assert.equal(f.field.value,'7.50');
  assert.equal(f.events(),1);
  assert.match(f.status.textContent,/editable estimate/);
  f.field.value='8.25';
  f.field.dispatchEvent(new Event('input'));
  assert.match(f.status.textContent,/source cleared/);
  f.click();
  assert.equal(f.field.value,'8.25');
  assert.equal(f.events(),2);
});

test('zero, read-only, bad input and disabled fields are never overwritten',()=>{
  for (const reason of [{value:'0'},{readOnly:true},{validity:{badInput:true}},{disabled:true}]) {
    const f=fixture();
    Object.assign(f.field,reason);
    const before=f.field.value;
    f.click();
    assert.equal(f.field.value,before);
    assert.equal(f.events(),0);
  }
});

test('an explicit zero-cost receipt is different from missing or malformed',()=>{
  const free=fixture('0');
  free.click();
  assert.equal(free.field.value,'0.00');
  const invalid=fixture('7.50');
  invalid.click();
  assert.equal(invalid.field.value,'');
});


test('combined workshop handoff reconciles existing Consumables in actual calculator payload and kit replaces Materials', async () => {
  const quick = require('../static/hq-quick-price.js');
  const kit = require('../static/hq-quote-kits.js');
  class Field {
    value=''; checked=false; textContent=''; dataset={}; handlers={}; validity={badInput:false,valid:true};
    addEventListener(type,fn){(this.handlers[type] ||= []).push(fn);}
    dispatchEvent(event){return Promise.all((this.handlers[event.type] || []).map(fn=>fn(event)));}
    replaceChildren(){} append(){}
  }
  const fields = new Map();
  const get=id=>{if(!fields.has(id))fields.set(id,new Field());return fields.get(id);};
  const doc={getElementById:get,createElement:()=>new Field(),querySelector:()=>({content:'synthetic-csrf'})};
  const emit=(id,type='input')=>get(id).dispatchEvent(new Event(type));
  const edit=(id,value)=>{get(id).value=value;return emit(id);};
  const calls=[];
  const serviceDefaults={hours:'2',materials:'20',consumables:'7.50'};
  const guidance={attach:()=>({setBands(){}}),readOffer:()=>({amount:null})};
  let pending;
  const timers={setTimeout(fn){pending=fn;return 1;},clearTimeout(){pending=undefined;}};
  get('tier').value='trade';
  get('service').value='Synthetic repair';
  get('quoteKit').open=true;
  get('receipt-quote-handoff').dataset={amountPence:'2550'};
  quick.mount(doc,guidance,async data=>{
    calls.push({...data});
    return {pricing_guidance:{hourly_rate_pence:7000},tier:'trade',labour_rate:70,cost_based_target:165.5,labour_allowance:140};
  },name=>name==='Synthetic repair'?serviceDefaults:null,timers);
  mount(doc,()=>new Event('input'));
  const response=value=>({ok:true,json:async()=>value});
  kit.mount(doc,async (_url,options)=>{
    if(!options.body)return response({kits:[{id:'kit',name:'Synthetic clear',revision:1,
      basis:{clear_ml:'5000',hardener_ml:'2500',purchase_price:'100'}}]});
    assert.equal(JSON.parse(options.body).action,'estimate');
    return response({cost_pence:400});
  },()=> 'synthetic');
  await new Promise(resolve=>setImmediate(resolve));
  await emit('useReceiptQuoteEstimate','click');
  assert.equal(get('quoteMaterials').value,'20');
  assert.equal(get('consumables').value,'7.50');
  get('quoteUseJobFigures').checked=true;
  await emit('quoteUseJobFigures','change');
  await edit('quoteMaterials','');
  await emit('useReceiptQuoteEstimate','click');
  assert.equal(get('quoteMaterials').value,'');
  assert.equal(get('consumables').value,'7.50');
  get('receiptConsumablesReview').value='included';
  await edit('consumables','8.00');
  await emit('useReceiptQuoteEstimate','click');
  assert.equal(get('quoteMaterials').value,''); // old decision is invalid after edit
  await edit('consumables','7.50');
  get('receiptConsumablesReview').value='included';
  await emit('useReceiptQuoteEstimate','click');
  await emit('calculate','click');
  assert.deepEqual(calls.at(-1),{tier:'trade',service:'Synthetic repair',hours:2,materials:25.5,
    consumables:0,overhead:0,use_job_figures:true});
  assert.equal(serviceDefaults.consumables,'7.50');
  assert.equal(get('consumables').value,'0.00');
  await edit('quoteMaterials','');
  await edit('consumables','3.20');
  get('receiptConsumablesReview').value='separate';
  await emit('useReceiptQuoteEstimate','click');
  await emit('calculate','click');
  assert.equal(calls.at(-1).materials,25.5);
  assert.equal(calls.at(-1).consumables,3.2);
  // Existing kit applies an explicitly reviewed replacement, not a second addition.
  await edit('qKitUsed','300');
  await emit('qKitPreview','click');
  await edit('qKitOther','25.50');
  await emit('qKitApply','click');
  await emit('calculate','click');
  assert.equal(calls.at(-1).materials,29.5);
  assert.equal(calls.at(-1).consumables,3.2);
  assert.match(get('receiptQuoteStatus').textContent,/source cleared/);
  await edit('quoteMaterials','0');
  await emit('useReceiptQuoteEstimate','click');
  await emit('calculate','click');
  assert.equal(calls.at(-1).materials,0);
  await edit('quoteMaterials','31.25');
  await edit('consumables','0');
  await emit('calculate','click');
  assert.equal(calls.at(-1).materials,31.25);
  assert.equal(calls.at(-1).consumables,0);
});
