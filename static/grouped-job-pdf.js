(() => {
  'use strict';
  const form = document.getElementById('pdfShareForm');
  const button = document.getElementById('sharePdf');
  const status = document.getElementById('sharePdfStatus');
  if (!form || !button || typeof File === 'undefined' || !navigator.share || !navigator.canShare) return;
  const filename = 'Tommy-Tints-Work-Breakdown.pdf';
  const type = 'application/pdf';
  if (!navigator.canShare({files: [new File([], filename, {type})]})) return;
  let prepared;
  let preparedAt = 0;
  button.hidden = false;
  button.addEventListener('click', async () => {
    button.disabled = true;
    try {
      // iOS may expire the original tap while the checked PDF is being built.
      // Keep a just-validated PDF briefly so a second tap can open Share synchronously.
      if (!prepared || Date.now() - preparedAt > 30000) {
        prepared = undefined;
        button.textContent = 'Share PDF…';
        status.textContent = 'Preparing your PDF…';
        const response = await fetch(form.action, {method: 'POST', body: new FormData(form),
          credentials: 'same-origin', cache: 'no-store', redirect: 'error'});
        if (!response.ok || !response.headers.get('Content-Type')?.startsWith(type)) throw Error();
        const file = new File([await response.blob()], filename, {type});
        if (!navigator.canShare({files: [file]})) throw Error();
        prepared = file;
        preparedAt = Date.now();
      }
      if (navigator.userActivation?.isActive === false) {
        button.textContent = 'Open share sheet…';
        status.textContent = 'PDF ready. Tap Open share sheet to choose where to send or save it.';
        return;
      }
      const file = prepared;
      prepared = undefined;
      button.textContent = 'Share PDF…';
      await navigator.share({files: [file], title: 'Tommy Tints work breakdown'});
      status.textContent = 'Returned from the share sheet. HQ cannot verify delivery.';
    } catch (error) {
      prepared = undefined;
      status.textContent = error.name === 'AbortError'
        ? 'Sharing cancelled. Nothing was sent by HQ.'
        : 'Unable to share. Use Download PDF; if jobs changed, preview them again.';
    } finally {
      button.disabled = false;
    }
  });
})();

(() => {
  const picker = document.getElementById('jobPicker');
  if (!picker) return;
  const choices = [...picker.querySelectorAll('input[type="checkbox"][name="jobs"]')];
  const carried = picker.querySelectorAll('input[type="hidden"][name="jobs"]').length;
  const summary = document.getElementById('selectionCount');
  const clear = document.getElementById('clearSelected');
  const open = document.getElementById('openSelectedPdf');
  const hint = document.getElementById('emptySelectionHint');
  function updateCount() {
    const count = carried + choices.filter(choice => choice.checked).length;
    summary.textContent = count + ' of 20 jobs selected.';
    clear.hidden = count === 0;
    if (open) open.disabled = count === 0;
    if (hint) hint.hidden = count > 0;
    for (const choice of choices) {
      choice.disabled = count >= 20 && !choice.checked;
    }
  }
  picker.addEventListener('change', updateCount);
  updateCount();
})();
