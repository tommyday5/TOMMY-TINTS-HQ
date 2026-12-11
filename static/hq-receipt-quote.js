(function () {
  'use strict';
  function mount(doc, createInputEvent) {
    const get = id => doc.getElementById(id);
    const panel = get('receipt-quote-handoff');
    const button = get('useReceiptQuoteEstimate');
    const field = get('quoteMaterials');
    const status = get('receiptQuoteStatus');
    if (!panel || !button || !field || !status) return;
    const text = panel.dataset.amountPence || '';
    if (!/^\d{1,9}$/.test(text)) return;
    const amount = Number(text);
    const overlap = get('receiptConsumablesReview');
    const consumables = get('consumables');
    const resetReview = () => { if (overlap) overlap.value = ''; };
    let applied = false;
    let applying = false;
    const clear = () => {
      if (applying || !applied) return;
      applied = false;
      status.textContent = 'Receipt source cleared. Review the current materials figure.';
    };
    field.addEventListener('input', clear);
    field.addEventListener('change', clear);
    const contextChanged = () => {
      if (applying) return;
      resetReview();
      clear();
    };
    get('service')?.addEventListener('change', contextChanged);
    get('quoteUseJobFigures')?.addEventListener('change', contextChanged);
    if (overlap && consumables) {
      consumables.addEventListener('input', contextChanged);
      consumables.addEventListener('change', contextChanged);
    }
    button.addEventListener('click', () => {
      if (field.readOnly || field.disabled || field.value.trim() !== '' || field.validity?.badInput) {
        status.textContent = 'Existing or locked materials figure unchanged. Use an empty editable field.';
        return;
      }
      let removeOverlap = false;
      if (overlap) {
        const current = consumables?.value.trim() || '';
        if (!consumables || consumables.readOnly || consumables.disabled ||
            consumables.validity?.badInput ||
            !/^(?:\d{1,7}(?:\.\d{1,2})?|\.\d{1,2})$/.test(current) ||
            Number(current) > 1000000) {
          status.textContent = 'Review the editable Consumables field first. Enter 0 if no separate costs apply.';
          return;
        }
        if (Number(current) !== 0 && !['separate', 'included'].includes(overlap.value)) {
          status.textContent = 'Review overlap with the current Consumables allowance before copying Materials.';
          return;
        }
        removeOverlap = Number(current) !== 0 && overlap.value === 'included';
      }
      applying = true;
      try {
        // Set both fields before any input event can trigger a quote calculation.
        field.value = (amount / 100).toFixed(2);
        if (removeOverlap) {
          consumables.value = '0.00';
          consumables.dispatchEvent(createInputEvent());
        }
        field.dispatchEvent(createInputEvent());
        applied = true;
        resetReview();
        status.textContent = 'Receipt amount copied to Materials as an editable estimate. ' +
          (removeOverlap ? 'Overlapping Consumables explicitly set to £0 for this quote only. ' : '') +
          'Nothing was saved.';
      } finally {
        applying = false;
      }
    });
  }
  if (typeof module !== 'undefined' && module.exports) module.exports = {mount};
  if (typeof document !== 'undefined') mount(document, () => new Event('input', {bubbles:true}));
})();
