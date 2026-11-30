(()=>{'use strict';const form=document.getElementById('pdfShareForm'),button=document.getElementById('sharePdf'),status=document.getElementById('sharePdfStatus');if(!form||!button||typeof File==='undefined'||!navigator.share||!navigator.canShare||!navigator.canShare({files:[new File([''], 'breakdown.pdf',{type:'application/pdf'})]}))return;
button.hidden=false;button.addEventListener('click',async()=>{button.disabled=true;status.textContent='Preparing your PDF…';try{const response=await fetch(form.action,{method:'POST',body:new FormData(form),credentials:'same-origin',cache:'no-store',redirect:'error'});if(!response.ok||!response.headers.get('Content-Type')?.startsWith('application/pdf'))throw Error();const blob=await response.blob();const file=new File([blob],'Tommy-Tints-Work-Breakdown.pdf',{type:'application/pdf'});if(!navigator.canShare({files:[file]}))throw Error();await navigator.share({files:[file],title:'Tommy Tints work breakdown'});status.textContent='Returned from the share sheet. HQ cannot verify delivery.'}catch(error){status.textContent=error.name==='AbortError'?'Sharing cancelled. Nothing was sent by HQ.':'Unable to share. Use Download / print PDF; if jobs changed, preview them again.'}finally{button.disabled=false}})})();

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
