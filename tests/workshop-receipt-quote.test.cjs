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
