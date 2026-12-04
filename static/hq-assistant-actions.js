(function () {
  'use strict';

  function show(doc, action, call, onSaved) {
    if (!['clearcoat_kit_price', 'draft_work_scope_append', 'measured_material_usage', 'finished_timer_review', 'earlier_job_time', 'internal_work_stage', 'create_native_draft', 'draft_workshop_estimate', 'create_native_contact', 'create_native_vehicle', 'actual_job_expense', 'actual_job_expense_correction', 'actual_job_material_cost_correction', 'actual_job_time_correction', 'private_draft_quote_price', 'private_job_completion'].includes(action?.kind) || typeof action.token !== 'string') return;
    const quotePrice = action.kind === 'private_draft_quote_price';
    const expenseCorrection = action.kind === 'actual_job_expense_correction';
    const expense = action.kind === 'actual_job_expense' || expenseCorrection;
    const vehicle = action.kind === 'create_native_vehicle';
    const contact = action.kind === 'create_native_contact';
    const create = action.kind === 'create_native_draft';
    const plan = action.kind === 'draft_workshop_estimate';
    const work = action.kind === 'draft_work_scope_append';
    const materialCorrection = action.kind === 'actual_job_material_cost_correction';
    const material = action.kind === 'measured_material_usage';
    const earlier = action.kind === 'earlier_job_time';
    const timeCorrection = action.kind === 'actual_job_time_correction';
    const timer = action.kind === 'finished_timer_review' || earlier || timeCorrection;
    const completion = action.kind === 'private_job_completion';
    const stage = action.kind === 'internal_work_stage';
    const log = doc.getElementById('assistantChatLog');
    const card = doc.createElement('div');
    card.className = 'card';
    const approve = doc.createElement('button');
    const dismiss = doc.createElement('button');
    const status = doc.createElement('p');
    status.setAttribute('role', 'status');
    for (const button of [approve, dismiss]) button.type = 'button';
    approve.textContent = completion ? 'Confirm internal job completion' : quotePrice ? 'Confirm and save private draft price' : expenseCorrection ? 'Confirm and correct allocated job expense' : expense ? 'Confirm and record allocated job expense' : vehicle ? 'Confirm and create private vehicle' : contact ? 'Confirm and create private customer' : plan ? 'Confirm and save draft estimate' : create ? 'Confirm and create private draft' : stage ? 'Confirm and record work stage' : earlier ? 'Confirm and save earlier actual time' : timeCorrection ? 'Confirm and correct saved job time' : timer ? 'Confirm and save measured time' : materialCorrection ? 'Confirm and correct allocated material cost' : material ? 'Confirm measured usage and save cost' : work ? 'Confirm and save draft description' : 'Confirm and save kit price';
    dismiss.textContent = 'Dismiss';
    dismiss.addEventListener('click', () => card.remove());
    approve.addEventListener('click', async () => {
      if (approve.disabled) return;
      approve.disabled = dismiss.disabled = true;
      status.textContent = completion ? 'Recording internal completion…' : quotePrice ? 'Saving private draft price…' : expenseCorrection ? 'Correcting allocated expense…' : expense ? 'Recording allocated expense…' : vehicle ? 'Creating private vehicle…' : contact ? 'Creating private customer…' : plan ? 'Saving draft estimate…' : create ? 'Creating private draft…' : stage ? 'Recording internal work stage…' : earlier ? 'Saving earlier actual time…' : timeCorrection ? 'Correcting saved job time…' : timer ? 'Saving measured time…' : materialCorrection ? 'Correcting allocated material cost…' : material ? 'Saving measured usage…' : work ? 'Saving the draft description…' : 'Saving the kit price…';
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
      if ((contact || vehicle) && /^[0-9a-f]{32}$/.test(saved.customer_id || '')) {
        const link = doc.createElement('a');
        link.href = '/hq/customers/' + saved.customer_id;
        link.textContent = vehicle ? 'Open customer and created vehicle' : 'Open created customer';
        card.append(link);
      }
      if (create && /^[0-9a-f]{32}$/.test(saved.work_id || '')) {
        const link = doc.createElement('a');
        link.href = '/hq/work/' + saved.work_id + '/edit';
        link.textContent = 'Open created draft';
        card.append(link);
      }
      approve.remove();
      dismiss.remove();
      onSaved();
    });
    card.append(approve, dismiss, status);
    if ((work || material || materialCorrection || timer || stage || plan || expense || quotePrice || completion) && /^[0-9a-f]{32}$/.test(action.work_id || '')) {
      const link = doc.createElement('a');
      link.href = '/hq/work/' + action.work_id + (completion ? '/costs' : expense ? '/expenses' : (plan || quotePrice) ? '/review' : stage ? '/progress' : timer ? '/time' : materialCorrection ? '/materials' : material ? '/materials/calculate' : '/edit');
      link.textContent = completion ? 'Open exact job cost review' : expense ? 'Open exact job expense ledger' : (plan || quotePrice) ? 'Open exact draft pricing review' : stage ? 'Open exact job work stages' : timer ? 'Open exact job time ledger' : materialCorrection ? 'Open exact job material ledger' : material ? 'Open exact job material calculator' : 'Open exact draft job or quote';
      card.append(link);
    }
    log.append(card);
    log.scrollTop = log.scrollHeight;
    return card;
  }
  if (typeof module !== 'undefined' && module.exports) module.exports = {show};
  if (typeof window !== 'undefined') window.hqAssistantAction = show;
})();
