const {readFileSync}=require('node:fs');
const {join}=require('node:path');
const html=readFileSync(join(__dirname,'../static/customer-booking-preview.html'),'utf8');
(async()=>{

const assert=(ok,msg)=>{if(!ok)throw Error(msg)};
const take=(start,end)=>{const a=html.indexOf(start),b=html.indexOf(end,a);assert(a>=0&&b>a,'source anchors');return html.slice(a,b)};
const state=take('const requestRetryKeys = new Map();','const selections = new Set();');
const navigation=take('$("begin").onclick=', '$("next").onclick=');
const restart=take('$("restart").onclick=', 'const parts=new Intl.DateTimeFormat');
const submit=take('const contactInputs=', '</script>');
const run=new Function('fetch','crypto',`
const storage=new Map();const window = {scrollTo(){},sessionStorage:{getItem:k=>storage.get(k)??null,setItem:(k,v)=>storage.set(k,v),removeItem:k=>storage.delete(k)}};
const elements = new Map();
const $=id=>{if(!elements.has(id)){const classes=new Set(id==='home'?['hidden']:[]);elements.set(id,{value:'',textContent:'',className:'',checked:false,disabled:false,classList:{add(x){classes.add(x)},remove(x){classes.delete(x)},contains(x){return classes.has(x)}},addEventListener(n,fn){this[n]=fn},removeAttribute(){},setAttribute(){},replaceChildren(){this.cleared=true},focus(){},checkValidity(){return true}})}return elements.get(id)};
let step=4,service='Window Tinting',requestKind='quote',requestIntakeEnabled=true,bookingDraftEdited=true;
const selections=new Set(['Rear windows']);const list={querySelectorAll:()=>[]};const show=n=>{step=n;$('wizard').classList.remove('hidden');$('home').classList.add('hidden')};
for(const [id,value] of Object.entries({customerName:'Synthetic guest',customerEmail:'test@example.invalid',customerPhone:'07700 900123',make:'Test',model:'Car',year:'2019',reg:'TESTA',propertyAddress:'Synthetic property A',propertyWindows:'Synthetic windows A',date:'2026-12-17',time:'11:00',customerNotes:'Synthetic notes A'}))$(id).value=value;
$('customerPrivacy').checked=true;
$('submitRequest').textContent='Send request for review';
`+state+navigation+restart+submit+`
return {$,getStep:()=>step,setScope:()=>{service='Window Tinting';step=4;selections.add('Rear windows')},size:()=>requestRetryKeys.size,state:()=>window.bookingsFormState()};
`);
let pending=[],sent=[],counter=0;
const env=run((_,opts)=>{sent.push(JSON.parse(opts.body));return new Promise((resolve,reject)=>pending.push({resolve,reject}))},{randomUUID:()=>String(++counter)});
const {$}=env;
const first=$('submitRequest').click();
assert($('previous').disabled&&$('restart').disabled&&$('customerNotes').disabled,'pending controls locked');
$('restart').onclick();$('previous').onclick();
assert(env.getStep()===4,'cannot navigate while pending');
await $('submitRequest').click();assert(sent.length===1,'double submit prevented');
pending.shift().reject(Error('Synthetic lost response'));await first;
assert(!$('submitRequest').disabled&&$('previous').disabled&&!$('customerNotes').disabled,'unknown outcome retains original retry and locks Previous');
assert(env.size()===1,'retry identity retained');
const unknownCopy=$('requestResult').textContent;
assert($('restart').disabled,'unknown outcome disables Start Again');
$('restart').onclick();
assert(env.getStep()===4&&env.size()===1&&env.state()==='outcome_unknown','direct restart cannot discard unresolved scope');
assert($('requestResult').textContent===unknownCopy,'unknown guidance survives restart attempt');
assert($('customerNotes').value==='Synthetic notes A'&&$('propertyAddress').value==='Synthetic property A'&&$('customerPrivacy').checked,'uncertain restart preserves previous inputs');

const reference='0123456789abcdef0123456789abcdef';
const ack={reference,status:'received',confirmed_booking:false};
const malformed=[
 ['empty reference',()=>({...ack,reference:''})],
 ['whitespace reference',()=>({...ack,reference:'   '})],
 ['short reference',()=>({...ack,reference:'0123456789'})],
 ['missing reference',()=>({status:'received',confirmed_booking:false})],
 ['numeric reference',()=>({...ack,reference:123})],
 ['null reference',()=>({...ack,reference:null})],
 ['array reference',()=>({...ack,reference:[reference]})],
 ['object reference',()=>({...ack,reference:{id:reference}})],
 ['nonhex reference',()=>({...ack,reference:'z'.repeat(32)})],
 ['trailing newline',()=>({...ack,reference:reference+'\n'})],
 ['wrong status',()=>({...ack,status:'pending'})],
 ['booking flag',()=>({...ack,confirmed_booking:true})],
 ['null JSON',()=>null],
 ['blank body',()=>JSON.parse('')],
 ['whitespace body',()=>JSON.parse('   ')],
 ['invalid JSON',()=>JSON.parse('{')]
];
for(const [label,body] of malformed){
 const attempt=$('submitRequest').click();
 assert(JSON.stringify(sent.at(-1))===JSON.stringify(sent[0]),label+' retains exact original request and key');
 pending.shift().resolve({ok:true,status:201,json:async()=>body()});await attempt;
 assert(env.state()==='outcome_unknown'&&env.size()===1,label+' remains uncertain');
 assert(!$('submitRequest').disabled&&!$('customerNotes').disabled,label+' original form remains editable');
 assert($('requestResult').className!=='request-success'&&!$('requestResult').textContent.includes('Reference:'),label+' no receipt');
 assert(/couldn’t confirm whether your request was received/.test($('requestResult').textContent),label+' plain recovery guidance');
 assert($('submitRequest').textContent==='Send request for review'&&$('customerEmail').value==='test@example.invalid'&&$('customerPrivacy').checked,label+' original controls preserved');
}
const retry=$('submitRequest').click();assert(JSON.stringify(sent.at(-1))===JSON.stringify(sent[0]),'same exact retry identity');
pending.shift().resolve({ok:true,status:201,json:async()=>ack});await retry;
assert(env.state()==='receipt'&&env.size()===0,'valid acknowledgement clears retry key and records receipt');
const completedCount=sent.length;await $('submitRequest').click();assert(sent.length===completedCount,'completed receipt prevents duplicate send');

assert($('submitRequest').disabled&&$('previous').disabled&&!$('restart').disabled,'completed receipt locked except restart');
assert($('requestResult').textContent.includes('0123456789'),'reference visible');
$('previous').onclick();assert(env.getStep()===4,'previous cannot expose stale completed receipt');
$('restart').onclick();assert(env.getStep()===1&&!$('submitRequest').disabled&&!$('previous').disabled&&!$('customerNotes').disabled,'explicit restart opens new request');
assert($('requestResult').textContent===''&&$('requestResult').className===''&&$('submitRequest').textContent==='Send request for review','old reference and success label cleared');
for(const id of ['reg','make','model','year','propertyAddress','propertyWindows','date','time','customerName','customerEmail','customerPhone','customerNotes','customerWebsite'])assert($(id).value==='',id+' cleared after completed restart');
assert(!$('customerPrivacy').checked,'privacy acknowledgement cleared');
assert($('wizard').classList.contains('hidden')&&!$('home').classList.contains('hidden'),'restart requires fresh intent');
assert($('workOptions').cleared&&$('summary').cleared,'old review and options cleared');
assert(env.state()==='unknown','no old receipt or attempt carried to home');
$('begin').onclick();env.setScope();
const beforeBlank=sent.length;await $('submitRequest').click();assert(sent.length===beforeBlank,'blank new enquiry cannot submit');
for(const [id,value] of Object.entries({customerName:'Synthetic guest B',customerEmail:'second@example.invalid',customerPhone:'07700 900124',make:'Test B',model:'Car B',date:'2026-12-18',time:'12:00',customerNotes:'Synthetic notes B'}))$(id).value=value;
$('customerPrivacy').checked=true;
const second=$('submitRequest').click();assert(sent.at(-1).retry_token!==sent[0].retry_token,'new request has distinct identity');
assert(sent[0].kind==='quote'&&sent.at(-1).kind==='booking','new intent chosen explicitly');
assert(sent.at(-1).name==='Synthetic guest B'&&sent.at(-1).email==='second@example.invalid'&&sent.at(-1).make==='Test B'&&sent.at(-1).registration===''&&sent.at(-1).notes.includes('Synthetic notes B')&&!sent.at(-1).notes.includes('Synthetic notes A'),'new payload does not inherit prior details');
pending.shift().resolve({ok:true,status:201,json:async()=>({reference:'abcdef0123456789abcdef0123456789',status:'received',confirmed_booking:false})});await second;
assert($('requestResult').textContent.includes('abcdef0123'),'second reference visible');

console.log('Booking restart and pending-response lifecycle checks passed');
})().catch(e=>{console.error(e);process.exitCode=1});
