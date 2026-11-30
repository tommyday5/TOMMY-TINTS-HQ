(function () {
  'use strict';

  function mount(doc, guidance, postEstimate, getService, timers) {
    const get = id => doc.getElementById(id);
    const offer = get('quoted');
    const guide = guidance.attach(get('quickPriceGuide'));
    const inputs = ['hours', 'quoteMaterials', 'consumables'];
    const fields = [...inputs, 'overhead'];
    const output = get('quoteResult');
    const custom = get('quoteUseJobFigures');
    const formatter = new Intl.NumberFormat('en-GB', {style: 'currency', currency: 'GBP'});
    let revision = 0;
    let timeout;
    let savedTarget = null;
    let gapOutput;
    let previousService = '';
    let manualFigures = null;

    function guideMessage(message) {
      guide.setBands(null, message);
      savedTarget = null;
      gapOutput = null;
      output.replaceChildren();
      get('rateDisplay').textContent = '';
    }
    function setServiceDefaults() {
      const item = getService(get('service').value);
      const linked = Boolean(get('service').value && item);
      get('quoteOverride').hidden = !linked;
      for (const id of fields) get(id).readOnly = linked && !custom.checked;
      if (linked && !custom.checked) {
        for (const [id, key] of [['hours', 'hours'], ['quoteMaterials', 'materials'], ['consumables', 'consumables']]) {
          get(id).value = item[key];
        }
        get('overhead').value = '0';
      }
      if (linked && !custom.checked) get('serviceInfo').textContent = 'Standard service hours and costs. The worksheet applies its consumables allowance.';
      else get('serviceInfo').textContent = 'Enter hours, materials and consumables. Enter 0 for any that do not apply.';
    }
    function updateGap() {
      if (!gapOutput || savedTarget == null) return;
      const proposed = guidance.readOffer(offer);
      if (!Number.isInteger(proposed.amount)) gapOutput.textContent = '—';
      else gapOutput.textContent = formatter.format((proposed.amount - savedTarget) / 100);
    }
    function renderEstimate(data) {
      output.replaceChildren();
      const bands = data.pricing_guidance;
      if (get('service').value) {
        const rate = bands && bands.hourly_rate_pence;
        get('rateDisplay').textContent = Number.isSafeInteger(rate) && rate > 0 ? 'Service labour rate · ' + formatter.format(rate / 100) + '/hr' : '';
        return;
      }
      get('rateDisplay').textContent = 'Manual ' + data.tier + ' labour rate · ' + formatter.format(Number(data.labour_rate)) + '/hr';
      const target = Number(data.cost_based_target);
      savedTarget = Math.round(target * 100);
      const list = doc.createElement('dl');
      list.className = 'quick-estimate-values';
      for (const [label, value] of [['Cost-based target', formatter.format(target)],
        ['Labour allowance', formatter.format(Number(data.labour_allowance))], ['Offer less cost-based target', '—']]) {
        const group = doc.createElement('div');
        const dt = doc.createElement('dt');
        const dd = doc.createElement('dd');
        dt.textContent = label;
        dd.textContent = value;
        group.append(dt, dd);
        list.append(group);
        gapOutput = dd;
      }
      output.append(list);
      updateGap();
    }
    function payload() {
      function number(id) {
        const field = get(id);
        if (!field.value.trim() && id !== 'overhead' && !(field.validity && field.validity.badInput)) {
          throw Error('Enter hours, materials and consumables. Enter 0 for any that do not apply.');
        }
        if ((field.validity && field.validity.badInput) || !Number.isFinite(Number(field.value)) || Number(field.value) < 0) {
          throw Error('Enter valid hours and costs of zero or more.');
        }
        return Number(field.value);
      }
      const data = {tier: get('tier').value, service: get('service').value, hours: number('hours'),
        materials: number('quoteMaterials'), consumables: number('consumables'), overhead: number('overhead')};
      if (data.service && custom.checked) data.use_job_figures = true;
      const proposed = guidance.readOffer(offer);
      if (Number.isInteger(proposed.amount)) data.quoted_price = proposed.amount / 100;
      return data;
    }
    async function calculate(current) {
      try {
        const data = await postEstimate(payload());
        if (revision !== current) return;
        renderEstimate(data);
        guide.setBands(data.pricing_guidance || null, 'Price guide unavailable');
      } catch (error) {
        if (revision === current) guideMessage(error.message || 'Unable to read the price guide.');
      }
    }
    function update(immediate) {
      const current = ++revision;
      timers.clearTimeout(timeout);
      if (!get('service').value && !fields.some(id => get(id).value.trim() !== '')) {
        guideMessage('Enter hours and costs or select a Cost Library service.');
        return;
      }
      guideMessage('Updating price guide…');
      if (immediate) return calculate(current);
      timeout = timers.setTimeout(() => calculate(current), 350);
    }

    get('service').addEventListener('change', () => {
      if (!previousService) manualFigures = fields.map(id => get(id).value);
      previousService = get('service').value;
      if (!previousService && manualFigures) fields.forEach((id, index) => { get(id).value = manualFigures[index]; });
      custom.checked = false;
      setServiceDefaults();
      update(true);
    });
    custom.addEventListener('change', () => { setServiceDefaults(); update(true); });
    get('tier').addEventListener('change', () => update(true));
    for (const id of fields) get(id).addEventListener('input', () => update(false));
    get('calculate').addEventListener('click', () => update(true));
    offer.addEventListener('input', updateGap);
    setServiceDefaults();
    update(false);
    return {refreshService() { setServiceDefaults(); update(false); }};
  }

  if (typeof module !== 'undefined' && module.exports) module.exports = {mount};
  if (typeof window !== 'undefined') window.HQQuickPrice = {mount};
})();
