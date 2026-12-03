'use strict';
for (const button of document.querySelectorAll('[data-hq-print]')) {
  if (typeof window.print !== 'function') continue;
  button.hidden = false;
  button.addEventListener('click', () => window.print());
}
