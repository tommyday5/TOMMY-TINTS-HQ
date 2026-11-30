const {test} = require('node:test');
const assert = require('node:assert/strict');
const guidance = require('../static/hq-price-guidance.js');
const {mount} = require('../static/hq-quick-price.js');

const sheetBands = {minimum_pence: 15000, recommended_pence: 17000, premium_pence: 18000,
  hourly_rate_pence: 6500, source: 'quick_quote_sheet'};

test('live verdict uses exact pence and only labels high prices when a premium guide exists', () => {
  for (const [amount, state] of [[null, 'no_offer'], [0, 'below_minimum'], [14999, 'below_minimum'],
    [15000, 'below_recommended'], [16999, 'below_recommended'], [17000, 'on_target'],
    [18000, 'on_target'], [18001, 'above_premium']]) {
    assert.equal(guidance.compare(amount, sheetBands).state, state);
  }
  const manual = {source: 'manual_estimate', minimum_pence: 100};
  assert.equal(guidance.compare(99, manual).label, 'Below calculated target');
  assert.equal(guidance.compare(999999, manual).label, 'Meets calculated target');
  assert.equal(guidance.compare(200, {minimum_pence: 300, recommended_pence: 200}).state, 'insufficient_basis');
  for (const [value, amount] of [['', null], ['.01', 1], ['125.20', 12520], ['0', 0]]) {
    assert.deepEqual(guidance.readOffer({value}), {amount});
  }
  for (const value of ['4.005', '-1', '1e2', '1000000000000000000']) assert.ok(guidance.readOffer({value}).invalid);
  assert.ok(guidance.readOffer({value: '', validity: {badInput: true}}).invalid);
});

function calculator() {
  class Element {
    constructor() {
      this.children = [];
      this.handlers = {};
      this.value = '';
      this.text = '';
      this.dataset = {};
    }
    get textContent() { return this.text + this.children.map(el => el.textContent).join(' '); }
    set textContent(value) { this.text = value; this.children = []; }
    get childElementCount() { return this.children.length; }
    replaceChildren(...nodes) { this.text = ''; this.children = nodes; }
    append(...nodes) { this.children.push(...nodes); }
    addEventListener(event, callback) { (this.handlers[event] ||= []).push(callback); }
    emit(event) { for (const callback of this.handlers[event] || []) callback(); }
  }
  const elements = new Map();
  function get(id) {
    if (!elements.has(id)) elements.set(id, new Element());
    return elements.get(id);
  }
  const doc = {getElementById: get, createElement: () => new Element()};
  const wrapper = get('quickPriceGuide');
  wrapper.ownerDocument = doc;
  wrapper.dataset.offerId = 'quoted';
  const verdict = new Element();
  wrapper.querySelector = selector => selector === '[data-price-verdict]' ? verdict : null;
  get('tier').value = 'retail';
  const calls = [];
  function post(data) {
    return new Promise((resolve, reject) => { calls.push({data, resolve, reject}); });
  }
  let later;
  const timers = {setTimeout(fn) { later = fn; return 1; }, clearTimeout() { later = undefined; }};
  const service = {hours: '2', materials: '20', consumables: '0'};
  mount(doc, guidance, post, name => name === 'Window Tint' ? service : null, timers);
  return {get, calls, verdict, flush() { const fn = later; later = undefined; if (fn) return fn(); },
    change(id, value, event) { get(id).value = value; get(id).emit(event); }};
}

test('phone form refreshes once for an edited scope, keeps stale responses out and compares offers locally', async () => {
  const {get, calls, verdict, flush, change} = calculator();
  assert.equal(calls.length, 0);
  change('hours', '3', 'input');
  await flush();
  assert.equal(calls.length, 0);
  assert.match(verdict.textContent, /Enter hours, materials and consumables/);
  change('quoteMaterials', '15', 'input');
  change('consumables', '0', 'input');
  const initial = flush();
  assert.deepEqual(calls[0].data, {tier: 'retail', service: '', hours: 3, materials: 15, consumables: 0, overhead: 0});

  change('service', 'Window Tint', 'change');
  assert.equal(get('hours').readOnly, true);
  assert.equal(get('overhead').readOnly, true);
  assert.equal(calls[1].data.use_job_figures, undefined);
  calls[1].resolve({pricing_guidance: sheetBands});
  await Promise.resolve();
  assert.match(get('rateDisplay').textContent, /£65.00\/hr/);
  calls[0].resolve({pricing_guidance: {minimum_pence: 5}});
  await initial;
  for (const [price, state] of [['149.99', 'below_minimum'], ['160', 'below_recommended'],
    ['170', 'on_target'], ['180.01', 'above_premium']]) {
    change('quoted', price, 'input');
    assert.equal(verdict.dataset.priceState, state);
  }
  assert.match(verdict.textContent, /£0.01.*above premium guide/);
  assert.equal(calls.length, 2);
  get('quoteUseJobFigures').checked = true;
  get('quoteUseJobFigures').emit('change');
  assert.equal(get('hours').readOnly, false);
  assert.equal(get('overhead').readOnly, false);
  assert.equal(calls[2].data.use_job_figures, true);
  change('hours', '4', 'input');
  change('overhead', '12.50', 'input');
  const override = flush();
  assert.equal(calls[3].data.hours, 4);
  assert.equal(calls[3].data.overhead, 12.5);
  assert.equal(calls[3].data.use_job_figures, true);
  calls[3].reject(new Error('Reconnect Google Sheets'));
  await override;
  assert.match(verdict.textContent, /Reconnect Google Sheets/);
  assert.doesNotMatch(verdict.textContent, /Premium|180.00/);

  change('service', '', 'change');
  assert.equal(get('hours').value, '3');
  assert.equal(get('quoteMaterials').value, '15');
  assert.equal(get('overhead').value, '');
  calls[4].resolve({tier: 'retail', labour_rate: '85', cost_based_target: '270', labour_allowance: '255',
    pricing_guidance: {source: 'manual_estimate', minimum_pence: 27000}});
  await Promise.resolve();
  change('quoted', '280', 'input');
  assert.match(verdict.textContent, /Meets calculated target/);
  assert.match(get('quoteResult').textContent, /£10.00/);
  assert.equal(calls.length, 5);
});
