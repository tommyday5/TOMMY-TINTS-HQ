(() => {
  'use strict';
  const panel = document.getElementById('timerMaterials');
  if (!panel) return;
  const content = panel.querySelector('[data-material-content]');
  let loaded = false;
  let pending = false;

  async function load(body, action) {
    if (pending) return;
    pending = true;
    content.setAttribute('aria-busy', 'true');
    const button = action?.querySelector('button');
    if (button) button.disabled = true;
    try {
      const response = await fetch(panel.dataset.url, {
        method: body ? 'POST' : 'GET', body, credentials: 'same-origin',
        cache: 'no-store', redirect: 'error'
      });
      if (!response.ok && response.status !== 400 && response.status !== 409) throw new Error();
      const page = new DOMParser().parseFromString(await response.text(), 'text/html');
      const fragment = page.querySelector('[data-timer-material-fragment]');
      if (!fragment) throw new Error();
      content.replaceChildren(fragment);
      loaded = true;
      if (fragment.dataset.saved === "yes") document.dispatchEvent(new Event("hq-material-saved"));
      if (body) fragment.querySelector('[role="alert"], [role="status"], [data-material-review]')?.focus();
    } catch {
      content.querySelector('[data-material-network-error]')?.remove();
      const notice = document.createElement('p');
      notice.className = 'error';
      notice.dataset.materialNetworkError = '';
      notice.setAttribute('role', 'alert');
      notice.textContent = body && body.get('action') === 'save'
        ? 'Could not verify the save. Retry this same review or check the job’s material history before entering it again.'
        : 'Could not load the calculator. Try again or open the full calculator below.';
      if (!body) {
        const retry = document.createElement('button');
        retry.type = 'button';
        retry.textContent = 'Retry';
        retry.onclick = () => load();
        notice.append(' ', retry);
      }
      content.prepend(notice);
    } finally {
      if (button) button.disabled = false;
      content.removeAttribute('aria-busy');
      pending = false;
    }
  }

  content.addEventListener('submit', event => {
    if (!(event.target instanceof HTMLFormElement)) return;
    event.preventDefault();
    if (!pending) load(new URLSearchParams(new FormData(event.target)), event.target);
  });
  panel.addEventListener('toggle', () => { if (panel.open && !loaded) load(); });
  document.querySelector('a[href="#timerMaterials"]')?.addEventListener('click', () => { panel.open = true; });
  if (location.hash === '#timerMaterials') panel.open = true;
  if (panel.open) load();
})();
