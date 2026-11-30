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
    find('services').addEventListener('click', () => load(workUrl, {}, data => {
      const select = field('service');
      const option = (value, label) => {
        const el = wrapper.ownerDocument.createElement('option');
        el.value = value;
        el.textContent = label;
        return el;
      };
      select.textContent = '';
      select.append(option('', 'Choose a service'), ...data.services.map(name => option(name, name)));
      if (data.services.includes(wrapper.dataset.service)) select.value = wrapper.dataset.service;
      inputs.hidden = false;
      select.focus();
    }));
    inputs.addEventListener('input', () => {
      find('loyalty').hidden = field('tier').value !== 'trade';
      reset('Choose Compare this service to use these figures.');
    });
    find('apply').addEventListener('click', () => {
      if (!field('service').value || !field('tier').value || !field('travel').value) {
        reset('Choose a service and tier, then enter the travel charge.');
        return;
      }
      const data = {};
      for (const el of inputs.querySelectorAll('[data-field]')) {
        if (!el.checkValidity()) { el.reportValidity(); return; }
        data[el.dataset.field] = el.value;
      }
      const hours = field('hours');
      if (hours.dataset.minutes && hours.value === hours.defaultValue) data.minutes = hours.dataset.minutes;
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
