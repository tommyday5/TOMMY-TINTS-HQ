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
  const originalLinks = group.children.slice(1).map(row => {
    row.open = true;
    row.handlers.toggle();
    return descendants(row).find(el => el.tagName === 'a').href;
  });
  assert.deepEqual(originalLinks, [
    'https://docs.google.com/test#gid=10&range=A5', 'https://docs.google.com/test#gid=10&range=A26']);
  const query = get('sheetJobsSearch');
  query.value = 'not a job';
  query.handlers.input();
  assert.equal(get('sheetJobsCount').textContent, 'No matching sheet jobs.');
  assert.equal(results.children.length, 0);
  browser.clear();
  assert.equal(get('sheetJobsBrowser').hidden, true);
});


function descendants(el) {
  return [el].concat(el.children.flatMap(descendants));
}

function rowDetails(row) {
  const doc = mockSheetDocument();
  doc.getElementById('openJobsSheet').href = 'https://docs.google.com/test#gid=10';
  const query = doc.getElementById('sheetJobsSearch');
  query.value = row.job_id;
  mount(doc).show({ref: row});
  const details = doc.getElementById('sheetJobsResults').children[0];
  assert.equal(details.open, true);
  const nodes = descendants(details);
  const amounts = nodes
    .filter(el => el.children[0] && el.children[0].tagName === 'dt')
    .map(el => [el.children[0].textContent, el.children.slice(1).map(dd => dd.textContent)]);
  return {figures: Object.fromEntries(amounts), links: nodes.filter(el => el.tagName === 'a')};
}

test('phone sheet details show each exact row’s actual, fallback and formula values, keeping genuine zeroes', () => {
  const id = '1'.repeat(32);
  const row = {...sheetRow(17, 'Example Fleet'), vehicle_label: 'Golf AB12 CDE',
    native_link: {state: 'verified', work_id: id}, worksheet: {
      quoted_price_pence: 35000, quoted_hours: '2.55', actual_hours: '3.00', actual_materials_pence: 0,
      estimated_materials_pence: 1200, materials_basis: 'actual',
      estimated_consumables_pence: 450, consumables_basis: 'estimate',
      actual_extra_costs_pence: null, contribution_pence: 34550, realised_hourly_pence: 11517}};
  assert.deepEqual(matchingRows({row}, '  fleet AB12CDE tint  '), [row]);
  const {figures, links} = rowDetails(row);
  assert.deepEqual(figures['Quoted time'], ['2h 33m']);
  assert.deepEqual(figures['Against quoted time'], ['27m over']);
  assert.deepEqual(figures['Materials · recorded'], ['£0.00', 'Estimate £12.00']);
  assert.deepEqual(figures['Consumables · estimate used'], ['£4.50']);
  assert.deepEqual(figures['Recorded extra costs'], ['Not entered']);
  assert.deepEqual(figures['Contribution before labour'], ['£345.50']);
  assert.deepEqual(figures['Realised hourly rate'], ['£115.17/hr']);
  assert.deepEqual(links.map(link => link.href), ['/?page=jobs&job_id=' + id,
    '/hq/work/' + id + '/time', 'https://docs.google.com/test#gid=10&range=A17']);
});

test('missing fields, formula errors and unsafe native identities do not produce numbers or native actions', () => {
  for (const [state, id, duplicate] of [['duplicate','f'.repeat(32),true],
    ['moved','f'.repeat(32),false], ['unverified','f'.repeat(32),false], ['verified','invalid',false],
    ['verified','f'.repeat(32),true]]) {
    const row = {...sheetRow(32), duplicate_reference: duplicate, native_link: {state, work_id: id},
      worksheet: {quoted_hours:'2', actual_hours:null, actual_materials_pence:null, estimated_materials_pence:1000,
        materials_basis:'unavailable', unavailable_fields:['actual_materials_pence', 'contribution_pence']}};
    const {figures, links} = rowDetails(row);
    assert.deepEqual(figures['Actual time on sheet'], ['Not entered']);
    assert.equal(figures['Against quoted time'], undefined);
    assert.deepEqual(figures.Materials, ['Unavailable in sheet', 'Estimate on sheet £10.00']);
    assert.deepEqual(figures['Contribution before labour'], ['Unavailable in sheet']);
    assert.deepEqual(figures['Realised hourly rate'], ['Not calculated']);
    assert.deepEqual(links.map(link => link.href), ['https://docs.google.com/test#gid=10&range=A32']);
  }
  assert.deepEqual(rowDetails({...sheetRow(37), worksheet:{reference_only:true}}).figures, {});
});

test('trade history finds spelling variants and totals only eligible reviewed rows', () => {
  const doc = mockSheetDocument();
  const get = id => doc.getElementById(id);
  const row = (n, customer, status, price, duplicate = false) => ({
    ...sheetRow(n, customer), status, worksheet: {quoted_price_pence: price}, duplicate_reference: duplicate
  });
  const rows = [
    row(5, 'Trade Motor', 'Awaiting Payment', 18000),
    row(6, 'Alex — Trade Motors', 'Awaiting Payment', 35000),
    row(7, 'TRADE MOTOR', 'Paid', 11000),
    row(8, 'Trade Motors', 'Declined', 42000),
    row(9, 'Trade Motors', 'Booked', 22000),
    row(10, 'Trade Motors', 'Awaiting Payment', null),
    row(11, 'Trade Motors', 'Awaiting Payment', 99999, true),
    row(12, 'Trade Motors', 'Completed', 5000),
    row(13, 'Other Garage', 'Awaiting Payment', 20000)
  ];
  const search = get('sheetJobsSearch');
  search.value = 'Trade Motors';
  const ui = mount(doc);
  ui.show(rows);
  assert.equal(get('sheetJobsCount').textContent, '8 sheet jobs');
  assert.match(get('sheetAwaitingPrices').textContent, /£530\.00.*2 priced.*Excluded 2/);
  const boxes = [];
  for (const detail of get('sheetJobsResults').children) {
    detail.open = true;
    detail.handlers.toggle();
    boxes.push(...descendants(detail).filter(el => el.type === 'checkbox'));
  }
  assert.equal(boxes.length, 3);
  for (const box of [boxes[0], boxes[2]]) {
    box.checked = true;
    box.handlers.change();
  }
  assert.equal(get('sheetSelectedPrices').textContent, 'Selected jobs: 2 · £230.00');
  search.value = 'Other Garage';
  search.handlers.input();
  assert.equal(get('sheetSelectedPrices').textContent, 'Selected jobs: 0 · £0.00');
  assert.match(get('sheetAwaitingPrices').textContent, /£200\.00/);
});
