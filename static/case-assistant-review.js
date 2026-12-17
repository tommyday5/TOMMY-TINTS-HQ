(() => {
  const form = document.querySelector('#case-figures[data-creditor-review]');
  if (!form) return;
  const snapshot = document.querySelector('#case-checked-snapshot');
  const inclusion = document.querySelector('#case-checked-inclusion');
  const reply = document.querySelector('#case-prepared-reply');
  const status = document.querySelector('#case-review-stale');
  const include = form.elements.namedItem('include_amounts');
  const reviewed = form.elements.namedItem('reviewed');
  const requestId = form.elements.namedItem('review_request_id');
  if (!requestId) return; // Outputs are hidden by default for creditor responses.
  const key = 'hq.case-review.pending.v1';
  const names = ['kind', 'record', 'review_context', 'claimed_total', 'item_amounts', 'clause_page', 'court'];
  const read = () => JSON.stringify(names.map(name => {
    const field = form.elements.namedItem(name);
    return field ? (field.type === 'checkbox' ? field.checked : field.value) : null;
  }));
  let last = read();
  let pending = false;
  let stale = false;
  function forget() {
    pending = false;
    try { sessionStorage.removeItem(key); } catch (_) { /* fail closed on response */ }
  }
  function clearReply() {
    if (reply) {
      for (const field of reply.querySelectorAll('input, textarea')) field.value = '';
      reply.hidden = true;
    }
  }
  function invalidate() {
    forget();
    stale = true;
    if (snapshot) snapshot.hidden = true;
    if (inclusion) inclusion.hidden = true;
    if (include) { include.checked = false; include.disabled = true; }
    if (reviewed) reviewed.checked = false;
    clearReply();
    if (status) status.hidden = false;
  }
  function detectEdit() {
    const current = read();
    if (current === last) return false;
    last = current;
    invalidate();
    return true;
  }
  function onEdit(event) {
    const field = event.target;
    if (field.form !== form) return;
    if (names.includes(field.name)) detectEdit();
    else if (field.name === 'include_amounts' || field.name === 'reviewed') {
      if (pending) invalidate();
      else clearReply();
    }
  }
  function restored() {
    const nav = performance.getEntriesByType('navigation')[0];
    return nav && nav.type === 'back_forward';
  }
  // Native form navigation: only the most recently submitted, unedited response
  // may reveal its server-rendered output. Store an opaque nonce, never inputs.
  const hasOutput = !!(snapshot || inclusion || reply);
  let currentResponse = false;
  try {
    currentResponse = !!requestId.value && sessionStorage.getItem(key) === requestId.value;
    sessionStorage.removeItem(key);
  } catch (_) { /* inaccessible storage cannot establish freshness */ }
  if (restored() || (hasOutput && !currentResponse)) invalidate();
  else if (currentResponse) {
    for (const output of [snapshot, inclusion, reply]) if (output) output.hidden = false;
  }
  requestId.value = '';
  document.addEventListener('input', onEdit);
  document.addEventListener('change', onEdit);
  form.addEventListener('submit', event => {
    const edited = detectEdit();
    const action = event.submitter && event.submitter.value;
    if (action !== 'reconcile' && (edited || (stale && include && include.checked))) {
      event.preventDefault();
      return;
    }
    clearReply();
    try {
      const nonce = Array.from(crypto.getRandomValues(new Uint8Array(16)), n => n.toString(16).padStart(2, '0')).join('');
      sessionStorage.setItem(key, nonce);
      requestId.value = nonce;
      pending = true;
    } catch (_) {
      event.preventDefault();
      invalidate();
    }
  });
  // On BFCache restore no new HTTP request is necessary to invalidate the UI.
  window.addEventListener('pageshow', event => {
    if (event.persisted || restored()) invalidate();
    else detectEdit();
  });
})();
