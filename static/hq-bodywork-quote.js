(function () {
  'use strict';
  const stages = [['bqRepair', 'Panel repair and preparation'], ['bqLines', 'Body-line reconstruction'],
    ['bqMatch', 'Colour matching and spray-out'], ['bqPaint', 'Refinish and finishing'],
    ['bqBlend', 'Adjacent-panel blending'], ['bqReserve', 'Extra time allowance']];
  function hundredths(raw) {
    const value = String(raw).trim();
    if (!value) return 0;
    if (!/^(?:[0-9]{1,3}(?:\.[0-9]{1,2})?|\.[0-9]{1,2})$/.test(value)) throw Error('Enter hours with up to two decimal places.');
    const result = Math.round(Number(value) * 100);
    if (result > 50000) throw Error('A stage cannot exceed 500 hours.');
    return result;
  }
  function colourAllowance(rawCards, matchHundredths, timeLimit = false) {
    const value = String(rawCards ?? '').trim();
    if (!value && !timeLimit) return '';
    if (value && !/^(?:[1-9]|[1-9][0-9])$/.test(value)) throw Error('Enter 1–99 whole spray-out cards, or leave it blank.');
    if (!matchHundredths) throw Error('Enter the included colour-matching hours before setting a limit.');
    const minutes = Math.round(matchHundredths * 60 / 100 * 10) / 10;
    const cards = value ? ' and '+value+(value === '1' ? ' spray-out card' : ' spray-out cards') : '';
    return 'Colour check includes up to '+minutes+' minutes of active matching'+cards+
      '. If the match is still visibly different when '+(value ? 'either limit' : 'that time limit')+
      ' is reached, we’ll pause and agree any extra matching or change of scope before continuing.';
  }
  function plan(read) {
    const scope = read('bqScope');
    const panels = read('bqPanels').trim();
    const applicable = stages.filter(([id]) => id !== 'bqBlend' || scope === 'blend');
    const pending = applicable.filter(([id]) => String(read(id)).trim() === '').map(([,label]) => label);
    const lines = applicable.map(([id, label]) => ({id, label, amount: hundredths(read(id))})).filter(x => x.amount);
    const totalHundredths = lines.reduce((sum, x) => sum + x.amount, 0);
    if (totalHundredths > 50000) throw Error('The estimate exceeds 500 hours.');
    if (!['panel', 'blend', 'check'].includes(scope)) throw Error('Choose whether blending is included.');
    if (scope === 'blend' && (!panels || panels.length > 100 || !lines.some(x => x.id === 'bqBlend'))) {
      throw Error('Enter the adjacent panels and include blending time.');
    }
    if (!lines.some(x => x.id !== 'bqReserve')) throw Error('Enter active hours for at least one work stage.');
    const scopeLine = {
      panel: 'Panel-only refinish, with no adjacent panels blended. A colour difference may be visible at the panel edge. If the colour check shows a visible difference, discuss and approve a revised scope before painting.',
      blend: 'Adjacent-panel blending included: ' + panels + '. Any additional panel work is subject to separate approval.',
      check: 'Adjacent-panel blending is not included at this stage. We will check the colour first. If blending is needed, we will confirm the extra scope and price before painting.'
    }[scope];
    const work = lines.filter(x => !['bqBlend', 'bqReserve'].includes(x.id)).map(x => x.label);
    const allowance = colourAllowance(read('bqMatchCards'), lines.find(x => x.id === 'bqMatch')?.amount, read('bqMatchTimeLimit') === 'yes');
    const customerScope = (work.length ? 'Included: ' + work.join('; ') + '. ' : '') + scopeLine + (allowance ? ' ' + allowance : '');
    return {total: totalHundredths / 100, lines, customerScope, pending};
  }
  // A point estimate may still be a subtotal. Explicit zero and an empty input
  // have the same arithmetic contribution but different evidence.
  function stageEstimateText(result) {
    return (result.pending.length ? 'Partial entered-stage subtotal: ' : 'Reviewed stage total: ')
      + result.total.toFixed(2) + ' hours.'
      + (result.pending.length ? ' Pending (not reviewed as zero): '+result.pending.join('; ')+'.' : '');
  }
  // Compare the visible calculator field, not an assumed effective pricing rate or saved time.
  function quoteHoursNote(result, raw) {
    if (!String(raw).trim()) return 'Quick Quote hours field is blank; pricing basis not verified.';
    let amount;
    try { amount = hundredths(raw); } catch (_) { return 'Quick Quote hours field needs review; pricing basis not verified.'; }
    const chosen = amount / 100;
    if (chosen === result.total) return '';
    return 'Quick Quote hours field: '+chosen.toFixed(2)+'h; entered-stage '+(result.pending.length?'subtotal':'total')+
      ': '+result.total.toFixed(2)+'h. Different figures; pricing basis not verified.';
  }
  // Optional owner-entered planning bounds. Never use these as saved time or approved hours.
  function rangePlan(read) {
    const scope = read('bqScope');
    const active = stages.filter(([id]) => id !== 'bqBlend' || scope === 'blend');
    if (!active.some(([id]) => read(id+'Low').trim() || read(id+'High').trim())) return null;
    if (!['panel','blend','check'].includes(scope)) throw Error('Choose the paint scope before reviewing a range.');
    const lines = [], pending = [];
    for (const [id,label] of active) {
      const low = read(id+'Low').trim(), high = read(id+'High').trim();
      const reviewed = hundredths(read(id));
      if (!low && !high && !reviewed && id !== 'bqBlend') { pending.push(label); continue; }
      if (!low || !high) throw Error('Enter both bounds for '+label+'. Missing hours are not zero.');
      const min = hundredths(low), max = hundredths(high);
      if (min > max) throw Error('Minimum exceeds maximum for '+label+'.');
      if (id === 'bqBlend' && (!read('bqPanels').trim() || read('bqPanels').trim().length > 100 || min === 0))
        throw Error('Name the adjacent panels and enter positive minimum blending hours.');
      lines.push({id,label,min,max,reviewed,reviewedEntered:read(id).trim() !== ''});
    }
    if (!lines.some(x => x.id !== 'bqReserve' && x.max > 0)) throw Error('Enter a range for at least one active work stage.');
    const low = lines.reduce((sum,x)=>sum+x.min,0), high = lines.reduce((sum,x)=>sum+x.max,0);
    if (high > 50000) throw Error('The range exceeds 500 hours.');
    return {low:low/100,high:high/100,lines,pending,complete:pending.length === 0,scope,unreviewed:lines.filter(x=>!x.reviewedEntered || x.reviewed<x.min || x.reviewed>x.max).map(x=>x.label)};
  }
  // Convert only explicitly bounded blank stages into editable planning values.
  // No inferred bounds, no overwriting owner-entered points, no price or save.
  function rangePointSuggestions(read) {
    const range = rangePlan(read);
    if (!range || !range.complete) throw Error('Enter both bounds for every applicable stage first; blank is not zero.');
    const outside = range.lines.filter(x => x.reviewedEntered && (x.reviewed < x.min || x.reviewed > x.max));
    if (outside.length) throw Error('Review existing hours outside their bounds first: '+outside.map(x=>x.label).join('; ')+'.');
    const suggestions = range.lines.filter(x=>!x.reviewedEntered)
      .map(x=>({id:x.id,label:x.label,value:(Math.floor((x.min+x.max+1)/2)/100).toFixed(2)}));
    const proposed = new Map(suggestions.map(x=>[x.id,x.value]));
    // Validate the complete resulting point estimate before changing any field.
    plan(id=>proposed.has(id)?proposed.get(id):read(id));
    return suggestions;
  }
  function mountRange(doc) {
    const get = id => doc.getElementById(id);
    if (!get('bqRangeStatus')) return;
    const read = id => id === 'bqMatchTimeLimit' ? (get(id)?.checked ? 'yes' : '') : (get(id)?.value ?? '');
    const fill = get('bqRangeFill');
    const fillStatus = get('bqRangeFillStatus');
    // Only a deliberate fill establishes provenance. Changes to the context
    // invalidate it even if the owner subsequently restores the old bounds.
    let origin = null;
    let invalidated = false;
    const contextIds = ['bqScope','bqPanels','service','tier','workDescription',
      ...stages.flatMap(([id])=>[id+'Low',id+'High'])];
    const context = () => JSON.stringify(contextIds.map(id=>get(id)?.value ?? ''));
    function checkOrigin() {
      if (origin && origin.context !== context()) {
        origin = null;
        invalidated = true;
      }
    }
    function draftNote() {
      checkOrigin();
      let range;
      try { range=rangePlan(read); } catch (_) { range=null; }
      const invalid = invalidated ? (origin
        ? ' Older midpoint origin invalidated by changed planning context; only the newly filled stages above have current origin evidence.'
        : ' Earlier midpoint origin invalidated by changed planning context; current hours are not attributed to it.') : '';
      if (!range) return invalidated ? 'Private planning evidence:'+invalid : '';
      const fmt = n => (n/100).toFixed(2);
      const details = range.lines.map(x => x.label+': '+fmt(x.min)+'–'+fmt(x.max)+'h'
        +(origin?.points.has(x.id) ? ' (earlier midpoint '+origin.points.get(x.id)+'h)' : '')
        +(x.reviewedEntered ? '; chosen '+fmt(x.reviewed)+'h' : '; chosen hours pending'));
      return 'Private owner-entered '+(range.complete?'':'partial ')+'planning bounds ('+
        range.scope+'): '+range.low.toFixed(2)+'–'+range.high.toFixed(2)+'h. '+details.join('; ')+'.'
        +(range.pending.length?' Bounds pending: '+range.pending.join('; ')+'.':'')
        +(origin ? ' Earlier midpoint hours were editable planning suggestions, not recommendations or approved hours.' : '')
        +invalid+' Historical calculator snapshot; recheck scope or tier changes.';
    }
    function renderSuggestions() {
      if (!fill || !fillStatus) return;
      try {
        const suggestions = rangePointSuggestions(read);
        fill.disabled = !suggestions.length;
        fillStatus.textContent = suggestions.length
          ? 'Editable midpoint suggestions for blank stages: '+suggestions.map(x=>x.label+' '+x.value+'h').join('; ')+'. Existing hours stay unchanged.'
          : 'All applicable stage hours are already entered. Edit them directly if needed.';
      } catch(error) {
        fill.disabled = true;
        fillStatus.textContent = error.message;
      }
    }
    function renderRange() {
      checkOrigin();
      get('bqRangeBlend').hidden = read('bqScope') !== 'blend';
      try {
        const range = rangePlan(read);
        get('bqRangeStatus').textContent = range
          ? (range.complete ? 'Owner-entered labour range for selected scope: ' : 'Partial labour range: ')+range.low.toFixed(2)+'–'+range.high.toFixed(2)+' active hours. '
            + (range.pending.length ? 'Unreviewed bounds (not zero): '+range.pending.join('; ')+'. ' : 'All included stages have explicit bounds. ')
            + (range.scope === 'check' ? 'Blending remains pending inspection and is excluded. ' : '')
            + (range.unreviewed.length ? 'Choose or recheck reviewed hours for: '+range.unreviewed.join('; ')+'. ' : 'Entered reviewed stage hours fall within these bounds. ')
            + 'No price calculated from this range. Estimate subject to inspection.'
          : 'Optional: enter both bounds for each included stage. Unentered stages are not confirmed as zero.';
      } catch (error) { get('bqRangeStatus').textContent = error.message; }
      renderSuggestions();
    }
    if (fill && fillStatus) fill.addEventListener('click', () => {
      try {
        checkOrigin();
        const suggestions = rangePointSuggestions(read);
        if (suggestions.length) {
          if (!origin) origin={context:context(),points:new Map()};
          for (const item of suggestions) origin.points.set(item.id,item.value);
        }
        for (const item of suggestions) get(item.id).value = item.value;
        // Notify the existing point estimate and stale pricing/optional review guards.
        for (const item of suggestions) get(item.id).dispatchEvent(new Event('input',{bubbles:true}));
        renderRange();
        if (suggestions.length) fillStatus.textContent = 'Filled '+suggestions.length+' blank stage(s) from your bounds. Edit and review these planning hours before using the existing Quick Quote calculator.';
      } catch(error) {
        renderSuggestions();
        fillStatus.textContent = error.message;
      }
    });
    for (const id of [...stages.flatMap(([id])=>[id,id+'Low',id+'High']), 'bqScope','bqPanels']) {
      get(id).addEventListener('input',renderRange);
      get(id).addEventListener('change',renderRange);
    }
    for (const id of ['service','tier','workDescription']) {
      const el=get(id);
      if (el) for (const event of ['input','change']) el.addEventListener(event,checkOrigin);
    }
    renderRange();
    return {draftNote};
  }
  const photoLimit = 4;
  const photoBytes = 10 * 1024 * 1024;
  function photoKind(bytes) {
    if (bytes[0] === 255 && bytes[1] === 216 && bytes[2] === 255) return 'image/jpeg';
    if ([137,80,78,71,13,10,26,10].every((v,i) => bytes[i] === v)) return 'image/png';
    if (bytes.length >= 12 && String.fromCharCode(...bytes.slice(0,4)) === 'RIFF'
        && String.fromCharCode(...bytes.slice(8,12)) === 'WEBP') return 'image/webp';
    return null;
  }
  async function validatePhoto(file) {
    if (!file || !Number.isFinite(file.size) || file.size < 12 || file.size > photoBytes)
      throw Error('Choose a non-empty image no larger than 10 MB.');
    const bytes = new Uint8Array(await file.slice(0,12).arrayBuffer());
    const kind = photoKind(bytes);
    // A format hint only, never proof of a valid or decodable HEIF image.
    const declared = String(file.type || '').toLowerCase();
    const heifBrand = bytes.length >= 12 && String.fromCharCode(...bytes.slice(4,8)) === 'ftyp'
      && ['heic','heix','hevc','hevx','heim','heis','hevm','hevs','mif1','msf1'].includes(String.fromCharCode(...bytes.slice(8,12)));
    if (!kind && (heifBrand || /^image\/(heic|heif)(-sequence)?$/.test(declared)))
      throw Error('Original HEIC/HEIF is not supported here yet. Choose a JPEG export of this photo; no camera setting change is needed.');
    if (!kind || (file.type && file.type.toLowerCase() !== kind))
      throw Error('Choose a genuine JPEG, PNG or WebP image.');
    return kind;
  }
  function previewDimensions(width, height) {
    if (!Number.isInteger(width) || !Number.isInteger(height) || width < 1 || height < 1
        || width > 12000 || height > 12000 || width * height > 50000000)
      throw Error('Image dimensions are too large or invalid.');
    if (Math.min(width,height) < 240) throw Error('Image is too small for a useful damage review.');
    const scale = Math.min(1, 1600 / Math.max(width,height));
    return [Math.round(width*scale), Math.round(height*scale)];
  }
  function photoPrompt(value) {
    return ({
      scuff: 'Consider repair/prep and refinish/finish; get a close-up in daylight to check the visible extent. Colour match and blend still require review.',
      second: 'Do not include the second panel yet. Get a whole-panel photo showing the join and inspect whether the wing is actually affected.',
      framing: 'Take a wider daylight photo showing the whole damaged panel, its joins and adjacent panels. Colour matching and blending remain undecided until inspection; do not add blend hours or price from this photo.',
      sensor: 'Inspect the obscured area in person before assigning repair stages. Do not assume sensor, mounting or safety scope from a photo.',
      unclear: 'Get a sharp close-up and whole-panel daylight view; inspect in person if still unclear. Do not infer damage-specific stages, hours, materials or blending from this image.'
    })[value] || 'Review the whole panel and damage before choosing stages.';
  }
  async function drawPhoto(doc, view, file, signal) {
    const kind = await validatePhoto(file);
    if (signal?.aborted) throw Error('Photo review cancelled.');
    // Decode a locally constructed blob, never a remote URL. Only pixels reach the canvas;
    // the original file name, EXIF and other metadata are not copied or retained by HQ.
    const url = view.URL.createObjectURL(new view.Blob([file], {type: kind}));
    const img = new view.Image();
    let abort, timeout;
    // A mobile browser may never deliver load/error for a broken local image.
    // Keep the review recoverable even without a manual Clear action.
    const schedule = view.setTimeout ? view.setTimeout.bind(view) : setTimeout;
    const unschedule = view.clearTimeout ? view.clearTimeout.bind(view) : clearTimeout;
    try {
      await new Promise((resolve, reject) => {
        abort = () => reject(Error('Photo review cancelled.'));
        signal?.addEventListener('abort', abort, {once:true});
        if (signal?.aborted) { abort(); return; }
        img.onload = resolve;
        img.onerror = () => reject(Error('Image could not be decoded. Try a JPEG export of this photo.'));
        timeout = schedule(() => reject(Error('Photo preview timed out. Try a JPEG export or a smaller photo.')), 15000);
        img.src = url;
      });
      if (signal?.aborted) throw Error('Photo review cancelled.');
      const [width,height] = previewDimensions(img.naturalWidth,img.naturalHeight);
      const canvas = doc.createElement('canvas');
      canvas.width = width; canvas.height = height;
      canvas.style.maxWidth = '100%';
      canvas.style.height = 'auto';
      canvas.setAttribute('role','img');
      canvas.setAttribute('aria-label','Private damage photo preview');
      const ctx = canvas.getContext('2d');
      if (!ctx) throw Error('Photo preview is unavailable on this device.');
      ctx.drawImage(img,0,0,width,height);
      return canvas;
    } finally {
      if (timeout !== undefined) unschedule(timeout);
      signal?.removeEventListener('abort', abort);
      img.onload = null; img.onerror = null;
      img.removeAttribute('src');
      view.URL.revokeObjectURL(url);
    }
  }
  function mountPhotos(doc, view, decode = drawPhoto) {
    const get = id => doc.getElementById(id);
    const gallery = get('bqPhotoGallery');
    if (!gallery || !view) return;
    const camera = get('bqPhotoCamera'), previews = get('bqPhotoPreviews');
    const status = get('bqPhotoStatus'), observation = get('bqPhotoObservation');
    const prompt = get('bqPhotoPrompt');
    const reviewed = get('bqPhotoCarry');
    const removeChoice = get('bqPhotoRemoveChoice'), removeButton = get('bqPhotoRemove');
    const observations = {scuff:'Visible surface scuff', second:'Possible second panel / wing involvement', framing:'Adjacent panels or joins not shown', sensor:'Obscured bumper / sensor area', unclear:'Damage extent unverified — photo detail inadequate'};
    let revision = 0, busy = false, activeDecode = null, reviewedContext = null;
    // A photo observation is an owner-reviewed note about the selected repair,
    // not an assertion about a newly selected panel or Cost Library service.
    const contextIds = ['service', 'bqScope', 'bqPanels', 'workDescription'];
    const context = () => JSON.stringify([revision, observation.value, ...contextIds.map(id => get(id)?.value ?? '')]);
    function updateRemoval() {
      if (!removeChoice || !removeButton) return;
      const previous = removeChoice.value;
      const options = Array.from(previews.children, (canvas, index) => {
        const option = doc.createElement('option');
        option.value = String(index + 1);
        option.textContent = 'Photo ' + (index + 1);
        canvas.setAttribute('aria-label', 'Private damage photo ' + (index + 1));
        return option;
      });
      removeChoice.replaceChildren(...options);
      removeChoice.value = options.some(option => option.value === previous) ? previous : (options[0]?.value || '');
      removeChoice.disabled = removeButton.disabled = busy || !options.length;
    }
    function updateReview() {
      updateRemoval();
      if (!reviewed) return;
      reviewed.disabled = busy || !previews.children.length || !Object.hasOwn(observations, observation.value);
      if (reviewed.disabled) reviewed.checked = false;
    }
    function invalidateReview() {
      reviewedContext = null;
      if (reviewed) reviewed.checked = false;
      updateReview();
    }
    function invalidateChangedContext() {
      const wasReviewed = reviewed?.checked;
      invalidateReview();
      if (wasReviewed) status.textContent = 'Repair context changed. Review the existing photos again before carrying the private observation.';
    }
    if (reviewed) reviewed.addEventListener('change', () => {
      updateReview();
      reviewedContext = reviewed.checked && !reviewed.disabled ? context() : null;
    });
    for (const id of contextIds) {
      const el = get(id);
      if (el) for (const event of ['input','change']) el.addEventListener(event, invalidateChangedContext);
    }
    function clear() {
      ++revision;
      const previous = activeDecode;
      activeDecode = null;
      busy = false;
      previous?.abort();
      previews.replaceChildren();
      camera.value = gallery.value = observation.value = '';
      prompt.textContent = photoPrompt('');
      status.textContent = 'Photos cleared. Nothing uploaded or saved.';
      invalidateReview();
    }
    async function add(input) {
      const files = Array.from(input.files || []).slice(0,photoLimit+1);
      input.value = '';
      if (!files.length) return;
      invalidateReview();
      if (busy) { status.textContent = 'Wait for the current local review to finish.'; return; }
      if (files.length + previews.children.length > photoLimit) {
        status.textContent = 'Maximum 4 photos. Clear the previous selection to start again.';
        return;
      }
      busy = true;
      updateReview();
      const current = revision;
      const controller = new AbortController();
      activeDecode = controller;
      let count = 0, errors = [];
      status.textContent = 'Checking photos locally…';
      try {
        for (const [index, file] of files.entries()) {
          if (current !== revision) break;
          try {
            const canvas = await decode(doc,view,file,controller.signal);
            if (current !== revision) break;
            previews.appendChild(canvas);
            count++;
          } catch (err) {
            // Never echo browser errors, file names or paths into the UI.
            const safeMessages = ['Choose a non-empty image no larger than 10 MB.',
              'Choose a genuine JPEG, PNG or WebP image.',
              'Original HEIC/HEIF is not supported here yet. Choose a JPEG export of this photo; no camera setting change is needed.',
              'Image could not be decoded. Try a JPEG export of this photo.',
              'Photo preview timed out. Try a JPEG export or a smaller photo.',
              'Image dimensions are too large or invalid.',
              'Image is too small for a useful damage review.',
              'Photo preview is unavailable on this device.'];
            const message = safeMessages.includes(err?.message) ? err.message
              : 'Photo could not be reviewed. Try a JPEG export of this photo.';
            errors.push('Photo ' + (index + 1) + ' of this selection: ' + message);
          }
        }
        if (current === revision) status.textContent = count + ' photo(s) added locally. Nothing uploaded or saved. ' + errors.join(' ');
      } finally {
        // A cleared selection may finish after a new selection starts. It cannot
        // release the new review lock or re-enable its draft handoff.
        if (activeDecode === controller) {
          activeDecode = null;
          busy = false;
          updateReview();
        }
      }
    }
    removeButton?.addEventListener('click', () => {
      if (busy || !removeChoice) return;
      const index = Number(removeChoice.value) - 1;
      if (!Number.isInteger(index) || String(index + 1) !== removeChoice.value || index < 0 || index >= previews.children.length) return;
      const canvas = previews.children[index];
      previews.removeChild(canvas);
      // Release the removed preview's pixel buffer; the other canvases stay intact.
      canvas.width = canvas.height = 0;
      ++revision;
      invalidateReview();
      status.textContent = previews.children.length
        ? 'Photo removed locally. Review the remaining photos again before carrying an observation.'
        : 'Last photo removed. Choose a new photo to review. Nothing uploaded or saved.';
    });
    gallery.addEventListener('change', () => add(gallery));
    camera.addEventListener('change', () => add(camera));
    observation.addEventListener('change', () => { prompt.textContent = photoPrompt(observation.value); invalidateReview(); });
    updateReview();
    get('bqPhotoClear').addEventListener('click',clear);
    view.addEventListener('pagehide',clear);
    view.addEventListener('pageshow',event=>{if(event.persisted) clear();});
    // HQ uses an in-page shell. Clear photo pixels when leaving the calculator, including locking HQ.
    const pane = get('calculator');
    if (pane && view.MutationObserver) {
      const observer = new view.MutationObserver(() => { if (pane.classList.contains('hidden')) clear(); });
      observer.observe(pane,{attributes:true,attributeFilter:['class']});
    }
    return {draftNote() {
      if (!reviewed || !reviewed.checked || busy || !previews.children.length || !Object.hasOwn(observations, observation.value)) return '';
      if (reviewedContext !== context()) {
        invalidateChangedContext();
        return '';
      }
      return 'Private owner photo observation (not AI or confirmed scope): '+observations[observation.value]+'. Next check: '+photoPrompt(observation.value);
    }};
  }
  // Worksheet statistics are whole-job, service-only context. Neither those
  // totals nor a broad native Paint/Repair timer proves an individual stage.
  function historicalScopeNote(scope) {
    if (scope === 'blend') return 'Historical scope not verified for blended work; no like-for-like comparison.';
    if (scope === 'check') return 'Blending remains undecided; no like-for-like historical comparison.';
    return 'Historical panel-only scope and complete labour capture are not verified; no like-for-like comparison.';
  }
  // The base price is the existing owner-entered Quick Quote selling price.
  // The uplift is another reviewed selling amount, not a guessed labour rate or cost.
  function optionalTradeBlend(read) {
    if (read('tier') !== 'trade' || !['panel','check'].includes(read('bqScope'))) return null;
    if (read('bqOptionEnabled') !== 'yes') return null;
    const panels = read('bqOptionPanels').trim();
    if (!panels || panels.length > 100 || /[\r\n]/.test(panels)) throw Error('Name the optional adjacent panels.');
    function pence(raw, label) {
      const value = String(raw).trim();
      if (!/^(?:[0-9]{1,6}(?:\.[0-9]{1,2})?|\.[0-9]{1,2})$/.test(value))
        throw Error('Enter the reviewed '+label+' in pounds and pence.');
      const result = Math.round(Number(value)*100);
      if (result <= 0) throw Error('Enter a positive '+label+'.');
      return result;
    }
    const base = pence(read('quoted'), 'panel-only price');
    const extra = pence(read('bqOptionPrice'), 'additional blend price');
    const bases = {inclusive:'VAT-inclusive', exclusive:'VAT-exclusive', not_charged:'VAT not charged'};
    const basis = Object.hasOwn(bases,read('bqOptionBasis')) ? bases[read('bqOptionBasis')] : null;
    if (!basis) throw Error('Confirm the same VAT basis applies to both amounts.');
    const choices = {pending:'not yet decided', declined:'owner reports customer declined', requested:'owner reports customer requested blend; reprice and approve revised scope before work'};
    const choice = Object.hasOwn(choices,read('bqOptionChoice')) ? choices[read('bqOptionChoice')] : null;
    if (!choice) throw Error('Choose the recorded customer decision (or not yet decided).');
    const pounds = n => '£'+(n/100).toFixed(2);
    return {base,extra,total:base+extra, text:'Panel-only '+pounds(base)+'; optional adjacent blend ('+panels+') +'+pounds(extra)
      +'; alternative total '+pounds(base+extra)+' ('+basis+'). Customer choice: '+choice
      +'. Optional blend is excluded from the base scope and is not authorised by this draft.'};
  }
  function mountTradeBlend(doc) {
    const get = id => doc.getElementById(id);
    if (!get('bqTradeOption')) return null;
    const enabled=get('bqOptionEnabled'), reviewed=get('bqOptionReviewed'), status=get('bqOptionStatus');
    const read=id=>id==='bqOptionEnabled' ? (enabled.checked?'yes':'') : get(id).value;
    // A reported choice belongs to the actual offer, not merely the review checkbox.
    const choiceField=get('bqOptionChoice');
    const terms=()=>JSON.stringify(['tier','bqScope','bqOptionEnabled','bqOptionPanels',
      'bqOptionPrice','bqOptionBasis','quoted','service','workDescription','bqMatch','bqMatchCards','bqMatchTimeLimit'].map(id=>[get(id)?.value,get(id)?.checked]));
    let lastTerms=terms(), choiceReset=false, reviewedSignature=null;
    function invalidate() { reviewed.checked=false; reviewedSignature=null; }
    function render() {
      const eligible=read('tier')==='trade' && ['panel','check'].includes(read('bqScope'));
      get('bqTradeOption').hidden=!eligible;
      if (!eligible) { enabled.checked=false; invalidate(); }
      const currentTerms=terms();
      if (currentTerms!==lastTerms) {
        lastTerms=currentTerms;
        invalidate();
        if (choiceField.value!=='pending') {
          choiceField.value='pending';
          choiceReset=true;
        }
      }
      get('bqOptionFields').hidden=!eligible || !enabled.checked;
      try {
        const option=optionalTradeBlend(read);
        status.textContent=option ? option.text+(choiceReset ? ' Offer changed: confirm the customer choice for these terms again.' : '')+' Review before carrying it into a private draft.' : '';
        return option;
      } catch(error) { status.textContent=error.message; return null; }
    }
    const inputs=['tier','bqScope','bqOptionEnabled','bqOptionPanels','bqOptionPrice','bqOptionBasis','bqOptionChoice','bqMatchCards','bqMatchTimeLimit',
      'quoted','service','workDescription','hours','quoteMaterials','consumables','overhead','quoteUseJobFigures',...stages.map(x=>x[0]),'bqPanels'];
    const signature=()=>JSON.stringify(inputs.map(id=>[get(id)?.value,get(id)?.checked]));
    reviewed.addEventListener('change',()=>{
      const option=render();
      reviewedSignature=reviewed.checked && option ? signature() : null;
    });
    for (const id of inputs) {
      const el=get(id);
      if (!el) continue;
      for (const event of ['input','change']) el.addEventListener(event,()=>{
        invalidate();
        if (id==='bqOptionChoice') choiceReset=false;
        render();
      });
    }
    const view=doc.defaultView;
    if (view) view.addEventListener('pagehide',invalidate);
    doc.addEventListener('visibilitychange',()=>{if(doc.hidden) invalidate();});
    const pane=get('calculator');
    if (pane && view?.MutationObserver) {
      const observer=new view.MutationObserver(()=>{if(pane.classList.contains('hidden')) invalidate();});
      observer.observe(pane,{attributes:true,attributeFilter:['class']});
    }
    render();
    return {draftNote() {
      if (!enabled.checked) return '';
      const option=render();
      if (!option || !reviewed.checked || reviewedSignature!==signature()) throw Error('Review the optional blend or turn it off before continuing.');
      return 'Private trade option review: '+option.text;
    }};
  }
  // An owner-entered offer can be carried as private planning text only.
  // It is not an approved price or a price calculated by this control.
  function mountOwnerOffer(doc) {
    const get=id=>doc.getElementById(id);
    const reviewed=get('bqCarryOffer'), status=get('bqCarryOfferStatus'), offer=get('quoted');
    if (!reviewed || !status || !offer) return null;
    const ids=['quoted','tier','service','workDescription','bqScope','bqPanels','bqMatchCards','bqMatchTimeLimit',
      ...stages.flatMap(([id])=>[id,id+'Low',id+'High']),
      'hours','quoteMaterials','consumables','overhead','quoteUseJobFigures'];
    const signature=()=>JSON.stringify(ids.map(id=>[get(id)?.value,get(id)?.checked]));
    let reviewedSignature=null;
    function amount() {
      const value=offer.value.trim();
      if (!/^(?:[0-9]{1,6}(?:\.[0-9]{1,2})?|\.[0-9]{1,2})$/.test(value)
          || offer.validity?.badInput) return null;
      const pence=Math.round(Number(value)*100);
      return pence>0?pence:null;
    }
    function render() {
      const pence=amount();
      if (reviewedSignature!==null && reviewedSignature!==signature()) {
        reviewed.checked=false; reviewedSignature=null;
      }
      reviewed.disabled=pence===null;
      if (reviewed.disabled) {reviewed.checked=false;reviewedSignature=null;}
      status.textContent=pence===null?'Enter a positive proposed customer price in Quick Quote first.'
        :'Current owner-entered offer: £'+(pence/100).toFixed(2)+'. VAT basis not recorded here. Review before carrying into the private draft.';
    }
    function invalidate() {reviewed.checked=false;reviewedSignature=null;render();}
    reviewed.addEventListener('change',()=>{
      render();
      reviewedSignature=reviewed.checked&&!reviewed.disabled?signature():null;
    });
    for (const id of ids) {
      const el=get(id);
      if (el) for (const event of ['input','change']) el.addEventListener(event,invalidate);
    }
    const view=doc.defaultView;
    if (view) view.addEventListener('pagehide',invalidate);
    doc.addEventListener('visibilitychange',()=>{if(doc.hidden) invalidate();});
    const pane=get('calculator');
    if (pane && view?.MutationObserver) {
      const observer=new view.MutationObserver(()=>{if(pane.classList.contains('hidden')) invalidate();});
      observer.observe(pane,{attributes:true,attributeFilter:['class']});
    }
    render();
    return {draftNote() {
      render();
      const pence=amount();
      if (!reviewed.checked || reviewedSignature!==signature() || pence===null) return '';
      return 'Private owner-entered proposed selling amount: £'+(pence/100).toFixed(2)
        +'. VAT basis not recorded; verify scope, pending stages and pricing at price review. Not saved as a price or approved.';
    }};
  }
  function mount(doc, fetchReference) {
    const get = id => doc.getElementById(id);
    if (!get('bodyworkQuote')) return;
    const photos = mountPhotos(doc, doc.defaultView);
    const rangeEvidence = mountRange(doc);
    const tradeBlend=mountTradeBlend(doc);
    const ownerOffer=mountOwnerOffer(doc);
    const read = id => {
      const el = get(id);
      if (id === 'bqMatchTimeLimit') return el?.checked ? 'yes' : '';
      if (id === 'bqMatchCards' && el?.validity?.badInput) return 'invalid';
      return el?.value ?? '';
    };
    let latest = 0;
    let reference = null;
    function render() {
      const blend = read('bqScope') === 'blend';
      get('bqBlendFields').hidden = !blend;
      try {
        const result = plan(read);
        const guide = reference && reference.median_hours;
        const warnings = [];
        const comparison = quoteHoursNote(result, read('hours'));
        if (comparison) warnings.push(comparison);
        if (guide != null) warnings.push(historicalScopeNote(read('bqScope')));
        get('bqEstimate').textContent = stageEstimateText(result) + ' ' + warnings.join(' ');
        get('bqCustomerScope').value = result.customerScope;
        get('bqApply').disabled = false;
        get('bqOpenDraft').disabled = false;
        return result;
      } catch (error) {
        get('bqEstimate').textContent = error.message;
        get('bqCustomerScope').value = '';
        get('bqApply').disabled = true;
        get('bqOpenDraft').disabled = true;
        return null;
      }
    }
    for (const id of [...stages.map(x => x[0]), 'bqScope', 'bqPanels', 'hours', 'bqMatchCards','bqMatchTimeLimit']) {
      get(id)?.addEventListener('input', render);
      get(id)?.addEventListener('change', render);
    }
    get('service').addEventListener('change', () => {
      ++latest;
      reference = null;
      get('bqReference').textContent = 'Check recorded times for the selected service.';
      render();
    });
    get('bqHistory').addEventListener('click', async () => {
      const service = read('service');
      const revision = ++latest;
      reference = null;
      render();
      if (!service) {
        get('bqReference').textContent = 'Choose the closest Cost Library service first.';
        return;
      }
      get('bqReference').textContent = 'Checking recorded actual hours…';
      try {
        const data = await fetchReference(service);
        if (revision !== latest) return;
        reference = data;
        get('bqReference').textContent = data.median_hours == null
          ? data.sample_count + ' matching job(s) with recorded time. No benchmark shown with fewer than 3 jobs.'
          : data.sample_count + ' matching jobs: ' + data.median_hours + 'h median, up to ' + data.upper_hours
            + 'h historical maximum (rounded up to 15 minutes). Check scope before using these as a guide.';
        get('bqReference').textContent += ' Source: Jobs worksheet, exact single service only; repair and blending scope not verified. Native timer hours are not combined. Whole-job context only: no body-line, colour-match, blend or reserve hours inferred.';
        if (Number.isInteger(data.native_linked_review_candidates)) {
          get('bqReference').textContent += ' ' + data.native_linked_review_candidates
            + ' completed HQ job(s) with a verified worksheet link and matching saved Cost Library label for further review; not additional samples.';
          if (Number.isInteger(data.native_direct_saved_timer_candidates)) {
            get('bqReference').textContent += ' Of these, ' + data.native_direct_saved_timer_candidates
              + ' have intact directly linked saved timer evidence for all active entries. Manual or adjusted entries need separate review; original approved estimate and comparable scope are not verified.';
          }
        } else {
          get('bqReference').textContent += ' Native link review unavailable.';
        }
        render();
      } catch (error) {
        if (revision === latest) get('bqReference').textContent = error.message;
      }
    });
    get('bqApply').addEventListener('click', () => {
      const result = render();
      if (!result) return;
      const override = get('quoteUseJobFigures');
      if (read('service') && !override.checked) {
        override.checked = true;
        override.dispatchEvent(new Event('change'));
      }
      get('hours').value = result.total.toFixed(2);
      get('hours').dispatchEvent(new Event('input',{bubbles:true}));
      clearDraftPreview();
      get('bqFeedback').textContent = result.pending.length
        ? 'Partial hours copied. Review pending stages (enter 0 only if not needed), then review costs and price before quoting.'
        : 'Hours copied. Review costs and the calculated selling price before quoting.';
    });
    // One composition path for a local read-only preview and the existing prefill.
    // Never submit the preview itself: re-read current fields on Continue.
    function composeDraft() {
      const result = render();
      if (!result) throw Error('Review the stage estimate before continuing.');
      const optionNote = tradeBlend?.draftNote();
      const description = read('workDescription').trim().slice(0, 300);
      return [
        description, 'Customer scope for review: ' + result.customerScope,
        'Internal planning estimate — ' + stageEstimateText(result) + ' '
          + result.lines.map(x => x.label + ': ' + (x.amount / 100).toFixed(2) + 'h').join('; ') + '.',
        quoteHoursNote(result, read('hours')), rangeEvidence?.draftNote(), optionNote, photos?.draftNote(), ownerOffer?.draftNote(),
        'Confirm scope and price before work starts. This draft is not customer approval.'
      ].filter(Boolean).join('\n\n');
    }
    const preview = get('bqDraftPreview'), previewStatus = get('bqDraftPreviewStatus');
    function clearDraftPreview() {
      if (!preview || !previewStatus) return;
      preview.value = '';
      preview.hidden = true;
      previewStatus.textContent = 'Preview the current private notes before continuing.';
    }
    function budgetMessage(notes) {
      const count = Array.from(notes).length;
      return count + ' / 1500 characters. ' + (count > 1500
        ? 'Too long: shorten the description or turn off optional notes before continuing. Nothing will be truncated.'
        : 'Private preview only. Nothing saved; current inputs will be checked again when continuing.');
    }
    if (preview && previewStatus) {
      get('bqPreviewDraft').addEventListener('click', () => {
        clearDraftPreview();
        try {
          const notes = composeDraft();
          preview.value = notes;
          preview.hidden = false;
          previewStatus.textContent = budgetMessage(notes);
        } catch (error) { previewStatus.textContent = error.message; }
      });
      // Clear local text when fields change or the owner leaves the calculator.
      doc.addEventListener('input', clearDraftPreview);
      doc.addEventListener('change', clearDraftPreview);
      get('bqPhotoClear')?.addEventListener('click', clearDraftPreview);
      get('bqPhotoRemove')?.addEventListener('click', clearDraftPreview);
      get('bqRangeFill')?.addEventListener('click', clearDraftPreview);
      const view = doc.defaultView, pane = get('calculator');
      view?.addEventListener('pagehide', clearDraftPreview);
      doc.addEventListener('visibilitychange', () => { if (doc.hidden) clearDraftPreview(); });
      if (pane && view?.MutationObserver) {
        const observer = new view.MutationObserver(() => { if (pane.classList.contains('hidden')) clearDraftPreview(); });
        observer.observe(pane, {attributes:true, attributeFilter:['class']});
      }
      clearDraftPreview();
    }
    get('bqDraft').addEventListener('submit', event => {
      try {
        const notes = composeDraft();
        if (Array.from(notes).length > 1500) throw Error('Private draft notes exceed 1500 characters. Shorten the description or turn off optional notes before continuing.');
        get('bqDraftTier').value = read('tier');
        get('bqDraftNotes').value = notes;
      } catch (error) {
        event.preventDefault();
        get('bqDraftNotes').value = '';
        clearDraftPreview();
        get('bqFeedback').textContent = error.message;
      }
    });
    render();
  }
  if (typeof module !== 'undefined' && module.exports) module.exports = {mount, plan, colourAllowance, stageEstimateText, quoteHoursNote, rangePlan, rangePointSuggestions, mountRange, photoKind, validatePhoto, previewDimensions, photoPrompt, mountPhotos, historicalScopeNote, optionalTradeBlend, mountTradeBlend, mountOwnerOffer};
  if (typeof window !== 'undefined') window.HQBodyworkQuote = {mount};
})();
