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
