(function () {
  'use strict';
  function mount(wrapper, guidance, request) {
    const control = guidance.attach(wrapper);
    const find = name => wrapper.querySelector('[data-' + name + ']');
    const field = name => wrapper.querySelector('[data-field="' + name + '"]');
    const saved = JSON.parse(find('price-bands').textContent);
    const inputs = find('inputs'), status = find('guide-status'), connect = find('connect');
    const id = encodeURIComponent(wrapper.dataset.workId);
    const workUrl = '/api/hq/work/' + id + '/service-price-guide';
    let version = 0;
    const reset = message => {
      version++;
      control.setBands(saved);
      find('reset').hidden = true;
      connect.hidden = true;
      status.textContent = message;
    };
    async function load(url, payload, receive) {
      const current = ++version;
      status.textContent = 'Reading the pricing workbook…';
      connect.hidden = true;
      control.setBands(saved);
      find('reset').hidden = true;
      try {
        const response = await request(url, payload ? {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(payload)} : {});
        if (current !== version) return;
        if (response.redirected) throw Error('Sign in to HQ to load the price guide.');
        const data = await response.json();
        if (current !== version) return;
        if (!response.ok) {
          connect.hidden = !data.connect_url;
          throw Error(data.error || 'Unable to load the workbook price guide.');
        }
        status.textContent = '';
        receive(data);
      } catch (error) {
        if (version === current) status.textContent = error.message || 'Could not reach the workbook.';
      }
    }
    const use = bands => {
      control.setBands(bands);
      find('reset').hidden = false;
    };
    const search = find('search'), results = find('service-results'), selection = find('selected-services');
    let names = [];
    const selected = new Set();
    const make = (tag, label) => {
      const el = wrapper.ownerDocument.createElement(tag);
      el.textContent = label;
      return el;
    };
    function button(label, action) {
      const el = make('button', label);
      el.type = 'button';
      el.addEventListener('click', action);
      return el;
    }
    function renderResults() {
      results.replaceChildren();
      const words = search.value.trim().toLocaleLowerCase('en-GB').split(/\s+/).filter(Boolean);
      if (!words.length) {
        find('search-status').textContent = 'Type a service name to see matches.';
        return;
      }
      const matches = names.filter(name => words.every(word => name.toLocaleLowerCase('en-GB').includes(word)) && !selected.has(name));
      for (const name of matches.slice(0, 12)) {
        results.append(button('Add ' + name, () => {
          if (selected.size >= 8) {
            find('search-status').textContent = 'Remove a service before adding another (maximum 8).';
            return;
          }
          selected.add(name);
          search.value = '';
          renderSelection();
          search.focus();
          dirty();
        }));
      }
      find('search-status').textContent = !matches.length ? 'No other matching services.' :
        matches.length > 12 ? 'First 12 matches shown. Type more to narrow the list.' : matches.length + ' matches.';
    }
    function renderSelection() {
      selection.replaceChildren();
      if (!selected.size) selection.append(make('li', 'No services selected.'));
      for (const name of selected) {
        const li = make('li', name + ' ');
        const remove = button('Remove', () => {
          selected.delete(name);
          renderSelection();
          search.focus();
          dirty();
        });
        remove.setAttribute('aria-label', 'Remove ' + name);
        li.append(remove);
        selection.append(li);
      }
      const multiple = selected.size > 1;
      find('single-overrides').hidden = multiple;
      find('multi-help').hidden = !multiple;
      find('apply').textContent = multiple ? 'Compare selected services' : 'Compare this service';
      renderResults();
    }
    function dirty() {
      find('loyalty').hidden = field('tier').value !== 'trade';
      reset('Compare the selected services to update the price guide.');
    }
    find('services').addEventListener('click', () => load(workUrl, {}, data => {
      const first = inputs.hidden;
      names = data.services;
      for (const name of selected) if (!names.includes(name)) selected.delete(name);
      if (first && names.includes(wrapper.dataset.service)) selected.add(wrapper.dataset.service);
      inputs.hidden = false;
      renderSelection();
      search.focus();
    }));
    search.addEventListener('input', renderResults);
    search.addEventListener('keydown', event => { if (event.key === 'Enter') event.preventDefault(); });
    inputs.addEventListener('input', event => { if (event.target !== search) dirty(); });
    find('apply').addEventListener('click', () => {
      if (!selected.size || !field('tier').value || !field('travel').value) {
        reset('Choose at least one service and a tier, then enter the travel charge.');
        return;
      }
      const multiple = selected.size > 1;
      const data = multiple ? {services: [...selected]} : {service: [...selected][0]};
      for (const el of inputs.querySelectorAll('[data-field]')) {
        if (multiple && el.closest('[data-single-overrides]')) continue;
        if (!el.checkValidity()) { el.reportValidity(); return; }
        data[el.dataset.field] = el.value;
      }
      const hours = field('hours');
      if (!multiple && hours.dataset.minutes && hours.value === hours.defaultValue) data.minutes = hours.dataset.minutes;
      load(workUrl, data, value => use(value.bands));
    });
    const linked = find('linked');
    if (linked) linked.addEventListener('click', () => load('/api/hq/work-records/' + id + '/sheet-comparison', null, data => {
      const row = data.sheet_job;
      if (data.state !== 'verified' || !row || !row.worksheet) {
        status.textContent = 'The original worksheet row could not be verified for this job.';
        return;
      }
      const values = row.worksheet;
      use({minimum_pence: values.minimum_pence, recommended_pence: values.recommended_pence, premium_pence: values.premium_pence,
        source: 'jobs_sheet', basis: 'Jobs worksheet · ' + row.job_id + ' · ' + row.services.join(', '),
        assumptions: ['Uses the worksheet’s calculated prices, including its travel and customer loyalty terms.']});
    }));
    find('reset').addEventListener('click', () => reset('Showing the saved job figures.'));
  }
  if (typeof module !== 'undefined' && module.exports) module.exports = {mount};
  if (typeof document !== 'undefined') document.querySelectorAll('[data-native-price-guide]').forEach(
    wrapper => mount(wrapper, window.HQPriceGuidance, window.fetch.bind(window)));
})();
