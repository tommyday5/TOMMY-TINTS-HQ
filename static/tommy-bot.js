(()=>{'use strict';
const rules=[
  ['Residential window tinting', /\b(residential|house|home window|conservatory|double.glaz(?:ed|ing)|solar film|privacy film)\b/i, 'We offer residential window film for privacy and heat reduction. The team can check which film is suitable for your glazing.'],
  ['Vehicle window tinting', /\b(tints?|tinting|sun\s?strip|tinted windows?)\b/i, 'We offer vehicle window tinting, sun strips and removal of existing tint. The team can check the options for your vehicle.'],
  ['Wheel refurbishment', /\b(alloys?|wheels?|rims?|kerb(?:ed|ing)?)\b/i, 'We offer alloy wheel refurbishment. The team can review kerb damage, a colour change or several wheels.'],
  ['Bodywork and paint', /\b(bodywork|paint(?:work)?|respray|scuff(?:ed|s)?|scratch(?:ed|es)?|dent(?:ed|s)?|bumper)\b/i, 'The team can review scuffs, scratches, dents and respray work. I can’t inspect the damage here.'],
  ['Vehicle wrapping', /\b(wrap(?:s|ping)?|de\s?chrome)\b/i, 'We offer full and partial vehicle wraps and dechroming. The team can help with the finish and which panels to include.'],
  ['Interior and leather repair', /\b(leather|bolster|seat repair|interior trim)\b/i, 'We offer interior and leather restoration, including seat bolsters and some colour or trim repairs.'],
  ['Valeting and detailing', /\b(valet(?:ing)?|detail(?:ing)?|clean(?:ing)?|polish(?:ed|ing)?|wash(?:ing)?|maintenance)\b/i, 'We offer valeting and detailing, including interior and exterior work and maintenance visits.']
];
const existing='If you’ve already submitted a request, use “Check an existing request or booking”. Do not submit another enquiry to regain access.';
const quote=existing+' For new enquiries only, tell us about the job in “Request a quote”.';
const booking=existing+' For new requests only, use “Request a time” to tell the team what suits you. It isn’t a confirmed appointment.';
function identify(input) {
  let matches=rules.filter(([,words])=>words.test(input));
  // Parts matter: a scratched wheel is not automatically a separate paint job.
  if (/\b(alloys?|wheels?|rims?)\b/i.test(input) && !/\b(also|plus|and|bodywork|bumper|panel|respray)\b/i.test(input))
    matches=matches.filter(([name])=>name!=='Bodywork and paint');
  if (/\b(residential|house|home window|conservatory|double.glaz(?:ed|ing))\b/i.test(input) && !/\b(car|van|vehicle|sun\s?strip)\b/i.test(input))
    matches=matches.filter(([name])=>name!=='Vehicle window tinting');
  return matches;
}
const unavailable=/\b(dash[ -]?cams?|ghosts?(?: immobilisers?)?|immobilis[ez]ers?)\b/i;
const privateTopic=/\b(payments?|refunds?|order status|order number|private|trade prices?|trade rates?|password|credit card)\b/i;
const formProblem=/missing or oversized|(?:can.t|cannot|won.t|unable to|trouble) (?:send|submit)|form (?:error|isn.t working)|phone number (?:required|needed)/i;
const combined=/\b(multiple services|more than one service|same car|same visit|one quote|all three|all together)\b/i;
// Route reported prior work before service discovery. These are navigation hints,
 // never assertions that a request, payment or appointment exists.
const stateValues = new Set(['unknown','not_attempted','validation_rejected','outcome_unknown','reload_outcome_unknown','receipt']);
function localFormState(){
  try{
    const value=typeof window.bookingsFormState==='function'?window.bookingsFormState():'unknown';
    return stateValues.has(value)?value:'unknown';
  }catch{return 'unknown';}
}
function protectedAction(state){
  return state==='receipt'?'existing':(state==='outcome_unknown'||state==='reload_outcome_unknown')?'check_submission':null;
}
function nextAction(input, state='unknown') {
  const forced=protectedAction(state);
  if(forced)return forced;
  const q=typeof input==='string'?input.trim():'';
  if(!q || q.length>280)return 'discovery';
  const noReceipt=/\b(?:no|lost|missing|cannot see|can.t see|don.t have|do not have|never got|didn.t get)\s+(?:(?:my|the|a|original|any)\s+)?(?:request |booking )?(?:reference|receipt)\b/i.test(q);
  const knownReceipt=!noReceipt && /\b(?:have|got|received|saved|kept|can see)\s+(?:(?:my|the|a|original|existing)\s+){0,2}(?:request |booking )?(?:reference|receipt)\b/i.test(q);
  const notSent=/\b(?:haven.t|have not|hadn.t|had not|never|not yet)\s+(?:actually\s+)?(?:sent|submitted)\b|\b(?:before|without)\s+(?:sending|submitting)\b/i.test(q);
  const lostReply=/\b(?:lost|missing|no|never got|didn.t get)\s+(?:(?:the|my|a|any)\s+)?(?:reply|response|acknowledg(?:e)?ment|receipt|reference)\b/i.test(q);
  const priorSend=/\b(?:already|previously)\s+(?:sent|submitted|uploaded|left|dropped off)\b|\b(?:sent|submitted|uploaded)\s+(?:(?:my|the|a|our|it|some)\s+){0,2}(?:enquir\w*|request|booking|form|photos?|pictures?|pics?|it)\b|\b(?:photos?|pictures?|pics?|wheels?|alloys?)\s+(?:were\s+)?(?:already|previously)\s+(?:sent|uploaded|left|dropped off)\b/i.test(q);
  const sendTrouble=formProblem.test(q)||/\bform\s+(?:fails?|failed|won.t work|doesn.t work)\b|\b(?:send|submit|submission)\s+(?:failed|fails|error)\b/i.test(q);
  // A reported click followed by disappearance is not evidence of either success or failure.
  const interruptedSend=/\b(?:hit|pressed|clicked|tapped)\s+(?:the\s+)?(?:send|submit)\b.*\b(?:blank|disappeared|froze|closed)\b/i.test(q);
  const reportedValidation=/missing or oversized|phone number (?:required|needed)/i.test(q);
  if(knownReceipt)return 'existing';
  if(!notSent && (interruptedSend || lostReply || (priorSend && sendTrouble) || (priorSend && noReceipt)))return 'check_submission';
  if(!notSent && (priorSend || /\b(?:existing|original)\s+(?:request|enquiry|booking|estimate|appointment)\b|\b(?:lost access|can.t access|cannot access)\b.*\bestimate\b|\b(?:is|was)\s+my\s+(?:appointment|booking)\s+confirmed\b|\b(?:waiting on|waiting for|chasing)\s+(?:my |the |a )?(?:quote|estimate|booking|request)\b/i.test(q)))return 'existing';
  if(sendTrouble)return notSent||reportedValidation||state==='not_attempted'||state==='validation_rejected'?'first_send':'check_submission';
  return 'discovery';
}
function reply(input, context=[], state='unknown') {
  if (typeof input!=='string' || !input.trim() || input.length>280) return null;
  const q=input.trim(), action=nextAction(q,state);
  if (action==='existing')
    return 'I can’t verify the status of your existing work or request in chat. Use “Check an existing request or booking” to check native records or contact the team with the original reference if available. Do not submit another enquiry to regain access.';
  if (action==='check_submission')
    return state==='outcome_unknown'
      ? 'The original form has an attempt with an unknown outcome. Return to the original form without changing the details, or contact the team to check it. Do not submit another enquiry to regain access.'
      : 'I can’t tell whether that earlier send reached the team. Use “Check an existing request or booking” or contact the team before trying another submission. If a reference was issued, keep it. Do not submit another enquiry to regain access.';
  if (unavailable.test(q))
    return 'Dashcams and Ghost immobilisers are coming soon. Fitting will be handled by an external specialist and is not available to quote or book yet.';
  if (privateTopic.test(q))
    return 'I can’t look up orders, account details, private prices or payments. The team can help with that directly.';
  if (action==='first_send')
    return 'Sorry the form’s giving you trouble. On Review details, check your name, email and phone number, then tick the box so we can reply. Try sending again without starting over. If it still won’t send, use Email Tommy Tints below.';
  if (/^(?:thanks|thank you|cheers)[!. ]*$/i.test(q))
    return 'You’re welcome. If you need anything else, just ask.';
  let matches=identify(q);
  const followup=/\b(how much|price|cost|quote|book|time|when|slots?|appointment|what do (?:i|you) need)\b/i.test(q);
  if(!matches.length && followup) matches=rules.filter(([name])=>context.includes(name));
  const multi=matches.length>1 || combined.test(q) ||
    /\b(deep clean|valet(?:ing)?|wash)\b.*\bpolish(?:ing)?\b|\bpolish(?:ing)?\b.*\b(deep clean|valet(?:ing)?|wash)\b/i.test(q);
  if(multi && !matches.some(([name])=>name==='Residential window tinting'))
    return existing+' For new work on the same car, send one enquiry. Pick the main service, then list the other work under Additional details. The team will review it together and confirm the price or availability.';
  const services=matches.length===1?matches[0][2]:matches.length>1?'We can help with '+matches.map(r=>r[0].toLowerCase()).join(', ')+'.':'';
  if (/\b(quote|prices?|pricing|cost|how much|estimate|charges?)\b/i.test(q))
    return (services?services+' ':'')+'I can’t confirm a price here. '+quote;
  if (/\b(book(?:ing)?|appointment|availab\w*|slots?|same day|when can)\b/i.test(q))
    return (services?services+' ':'')+'I can’t see the live diary. '+booking;
  if (services) {
    const prompts={'Vehicle window tinting':'Which windows did you have in mind?',
      'Residential window tinting':'Is privacy or heat reduction the main thing you’re after?',
      'Wheel refurbishment':'Is it one wheel or the whole set?',
      'Bodywork and paint':'Which panel is damaged?', 'Vehicle wrapping':'Is it the whole car or just a few panels?',
      'Interior and leather repair':'Which part needs repairing?', 'Valeting and detailing':'Is it the interior, exterior or both?'};
    return services+' '+(prompts[matches[0]?.[0]]||quote);
  }
  if (/\b(products?|microfibres?|microfibers?|cloths?|shop|towels?)\b/i.test(q))
    return 'Use “Browse products” to see the current public shop. I can’t confirm stock or look up an order here.';
  if (/^(hi|hello|hey)[!. ]*$/i.test(q))
    return 'Hi! What would you like done? Tell me a little about the job or ask for help with the enquiry form.';
  return 'I’m not sure I can answer that. '+existing+' For new work, ask about a service or use “Request a quote”.';
}
if(typeof module==='object' && module.exports && typeof document==='undefined'){module.exports={reply,nextAction};return;}
if(document.querySelector('.tt-bot'))return;
const root=document.createElement('div');root.className='tt-bot';
root.innerHTML=`<section class="tt-welcome" aria-label="Meet Tommy Tints Bot"><img src="/static/bot/tommy-full.webp" width="150" height="170" alt="Tommy Tints Bot in branded cap and hoodie giving a thumbs-up"><div><h2>Hi, need a hand?</h2><p>I’m Tommy Tints Bot. Ask about a service or get help with a quote.</p><button type="button" class="tt-start">Open chat</button> <button type="button" class="tt-dismiss">Dismiss welcome</button></div></section><button class="tt-launch" type="button" aria-label="Open Tommy Tints Bot" aria-expanded="false" aria-controls="tt-conversation"><img src="/static/bot/tommy-avatar-192.webp" width="72" height="72" alt=""></button><section class="tt-panel" id="tt-conversation" role="dialog" aria-modal="false" aria-labelledby="tt-title" hidden><header><img src="/static/bot/tommy-chat.webp" width="60" height="60" alt="Tommy Tints Bot"><h2 id="tt-title">Tommy Tints Bot</h2><button type="button" class="tt-close" aria-label="Close assistant">×</button></header><p class="tt-status">Virtual assistant. I can help with services and requests, but I can’t see your account or the diary.</p><button class="tt-records-open" type="button" aria-controls="tt-record-help" aria-expanded="false">Check an existing request or booking</button><div class="tt-discovery"><form class="tt-ask" aria-describedby="tt-chat-privacy"><label for="tt-chat-input">Ask about a service</label><p id="tt-chat-privacy">Questions stay on this page. Please don’t enter personal details or a registration.</p><div><input id="tt-chat-input" type="text" maxlength="280" required autocomplete="off" spellcheck="false" placeholder="Can you repair a scuffed wheel?"><button type="submit">Ask</button></div></form><p class="tt-message" aria-live="polite" aria-atomic="true">Quotes and appointments need the team’s approval.</p><div class="tt-actions"><button type="button" data-action="quote">Request a quote</button><button type="button" data-action="begin">Request a time</button><a href="/book/shop">Browse products</a></div><p>Can’t submit an enquiry? <a href="mailto:info@tommytintsltd.co.uk">Email Tommy Tints</a>.</p></div><section id="tt-record-help" hidden aria-labelledby="tt-record-title"><h3 id="tt-record-title" tabindex="-1">Check your existing records</h3><p class="tt-record-next" aria-live="polite" hidden></p><p>Chat cannot verify a request, estimate, appointment or payment. Signed-in customers can check their native HQ records directly.</p><p><a href="/customer/account" target="_blank" rel="noopener noreferrer">My work and published invoices (opens separately)</a> · <a href="/customer/availability" target="_blank" rel="noopener noreferrer">My appointment status (opens separately)</a></p><p>If you submitted as a guest and cannot access your estimate, access may be unavailable even when your request was saved. Please <a href="mailto:info@tommytintsltd.co.uk">contact Tommy Tints</a> with your original reference if available; do not submit another enquiry just to regain access. A reference is not an access key.</p><button class="tt-return-form" type="button" hidden>Return to original form</button><button class="tt-records-back" type="button">Back to service questions</button></section></section>`;
const home=document.querySelector('#home');document.body.append(root);
const welcome=root.querySelector('.tt-welcome'),panel=root.querySelector('.tt-panel'),launch=root.querySelector('.tt-launch'),input=root.querySelector('#tt-chat-input'),answer=root.querySelector('.tt-message');
const start=welcome.querySelector('.tt-start');
let dismissed=false;try{dismissed=localStorage.getItem('tt-bot-welcome-v1')==='dismissed'}catch{}
welcome.hidden=!home||dismissed;
let previousFocus=launch, topics=[];
function retireWelcome(){welcome.hidden=true;try{localStorage.setItem('tt-bot-welcome-v1','dismissed')}catch{}}
function open(){previousFocus=document.activeElement;retireWelcome();panel.hidden=false;launch.setAttribute('aria-expanded','true');if(!showProtectedHelp())root.querySelector('.tt-close').focus()}
const recordsOpen=root.querySelector('.tt-records-open'),recordHelp=root.querySelector('#tt-record-help'),discovery=root.querySelector('.tt-discovery');
const recordNext=root.querySelector('.tt-record-next'), recordsBack=root.querySelector('.tt-records-back'), returnForm=root.querySelector('.tt-return-form');
function showProtectedHelp(){
  const state=localFormState();
  if(!protectedAction(state))return false;
  topics=[];
  showRecordHelp(true,true,reply('Check the original request',[],state));
  return true;
}
function showRecordHelp(show, moveFocus=true, guidance=''){
  recordNext.textContent=show?guidance:'';
  recordNext.hidden=!show||!guidance;
  recordsOpen.hidden=show;recordsOpen.setAttribute('aria-expanded',String(show));
  recordHelp.hidden=!show;discovery.hidden=show;
  const state=localFormState();
  recordsBack.hidden=show&&!!protectedAction(state);
  returnForm.hidden=!show||state!=='outcome_unknown';
  if(moveFocus)(show?root.querySelector('#tt-record-title'):recordsOpen).focus();
}
recordsOpen.addEventListener('click',()=>{if(!showProtectedHelp())showRecordHelp(true)});
recordsBack.addEventListener('click',()=>{if(!showProtectedHelp())showRecordHelp(false)});
returnForm.addEventListener('click',()=>{close();document.getElementById('step-title')?.focus({preventScroll:true})});
function close(){showRecordHelp(false,false);panel.hidden=true;input.value='';launch.setAttribute('aria-expanded','false');(previousFocus?.isConnected&&previousFocus.getClientRects().length?previousFocus:launch).focus()}
launch.addEventListener('click',()=>panel.hidden?open():close());start.addEventListener('click',open);root.querySelector('.tt-close').addEventListener('click',close);
welcome.querySelector('.tt-dismiss').addEventListener('click',()=>{retireWelcome();launch.focus()});
root.addEventListener('keydown',e=>{if(e.key==='Escape'&&!panel.hidden)close()});
root.querySelector('form').addEventListener('submit',e=>{
  e.preventDefault();
  const question=input.value, state=localFormState(), action=nextAction(question,state), result=reply(question,topics,state);
  input.value='';
  if(action==='existing'||action==='check_submission'){
    topics=[];
    answer.textContent='Quotes and appointments need the team’s approval.';
    showRecordHelp(true,true,result);
    return;
  }
  if(unavailable.test(question)||privateTopic.test(question)||action==='first_send')topics=[];
  else{const next=identify(question).map(([name])=>name);if(next.length)topics=next;}
  answer.textContent=result||'Please enter a short service question.';
});
root.querySelectorAll('[data-action]').forEach(b=>b.addEventListener('click',()=>{
  if(showProtectedHelp())return;
  const target=document.getElementById(b.dataset.action);
  if(target){
    close();
    if(home?.classList.contains('hidden')){document.getElementById('step-title')?.scrollIntoView({block:'nearest'});return;}
    target.click();
    const title=document.getElementById('step-title');
    if(title){title.tabIndex=-1;title.focus();}
  }else location.href='/book';
}));
if(home){const intro=document.createElement('div');intro.className='tt-bot';intro.append(welcome);(home.querySelector('.hero')||home.lastElementChild).after(intro)}
})();
