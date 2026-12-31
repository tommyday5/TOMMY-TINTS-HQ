const {readFileSync}=require('node:fs');
const {join}=require('node:path');
async function exercise(html,bot){
 const assert=(condition,message)=>{if(!condition)throw Error(message)};
 const take=(start,end)=>{const a=html.indexOf(start),z=html.indexOf(end,a);assert(a>=0&&z>a,"anchors");return html.slice(a,z)};
 const state=take('const requestRetryKeys = new Map();','const selections = new Set();'), navigation=take('$("begin").onclick=', '$("next").onclick='), restart=take('$("restart").onclick=', 'const parts=new Intl.DateTimeFormat'), submit=take('const contactInputs=', '</script>');
 const run=new Function('storage','fetch','crypto',`
 const window={sessionStorage:storage,scrollTo(){}};
 const elements=new Map();
 const $=id=>{if(!elements.has(id)){const classes=new Set();elements.set(id,{value:'',textContent:'',className:'',checked:false,disabled:false,hidden:false,classList:{add(x){classes.add(x)},remove(x){classes.delete(x)},contains(x){return classes.has(x)}},addEventListener(n,f){this[n]=f},removeAttribute(){},setAttribute(){},replaceChildren(){},focus(){},checkValidity(){return true}})}return elements.get(id)};
 let step=4,service='Window Tinting',requestKind='quote',requestIntakeEnabled=true,bookingDraftEdited=false;const list={querySelectorAll:()=>[]};
 const selections=new Set(['Rear windows']);const show=n=>{step=n};
 `+state+navigation+restart+submit+`
 return {$,state:()=>window.bookingsFormState(),step:()=>step,fill(){for(const [id,value] of Object.entries({customerName:'Fixture only',customerEmail:'test@example.invalid',customerPhone:'07700 900123',make:'Test',model:'Car',date:'2027-01-01',time:'11:00',customerNotes:'Synthetic notes'}))$(id).value=value;$('customerPrivacy').checked=true;}};
 `);
 const key="tt-bookings-unconfirmed-send-v1", data=new Map();
 let denyRead=false,denyWrite=false,denyClear=false, calls=[],seq=0;
 const storage={getItem:k=>{if(denyRead)throw Error("denied");return data.get(k)??null},setItem:(k,v)=>{if(denyWrite)throw Error("denied");data.set(k,v)},removeItem:k=>{if(denyClear)throw Error("denied");data.delete(k)}};
 const crypto={randomUUID:()=>String(++seq)};
 const ack={status:'received',confirmed_booking:false,reference:'0123456789abcdef0123456789abcdef'};
 let mode='lost';
 const fetch=async(url,options)=>{assert(url==='/api/public/customer-request','only synthetic intake');calls.push(JSON.parse(options.body));if(!denyWrite)assert(data.size===1&&data.get(key)==='pending','marker exists before transport, no PII');if(mode==='lost')throw Error('lost');if(mode==='bad')return {ok:true,json:async()=>({reference:'bad'})};if(mode==='reject')return {ok:false,status:400,json:async()=>({error:'Invalid email address'})};return {ok:true,status:201,json:async()=>ack}};
 const a=run(storage,fetch,crypto);a.fill();await a.$('submitRequest').click();
 assert(a.state()==='outcome_unknown'&&data.get(key)==='pending','unknown saved status');
 const second=run(storage,fetch,crypto);
 assert(second.state()==='reload_outcome_unknown'&&!second.$('reloadRecovery').hidden&&second.$('begin').disabled&&second.$('quote').disabled,'replacement blocked with guidance');
 second.$('begin').onclick();second.$('quote').onclick();second.fill();await second.$('submitRequest').click();assert(calls.length===1&&second.step()===4,'no transport or navigation from blocked document');
 denyClear=true;second.$('reloadNewIntent').onclick();assert(second.state()==='reload_outcome_unknown'&&!!second.$('reloadRecoveryError').textContent,'failed clear remains blocked');denyClear=false;
 mode='bad';await a.$('submitRequest').click();assert(calls[1].retry_token===calls[0].retry_token&&data.has(key),'malformed retry keeps identity and marker');
 mode='reject';await a.$('submitRequest').click();assert(data.has(key)&&a.state()==='outcome_unknown','retry rejection cannot clear uncertain prior send');
 mode='ok';await a.$('submitRequest').click();assert(!data.has(key)&&a.state()==='receipt','valid receipt clears marker');
 mode='reject';const c=run(storage,fetch,crypto);c.fill();await c.$('submitRequest').click();assert(!data.has(key)&&c.state()==='validation_rejected','definite first rejection clears marker');
 data.set(key,'pending');const d=run(storage,fetch,crypto);d.fill();d.$('reg').value='SYNTH';d.$('propertyAddress').value='Synthetic property';d.$('reloadNewIntent').onclick();assert(!data.has(key)&&d.state()!=='reload_outcome_unknown'&&!d.$('begin').disabled&&calls.length===5,'explicit different intent clears marker without sending');assert(d.$('customerEmail').value===''&&d.$('reg').value===''&&d.$('propertyAddress').value===''&&!d.$('customerPrivacy').checked&&d.step()===1,'explicit new intent clears even browser-restored fields');
 denyRead=true;denyWrite=true;mode='lost';const e=run(storage,fetch,crypto);assert(!e.$('reloadStorageWarning').hidden,'storage failure disclosed');e.fill();await e.$('submitRequest').click();assert(e.state()==='outcome_unknown','same page protection still operates without storage');
 const exports={};new Function('module',bot)({exports});const module={exports:{}};new Function('module',bot)(module);assert(module.exports.nextAction('new quote','reload_outcome_unknown')==='check_submission','bot does not suggest duplicate submission');assert(!module.exports.reply('new quote',[],'reload_outcome_unknown').includes('Return to the original form'),'bot does not pretend original form survives');
 return 'Synthetic status/reload/transport/FAQ checks including restored-field clearing passed';
}
exercise(readFileSync(join(__dirname,'../static/customer-booking-preview.html'),'utf8'),readFileSync(join(__dirname,'../static/tommy-bot.js'),'utf8')).then(console.log).catch(e=>{console.error(e);process.exitCode=1});
