const test = require('node:test');
const assert = require('node:assert/strict');
const {plan} = require('../static/hq-bodywork-quote.js');
const estimate = values => plan(id => values[id] ?? '');
const base = {bqRepair:'2.25', bqLines:'1.15', bqMatch:'.75', bqPaint:'1.50', bqReserve:'.25'};

test('totals active stages exactly and keeps stale blend fields out of panel-only work', () => {
  const result = estimate({...base, bqScope:'panel', bqBlend:'2.5', bqPanels:'rear quarter'});
  assert.equal(result.total, 5.9);
  assert.match(result.customerScope, /Body-line reconstruction/);
  assert.match(result.customerScope, /no adjacent panels/);
  assert.doesNotMatch(result.customerScope, /rear quarter/);
});

test('blend is only included with a named panel and explicit time', () => {
  assert.throws(() => estimate({...base, bqScope:'blend', bqBlend:'1'}), /adjacent panels/);
  assert.throws(() => estimate({...base, bqScope:'blend', bqPanels:'rear quarter'}), /blending time/);
  assert.throws(() => estimate({bqScope:'panel', bqReserve:'1'}), /work stage/);
  assert.throws(() => estimate({...base, bqLines:'-1', bqScope:'panel'}), /decimal places/);
  const result = estimate({...base, bqScope:'blend', bqPanels:'rear quarter', bqBlend:'1'});
  assert.equal(result.total, 6.9);
  assert.match(result.customerScope, /included: rear quarter/);
});

test('check-first scope explicitly requires approval and excludes the blend', () => {
  const result = estimate({...base, bqScope:'check', bqBlend:'1'});
  assert.equal(result.total, 5.9);
  assert.match(result.customerScope, /not included/);
  assert.match(result.customerScope, /extra scope and price before painting/);
});
