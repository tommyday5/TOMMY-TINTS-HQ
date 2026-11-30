const {test} = require('node:test');
const assert = require('node:assert/strict');
const {matchingRows, customerGroups, mount} = require('../static/sheet-job-browser.js');

function sheetRow(number, name = '', ref = 'J' + number) {
  return {job_id: ref, sheet_row: number, customer_label: name, vehicle_label: 'Golf', status: 'Booked', services: ['Rear tints']};
}

test('search preserves duplicate references and groups exact sheet names only', () => {
  const jobs = {duplicate: sheetRow(54, 'Sam', 'J007'), original: sheetRow(5, 'Sam', 'J007'),
    lower: sheetRow(8, 'sam', 'J007'), blank: sheetRow(25, '', 'J007'), blank2: sheetRow(26, '', 'J007')};
  const rows = matchingRows(jobs, ' j007 ');
  assert.deepEqual(rows.map(row => row.sheet_row), [5, 8, 25, 26, 54]);
  for (const term of ['rear tints', 'GOLF', 'booked']) assert.equal(matchingRows(jobs, term).length, 5);
  const groups = customerGroups(rows);
  assert.deepEqual(groups.find(group => group.label === 'Sam').rows.map(row => row.sheet_row), [5, 54]);
  assert.equal(groups.length, 4);
  assert.ok(groups.filter(group => !group.label).every(group => group.rows.length === 1));
});

function mockSheetDocument() {
  function makeElement(tagName) {
    return {tagName, value: '', children: [], handlers: {},
      addEventListener(name, fn) { this.handlers[name] = fn; },
      append(...nodes) { this.children.push(...nodes); },
      replaceChildren() { this.children = []; }};
  }
  const nodes = new Map();
  return {
    createElement: makeElement,
    getElementById(id) {
      if (!nodes.has(id)) nodes.set(id, makeElement('div'));
      return nodes.get(id);
    }
  };
}

test('phone history shows source rows in batches and groups all matching rows before paging', () => {
  const doc = mockSheetDocument();
  const get = id => doc.getElementById(id);
  get('openJobsSheet').href = 'https://docs.google.com/test#gid=10';
  const browser = mount(doc);
  const jobs = {};
  for (let i = 5; i <= 26; i++) jobs['ref' + i] = sheetRow(i, 'Name ' + i);
  jobs.ref26 = sheetRow(26, 'Name 5');
  browser.show(jobs);
  const results = get('sheetJobsResults');
  const more = get('moreSheetJobs');
  assert.equal(results.children.length, 20);
  assert.equal(more.hidden, false);
  more.handlers.click();
  assert.equal(results.children.length, 22);
  assert.equal(more.hidden, true);
  const view = get('sheetJobsView');
  view.value = 'customer';
  view.handlers.change();
  const group = results.children.find(entry => entry.children[0].textContent === 'Name 5 · 2 jobs');
  assert.deepEqual(group.children.slice(1).map(row => row.children[0].href), [
    'https://docs.google.com/test#gid=10&range=A5', 'https://docs.google.com/test#gid=10&range=A26']);
  const query = get('sheetJobsSearch');
  query.value = 'not a job';
  query.handlers.input();
  assert.equal(get('sheetJobsCount').textContent, 'No matching sheet jobs.');
  assert.equal(results.children.length, 0);
  browser.clear();
  assert.equal(get('sheetJobsBrowser').hidden, true);
});
