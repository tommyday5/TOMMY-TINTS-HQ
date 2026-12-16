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
