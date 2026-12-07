const { test } = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const source = fs.readFileSync(path.join(__dirname, '../templates/native_work.html'), 'utf8');

test('bodywork draft implicit submit default is Find customer, never Save', () => {
  // The external associated submitter precedes the work form in document order.
  // HTML implicit submission clicks the first submit button owned by the form.
  const find = source.match(/<button\b[^>]*form="nativeWorkForm"[^>]*>/)[0];
  const save = source.match(/<button type="submit"\{% if new and bodywork_prefill %\}[^>]*>/)[0];
  assert.match(find, /name="intent" value="bodywork_search" formnovalidate/);
  assert.match(save, /name="intent" value="bodywork_save"/);
  assert.ok(source.indexOf(find) < source.indexOf(save));
  assert.match(source, /<input id="customerSearch"[^>]*form="nativeWorkForm"/);
  assert.match(source, /name="bodywork_draft" value="1"/);
});

test('detail Enter is suppressed; search Enter retains native safe default, explicit buttons remain usable', () => {
  const script = source.match(/<script id="bodyworkDraftKeyboard">([\s\S]*?)<\/script>/)[1];
  let handler;
  vm.runInNewContext(script, {document: { getElementById(id) {
    assert.equal(id, 'nativeWorkForm');
    return {addEventListener(type, callback) {
      assert.equal(type, 'keydown');
      handler = callback;
    }};
  }}});
  function press(tagName, type, extra = {}) {
    let prevented = false;
    handler({key:'Enter', target:{tagName,type}, preventDefault(){prevented=true;}, ...extra});
    return prevented;
  }
  for (const type of ['text','email','tel','number']) assert.equal(press('INPUT',type),true);
  assert.equal(press('TEXTAREA','textarea'),false);
  assert.equal(press('BUTTON','submit'),false);
  assert.equal(press('INPUT','date'),false);
  assert.equal(press('INPUT','text',{isComposing:true}),false);
  assert.equal(press('INPUT','text',{key:'a'}),false);
  // Search is outside the form, so its keydown does not bubble through this listener.
  // Its associated first submitter is checked by the preceding test.
  assert.ok(source.indexOf('id="customerSearch"') < source.indexOf('id="nativeWorkForm"'));
});
