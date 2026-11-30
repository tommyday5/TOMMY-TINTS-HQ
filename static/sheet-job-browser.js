(function () {
  'use strict';

  const currency = new Intl.NumberFormat('en-GB', {style: 'currency', currency: 'GBP'});

  function matchingRows(jobs, query) {
    const terms = query.trim().toLowerCase().split(/\s+/).filter(Boolean);
    return Object.values(jobs).filter(row => {
      const fields = [row.job_id, row.customer_label, row.vehicle_label, row.status, ...(row.services || [])]
        .map(value => String(value || '').toLowerCase());
      fields.push(String(row.vehicle_label || '').toLowerCase().replace(/\s+/g, ''));
      const customerWords = String(row.customer_label || '').toLowerCase().split(/[^a-z0-9]+/);
      return terms.every(term => fields.some(field => field.includes(term)) ||
        (term === 'motors' && customerWords.includes('motor')));
    }).sort((left, right) => left.sheet_row - right.sheet_row);
  }

  function minutesFromHours(hours) {
    if (hours == null || String(hours).trim() === '') return null;
    const value = Number(hours);
    return Number.isFinite(value) && value >= 0 ? Math.round(value * 60) : null;
  }

  function duration(minutes) {
    const hours = Math.floor(minutes / 60);
    const rest = minutes % 60;
    return hours ? hours + 'h' + (rest ? ' ' + rest + 'm' : '') : rest + 'm';
  }

  function money(pence) {
    return Number.isSafeInteger(pence) ? currency.format(pence / 100) : null;
  }

  function customerGroups(rows) {
    const groups = new Map();
    const unlabelled = [];
    for (const row of rows) {
      if (!row.customer_label) {
        unlabelled.push({label: '', rows: [row]});
        continue;
      }
      if (!groups.has(row.customer_label)) {
        groups.set(row.customer_label, {label: row.customer_label, rows: []});
      }
      groups.get(row.customer_label).rows.push(row);
    }
    return [...groups.values()].sort((a, b) => a.label.localeCompare(b.label)).concat(unlabelled);
  }

  function mount(doc) {
    const get = id => doc.getElementById(id);
    const browser = get('sheetJobsBrowser');
    const query = get('sheetJobsSearch');
    const view = get('sheetJobsView');
    const counter = get('sheetJobsCount');
    const results = get('sheetJobsResults');
    const more = get('moreSheetJobs');
    const pageSize = 20;
    let jobs = {};
    let entries = [];
    let shown = 0;
    let onlyMatch = null;

    const selectedRows = new Map();
    const eligible = row => !row.duplicate_reference && Number.isSafeInteger(row.worksheet?.quoted_price_pence) &&
      row.worksheet.quoted_price_pence >= 0 && /^(awaiting payment|completed)$/i.test((row.status || '').trim());
    function showSelected() {
      let total = 0;
      for (const amount of selectedRows.values()) total += amount;
      get('sheetSelectedPrices').textContent = 'Selected jobs: ' + selectedRows.size + ' · ' + money(total);
    }

    function element(tag, content) {
      const el = doc.createElement(tag);
      el.textContent = content;
      return el;
    }

    function jobFigures(body, sheet) {
      if (!sheet || sheet.reference_only) {
        body.append(element('p', sheet ? 'Only the job reference is recorded on this row.' : 'Worksheet figures unavailable.'));
        return;
      }
      const unavailable = new Set(sheet.unavailable_fields || []);
      const grid = element('dl', '');
      grid.className = 'sheet-job-figures';
      function figure(label, value, missingKey, note, blankLabel) {
        const item = element('div', '');
        const fallback = unavailable.has(missingKey) ? 'Unavailable in sheet' : (blankLabel || 'Not entered');
        item.append(element('dt', label), element('dd', value == null ? fallback : value));
        if (note) item.append(element('dd', note));
        grid.append(item);
      }
      const quoted = minutesFromHours(sheet.quoted_hours);
      const actual = minutesFromHours(sheet.actual_hours);
      figure('Quoted price', money(sheet.quoted_price_pence), 'quoted_price_pence');
      figure('Quoted time', quoted === null ? null : duration(quoted), 'quoted_hours');
      figure('Actual time on sheet', actual === null ? null : duration(actual), 'actual_hours');
      if (actual !== null && quoted !== null) {
        const difference = actual - quoted;
        figure('Against quoted time', difference === 0 ? 'On estimate' :
          duration(Math.abs(difference)) + (difference > 0 ? ' over' : ' under'));
      }
      function cost(label, actualPence, estimatePence, basis, key) {
        const estimate = money(estimatePence);
        if (basis === 'actual') {
          figure(label + ' · recorded', money(actualPence), key, estimate === null ? '' : 'Estimate ' + estimate);
        } else if (basis === 'estimate') {
          figure(label + ' · estimate used', estimate, key);
        } else {
          figure(label, null, key, estimate === null ? '' : 'Estimate on sheet ' + estimate);
        }
      }
      cost('Materials', sheet.actual_materials_pence, sheet.estimated_materials_pence,
        sheet.materials_basis, 'actual_materials_pence');
      cost('Consumables', sheet.actual_consumables_pence, sheet.estimated_consumables_pence,
        sheet.consumables_basis, 'actual_consumables_pence');
      figure('Recorded extra costs', money(sheet.actual_extra_costs_pence), 'actual_extra_costs_pence');
      figure('Contribution before labour', money(sheet.contribution_pence), 'contribution_pence', null, 'Not calculated');
      const rate = money(sheet.realised_hourly_pence);
      figure('Realised hourly rate', rate === null ? null : rate + '/hr', 'realised_hourly_pence', sheet.realised_rate_status, 'Not calculated');
      body.append(grid);
      if (sheet.pricing_lesson) body.append(element('p', 'Pricing lesson · ' + sheet.pricing_lesson));
    }

    function jobRow(row) {
      const details = element('details', '');
      details.className = 'sheet-job-row';
      const opener = element('summary', '');
      const title = element('strong', row.job_id + ' · Sheet row ' + row.sheet_row);
      const names = [row.vehicle_label, row.customer_label, row.status].filter(Boolean);
      opener.append(title);
      if (names.length) opener.append(element('span', names.join(' · ')));
      if (row.services && row.services.length) opener.append(element('span', row.services.join(', ')));
      details.append(opener);

      let rendered = false;
      function showDetails() {
        if (rendered || !details.open) return;
        rendered = true;
        const body = element('div', '');
        body.className = 'sheet-job-body';
        if (row.worksheet && row.worksheet.job_date) body.append(element('p', 'Job date · ' + row.worksheet.job_date));
        if (row.duplicate_reference) body.append(element('p', 'This job number also appears on another worksheet row.'));
        if (query.value.trim() && eligible(row)) {
          const label = element('label', '');
          label.className = 'sheet-total-choice';
          const box = element('input', '');
          box.type = 'checkbox';
          box.checked = selectedRows.has(row.sheet_row);
          box.addEventListener('change', () => {
            if (box.checked) selectedRows.set(row.sheet_row, row.worksheet.quoted_price_pence);
            else selectedRows.delete(row.sheet_row);
            showSelected();
          });
          label.append(box, element('span', 'Include ' + money(row.worksheet.quoted_price_pence) + ' in selected total'));
          body.append(label);
        }
        jobFigures(body, row.worksheet);
        const actions = element('div', '');
        actions.className = 'sheet-job-actions';
        const link = row.native_link;
        if (!row.duplicate_reference && link && link.state === 'verified' && /^[0-9a-f]{32}$/.test(link.work_id || '')) {
          const card = element('a', 'Open saved HQ job');
          card.href = '/?page=jobs&job_id=' + link.work_id;
          const timer = element('a', 'Job timer');
          timer.href = '/hq/work/' + link.work_id + '/time';
          actions.append(card, timer);
        }
        const source = element('a', 'Open original sheet row ' + row.sheet_row);
        source.href = get('openJobsSheet').href + '&range=A' + row.sheet_row;
        source.target = '_blank';
        source.rel = 'noopener noreferrer';
        actions.append(source);
        body.append(actions);
        details.append(body);
      }
      details.addEventListener('toggle', showDetails);
      if (row === onlyMatch) {
        details.open = true;
        showDetails();
      }
      return details;
    }

    function renderEntry(entry) {
      if (view.value !== 'customer') return jobRow(entry);
      if (!entry.label) return jobRow(entry.rows[0]);
      const group = element('details', '');
      group.className = 'sheet-job-group';
      group.open = onlyMatch !== null && onlyMatch === entry.rows[0];
      const count = entry.rows.length;
      group.append(element('summary', entry.label + ' · ' + count + (count === 1 ? ' job' : ' jobs')));
      for (const row of entry.rows) group.append(jobRow(row));
      return group;
    }

    function appendPage() {
      const page = entries.slice(shown, shown + pageSize);
      for (const entry of page) results.append(renderEntry(entry));
      shown += page.length;
      more.hidden = shown >= entries.length;
    }

    function refresh() {
      const rows = matchingRows(jobs, query.value);
      get('sheetJobTotals').hidden = !rows.length || !query.value.trim();
      const awaiting = rows.filter(row => (row.status || '').trim().toLowerCase() === 'awaiting payment');
      const priced = awaiting.filter(eligible);
      const sum = priced.reduce((total, row) => total + row.worksheet.quoted_price_pence, 0);
      get('sheetAwaitingPrices').textContent = !awaiting.length ? 'No matching rows marked awaiting payment.' :
        'Quoted on rows marked awaiting payment: ' + (priced.length ? money(sum) : 'unavailable') + ' (' + priced.length + ' priced).' +
        (priced.length < awaiting.length ? ' Excluded ' + (awaiting.length - priced.length) + ' with a missing price or duplicate reference.' : '');
      showSelected();
      onlyMatch = query.value.trim() && rows.length === 1 ? rows[0] : null;
      counter.textContent = rows.length ? rows.length + (rows.length === 1 ? ' sheet job' : ' sheet jobs') : 'No matching sheet jobs.';
      entries = view.value === 'customer' ? customerGroups(rows) : rows;
      shown = 0;
      results.replaceChildren();
      appendPage();
    }

    query.addEventListener('input', () => { selectedRows.clear(); refresh(); });
    view.addEventListener('change', refresh);
    more.addEventListener('click', appendPage);
    return {
      show(data) {
        selectedRows.clear();
        jobs = data;
        browser.hidden = false;
        refresh();
      },
      clear() {
        selectedRows.clear();
        jobs = {};
        entries = [];
        results.replaceChildren();
        counter.textContent = '';
        browser.hidden = true;
      }
    };
  }

  const api = {matchingRows, customerGroups, mount};
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (typeof window !== 'undefined') window.SheetJobBrowser = api;
})();
