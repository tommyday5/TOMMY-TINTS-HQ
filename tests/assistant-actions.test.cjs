const test = require('node:test');
const assert = require('node:assert/strict');
const {show} = require('../static/hq-assistant-actions.js');

function setup() {
  const element = () => ({
    children: [], handlers: {}, textContent: '', removed: false,
    setAttribute() {}, append(...items) {this.children.push(...items);},
    addEventListener(event, handler) {this.handlers[event] = handler;},
    remove() {this.removed = true;},
  });
  const log = element();
  return {doc: {getElementById: () => log, createElement: element}, log};
}

test('shows a review without writing; dismiss makes no request', () => {
  const {doc} = setup();
  const card = show(doc, {kind:'clearcoat_kit_price', token:'signed'}, () => assert.fail(), () => assert.fail());
  assert.equal(card.children[0].textContent, 'Confirm and save kit price');
  card.children[1].handlers.click();
  assert.equal(card.removed, true);
});

test('confirmation sends only the signed review and shows verified save', async () => {
  const {doc} = setup();
  let writes = 0, saved = 0;
  const card = show(doc, {kind:'clearcoat_kit_price', token:'signed'}, async (...args) => {
    writes++;
    assert.deepEqual(args, ['/api/hq/assistant/actions/confirm', 'POST', {token:'signed', decision:'confirm'}]);
    return {reply:'Kit price saved', actions_executed:1, action:'clearcoat_kit_price'};
  }, () => saved++);
  assert.equal(writes, 0);
  await Promise.all([card.children[0].handlers.click(), card.children[0].handlers.click()]);
  assert.equal(writes, 1);
  assert.equal(saved, 1);
  assert.equal(card.children[2].textContent, 'Kit price saved');
});

test('failed confirmation renders the error, not a claimed save', async () => {
  const {doc} = setup();
  const card = show(doc, {kind:'clearcoat_kit_price', token:'signed'}, async () => {
    throw Error('Ask for a fresh review.');
  }, () => assert.fail());
  await card.children[0].handlers.click();
  assert.equal(card.children[2].textContent, 'Ask for a fresh review.');
  assert.equal(card.children[0].disabled, false);
});

test('draft work shows a distinct confirm action and links only to the exact native draft', async () => {
  const {doc} = setup();
  const workId = 'a'.repeat(32);
  let writes = 0;
  const card = show(doc, {kind:'draft_work_scope_append', token:'review', work_id:workId}, async (...args) => {
    writes++;
    assert.deepEqual(args, ['/api/hq/assistant/actions/confirm', 'POST', {token:'review', decision:'confirm'}]);
    return {reply:'Draft description saved', action:'draft_work_scope_append', actions_executed:1};
  }, () => {});
  assert.equal(card.children[0].textContent, 'Confirm and save draft description');
  assert.equal(card.children[3].href, '/hq/work/' + workId + '/edit');
  assert.equal(writes, 0);
  await card.children[0].handlers.click();
  assert.equal(writes, 1);
  assert.equal(card.children[2].textContent, 'Draft description saved');
});

test('measured material uses explicit confirmation and exact job calculator link', async () => {
  const {doc} = setup();
  const workId = 'b'.repeat(32);
  let writes = 0;
  const card = show(doc, {kind:'measured_material_usage', token:'review', work_id:workId}, async (...args) => {
    writes++;
    assert.deepEqual(args, ['/api/hq/assistant/actions/confirm', 'POST', {token:'review', decision:'confirm'}]);
    return {reply:'Measured material usage saved', action:'measured_material_usage', actions_executed:1};
  }, () => {});
  assert.equal(card.children[0].textContent, 'Confirm measured usage and save cost');
  assert.equal(card.children[3].href, '/hq/work/' + workId + '/materials/calculate');
  assert.equal(writes, 0);
  await card.children[0].handlers.click();
  assert.equal(writes, 1);
  assert.equal(card.children[2].textContent, 'Measured material usage saved');
});

test('finished timer confirmation opens exact job time ledger and writes only after confirmation', async () => {
  const {doc} = setup();
  const workId = 'c'.repeat(32);
  let writes = 0;
  const card = show(doc, {kind:'finished_timer_review', token:'review', work_id:workId}, async (...args) => {
    writes++;
    assert.deepEqual(args, ['/api/hq/assistant/actions/confirm', 'POST', {token:'review', decision:'confirm'}]);
    return {reply:'Finished timer saved', action:'finished_timer_review', actions_executed:1};
  }, () => {});
  assert.equal(card.children[0].textContent, 'Confirm and save measured time');
  assert.equal(card.children[3].href, '/hq/work/' + workId + '/time');
  assert.equal(writes, 0);
  await card.children[0].handlers.click();
  assert.equal(writes, 1);
  assert.equal(card.children[2].textContent, 'Finished timer saved');
});

test('internal work stage uses explicit confirmation and exact progress link', async () => {
  const {doc} = setup();
  const workId = 'd'.repeat(32);
  let writes = 0;
  const card = show(doc, {kind:'internal_work_stage', token:'review', work_id:workId}, async (...args) => {
    writes++;
    assert.deepEqual(args, ['/api/hq/assistant/actions/confirm', 'POST', {token:'review', decision:'confirm'}]);
    return {reply:'Internal work stage recorded', action:'internal_work_stage', actions_executed:1};
  }, () => {});
  assert.equal(card.children[0].textContent, 'Confirm and record work stage');
  assert.equal(card.children[3].href, '/hq/work/' + workId + '/progress');
  assert.equal(writes, 0);
  await card.children[0].handlers.click();
  assert.equal(writes, 1);
  assert.equal(card.children[2].textContent, 'Internal work stage recorded');
});

test('new draft requires confirmation and only links the verified created ID', async () => {
  const {doc} = setup();
  const workId = 'e'.repeat(32);
  let writes = 0;
  const card = show(doc, {kind:'create_native_draft', token:'review'}, async (...args) => {
    writes++;
    assert.deepEqual(args, ['/api/hq/assistant/actions/confirm', 'POST', {token:'review', decision:'confirm'}]);
    return {reply:'Private draft saved', action:'create_native_draft', actions_executed:1, work_id:workId};
  }, () => {});
  assert.equal(card.children[0].textContent, 'Confirm and create private draft');
  assert.equal(card.children.length, 3);
  assert.equal(writes, 0);
  await card.children[0].handlers.click();
  assert.equal(writes, 1);
  assert.equal(card.children[3].href, '/hq/work/' + workId + '/edit');
});


test('workshop estimate requires confirmation and links to exact native price review', async () => {
  const {doc} = setup();
  const workId = 'f'.repeat(32);
  let writes = 0;
  const card = show(doc, {kind:'draft_workshop_estimate', token:'review', work_id:workId}, async (...args) => {
    writes++;
    assert.deepEqual(args, ['/api/hq/assistant/actions/confirm', 'POST', {token:'review', decision:'confirm'}]);
    return {reply:'Draft workshop estimate saved', action:'draft_workshop_estimate', actions_executed:1};
  }, () => {});
  assert.equal(card.children[0].textContent, 'Confirm and save draft estimate');
  assert.equal(card.children[3].href, '/hq/work/' + workId + '/review');
  assert.equal(writes, 0);
  await card.children[0].handlers.click();
  assert.equal(writes, 1);
  assert.equal(card.children[2].textContent, 'Draft workshop estimate saved');
});


test('customer creation confirms once and links only the returned canonical customer', async () => {
  const {doc} = setup();
  const customerId = 'a'.repeat(32);
  let writes = 0;
  const card = show(doc, {kind:'create_native_contact', token:'review'}, async (...args) => {
    writes++;
    assert.deepEqual(args, ['/api/hq/assistant/actions/confirm', 'POST', {token:'review', decision:'confirm'}]);
    return {reply:'Private customer saved', action:'create_native_contact', actions_executed:1, customer_id:customerId};
  }, () => {});
  assert.equal(card.children[0].textContent, 'Confirm and create private customer');
  assert.equal(writes, 0);
  await card.children[0].handlers.click();
  assert.equal(writes, 1);
  assert.equal(card.children[3].href, '/hq/customers/' + customerId);
});


test('private vehicle action requires confirmation and opens its returned customer', async () => {
  const {doc} = setup();
  const customerId = 'b'.repeat(32);
  let writes = 0;
  const card = show(doc, {kind:'create_native_vehicle', token:'review'}, async (...args) => {
    writes++;
    assert.deepEqual(args, ['/api/hq/assistant/actions/confirm', 'POST', {token:'review', decision:'confirm'}]);
    return {reply:'Private vehicle saved', action:'create_native_vehicle', actions_executed:1, customer_id:customerId, vehicle_id:'c'.repeat(32)};
  }, () => {});
  assert.equal(card.children[0].textContent, 'Confirm and create private vehicle');
  assert.equal(writes, 0);
  await card.children[0].handlers.click();
  assert.equal(writes, 1);
  assert.equal(card.children[3].href, '/hq/customers/' + customerId);
});

test('allocated expense requires confirmation and links to exact job expense ledger', async () => {
  const {doc} = setup();
  const workId = 'a'.repeat(32);
  let writes = 0;
  const card = show(doc, {kind:'actual_job_expense', token:'review', work_id:workId}, async (...args) => {
    writes++;
    assert.deepEqual(args, ['/api/hq/assistant/actions/confirm', 'POST', {token:'review', decision:'confirm'}]);
    return {reply:'Allocated expense saved', action:'actual_job_expense', actions_executed:1};
  }, () => {});
  assert.equal(card.children[0].textContent, 'Confirm and record allocated job expense');
  assert.equal(card.children[3].href, '/hq/work/' + workId + '/expenses');
  assert.equal(writes, 0);
  await card.children[0].handlers.click();
  assert.equal(writes, 1);
  assert.equal(card.children[2].textContent, 'Allocated expense saved');
});


test('private draft price requires explicit confirmation and exact review link', async () => {
  const {doc} = setup();
  const workId = 'a'.repeat(32);
  let writes = 0;
  const card = show(doc, {kind:'private_draft_quote_price', token:'review', work_id:workId}, async (...args) => {
    writes++;
    assert.deepEqual(args, ['/api/hq/assistant/actions/confirm', 'POST', {token:'review', decision:'confirm'}]);
    return {reply:'Private draft quote price saved', action:'private_draft_quote_price', actions_executed:1};
  }, () => {});
  assert.equal(card.children[0].textContent, 'Confirm and save private draft price');
  assert.equal(card.children[3].href, '/hq/work/' + workId + '/review');
  assert.equal(writes, 0);
  await card.children[0].handlers.click();
  assert.equal(writes, 1);
});


test('expense correction uses its own confirmation and exact expense ledger link', async () => {
  const {doc} = setup();
  const workId = 'e'.repeat(32);
  let writes = 0;
  const card = show(doc, {kind:'actual_job_expense_correction', token:'signed', work_id:workId}, async (...args) => {
    writes++;
    assert.deepEqual(args, ['/api/hq/assistant/actions/confirm', 'POST', {token:'signed', decision:'confirm'}]);
    return {reply:'Expense correction saved', action:'actual_job_expense_correction', actions_executed:1};
  }, () => {});
  assert.equal(card.children[0].textContent, 'Confirm and correct allocated job expense');
  assert.equal(card.children[3].href, '/hq/work/' + workId + '/expenses');
  assert.equal(writes, 0);
  await card.children[0].handlers.click();
  assert.equal(writes, 1);
  assert.equal(card.children[2].textContent, 'Expense correction saved');
});


test('material correction uses exact ledger and explicit confirmation', async () => {
  const {doc} = setup();
  const workId = 'e'.repeat(32);
  let writes = 0;
  const card = show(doc, {kind:'actual_job_material_cost_correction', token:'signed', work_id:workId}, async (...args) => {
    writes++;
    assert.deepEqual(args, ['/api/hq/assistant/actions/confirm', 'POST', {token:'signed', decision:'confirm'}]);
    return {reply:'Material correction saved', action:'actual_job_material_cost_correction', actions_executed:1};
  }, () => {});
  assert.equal(card.children[0].textContent, 'Confirm and correct allocated material cost');
  assert.equal(card.children[3].href, '/hq/work/' + workId + '/materials');
  assert.equal(writes, 0);
  await card.children[0].handlers.click();
  assert.equal(writes, 1);
  assert.equal(card.children[2].textContent, 'Material correction saved');
});


test('saved time correction has explicit approval and exact time ledger', async () => {
  const {doc} = setup();
  const workId = 'e'.repeat(32);
  let writes = 0;
  const card = show(doc, {kind:'actual_job_time_correction', token:'signed', work_id:workId}, async (...args) => {
    writes++;
    assert.deepEqual(args, ['/api/hq/assistant/actions/confirm', 'POST', {token:'signed', decision:'confirm'}]);
    return {reply:'Time correction saved', action:'actual_job_time_correction', actions_executed:1};
  }, () => {});
  assert.equal(card.children[0].textContent, 'Confirm and correct saved job time');
  assert.equal(card.children[3].href, '/hq/work/' + workId + '/time');
  assert.equal(writes, 0);
  await card.children[0].handlers.click();
  assert.equal(writes, 1);
  assert.equal(card.children[2].textContent, 'Time correction saved');
});

test('private completion requires explicit confirmation and exact cost review link', async () => {
  const {doc} = setup();
  const workId = 'f'.repeat(32);
  let writes = 0;
  const card = show(doc, {kind:'private_job_completion', token:'signed', work_id:workId}, async (...args) => {
    writes++;
    assert.deepEqual(args, ['/api/hq/assistant/actions/confirm', 'POST', {token:'signed', decision:'confirm'}]);
    return {reply:'Internal job status completed', action:'private_job_completion', actions_executed:1};
  }, () => {});
  assert.equal(card.children[0].textContent, 'Confirm internal job completion');
  assert.equal(card.children[3].href, '/hq/work/' + workId + '/costs');
  assert.equal(writes, 0);
  await card.children[0].handlers.click();
  assert.equal(writes, 1);
  assert.equal(card.children[2].textContent, 'Internal job status completed');
});
