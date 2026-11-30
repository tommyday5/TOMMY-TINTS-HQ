(function () {
  'use strict';

  function matchingRows(jobs, query) {
    const term = query.trim().toLowerCase();
    return Object.values(jobs).filter(row => {
      const fields = [row.job_id, row.customer_label, row.vehicle_label, row.status, ...(row.services || [])];
      return fields.some(field => String(field || '').toLowerCase().includes(term));
    }).sort((left, right) => left.sheet_row - right.sheet_row);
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

    function element(tag, content) {
      const el = doc.createElement(tag);
      el.textContent = content;
      return el;
    }

    function jobRow(row) {
      const item = element('article', '');
      const title = element('a', row.job_id + ' · Sheet row ' + row.sheet_row);
      title.href = get('openJobsSheet').href + '&range=A' + row.sheet_row;
      title.target = '_blank';
      title.rel = 'noopener noreferrer';
      const summary = [row.customer_label || 'No customer recorded', row.vehicle_label, row.status].filter(Boolean);
      item.append(title, element('p', summary.join(' · ')));
      if (row.services && row.services.length) item.append(element('p', row.services.join(', ')));
      return item;
    }

    function renderEntry(entry) {
      if (view.value !== 'customer') return jobRow(entry);
      if (!entry.label) return jobRow(entry.rows[0]);
      const group = element('details', '');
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
      counter.textContent = rows.length ? rows.length + (rows.length === 1 ? ' sheet job' : ' sheet jobs') : 'No matching sheet jobs.';
      entries = view.value === 'customer' ? customerGroups(rows) : rows;
      shown = 0;
      results.replaceChildren();
      appendPage();
    }

    query.addEventListener('input', refresh);
    view.addEventListener('change', refresh);
    more.addEventListener('click', appendPage);
    return {
      show(data) {
        jobs = data;
        browser.hidden = false;
        refresh();
      },
      clear() {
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
