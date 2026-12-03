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

  function mount(doc, fetcher, uuid) {
    const el = id => doc.getElementById(id);
    const panel = el('quoteKit');
    if (!panel) return;
    let kits = new Map(), loaded = false, loading = false, saving = false, sequence = 0, cost = null;
    const select = el('qKitProduct'), edit = el('qKitEdit'), used = el('qKitUsed');
    const result = el('qKitResult'), notice = el('qKitNotice'), preview = el('qKitPreview'), save = el('qKitSaveButton');
    const csrf = doc.querySelector('meta[name="hq-csrf"]').content;
    function buttons() {
      preview.disabled = !loaded || loading || saving || !kits.has(select.value);
      save.disabled = !loaded || loading || saving;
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
    function clear() {
      ++sequence; cost = null; result.textContent = '';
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
    panel.addEventListener('toggle', () => {if (panel.open && !loaded) void load();});
    if (panel.open) void load();
    select.addEventListener('change', () => {clear(); buttons();});
    used.addEventListener('input', clear);
    edit.addEventListener('change', editFields);

    el('qKitSave').addEventListener('submit', async event => {
      event.preventDefault();
      if (saving || !loaded) return;
      saving = true; buttons();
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
      const kit = kits.get(select.value), current = sequence;
      if (!kit || !used.value.trim() || (used.validity && !used.validity.valid)) {
        result.textContent = 'Select a kit and enter the estimated mixed ml.'; return;
      }
      result.textContent = 'Calculating clearcoat cost…';
      try {
        const data = await request({action:'estimate', product:kit.id, revision:kit.revision, used:used.value});
        if (current !== sequence) return;
        if (!Number.isSafeInteger(data.cost_pence) || data.cost_pence < 0) throw Error('The kit cost is unavailable.');
        cost = data.cost_pence;
        result.textContent = 'Estimated clearcoat cost: ' + money.format(cost / 100);
        el('qKitApplyFields').hidden = false;
      } catch (error) {
        if (current !== sequence) return;
        if (error.status === 409) {await load(); notice.textContent = error.message;}
        else result.textContent = error.message;
      }
    });
    el('qKitApply').addEventListener('click', () => {
      if (cost === null) return;
      try {
        const total = cost + otherPence(el('qKitOther').value);
        if (total > 100000000) throw Error('The combined materials amount exceeds the quote limit.');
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
  if (typeof module !== 'undefined' && module.exports) module.exports = {mount, otherPence};
  if (typeof window !== 'undefined') mount(document, window.fetch.bind(window), () => window.crypto.randomUUID());
})();
