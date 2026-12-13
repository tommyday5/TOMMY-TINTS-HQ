(function () {
  'use strict';

  const pounds = new Intl.NumberFormat('en-GB', {style: 'currency', currency: 'GBP'});
  const bound = new WeakMap();
  const asMoney = pence => pounds.format(pence / 100);
  const hasPrice = value => Number.isSafeInteger(value) && value >= 0;

  function readOffer(input) {
    if (input.validity && input.validity.badInput) return {invalid: true};
    const text = input.value.trim();
    if (!text) return {amount: null};
    if (!/^(?:\d+(?:\.\d{0,2})?|\.\d{1,2})$/.test(text)) return {invalid: true};
    const [whole, fraction = ''] = text.split('.');
    const pence = Number(whole) * 100 + Number(fraction.padEnd(2, '0'));
    return hasPrice(pence) ? {amount: pence} : {invalid: true};
  }

  function compare(offer, bands) {
    if (!bands) return {state: 'insufficient_basis', label: 'Price guide unavailable'};
    const minimum = bands.minimum_pence;
    const target = bands.recommended_pence;
    const premium = bands.premium_pence;
    const manual = bands.source === 'manual_estimate';
    if ((offer !== null && !hasPrice(offer)) || !hasPrice(minimum) || minimum === 0 ||
        (target != null && (!hasPrice(target) || target < minimum)) ||
        (premium != null && (!hasPrice(premium) || target == null || premium < target))) {
      return {state: 'insufficient_basis', label: 'Price guide unavailable'};
    }
    if (offer === null) return {state: 'no_offer', label: 'Enter a proposed price'};
    if (offer < minimum) return {state: 'below_minimum', label: manual ? 'Below calculated target' : 'Below minimum', anchor: minimum};
    if (target == null) return {state: 'meets_minimum', label: manual ? 'Meets calculated target' : 'Meets your minimum', anchor: minimum};
    if (offer < target) return {state: 'below_recommended', label: 'Below recommended price', anchor: target};
    if (premium != null && offer > premium) return {state: 'above_premium', label: 'Above your premium guide', anchor: premium};
    return {state: 'on_target', label: premium == null ? 'Meets recommended price' : 'Within your price guide', anchor: target};
  }

  function attach(wrapper) {
    if (bound.has(wrapper)) return bound.get(wrapper);
    const doc = wrapper.ownerDocument;
    const input = doc.getElementById(wrapper.dataset.offerId);
    const output = wrapper.querySelector('[data-price-verdict]');
    if (!input || !output) return null;
    let bands = null;
    let status = '';
    const supplied = wrapper.querySelector('[data-price-bands]');
    if (supplied) {
      try { bands = JSON.parse(supplied.textContent); } catch { /* A missing guide leaves the price editable. */ }
    }
    function node(tag, value) {
      const el = doc.createElement(tag);
      el.textContent = value;
      return el;
    }
    function render() {
      const offer = readOffer(input);
      const verdict = offer.invalid ? {state: 'invalid', label: 'Enter zero or a positive price, to the nearest penny'} : compare(offer.amount, bands);
      output.dataset.priceState = verdict.state;
      const explanationOpen = output.querySelector?.('[data-price-explanation]')?.open;
      const customerOpen = output.querySelector?.('[data-customer-breakdown]')?.open;
      output.textContent = '';
      output.append(node('strong', status && !bands && !offer.invalid ? status : verdict.label));
      if (bands) {
        const manual = bands.source === 'manual_estimate';
        const values = [[bands.minimum_pence,manual ? 'Calculated target' : 'Minimum'], [bands.recommended_pence,'Recommended'], [bands.premium_pence,'Premium']];
        const list = node('dl', '');
        for (const [value, label] of values) {
          if (!hasPrice(value)) continue;
          const cell = node('div', '');
          cell.append(node('dt', label), node('dd', asMoney(value)));
          list.append(cell);
        }
        if (hasPrice(verdict.anchor) && hasPrice(offer.amount)) {
          const diff = offer.amount - verdict.anchor;
          const minimumName = manual ? 'calculated target' : 'minimum';
          const name = {below_minimum:minimumName, meets_minimum:minimumName, below_recommended:'recommended price',
            above_premium:'premium guide', on_target:'recommended price'}[verdict.state];
          if (diff) {
            const percent = verdict.anchor ? ' (' + (Math.abs(diff) / verdict.anchor * 100).toLocaleString('en-GB', {maximumFractionDigits: 1}) + '%)' : '';
            output.append(node('p', asMoney(Math.abs(diff)) + percent + (diff < 0 ? ' below ' : ' above ') + name + '.'));
          } else output.append(node('p', 'Matches the ' + name + '.'));
        }
        if (list.childElementCount && verdict.state !== 'insufficient_basis') output.append(list);
        const basis = bands.basis || (manual ? 'Manual estimate using the hours and costs entered.' :
          bands.source === 'quick_quote_sheet' ? 'Quick Quote worksheet pricing rules.' : '');
        if (basis) output.append(node('small', basis));
        for (const note of bands.assumptions || []) if (note && note !== basis) output.append(node('small', note));
        const lines = Array.isArray(bands.lines) ? bands.lines : [];
        if (lines.length && hasPrice(bands.recommended_pence)) {
          const customer = node('details', '');
          customer.dataset.customerBreakdown = '';
          customer.open = !!customerOpen;
          customer.append(node('summary', 'Customer price breakdown'));
          const items = node('ul', '');
          for (const line of lines) items.append(node('li', line.service + ': ' + asMoney(line.recommended_pence)));
          if (bands.travel_pence) items.append(node('li', 'Travel: ' + asMoney(bands.travel_pence)));
          customer.append(items, node('strong', 'Recommended total: ' + asMoney(bands.recommended_pence)),
                          node('small', 'Guide only. Review overlap and scope before giving a price.'));
          output.append(customer);
        }
        if (lines.length || bands.calculation) {
          const explanation = node('details', '');
          explanation.dataset.priceExplanation = '';
          explanation.open = !!explanationOpen;
          explanation.append(node('summary', 'How it’s calculated · private'));
          for (const line of lines.length ? lines : [bands]) {
            if (line.service) explanation.append(node('p', line.service));
            const basis = line.calculation || {};
            const inputs = [];
            if (hasPrice(basis.labour_pence) && hasPrice(basis.rate_pence)) {
              const hours = Number(basis.hours).toLocaleString('en-GB', {maximumFractionDigits: 4});
              inputs.push('Labour: ' + hours + ' h × ' + asMoney(basis.rate_pence) + ' = ' + asMoney(basis.labour_pence));
            } else inputs.push('Labour: unavailable');
            inputs.push('Materials: ' + (hasPrice(basis.materials_pence) ? asMoney(basis.materials_pence) : 'unavailable'));
            inputs.push('Consumables: ' + (hasPrice(basis.consumables_pence) ? asMoney(basis.consumables_pence) : 'unavailable'));
            if (!lines.length && hasPrice(basis.travel_pence)) inputs.push('Travel: ' + asMoney(basis.travel_pence));
            explanation.append(node('small', inputs.join(' · ')));
            const adjustments = [];
            if (basis.recommended_uplift_percent != null) adjustments.push('Service uplift: ' + basis.recommended_uplift_percent + '%');
            if (basis.loyalty_percent && basis.loyalty_percent !== '0') adjustments.push('Loyalty discount: ' + basis.loyalty_percent + '%');
            if (basis.premium_uplift_percent != null) adjustments.push('Premium uplift: ' + basis.premium_uplift_percent + '%');
            if (adjustments.length) explanation.append(node('small', adjustments.join(' · ')));
            const amounts = [[line.minimum_pence,'Minimum'], [line.recommended_pence,'Recommended'], [line.premium_pence,'Premium']];
            explanation.append(node('small', amounts.map(([v, name]) => name + ': ' + (hasPrice(v) ? asMoney(v) : 'unavailable')).join(' · ')));
            if (lines.length) for (const note of line.assumptions || []) {
              if (note.startsWith('Includes £0.00 travel.')) continue;
              explanation.append(node('small', note));
            }
          }
          if (lines.length) explanation.append(node('small', 'Shared travel added once: ' + asMoney(bands.travel_pence)));
          explanation.append(node('small', 'The worksheet rounds each minimum up to £5, then applies the service’s pricing adjustments and applicable discounts to its higher prices.'));
          output.append(explanation);
        }
      }
    }
    const control = {
      setBands(value, message = '') {
        bands = value && typeof value === 'object' ? value : null;
        status = message;
        render();
      }
    };
    bound.set(wrapper, control);
    input.addEventListener('input', render);
    render();
    return control;
  }

  const api = {attach, compare, readOffer};
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (typeof window !== 'undefined') {
    window.HQPriceGuidance = api;
    const initialise = () => document.querySelectorAll('[data-price-guidance]').forEach(attach);
    if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', initialise);
    else initialise();
  }
})();
