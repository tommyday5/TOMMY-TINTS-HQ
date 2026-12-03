(function () {
  'use strict';

  function show(doc, action, call, onSaved) {
    if (!['clearcoat_kit_price', 'draft_work_scope_append', 'measured_material_usage', 'finished_timer_review', 'internal_work_stage'].includes(action?.kind) || typeof action.token !== 'string') return;
    const work = action.kind === 'draft_work_scope_append';
    const material = action.kind === 'measured_material_usage';
    const timer = action.kind === 'finished_timer_review';
    const stage = action.kind === 'internal_work_stage';
    const log = doc.getElementById('assistantChatLog');
    const card = doc.createElement('div');
    card.className = 'card';
    const approve = doc.createElement('button');
    const dismiss = doc.createElement('button');
    const status = doc.createElement('p');
    status.setAttribute('role', 'status');
    for (const button of [approve, dismiss]) button.type = 'button';
    approve.textContent = stage ? 'Confirm and record work stage' : timer ? 'Confirm and save measured time' : material ? 'Confirm measured usage and save cost' : work ? 'Confirm and save draft description' : 'Confirm and save kit price';
    dismiss.textContent = 'Dismiss';
    dismiss.addEventListener('click', () => card.remove());
    approve.addEventListener('click', async () => {
      if (approve.disabled) return;
      approve.disabled = dismiss.disabled = true;
      status.textContent = stage ? 'Recording internal work stage…' : timer ? 'Saving measured time…' : material ? 'Saving measured usage…' : work ? 'Saving the draft description…' : 'Saving the kit price…';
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
    if ((work || material || timer || stage) && /^[0-9a-f]{32}$/.test(action.work_id || '')) {
      const link = doc.createElement('a');
      link.href = '/hq/work/' + action.work_id + (stage ? '/progress' : timer ? '/time' : material ? '/materials/calculate' : '/edit');
      link.textContent = stage ? 'Open exact job work stages' : timer ? 'Open exact job time ledger' : material ? 'Open exact job material calculator' : 'Open exact draft job or quote';
      card.append(link);
    }
    log.append(card);
    log.scrollTop = log.scrollHeight;
    return card;
  }
  if (typeof module !== 'undefined' && module.exports) module.exports = {show};
  if (typeof window !== 'undefined') window.hqAssistantAction = show;
})();
