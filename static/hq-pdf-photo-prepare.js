'use strict';
(() => {
  const form = document.querySelector('[data-pdf-photo-form]');
  if (!form) return;
  const input = form.querySelector('input[type=file]');
  const button = form.querySelector('button[type=submit]');
  const status = form.querySelector('[data-pdf-photo-status]');
  if (!input || !button || !status) return;
  const exports = document.querySelector('[data-pdf-photo-export]');
  const clear = form.querySelector('[data-pdf-photo-clear]');
  const syncExport = () => {
    const selected = Boolean(input.files?.length);
    if (exports) exports.hidden = selected;
    if (clear) clear.hidden = !selected;
  };
  const nativeLimit = 6 * 1024 * 1024;
  let pending = false, generation = 0;
  const fail = text => { status.textContent = text; };
  window.addEventListener('pagehide', () => { generation++; pending=false; button.disabled=false; });
  const selectionChanged = () => { generation++; pending=false; button.disabled=false; status.textContent=''; syncExport(); };
  input.addEventListener('change', selectionChanged);
  clear?.addEventListener('click', () => { input.value=''; selectionChanged(); });
  window.addEventListener('pageshow', syncExport);
  syncExport();
  if (typeof DataTransfer !== 'function' || typeof File !== 'function') return;
  async function normalize(file, ordinal) {
    if (!file.size || file.size > 20 * 1024 * 1024) throw Error('Photo '+ordinal+' is too large. Choose a smaller JPEG copy or screenshot.');
    const url = URL.createObjectURL(file);
    const image = new Image();
    const canvas = document.createElement('canvas');
    let deadline;
    try {
      image.src = url;
      await Promise.race([image.decode(), new Promise((_, reject) => { deadline = setTimeout(reject, 10000); })]);
      if (!image.naturalWidth || !image.naturalHeight || image.naturalWidth * image.naturalHeight > 55000000) throw Error();
      const scale = Math.min(1, 1440 / Math.max(image.naturalWidth, image.naturalHeight));
      canvas.width = Math.max(1, Math.round(image.naturalWidth * scale));
      canvas.height = Math.max(1, Math.round(image.naturalHeight * scale));
      const c = canvas.getContext('2d', {alpha:false});
      if (!c) throw Error();
      c.fillStyle = '#fff';
      c.fillRect(0,0,canvas.width,canvas.height);
      c.drawImage(image,0,0,canvas.width,canvas.height);
      const JPEG = await new Promise(resolve => canvas.toBlob(resolve,'image/jpeg',.78));
      if (!JPEG || JPEG.type !== 'image/jpeg' || !JPEG.size || JPEG.size > nativeLimit) throw Error();
      return new File([JPEG], 'damage-photo-'+ordinal+'.jpg', {type:'image/jpeg'});
    } catch (_) {
      throw Error('This browser could not prepare photo '+ordinal+'. If it is an iPhone High Efficiency photo, choose a JPEG copy or screenshot. No photos were added.');
    } finally {
      clearTimeout(deadline);
      URL.revokeObjectURL(url);
      image.removeAttribute('src');
      canvas.width=canvas.height=0;
    }
  }
  form.addEventListener('submit', async event => {
    event.preventDefault();
    if (pending) return;
    syncExport();
    const files = Array.from(input.files || []);
    if (!files.length || files.length > 3) { fail('Choose between one and three photos.'); return; }
    const request = ++generation;
    pending=true;
    button.disabled=true;
    status.textContent='Preparing private JPEG copies on this device…';
    try {
      const reviewed = new DataTransfer();
      for (const [i, file] of files.entries()) {
        const copy = await normalize(file,i+1);
        if (request !== generation) return;
        reviewed.items.add(copy);
      }
      input.files = reviewed.files;
      if (input.files.length !== files.length) throw Error('Photo preparation did not finish. Select JPEG copies and try again.');
      HTMLFormElement.prototype.submit.call(form);
    } catch (error) {
      if (request===generation) fail(error.message || 'Could not prepare the photos. Choose a JPEG copy and try again.');
    } finally {
      if (request===generation) { pending=false; button.disabled=false; }
    }
  });
})();