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
    let applied = false;
    let applying = false;
    const clear = () => {
      if (applying || !applied) return;
      applied = false;
      status.textContent = 'Receipt source cleared. Review the current materials figure.';
    };
    field.addEventListener('input', clear);
    field.addEventListener('change', clear);
    get('service')?.addEventListener('change', clear);
    get('quoteUseJobFigures')?.addEventListener('change', clear);
    button.addEventListener('click', () => {
      if (field.readOnly || field.disabled || field.value.trim() !== '' || field.validity?.badInput) {
        status.textContent = 'Existing or locked materials figure unchanged. Use an empty editable field.';
        return;
      }
      applying = true;
      try {
        field.value = (amount / 100).toFixed(2);
        field.dispatchEvent(createInputEvent());
        applied = true;
        status.textContent = 'Receipt amount copied to Materials as an editable estimate. Nothing was saved.';
      } finally {
        applying = false;
      }
    });
  }
  if (typeof module !== 'undefined' && module.exports) module.exports = {mount};
  if (typeof document !== 'undefined') mount(document, () => new Event('input', {bubbles:true}));
})();
