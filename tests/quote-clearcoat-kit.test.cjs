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
