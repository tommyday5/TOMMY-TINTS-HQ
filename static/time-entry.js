/* Progressive enhancement: canonical whole minutes remain the server contract. */
(function () {
  'use strict';
  function total(hours, minutes) {
    if (!/^\d{1,2}$/.test(hours) || !/^\d{1,2}$/.test(minutes)) return null;
    const h = Number(hours), m = Number(minutes), result = h * 60 + m;
    return h <= 24 && m <= 59 && result >= 1 && result <= 1440 ? result : null;
  }
  if (typeof module !== 'undefined') module.exports = { total };
  if (typeof document === 'undefined') return;
  document.querySelectorAll('form input[name="minutes"]').forEach(function (canonical, index) {
    // Existing correction forms deliberately retain their strict minute controls.
    if (canonical.closest('#timeHistory')) return;
    const parts = document.createElement('div');
    parts.className = 'time-parts';
    const initial = /^\d+$/.test(canonical.value) ? Number(canonical.value) : 0;
    const fields = ['Working hours', 'Extra minutes'].map(function (label, part) {
      const group = document.createElement('label'); group.textContent = label;
      const input = document.createElement('input');
      input.type = 'number'; input.inputMode = 'numeric'; input.min = '0';
      input.max = part ? '59' : '24'; input.step = '1'; input.required = true;
      input.value = String(part ? initial % 60 : Math.floor(initial / 60));
      input.id = 'time-part-' + index + '-' + part;
      group.appendChild(input); parts.appendChild(group); return input;
    });
    // Insert beside the original field; retain that field for no-JS and server validation.
    const wrapper = canonical.closest('label') || canonical.parentElement;
    wrapper.parentElement.insertBefore(parts, wrapper);
    canonical.type = 'hidden';
    wrapper.hidden = true;
    function sync() {
      const value = total(fields[0].value, fields[1].value);
      fields[1].setCustomValidity(value === null ? 'Enter working time between 1 minute and 24 hours.' : '');
      canonical.value = value === null ? '' : String(value);
      canonical.dispatchEvent(new Event('input', { bubbles: true }));
    }
    fields.forEach(function (field) { field.addEventListener('input', sync); });
    canonical.addEventListener('hq-reviewed-minutes', function () {
      const measured = Number(canonical.value);
      fields[0].value = String(Math.floor(measured / 60));
      fields[1].value = String(measured % 60);
      sync();
      fields[0].focus();
    });
    sync();
  });
  function showSavedEntries() {
    if (window.location.hash === '#saved-time-entries' || window.location.hash === '#timeHistory') {
      const history = document.getElementById('timeHistory');
      if (history) history.open = true;
    }
  }
  window.addEventListener('hashchange', showSavedEntries);
  showSavedEntries();
  document.querySelectorAll('a[href="#earlierEntry"]').forEach(function (link) {
    link.addEventListener('click', function () { const panel = document.getElementById('earlierEntry'); if (panel) panel.open = true; });
  });
}());
