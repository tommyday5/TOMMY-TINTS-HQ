'use strict';

// Private HTML reports retain their existing browser-print button.
for (const button of document.querySelectorAll('[data-hq-print]')) {
  if (typeof window.print !== 'function') continue;
  button.hidden = false;
  button.addEventListener('click', () => window.print());
}

for (const actions of document.querySelectorAll('[data-hq-pdf-actions]')) {
  const open = actions.querySelector('[data-pdf-open]');
  const print = actions.querySelector('[data-pdf-print]');
  const download = actions.querySelector('[data-pdf-download]');
  const share = actions.querySelector('[data-pdf-share]');
  const status = document.getElementById(actions.dataset.statusId);
  if (!open || !print || !download || !share || !status) continue;
  const ios = /iPad|iPhone|iPod/.test(navigator.userAgent || '') ||
    (navigator.platform === 'MacIntel' && navigator.maxTouchPoints > 1);
  const originalShareLabel = share.textContent;
  let prepared = null;
  let busy = false;
  let generation = 0;
  const reset = () => {
    generation++;
    prepared = null;
    busy = false;
    share.textContent = originalShareLabel;
    share.removeAttribute('aria-busy');
    status.textContent = '';
  };
  window.addEventListener('pagehide', reset);

  print.addEventListener('click', event => {
    if (ios || typeof window.print !== 'function') {
      status.textContent = 'In the PDF viewer, tap Share, then Print.';
      return; // Let the direct, user-initiated PDF link open.
    }
    event.preventDefault();
    status.textContent = 'If the print window did not open, use Open PDF, then Print.';
    window.print();
  });
  if (ios) {
    // Standalone iOS may discard attachment downloads. Use the system PDF viewer.
    download.href = open.href;
    download.target = open.target;
    download.rel = open.rel;
    download.removeAttribute('download');
    download.addEventListener('click', () => {
      status.textContent = 'In the PDF viewer, tap Share, then Save to Files.';
    });
  }

  const filename = actions.dataset.filename || 'Tommy-Tints-Work-Breakdown.pdf';
  const type = 'application/pdf';
  const supportsFiles = file => {
    try {
      return typeof navigator.share === 'function' &&
        typeof navigator.canShare === 'function' && navigator.canShare({files: [file]});
    } catch (_) { return false; }
  };
  share.addEventListener('click', async event => {
    if (typeof File !== 'function' || !supportsFiles(new File(['%PDF-'], filename, {type}))) {
      status.textContent = 'In the PDF viewer, tap Share to send or save the PDF.';
      return; // The anchor is also the fallback when native sharing is unavailable.
    }
    event.preventDefault();
    if (busy) return;
    busy = true;
    share.setAttribute('aria-busy', 'true');
    const request = generation;
    try {
      if (prepared && Date.now() - prepared.at <= 30000) {
        const file = prepared.file;
        prepared = null;
        share.textContent = originalShareLabel;
        // Call directly during the fresh tap. Preparing the PDF can outlast iOS activation.
        await navigator.share({files: [file], title: 'Tommy Tints work breakdown'});
        if (request === generation) status.textContent = 'Returned from the share sheet. HQ cannot verify delivery.';
      } else {
        prepared = null;
        share.textContent = originalShareLabel;
        status.textContent = 'Preparing your PDF…';
        const form = actions.closest('form');
        const response = await fetch(form ? form.getAttribute('action') : open.href, {
          ...(form ? {method: 'POST', body: new FormData(form)} : {}),
          credentials: 'same-origin', cache: 'no-store', redirect: 'error'
        });
        if (!response.ok || response.headers.get('Content-Type')?.split(';')[0].trim() !== type) throw Error();
        const blob = await response.blob();
        if (await blob.slice(0, 5).text() !== '%PDF-') throw Error();
        if (request !== generation) return;
        const file = new File([blob], filename, {type});
        if (!supportsFiles(file)) throw Error();
        prepared = {file, at: Date.now()};
        share.textContent = 'Open share sheet…';
        status.textContent = 'PDF ready. Tap Open share sheet to send, print or save it.';
      }
    } catch (error) {
      if (request !== generation) return;
      prepared = null;
      share.textContent = originalShareLabel;
      status.textContent = error.name === 'AbortError'
        ? 'Sharing cancelled. Nothing was sent by HQ.'
        : 'Could not share. Try Open PDF, or preview the job again if it changed.';
    } finally {
      if (request === generation) {
        busy = false;
        share.removeAttribute('aria-busy');
      }
    }
  });
}
