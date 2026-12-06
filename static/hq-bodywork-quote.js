(function () {
  'use strict';
  const stages = [['bqRepair', 'Panel repair and preparation'], ['bqLines', 'Body-line reconstruction'],
    ['bqMatch', 'Colour matching and spray-out'], ['bqPaint', 'Refinish and finishing'],
    ['bqBlend', 'Adjacent-panel blending'], ['bqReserve', 'Extra time allowance']];
  function hundredths(raw) {
    const value = String(raw).trim();
    if (!value) return 0;
    if (!/^(?:[0-9]{1,3}(?:\.[0-9]{1,2})?|\.[0-9]{1,2})$/.test(value)) throw Error('Enter hours with up to two decimal places.');
    const result = Math.round(Number(value) * 100);
    if (result > 50000) throw Error('A stage cannot exceed 500 hours.');
    return result;
  }
  function plan(read) {
    const scope = read('bqScope');
    const panels = read('bqPanels').trim();
    const lines = stages.filter(([id]) => id !== 'bqBlend' || scope === 'blend')
      .map(([id, label]) => ({id, label, amount: hundredths(read(id))})).filter(x => x.amount);
    const totalHundredths = lines.reduce((sum, x) => sum + x.amount, 0);
    if (totalHundredths > 50000) throw Error('The estimate exceeds 500 hours.');
    if (!['panel', 'blend', 'check'].includes(scope)) throw Error('Choose whether blending is included.');
    if (scope === 'blend' && (!panels || panels.length > 100 || !lines.some(x => x.id === 'bqBlend'))) {
      throw Error('Enter the adjacent panels and include blending time.');
    }
    if (!lines.some(x => x.id !== 'bqReserve')) throw Error('Enter active hours for at least one work stage.');
    const scopeLine = {
      panel: 'Panel-only refinish, with no adjacent panels blended. A colour difference may be visible at the panel edge. If the colour check shows a visible difference, discuss and approve a revised scope before painting.',
      blend: 'Adjacent-panel blending included: ' + panels + '. Any additional panel work is subject to separate approval.',
      check: 'Adjacent-panel blending is not included at this stage. We will check the colour first. If blending is needed, we will confirm the extra scope and price before painting.'
    }[scope];
    const work = lines.filter(x => !['bqBlend', 'bqReserve'].includes(x.id)).map(x => x.label);
    const customerScope = (work.length ? 'Included: ' + work.join('; ') + '. ' : '') + scopeLine;
    return {total: totalHundredths / 100, lines, customerScope};
  }
  function mount(doc, fetchReference) {
    const get = id => doc.getElementById(id);
    if (!get('bodyworkQuote')) return;
    const read = id => get(id).value;
    let latest = 0;
    let reference = null;
    function render() {
      const blend = read('bqScope') === 'blend';
      get('bqBlendFields').hidden = !blend;
      try {
        const result = plan(read);
        const current = read('hours').trim() === '' ? null : Number(read('hours'));
        const guide = reference && reference.median_hours;
        const warnings = [];
        if (current !== null && Number.isFinite(current) && current < result.total) {
          warnings.push('Quick Quote is using less time than your stage estimate.');
        }
        if (guide != null && result.total < guide) {
          warnings.push('Your stage estimate is lower than the worksheet service-only median. Check repair and blending scope before comparing.');
        }
        get('bqEstimate').textContent = 'Reviewed stage total: ' + result.total.toFixed(2) + ' hours. ' + warnings.join(' ');
        get('bqCustomerScope').value = result.customerScope;
        get('bqApply').disabled = false;
        get('bqOpenDraft').disabled = false;
        return result;
      } catch (error) {
        get('bqEstimate').textContent = error.message;
        get('bqCustomerScope').value = '';
        get('bqApply').disabled = true;
        get('bqOpenDraft').disabled = true;
        return null;
      }
    }
    for (const id of [...stages.map(x => x[0]), 'bqScope', 'bqPanels', 'hours']) {
      get(id).addEventListener('input', render);
      get(id).addEventListener('change', render);
    }
    get('service').addEventListener('change', () => {
      ++latest;
      reference = null;
      get('bqReference').textContent = 'Check recorded times for the selected service.';
      render();
    });
    get('bqHistory').addEventListener('click', async () => {
      const service = read('service');
      const revision = ++latest;
      reference = null;
      render();
      if (!service) {
        get('bqReference').textContent = 'Choose the closest Cost Library service first.';
        return;
      }
      get('bqReference').textContent = 'Checking recorded actual hours…';
      try {
        const data = await fetchReference(service);
        if (revision !== latest) return;
        reference = data;
        get('bqReference').textContent = data.median_hours == null
          ? data.sample_count + ' matching job(s) with recorded time. No benchmark shown with fewer than 3 jobs.'
          : data.sample_count + ' matching jobs: ' + data.median_hours + 'h median, up to ' + data.upper_hours
            + 'h historical maximum (rounded up to 15 minutes). Check scope before using these as a guide.';
        get('bqReference').textContent += ' Source: Jobs worksheet, exact single service only; repair and blending scope not verified. Native timer hours are not combined.';
        if (Number.isInteger(data.native_linked_review_candidates)) {
          get('bqReference').textContent += ' ' + data.native_linked_review_candidates
            + ' completed HQ job(s) with a verified worksheet link and matching saved Cost Library label for further review; not additional samples.';
          if (Number.isInteger(data.native_direct_saved_timer_candidates)) {
            get('bqReference').textContent += ' Of these, ' + data.native_direct_saved_timer_candidates
              + ' have intact directly linked saved timer evidence for all active entries. Manual or adjusted entries need separate review; original approved estimate and comparable scope are not verified.';
          }
        } else {
          get('bqReference').textContent += ' Native link review unavailable.';
        }
        render();
      } catch (error) {
        if (revision === latest) get('bqReference').textContent = error.message;
      }
    });
    get('bqApply').addEventListener('click', () => {
      const result = render();
      if (!result) return;
      const override = get('quoteUseJobFigures');
      if (read('service') && !override.checked) {
        override.checked = true;
        override.dispatchEvent(new Event('change'));
      }
      get('hours').value = result.total.toFixed(2);
      get('hours').dispatchEvent(new Event('input'));
      get('bqFeedback').textContent = 'Hours copied. Review costs and the calculated selling price before quoting.';
    });
    get('bqDraft').addEventListener('submit', event => {
      const result = render();
      if (!result) {
        event.preventDefault();
        return;
      }
      const description = read('workDescription').trim().slice(0, 300);
      get('bqDraftTier').value = read('tier');
      get('bqDraftNotes').value = [
        description, 'Customer scope for review: ' + result.customerScope,
        'Internal planning estimate: ' + result.total.toFixed(2) + ' hours. '
          + result.lines.map(x => x.label + ': ' + (x.amount / 100).toFixed(2) + 'h').join('; ') + '.',
        'Confirm scope and price before work starts. This draft is not customer approval.'
      ].filter(Boolean).join('\n\n');
    });
    render();
  }
  if (typeof module !== 'undefined' && module.exports) module.exports = {mount, plan};
  if (typeof window !== 'undefined') window.HQBodyworkQuote = {mount};
})();
