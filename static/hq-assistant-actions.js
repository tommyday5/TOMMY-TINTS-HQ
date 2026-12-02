(function () {
  'use strict';

  function show(doc, action, call, onSaved) {
    if (action?.kind !== 'clearcoat_kit_price' || typeof action.token !== 'string') return;
    const log = doc.getElementById('assistantChatLog');
    const card = doc.createElement('div');
    card.className = 'card';
    const approve = doc.createElement('button');
    const dismiss = doc.createElement('button');
    const status = doc.createElement('p');
    status.setAttribute('role', 'status');
    for (const button of [approve, dismiss]) button.type = 'button';
    approve.textContent = 'Confirm and save kit price';
    dismiss.textContent = 'Dismiss';
    dismiss.addEventListener('click', () => card.remove());
    approve.addEventListener('click', async () => {
      if (approve.disabled) return;
      approve.disabled = dismiss.disabled = true;
      status.textContent = 'Saving the kit price…';
      let saved;
      try {
        saved = await call('/api/hq/assistant/actions/confirm', 'POST',
          {token: action.token, decision: 'confirm'});
        if (saved.action !== action.kind || saved.actions_executed !== 1) throw Error('Save not confirmed.');
      } catch (error) {
        status.textContent = error.message;
        approve.disabled = dismiss.disabled = false;
        return;
      }
      status.textContent = saved.reply;
      approve.remove();
      dismiss.remove();
      onSaved();
    });
    card.append(approve, dismiss, status);
    log.append(card);
    log.scrollTop = log.scrollHeight;
    return card;
  }
  if (typeof module !== 'undefined' && module.exports) module.exports = {show};
  if (typeof window !== 'undefined') window.hqAssistantAction = show;
})();
