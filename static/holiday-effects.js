(() => {
  'use strict';
  const now = new Date();
  if (now.getMonth() !== 11 || now.getDate() < 12 || now.getDate() > 26) return;
  const expires = new Date(now.getFullYear(), 11, 27).getTime();
  const anchor = document.querySelector('[data-holiday-anchor]') || document.querySelector('#overview .dashboard-intro');
  if (!anchor || document.querySelector('.holiday-snow')) return;
  const key = 'holiday-effects-2026:' + (anchor.dataset.holidayAnchor || 'owner');
  let enabled = true;
  try { enabled = localStorage.getItem(key) !== 'off'; } catch (_) {}
  const tools = document.createElement('div'); tools.className = 'holiday-tools';
  const snow = document.createElement('div'); snow.className = 'holiday-snow'; snow.setAttribute('aria-hidden', 'true');
  const toggle = document.createElement('button'); toggle.type = 'button'; toggle.className = 'holiday-toggle';
  const logos = [...document.querySelectorAll('[data-holiday-logo]')].map(logo => {
    const wrapper = document.createElement('span');
    wrapper.className = 'holiday-logo-wrap';
    logo.before(wrapper); wrapper.append(logo);
    const icon = document.createElement('template'); icon.innerHTML = '<svg class="holiday-hat" aria-hidden="true" focusable="false" viewBox="0 0 64 48"><path d="M7 35c5-5 9-23 18-29C37-3 47 8 52 23l-9 3-8-8-5 17Z" fill="#e92a42" stroke="#92122d" stroke-width="2"/><path d="M6 32h32a5 5 0 0 1 5 5v3a4 4 0 0 1-4 4H7a5 5 0 0 1-5-5v-3a4 4 0 0 1 4-4Z" fill="#f8f9ff"/><circle cx="50" cy="27" r="7" fill="#f8f9ff"/></svg>';
    const decoration = icon.content.firstElementChild; wrapper.append(decoration);
    return decoration;
  });
  function render() {
    snow.hidden = !enabled;
    for (const hat of logos) hat.hidden = !enabled;
    toggle.textContent = 'Christmas effects';
    toggle.setAttribute('aria-pressed', String(enabled));
  }
  toggle.addEventListener('click', () => {
    enabled = !enabled;
    try { localStorage.setItem(key, enabled ? 'on' : 'off'); } catch (_) {}
    render();
  });
  tools.append(toggle);
  anchor.after(tools);
  render();
  document.body.append(snow);
  function expire() {
    if (Date.now() < expires) return;
    snow.remove();
    tools.remove();
    for (const hat of logos) hat.remove();
    document.removeEventListener('visibilitychange', expire);
  }
  window.setTimeout(expire, Math.max(0, expires - Date.now()));
  document.addEventListener('visibilitychange', expire);
})();
