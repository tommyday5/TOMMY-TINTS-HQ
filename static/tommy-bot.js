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
const quote='Tell us a little about the job in “Request a quote” and the team can take a look.';
const booking='Use “Request a time” to tell the team what suits you. It isn’t a confirmed appointment.';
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
function reply(input, context=[]) {
  if (typeof input!=='string' || !input.trim() || input.length>280) return null;
  const q=input.trim();
  if (unavailable.test(q))
    return 'Dashcams and Ghost immobilisers are coming soon. Fitting will be handled by an external specialist and is not available to quote or book yet.';
  if (privateTopic.test(q))
    return 'I can’t look up orders, account details, private prices or payments. The team can help with that directly.';
  if (formProblem.test(q))
    return 'Sorry the form’s giving you trouble. On Review details, check your name, email and phone number, then tick the box so we can reply. Try sending again without starting over. If it still won’t send, use Email Tommy Tints below.';
  if (/^(?:thanks|thank you|cheers)[!. ]*$/i.test(q))
    return 'You’re welcome. If you need anything else, just ask.';
  let matches=identify(q);
  const followup=/\b(how much|price|cost|quote|book|time|when|slots?|appointment|what do (?:i|you) need)\b/i.test(q);
  if(!matches.length && followup) matches=rules.filter(([name])=>context.includes(name));
  const multi=matches.length>1 || combined.test(q) ||
    /\b(deep clean|valet(?:ing)?|wash)\b.*\bpolish(?:ing)?\b|\bpolish(?:ing)?\b.*\b(deep clean|valet(?:ing)?|wash)\b/i.test(q);
  if(multi && !matches.some(([name])=>name==='Residential window tinting'))
    return 'If it’s work on the same car, you can send one enquiry. Pick the main service, then list the other work under Additional details. The team will review it together and confirm the price or availability.';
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
  return 'I’m not sure I can answer that. Ask about a service, or use “Request a quote” and the team can take a look.';
}
if(typeof module==='object' && module.exports && typeof document==='undefined'){module.exports={reply};return;}
if(document.querySelector('.tt-bot'))return;
const root=document.createElement('div');root.className='tt-bot';
root.innerHTML=`<section class="tt-welcome" aria-label="Meet Tommy Tints Bot"><img src="/static/bot/tommy-full.webp" width="150" height="170" alt="Tommy Tints Bot in branded cap and hoodie giving a thumbs-up"><div><h2>Hi, need a hand?</h2><p>I’m Tommy Tints Bot. Ask about a service or get help with a quote.</p><button type="button" class="tt-start">Open chat</button> <button type="button" class="tt-dismiss">Dismiss welcome</button></div></section><button class="tt-launch" type="button" aria-label="Open Tommy Tints Bot" aria-expanded="false" aria-controls="tt-conversation"><img src="/static/bot/tommy-avatar-192.webp" width="72" height="72" alt=""></button><section class="tt-panel" id="tt-conversation" role="dialog" aria-modal="false" aria-labelledby="tt-title" hidden><header><img src="/static/bot/tommy-chat.webp" width="60" height="60" alt="Tommy Tints Bot"><h2 id="tt-title">Tommy Tints Bot</h2><button type="button" class="tt-close" aria-label="Close assistant">×</button></header><p class="tt-status">Virtual assistant. I can help with services and requests, but I can’t see your account or the diary.</p><form class="tt-ask" aria-describedby="tt-chat-privacy"><label for="tt-chat-input">Ask about a service</label><p id="tt-chat-privacy">Questions stay on this page. Please don’t enter personal details or a registration.</p><div><input id="tt-chat-input" type="text" maxlength="280" required autocomplete="off" spellcheck="false" placeholder="Can you repair a scuffed wheel?"><button type="submit">Ask</button></div></form><p class="tt-message" aria-live="polite" aria-atomic="true">Quotes and appointments need the team’s approval.</p><div class="tt-actions"><button type="button" data-action="quote">Request a quote</button><button type="button" data-action="begin">Request a time</button><a href="/book/shop">Browse products</a></div><p>Can’t submit an enquiry? <a href="mailto:info@tommytintsltd.co.uk">Email Tommy Tints</a>.</p></section>`;
const home=document.querySelector('#home');document.body.append(root);
const welcome=root.querySelector('.tt-welcome'),panel=root.querySelector('.tt-panel'),launch=root.querySelector('.tt-launch'),input=root.querySelector('#tt-chat-input'),answer=root.querySelector('.tt-message');
const start=welcome.querySelector('.tt-start');
let dismissed=false;try{dismissed=localStorage.getItem('tt-bot-welcome-v1')==='dismissed'}catch{}
welcome.hidden=!home||dismissed;
let previousFocus=launch, topics=[];
function retireWelcome(){welcome.hidden=true;try{localStorage.setItem('tt-bot-welcome-v1','dismissed')}catch{}}
function open(){previousFocus=document.activeElement;retireWelcome();panel.hidden=false;launch.setAttribute('aria-expanded','true');root.querySelector('.tt-close').focus()}
function close(){panel.hidden=true;input.value='';launch.setAttribute('aria-expanded','false');(previousFocus?.isConnected&&previousFocus.getClientRects().length?previousFocus:launch).focus()}
launch.addEventListener('click',()=>panel.hidden?open():close());start.addEventListener('click',open);root.querySelector('.tt-close').addEventListener('click',close);
welcome.querySelector('.tt-dismiss').addEventListener('click',()=>{retireWelcome();launch.focus()});
root.addEventListener('keydown',e=>{if(e.key==='Escape'&&!panel.hidden)close()});
root.querySelector('form').addEventListener('submit',e=>{e.preventDefault();const question=input.value, result=reply(question,topics);if(unavailable.test(question)||privateTopic.test(question)||formProblem.test(question))topics=[];else{const next=identify(question).map(([name])=>name);if(next.length)topics=next;}input.value='';answer.textContent=result||'Please enter a short service question.'});
root.querySelectorAll('[data-action]').forEach(b=>b.addEventListener('click',()=>{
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
