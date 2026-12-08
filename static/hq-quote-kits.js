(function () {
  'use strict';
  const money = new Intl.NumberFormat('en-GB', {style: 'currency', currency: 'GBP'});
  const api = '/api/hq/quote/clearcoat-kit';

  function otherPence(value) {
    value = value.trim();
    if (!/^(?:\d{1,7}(?:\.\d{1,2})?|\.\d{1,2})$/.test(value) || Number(value) > 1000000) {
      throw Error('Enter the cost of other materials, or 0 if none.');
    }
    const [whole, fractional = ''] = value.split('.');
    return Number(whole) * 100 + Number(fractional.padEnd(2, '0'));
  }

  function replacementMaterials(low, high, other) {
    if (!Number.isSafeInteger(low) || !Number.isSafeInteger(high) || low < 0 || high < low)
      throw Error('The kit cost range is unavailable.');
    const extra = otherPence(other);
    if (high + extra > 100000000) throw Error('The combined materials amount exceeds the quote limit.');
    return [low + extra, high + extra];
  }

  // Read-only combined preview. The server computes totals from raw reviewed inputs.
  function mountPrivateRange(doc, fetcher, csrf, getKit, staleKit = () => {}) {
    const el = id => doc.getElementById(id);
    const button = el('qPrivatePreview'), result = el('qPrivateResult');
    const view = doc.defaultView;
    if (!view || !button || !result) return null;
    const reviewed = el('qPrivateReviewed');
    let sequence = 0;
    const stageNames = ['Repair','Lines','Match','Paint','Reserve'];
    const read = id => el(id).value.trim();
    function invalidate(resetReview = true) {
      ++sequence;
      result.textContent = '';
      if (resetReview) reviewed.checked = false;
    }
    function payload() {
      if (doc.hidden === true) throw Error('Return to Quick Quote and calculate again.');
      const kit = getKit(), scope = read('bqScope');
      if (!kit) throw Error('Reload and choose a saved kit first.');
      if (!reviewed.checked) throw Error('Review the same repair scope and materials first.');
      if (!['panel','blend'].includes(scope)) throw Error('Confirm paint scope first.');
      const stages = {};
      for (const stage of [...stageNames, ...(scope === 'blend' ? ['Blend'] : [])]) {
        const pair = [read('bq'+stage+'Low'),read('bq'+stage+'High')];
        if (pair.some(v => v === '')) throw Error('Review both bounds for every applicable stage; blank is not zero.');
        stages[stage.toLowerCase()] = pair;
      }
      const data = {service:read('service'), tier:read('tier'), scope,
        stages, product:kit.id, revision:kit.revision,
        low:read('qKitRangeLow'), high:read('qKitRangeHigh'), other:read('qKitRangeOther'),
        materials_reviewed:true, consumables:read('qPrivateConsumables'), overhead:read('qPrivateOverhead')};
      if (scope === 'blend') data.panels = read('bqPanels');
      if (![data.service,data.low,data.high,data.other,data.consumables,data.overhead].every(Boolean))
        throw Error('Choose a service and enter all material and additional cost amounts; use explicit zero when reviewed none.');
      return data;
    }
    function formatRange(values) {
      if (!Array.isArray(values) || values.length !== 2 ||
          !values.every(v => Number.isSafeInteger(v) && v >= 0) || values[0] > values[1])
        throw Error('The current Cost Library range is unavailable.');
      return values.map(v=>money.format(v/100)).join('–');
    }
    // Invalidate when any Quick Quote input changes, including manual overrides.
    const pane = el('calculator');
    if (pane) {
      const changed = event => invalidate(event.target !== reviewed);
      pane.addEventListener('input',changed,true);
      pane.addEventListener('change',changed,true);
      if (view.MutationObserver) {
        const observer = new view.MutationObserver(() => {
          if (pane.classList.contains('hidden')) invalidate();
        });
        observer.observe(pane,{attributes:true,attributeFilter:['class']});
      }
    }
    // iOS can suspend an installed PWA without a window focus or pagehide event.
    // Invalidate both the result and any outstanding request before resuming.
    doc.addEventListener?.('visibilitychange',()=>{ if (doc.hidden === true) invalidate(); });
    view.addEventListener('pagehide',()=>invalidate());
    view.addEventListener('pageshow',event=>{ if (event.persisted) invalidate(); });
    for (const id of ['qPrivateRange','quoteKit']) {
      const section = el(id);
      section?.addEventListener('toggle',()=>{ if (section.open === false) invalidate(); });
    }
    view.addEventListener('hq-kit-price-saved',()=>invalidate());
    view.addEventListener('focus',()=>invalidate());
    button.addEventListener('click',async () => {
      invalidate(false);
      const current = sequence;
      let data;
      try { data = payload(); }
      catch (error) { result.textContent = error.message; return; }
      const fingerprint = JSON.stringify(data);
      const stillCurrent = () => {
        if (current !== sequence) return false;
        try { return fingerprint === JSON.stringify(payload()); }
        catch { return false; }
      };
      result.textContent = 'Reading current saved pricing…';
      try {
        const response = await fetcher('/api/hq/quote/private-bodywork-range',{
          method:'POST', credentials:'same-origin', cache:'no-store',
          headers:{'Content-Type':'application/json','X-HQ-CSRF':csrf}, body:fingerprint});
        if (!stillCurrent()) { if (current === sequence) invalidate(); return; }
        if (response.redirected || response.status === 401 || response.status === 403)
          throw Error('Refresh HQ and check your Google Sheets connection before calculating again.');
        if (response.status === 409) {
          result.textContent = 'Saved kit changed. Close and reopen the kit section to refresh, then calculate again.';
          reviewed.checked = false;
          staleKit();
          return;
        }
        if (response.status === 400) throw Error('Review all stage bounds, paint scope, kit quantities and costs; the calculation was not accepted.');
        if (!response.ok) throw Error('Current Cost Library pricing is unavailable. Try again.');
        const value = await response.json();
        if (!stillCurrent()) { if (current === sequence) invalidate(); return; }
        if (value.snapshot_only !== true || value.product !== data.product ||
            value.product_revision !== data.revision || value.service !== data.service ||
            value.tier !== data.tier || value.scope !== data.scope ||
            value.offer_comparison_available !== false ||
            !Number.isSafeInteger(value.hourly_rate_pence) || value.hourly_rate_pence <= 0)
          throw Error('The returned pricing basis could not be verified. Calculate again.');
        const minimum = formatRange(value.minimum_pence);
        const materials = formatRange(value.replacement_material_pence);
        result.textContent = 'Private Cost Library minimum planning range: '+minimum+
          '. Saved '+data.tier+' rate: '+money.format(value.hourly_rate_pence/100)+'/h.'+
          ' Replacement materials: '+materials+'. VAT basis unverified; no offer comparison.'+
          ' Estimate subject to inspection. Nothing saved or sent.';
      } catch (error) {
        if (!stillCurrent()) { if (current === sequence) invalidate(); return; }
        // Do not echo network or arbitrary server errors.
        const safe = ['Refresh HQ and check your Google Sheets connection before calculating again.',
          'Saved kit changed. Close and reopen the kit section to refresh, then calculate again.',
          'Review all stage bounds, paint scope, kit quantities and costs; the calculation was not accepted.',
          'Current Cost Library pricing is unavailable. Try again.',
          'The returned pricing basis could not be verified. Calculate again.',
          'The current Cost Library range is unavailable.'];
        result.textContent = safe.includes(error.message) ? error.message : 'Private range unavailable. Try again.';
      }
    });
    return {invalidate, button};
  }

  function mount(doc, fetcher, uuid) {
    const el = id => doc.getElementById(id);
    const panel = el('quoteKit');
    if (!panel) return;
    let kits = new Map(), loaded = false, loading = false, saving = false, sequence = 0, cost = null;
    let rangeSequence = 0, costBasis = null;
    const select = el('qKitProduct'), edit = el('qKitEdit'), used = el('qKitUsed');
    const result = el('qKitResult'), notice = el('qKitNotice'), preview = el('qKitPreview'), save = el('qKitSaveButton');
    const rangeButton = el('qKitRangePreview'), rangeResult = el('qKitRangeResult');
    const csrf = doc.querySelector('meta[name="hq-csrf"]').content;
    const privateRange = mountPrivateRange(doc, fetcher, csrf,
      () => loaded && !loading && !saving ? kits.get(select.value) : null,
      () => { loaded = false; buttons(); });
    function buttons() {
      preview.disabled = !loaded || loading || saving || !kits.has(select.value);
      save.disabled = !loaded || loading || saving;
      if (rangeButton) rangeButton.disabled = preview.disabled;
      if (privateRange) privateRange.button.disabled = preview.disabled;
    }
    async function request(data) {
      const response = await fetcher(api, data
        ? {method:'POST', credentials:'same-origin', headers:{'Content-Type':'application/json', 'X-HQ-CSRF':csrf}, body:JSON.stringify(data)}
        : {credentials:'same-origin'});
      if (response.redirected) throw Error('Sign back into HQ to load your kit prices.');
      const json = await response.json();
      if (!response.ok) {
        const error = Error(json.error || 'Unable to load kit prices.');
        error.status = response.status;
        throw error;
      }
      return json;
    }
    const pane = el('calculator');
    function currentKitBasis() {
      const kit = kits.get(select.value);
      if (!loaded || loading || saving || !kit || doc.hidden === true ||
          panel.open === false || pane?.classList?.contains('hidden')) return null;
      // The reviewed quantity belongs to this repair, not a later quote or kit.
      return JSON.stringify([kit.id, kit.revision, used.value, ...['service','tier','bqScope','bqPanels']
        .map(id => el(id)?.value ?? '')]);
    }
    function clearRange() {
      ++rangeSequence;
      if (rangeResult) rangeResult.textContent = '';
    }
    function clear() {
      if (privateRange) privateRange.invalidate();
      clearRange();
      ++sequence; cost = null; costBasis = null; result.textContent = '';
      el('qKitApplyFields').hidden = true;
    }
    function editFields() {
      const kit = kits.get(edit.value);
      el('qKitName').value = kit ? kit.name : '';
      el('qKitPrice').value = kit ? kit.basis.purchase_price : '';
      el('qKitClear').value = kit ? kit.basis.clear_ml : '5000';
      el('qKitHardener').value = kit ? kit.basis.hardener_ml : '2500';
      el('qKitVolumes').open = Boolean(kit && (+kit.basis.clear_ml !== 5000 || +kit.basis.hardener_ml !== 2500));
    }
    function populate(rows, selected, edited) {
      kits = new Map(rows.map(row => [row.id, row]));
      function option(value, label) {
        const item = doc.createElement('option'); item.value = value; item.textContent = label; return item;
      }
      select.replaceChildren(option('', kits.size ? 'Choose a kit' : 'No saved clearcoat kits'));
      edit.replaceChildren(option('', 'New kit'));
      for (const kit of kits.values()) {
        const totalMl = +kit.basis.clear_ml + +kit.basis.hardener_ml;
        select.append(option(kit.id, kit.name + ' · ' + money.format(kit.basis.purchase_price) + ' / ' + totalMl.toLocaleString('en-GB') + ' ml'));
        edit.append(option(kit.id, kit.name));
      }
      select.value = kits.has(selected) ? selected : (kits.size === 1 ? kits.keys().next().value : '');
      edit.value = kits.has(edited) ? edited : '';
      if (!kits.size) el('qKitSetup').open = true;
      editFields(); clear(); buttons();
    }
    async function load() {
      if (loading) return;
      loading = true; buttons();
      try {
        const data = await request();
        loaded = true; populate(data.kits, select.value, edit.value);
        notice.textContent = '';
      } catch (error) {
        notice.textContent = error.message + ' Close and reopen this section to retry.';
      } finally {loading = false; buttons();}
    }
    const view = doc.defaultView;
    if (view) view.addEventListener('hq-kit-price-saved', () => {
      loaded = false; clear(); buttons();
      notice.textContent = 'A kit price changed. Close and reopen this section to refresh prices.';
    });
    // The reviewed single-quantity amount can be applied to a quote. Do not
    // leave it (or a materials range) actionable after the app is suspended.
    doc.addEventListener?.('visibilitychange', () => {if (doc.hidden === true) clear();});
    if (view) {
      view.addEventListener('pagehide', clear);
      view.addEventListener('pageshow', event => {if (event.persisted) clear();});
    }
    panel.addEventListener('toggle', () => {
      if (!panel.open) clear();
      else if (!loaded) void load();
    });
    if (panel.open) void load();
    select.addEventListener('change', () => {clear(); buttons();});
    used.addEventListener('input', clear);
    used.addEventListener('change', clear);
    for (const id of ['service','tier','bqScope','bqPanels']) {
      const field = el(id);
      field?.addEventListener('input', clear);
      field?.addEventListener('change', clear);
    }
    if (pane && view?.MutationObserver) {
      const observer = new view.MutationObserver(() => {
        if (pane.classList?.contains('hidden')) clear();
      });
      observer.observe(pane,{attributes:true,attributeFilter:['class']});
    }
    edit.addEventListener('change', editFields);

    el('qKitSave').addEventListener('submit', async event => {
      event.preventDefault();
      if (saving || !loaded) return;
      saving = true; clear(); buttons();
      const kit = kits.get(edit.value);
      try {
        const data = await request({action:'save', operation:uuid().replaceAll('-', ''), product_id:kit?.id || '',
          product_revision:String(kit?.revision || 0), name:el('qKitName').value, price:el('qKitPrice').value,
          clear_ml:el('qKitClear').value, hardener_ml:el('qKitHardener').value});
        populate(data.kits, data.selected, data.selected);
        notice.textContent = 'Kit price saved. Previous job records haven’t changed.';
      } catch (error) {
        if (error.status === 409) await load();
        notice.textContent = error.message;
      } finally {saving = false; buttons();}
    });

    preview.addEventListener('click', async () => {
      clear();
      const kit = kits.get(select.value), current = sequence, basis = currentKitBasis();
      if (!basis || !kit || !used.value.trim() || (used.validity && !used.validity.valid)) {
        result.textContent = 'Select a kit and enter the estimated mixed ml.'; return;
      }
      result.textContent = 'Calculating clearcoat cost…';
      try {
        const data = await request({action:'estimate', product:kit.id, revision:kit.revision, used:used.value});
        if (current !== sequence) return;
        if (basis !== currentKitBasis()) { clear(); return; }
        if (!Number.isSafeInteger(data.cost_pence) || data.cost_pence < 0) throw Error('The kit cost is unavailable.');
        cost = data.cost_pence;
        costBasis = basis;
        result.textContent = 'Estimated clearcoat cost: ' + money.format(cost / 100);
        el('qKitApplyFields').hidden = false;
      } catch (error) {
        if (current !== sequence) return;
        if (basis !== currentKitBasis()) { clear(); return; }
        if (error.status === 409) {loaded = false; await load(); notice.textContent = error.message;}
        else result.textContent = error.message;
      }
    });
    if (rangeButton && rangeResult) {
      for (const id of ['qKitRangeLow','qKitRangeHigh','qKitRangeOther'])
        el(id).addEventListener('input', clearRange);
      rangeButton.addEventListener('click', async () => {
        clearRange();
        const current = rangeSequence, kit = kits.get(select.value);
        if (!loaded || loading || saving || !kit) return;
        const low = el('qKitRangeLow').value.trim(), high = el('qKitRangeHigh').value.trim();
        const other = el('qKitRangeOther').value.trim();
        rangeResult.textContent = 'Checking the saved kit range…';
        try {
          if (![low, high].every(v => /^\d{1,9}(?:\.\d{1,3})?$/.test(v) && Number(v) <= 1000000)
              || Number(low) > Number(high))
            throw Error('Enter both ordered mixed ml bounds; blank is not zero.');
          if (other !== '') otherPence(other);
          const data = await request({action:'estimate_range',product:kit.id,revision:kit.revision,low,high});
          if (current !== rangeSequence) return;
          const [lo,hi] = replacementMaterials(data.low_pence,data.high_pence,'0');
          const kitLabel = money.format(lo/100)+'–'+money.format(hi/100);
          if (other === '') {
            rangeResult.textContent = 'Partial materials range (clearcoat only): '+kitLabel+'. Other materials are unknown.';
          } else {
            const [totalLow,totalHigh] = replacementMaterials(lo,hi,other);
            rangeResult.textContent = 'Clearcoat: '+kitLabel+'. Replacement materials range (kit plus declared other materials): '
              +money.format(totalLow/100)+'–'+money.format(totalHigh/100)+'.';
          }
          rangeResult.textContent += ' Private planning only; never add this to the existing allowance. Nothing changed or saved.';
        } catch (error) {
          if (current !== rangeSequence) return;
          if (error.status === 409) { clear(); loaded = false; await load(); notice.textContent = error.message; }
          else rangeResult.textContent = error.message;
        }
      });
    }
    el('qKitApply').addEventListener('click', () => {
      if (cost === null) return;
      if (costBasis !== currentKitBasis()) {
        clear();
        notice.textContent = 'Repair or kit inputs changed. Calculate clearcoat again before applying.';
        return;
      }
      try {
        const [total] = replacementMaterials(cost, cost, el('qKitOther').value);
        const custom = el('quoteUseJobFigures');
        if (el('service').value && !custom.checked) {
          custom.checked = true;
          custom.dispatchEvent(new Event('change'));
        }
        el('quoteMaterials').value = (total / 100).toFixed(2);
        el('quoteMaterials').dispatchEvent(new Event('input'));
        notice.textContent = 'Quick Quote materials set to ' + money.format(total / 100) + '. Nothing saved or sent.';
      } catch (error) {notice.textContent = error.message;}
    });
  }
  if (typeof module !== 'undefined' && module.exports) module.exports = {mount, mountPrivateRange, otherPence, replacementMaterials};
  if (typeof window !== 'undefined') mount(document, window.fetch.bind(window), () => window.crypto.randomUUID());
})();
