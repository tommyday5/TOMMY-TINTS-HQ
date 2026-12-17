const {readFileSync}=require('node:fs');
const {join}=require('node:path');
const html=readFileSync(join(__dirname,'../static/customer-booking-preview.html'),'utf8');
(async()=>{

const assert=(ok,msg)=>{if(!ok)throw Error(msg)};
const take=(start,end)=>{const a=html.indexOf(start),b=html.indexOf(end,a);assert(a>=0&&b>a,'source anchors');return html.slice(a,b)};
const state=take('const requestRetryKeys = new Map();','const selections = new Set();');
const navigation=take('$("previous").onclick=', '$("next").onclick=');
const restart=take('$("restart").onclick=', 'const parts=new Intl.DateTimeFormat');
const submit=take('const contactInputs=', '</script><script id="holiday-2026-script">');
const run=new Function('fetch','crypto',`
const elements = new Map();
const $=id=>{if(!elements.has(id))elements.set(id,{value:'',textContent:'',className:'',checked:false,disabled:false,addEventListener(n,fn){this[n]=fn},removeAttribute(){},setAttribute(){},focus(){},checkValidity(){return true}});return elements.get(id)};
let step=4,service='Window Tinting',requestKind='booking',requestIntakeEnabled=true;
const selections=new Set(['Rear windows']);const list={querySelectorAll:()=>[]};const show=n=>step=n;
for(const [id,value] of Object.entries({customerName:'Synthetic guest',customerEmail:'test@example.invalid',customerPhone:'07700 900123',make:'Test',model:'Car',date:'2026-12-17',time:'11:00'}))$(id).value=value;
$('customerPrivacy').checked=true;
$('submitRequest').textContent='Send request for review';
`+state+navigation+restart+submit+`
return {$,getStep:()=>step,setScope:()=>{service='Window Tinting';step=4;selections.add('Rear windows')},size:()=>requestRetryKeys.size};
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
assert(!$('submitRequest').disabled&&!$('previous').disabled&&!$('customerNotes').disabled,'failure unlocks controls');
assert(env.size()===1,'retry identity retained');
const retry=$('submitRequest').click();assert(sent[1].retry_token===sent[0].retry_token,'same exact retry identity');
pending.shift().resolve({ok:true,json:async()=>({reference:'0123456789abcdef0123456789abcdef'})});await retry;
assert($('submitRequest').disabled&&$('previous').disabled&&!$('restart').disabled,'completed receipt locked except restart');
assert($('requestResult').textContent.includes('0123456789'),'reference visible');
$('previous').onclick();assert(env.getStep()===4,'previous cannot expose stale completed receipt');
$('restart').onclick();assert(env.getStep()===1&&!$('submitRequest').disabled&&!$('previous').disabled&&!$('customerNotes').disabled,'explicit restart opens new request');
assert($('requestResult').textContent===''&&$('requestResult').className===''&&$('submitRequest').textContent==='Send request for review','old reference and success label cleared');
env.setScope();const second=$('submitRequest').click();assert(sent[2].retry_token!==sent[1].retry_token,'new request has distinct identity');
pending.shift().resolve({ok:true,json:async()=>({reference:'abcdef0123456789abcdef0123456789'})});await second;
assert($('requestResult').textContent.includes('abcdef0123'),'second reference visible');

console.log('Booking restart and pending-response lifecycle checks passed');
})().catch(e=>{console.error(e);process.exitCode=1});
