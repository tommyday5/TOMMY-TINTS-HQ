const test = require('node:test');
const assert = require('node:assert/strict');
const {plan, stageEstimateText, historicalScopeNote} = require('../static/hq-bodywork-quote.js');
const estimate = values => plan(id => values[id] ?? '');
const base = {bqRepair:'2.25', bqLines:'1.15', bqMatch:'.75', bqPaint:'1.50', bqReserve:'.25'};

test('point estimate distinguishes pending stage evidence from explicit zero without changing entered hours', () => {
  const partial=estimate({bqScope:'panel',bqRepair:'2',bqPaint:'1.5',bqBlend:'3'});
  assert.equal(partial.total,3.5);
  assert.deepEqual(partial.pending,['Body-line reconstruction','Colour matching and spray-out','Extra time allowance']);
  assert.match(stageEstimateText(partial),/Partial entered-stage subtotal: 3.50 hours/);
  assert.match(stageEstimateText(partial),/Pending \(not reviewed as zero\): Body-line reconstruction/);
  assert.doesNotMatch(partial.customerScope,/Pending|Extra time allowance|Adjacent-panel blending included/);
  const reviewed=estimate({bqScope:'panel',bqRepair:'2',bqPaint:'1.5',bqLines:'0',bqMatch:'0.00',bqReserve:'0'});
  assert.equal(reviewed.total,partial.total);
  assert.deepEqual(reviewed.pending,[]);
  assert.equal(stageEstimateText(reviewed),'Reviewed stage total: 3.50 hours.');
  const check=estimate({bqScope:'check',...base,bqBlend:''});
  assert.deepEqual(check.pending,[]);
  assert.match(check.customerScope,/not included at this stage/);
  assert.throws(()=>estimate({bqScope:'blend',...base,bqPanels:'wing',bqBlend:''}),/blending time/);
});


test('totals active stages exactly and keeps stale blend fields out of panel-only work', () => {
  const result = estimate({...base, bqScope:'panel', bqBlend:'2.5', bqPanels:'rear quarter'});
  assert.equal(result.total, 5.9);
  assert.match(result.customerScope, /Body-line reconstruction/);
  assert.match(result.customerScope, /no adjacent panels/);
  assert.doesNotMatch(result.customerScope, /rear quarter/);
});

test('blend is only included with a named panel and explicit time', () => {
  assert.throws(() => estimate({...base, bqScope:'blend', bqBlend:'1'}), /adjacent panels/);
  assert.throws(() => estimate({...base, bqScope:'blend', bqPanels:'rear quarter'}), /blending time/);
  assert.throws(() => estimate({bqScope:'panel', bqReserve:'1'}), /work stage/);
  assert.throws(() => estimate({...base, bqLines:'-1', bqScope:'panel'}), /decimal places/);
  const result = estimate({...base, bqScope:'blend', bqPanels:'rear quarter', bqBlend:'1'});
  assert.equal(result.total, 6.9);
  assert.match(result.customerScope, /included: rear quarter/);
});

test('check-first scope explicitly requires approval and excludes the blend', () => {
  const result = estimate({...base, bqScope:'check', bqBlend:'1'});
  assert.equal(result.total, 5.9);
  assert.match(result.customerScope, /not included/);
  assert.match(result.customerScope, /extra scope and price before painting/);
});

const {photoKind, validatePhoto, previewDimensions, photoPrompt, mountPhotos} = require('../static/hq-bodywork-quote.js');
const jpeg = Uint8Array.from([255,216,255,0,0,0,0,0,0,0,0,0]);
const png = Uint8Array.from([137,80,78,71,13,10,26,10,0,0,0,0]);
const fixture = (bytes,type,size=bytes.length) => ({size,type,slice:()=>({arrayBuffer:async()=>bytes.buffer})});
test('photo intake rejects oversized, spoofed and unsupported files before decode', async () => {
  assert.equal(photoKind(jpeg), 'image/jpeg');
  assert.equal(photoKind(png), 'image/png');
  assert.equal(await validatePhoto(fixture(jpeg,'image/jpeg')), 'image/jpeg');
  await assert.rejects(validatePhoto(fixture(jpeg,'image/png')), /genuine/);
  await assert.rejects(validatePhoto(fixture(jpeg,'image/jpeg',11*1024*1024)), /10 MB/);
  await assert.rejects(validatePhoto(fixture(new Uint8Array(12),'image/jpeg')), /genuine/);
  assert.deepEqual(previewDimensions(4000,3000), [1600,1200]);
  assert.throws(()=>previewDimensions(100,100), /too small/);
  assert.throws(()=>previewDimensions(10000,10000), /too large/);
});
test('owner observations offer inspection prompts, not inferred scope or pricing', () => {
  assert.match(photoPrompt('scuff'), /close-up/);
  assert.match(photoPrompt('second'), /Do not include the second panel/);
  assert.match(photoPrompt('sensor'), /Inspect the obscured area in person/);
  assert.match(photoPrompt(''), /whole panel/);
});
test('local photo selection appends up to four, reports decode failure and clears pending previews', async () => {
  const ids = ['bqPhotoCamera','bqPhotoGallery','bqPhotoPreviews','bqPhotoStatus','bqPhotoObservation','bqPhotoPrompt','bqPhotoClear'];
  const elements = Object.fromEntries(ids.map(id=>[id,{value:'',children:[],events:{},
    addEventListener(name,fn){this.events[name]=fn;},
    appendChild(child){this.children.push(child);},
    replaceChildren(){this.children=[];}
  }]));
  const doc = {getElementById:id=>elements[id]};
  const events = {};
  const view = {addEventListener:(name,fn)=>{events[name]=fn;}};
  let release;
  mountPhotos(doc,view,async (_doc,_view,file)=>{
    if(file==='bad') throw Error('Image could not be decoded. Try a JPEG export of this photo.');
    if(file==='private') throw Error('customer-private-filename.jpg');
    if(file==='pending') return new Promise(resolve=>{release=resolve;});
    return file;
  });
  const gallery=elements.bqPhotoGallery, camera=elements.bqPhotoCamera, previews=elements.bqPhotoPreviews;
  gallery.files=['one','two','bad']; await gallery.events.change();
  assert.deepEqual(previews.children,['one','two']);
  assert.match(elements.bqPhotoStatus.textContent,/Photo 3 of this selection: Image could not be decoded.*JPEG export/);
  gallery.files=['private']; await gallery.events.change();
  assert.match(elements.bqPhotoStatus.textContent,/Photo 1 of this selection: Photo could not be reviewed/);
  assert.doesNotMatch(elements.bqPhotoStatus.textContent,/customer-private-filename/);
  assert.deepEqual(previews.children,['one','two']);
  camera.files=['three']; await camera.events.change();
  assert.equal(previews.children.length,3);
  gallery.files=['four','five']; await gallery.events.change();
  assert.equal(previews.children.length,3);
  gallery.files=['pending']; const pending=gallery.events.change();
  events.pagehide(); release('late'); await pending;
  assert.deepEqual(previews.children,[]);
  assert.match(elements.bqPhotoStatus.textContent,/cleared/);
});

test('original HEIC/HEIF receives a local JPEG fallback without accepting the format', async () => {
  const heic = Uint8Array.from([0,0,0,24,102,116,121,112,104,101,105,99]);
  assert.equal(photoKind(heic), null);
  for (const type of ['image/heic','image/heif','','application/octet-stream']) {
    await assert.rejects(validatePhoto(fixture(heic,type)), /HEIC\/HEIF.*JPEG export.*no camera setting change/);
  }
  await assert.rejects(validatePhoto(fixture(new Uint8Array(12),'image/heic')), /JPEG export/);
  assert.equal(await validatePhoto(fixture(jpeg,'image/jpeg')), 'image/jpeg');
  await assert.rejects(validatePhoto(fixture(jpeg,'image/heic')), /genuine/);
});

const {rangePlan, mountRange} = require('../static/hq-bodywork-quote.js');
const bounds = values => rangePlan(id => values[id] ?? '');
const rangeFixture = {bqScope:'panel',bqRepair:'1.25',bqRepairLow:'1',bqRepairHigh:'1.50',
  bqPaint:'2',bqPaintLow:'1.75',bqPaintHigh:'2.25'};
test('optional stage ranges use exact hundredths and never change reviewed hours or customer scope', () => {
  assert.equal(bounds({bqScope:'panel',bqRepair:'1'}),null);
  const original=estimate(rangeFixture);
  const result=bounds({...rangeFixture,bqBlendLow:'10',bqBlendHigh:'20'});
  assert.equal(result.low,2.75);
  assert.equal(result.high,3.75);
  assert.deepEqual(result.unreviewed,[]);
  assert.deepEqual(estimate(rangeFixture),original);
  assert.equal(original.total,3.25);
  assert.doesNotMatch(original.customerScope,/range|minimum|maximum/);
});
test('range withholds incomplete, inverted, excessive and unscoped bounds', () => {
  assert.throws(()=>bounds({...rangeFixture,bqRepairLow:''}),/both bounds/);
  assert.throws(()=>bounds({...rangeFixture,bqMatch:'.5'}),/both bounds/);
  assert.throws(()=>bounds({...rangeFixture,bqPaintLow:'3'}),/exceeds maximum/);
  assert.throws(()=>bounds({...rangeFixture,bqPaintHigh:'500'}),/exceeds 500/);
  assert.throws(()=>bounds({...rangeFixture,bqPaintHigh:'2.555'}),/decimal places/);
  assert.throws(()=>bounds({...rangeFixture,bqScope:''}),/paint scope/);
  assert.throws(()=>bounds({bqScope:'panel',bqReserveLow:'0',bqReserveHigh:'1'}),/work stage/);
});
test('range excludes unchecked blend, needs named approved scope inputs, and flags unreviewed stages', () => {
  const blend={...rangeFixture,bqBlendLow:'.5',bqBlendHigh:'1.25',bqBlend:'1'};
  assert.equal(bounds({...blend,bqScope:'check'}).high,3.75);
  assert.throws(()=>bounds({...blend,bqScope:'blend'}),/adjacent panels/);
  assert.throws(()=>bounds({...blend,bqScope:'blend',bqPanels:'wing',bqBlendLow:'0'}),/positive minimum/);
  assert.equal(bounds({...blend,bqScope:'blend',bqPanels:'wing'}).high,5);
  assert.deepEqual(bounds({...rangeFixture,bqRepair:'2',bqPaint:''}).unreviewed,
    ['Panel repair and preparation','Refinish and finishing']);
  assert.deepEqual(bounds({...rangeFixture,bqLines:'0',bqLinesLow:'0',bqLinesHigh:'0'}).unreviewed,[]);
});
test('range input changes update only private preview, not existing stage or quote values', () => {
  const ids=['bqRepair','bqLines','bqMatch','bqPaint','bqBlend','bqReserve'];
  const all=[...ids.flatMap(id=>[id,id+'Low',id+'High']),'bqScope','bqPanels','bqRangeStatus','bqRangeBlend','hours'];
  const elements=Object.fromEntries(all.map(id=>[id,{value:rangeFixture[id]??'',events:{},
    addEventListener(name,fn){this.events[name]=fn;}}]));
  elements.hours.value='9';
  mountRange({getElementById:id=>elements[id]});
  assert.match(elements.bqRangeStatus.textContent,/2.75–3.75 active hours/);
  assert.equal(elements.bqRangeBlend.hidden,true);
  elements.bqRepairHigh.value='2'; elements.bqRepairHigh.events.input();
  assert.match(elements.bqRangeStatus.textContent,/2.75–4.25 active hours/);
  assert.equal(elements.bqRepair.value,'1.25');
  assert.equal(elements.hours.value,'9');
  elements.bqPaintLow.value=''; elements.bqPaintLow.events.change();
  assert.match(elements.bqRangeStatus.textContent,/both bounds/);
  assert.equal(elements.hours.value,'9');
});


test('whole selected-scope coverage requires explicit bounds including reviewed unused stages', () => {
  const partial=bounds(rangeFixture);
  assert.equal(partial.complete,false);
  assert.deepEqual(partial.pending,['Body-line reconstruction','Colour matching and spray-out','Extra time allowance']);
  const complete={...rangeFixture,bqLinesLow:'0',bqLinesHigh:'0',bqMatchLow:'0',bqMatchHigh:'0',bqReserveLow:'0',bqReserveHigh:'0'};
  assert.equal(bounds(complete).complete,true);
  assert.deepEqual(bounds(complete).pending,[]);
  assert.equal(bounds({...complete,bqScope:'check'}).scope,'check');
  assert.equal(bounds({...complete,bqReserveLow:'',bqReserveHigh:''}).complete,false);
});

test('service-only history never supplies scope-matched stage estimates', () => {
  assert.match(historicalScopeNote('panel'), /panel-only scope.*not verified/);
  assert.match(historicalScopeNote('blend'), /not verified for blended work/);
  assert.match(historicalScopeNote('check'), /undecided/);
  for (const scope of ['panel','blend','check']) {
    const input={...base,bqScope:scope,bqPanels:'wing',bqBlend:'1'};
    const original=estimate(input);
    // Broad Paint/Repair history is not passed into or applied to stage fields.
    historicalScopeNote(scope);
    assert.deepEqual(estimate(input),original);
    assert.match(historicalScopeNote(scope), /no like-for-like/i);
  }
  assert.match(photoPrompt('framing'), /wider daylight photo.*adjacent panels/);
  assert.match(photoPrompt('framing'), /do not add blend hours or price/);
});

const {optionalTradeBlend, mountTradeBlend} = require('../static/hq-bodywork-quote.js');
const optionFixture={tier:'trade',bqScope:'panel',bqOptionEnabled:'yes',quoted:'350.10',
  bqOptionPrice:'120.25',bqOptionPanels:'front door',bqOptionBasis:'inclusive',bqOptionChoice:'pending'};
const option=values=>optionalTradeBlend(id=>values[id]??'');
test('trade blend option uses reviewed selling amounts, exact pence and explicit shared VAT basis',()=>{
  const result=option(optionFixture);
  assert.equal(result.total,47035);
  assert.match(result.text,/Panel-only £350.10.*\+£120.25.*£470.35 \(VAT-inclusive\)/);
  assert.match(result.text,/not authorised/);
  assert.match(option({...optionFixture,bqOptionChoice:'declined'}).text,/owner reports customer declined/);
  assert.match(option({...optionFixture,bqOptionChoice:'requested'}).text,/reprice and approve revised scope/);
  assert.equal(option({...optionFixture,tier:'retail'}),null);
  assert.equal(option({...optionFixture,bqScope:'blend'}),null);
  assert.equal(option({...optionFixture,bqOptionEnabled:''}),null);
  for(const [key,value] of [['quoted',''],['bqOptionPrice',''],['bqOptionPrice','0'],
    ['bqOptionPrice','1.001'],['bqOptionPrice','-5'],['bqOptionBasis',''],['bqOptionBasis','toString'],
    ['bqOptionPanels',''],['bqOptionChoice','unknown']]) {
    assert.throws(()=>option({...optionFixture,[key]:value}));
  }
  const original=estimate({...base,bqScope:'panel'});
  assert.deepEqual(estimate({...base,bqScope:'panel',...optionFixture}),original);
});
test('optional blend handoff requires exact reviewed inputs; draft never adds time or selling price',()=>{
  const ids=[...Object.keys(optionFixture),'bqTradeOption','bqOptionReviewed','bqOptionFields','bqOptionStatus','hours','quoteMaterials'];
  const elements=Object.fromEntries(ids.map(id=>[id,{value:optionFixture[id]??'',checked:false,events:{},
    addEventListener(name,fn){this.events[name]=fn;}}]));
  const events={}, viewEvents={};
  const doc={getElementById:id=>elements[id],addEventListener:(n,f)=>{events[n]=f;},
    defaultView:{addEventListener:(n,f)=>{viewEvents[n]=f;}}};
  const review=elements.bqOptionReviewed, enabled=elements.bqOptionEnabled;
  enabled.checked=true; elements.hours.value='5';elements.quoteMaterials.value='40';
  const controller=mountTradeBlend(doc);
  assert.throws(()=>controller.draftNote(),/Review the optional blend/);
  review.checked=true; review.events.change();
  assert.match(controller.draftNote(),/Private trade option review.*£470.35/);
  assert.equal(elements.hours.value,'5');
  assert.equal(elements.quoted.value,'350.10');
  assert.equal(elements.quoteMaterials.value,'40');
  elements.quoted.value='351.10';
  assert.throws(()=>controller.draftNote(),/Review the optional blend/);
  review.checked=true; review.events.change();
  assert.match(controller.draftNote(),/£471.35/);
  doc.hidden=true; events.visibilitychange();
  assert.throws(()=>controller.draftNote(),/Review the optional blend/);
  review.checked=true; review.events.change();
  elements.bqOptionChoice.value='requested';elements.bqOptionChoice.events.change();
  assert.equal(review.checked,false);
  assert.throws(()=>controller.draftNote(),/Review the optional blend/);
  elements.tier.value='retail';elements.tier.events.change();
  assert.equal(enabled.checked,false);
  assert.equal(controller.draftNote(),'');
});

test('a changed offer cannot carry the previous reported customer choice into a new review',()=>{
  const ids=[...Object.keys(optionFixture),'bqTradeOption','bqOptionReviewed','bqOptionFields','bqOptionStatus','hours','quoteMaterials','calculator','service','workDescription'];
  const elements=Object.fromEntries(ids.map(id=>[id,{value:optionFixture[id]??'',checked:false,events:{},
    addEventListener(name,fn){this.events[name]=fn;}}]));
  let onMutation, hidden=false;
  elements.calculator.classList={contains:()=>hidden};
  const doc={getElementById:id=>elements[id],addEventListener(){},defaultView:{
    addEventListener(){},MutationObserver:class{constructor(fn){onMutation=fn;} observe(){}}
  }};
  const review=elements.bqOptionReviewed, choice=elements.bqOptionChoice;
  elements.bqOptionEnabled.checked=true; elements.hours.value='5';elements.quoteMaterials.value='40';
  const controller=mountTradeBlend(doc);
  const accept=()=>{review.checked=true;review.events.change();};
  for (const [id,value] of [['quoted','351.10'],['bqOptionPrice','125.25'],['bqOptionPanels','rear quarter'],
    ['bqOptionBasis','exclusive'],['workDescription','Different repair'],['service','Different service'],['bqScope','check']]) {
    choice.value='requested';choice.events.change();accept();
    assert.match(controller.draftNote(),/owner reports customer requested/);
    elements[id].value=value;elements[id].events.change();
    assert.equal(choice.value,'pending');
    assert.equal(review.checked,false);
    assert.match(elements.bqOptionStatus.textContent,/Offer changed/);
    assert.throws(()=>controller.draftNote(),/Review the optional blend/);
    accept();assert.match(controller.draftNote(),/not yet decided/);
  }
  choice.value='declined';choice.events.change();accept();
  elements.quoted.value='360'; // Calculator updates need not emit an event.
  accept();
  assert.equal(choice.value,'pending');
  assert.equal(review.checked,false);
  assert.throws(()=>controller.draftNote(),/Review the optional blend/);
  accept();assert.match(controller.draftNote(),/not yet decided/);
  hidden=true;onMutation();hidden=false;onMutation();
  assert.throws(()=>controller.draftNote(),/Review the optional blend/);
  assert.equal(elements.hours.value,'5');
  assert.equal(elements.quoteMaterials.value,'40');
  assert.equal(elements.quoted.value,'360');
});

test('photo observation is a reviewed private text-only draft note, never stage or price input', async () => {
  const ids=['bqPhotoCamera','bqPhotoGallery','bqPhotoPreviews','bqPhotoStatus','bqPhotoObservation','bqPhotoPrompt','bqPhotoClear','bqPhotoCarry','bqScope','bqPanels','service','workDescription','bqRepair','quoted'];
  const el=Object.fromEntries(ids.map(id=>[id,{value:'',checked:false,children:[],events:{},
    addEventListener(name,fn){this.events[name]=fn;},
    appendChild(child){this.children.push(child);},replaceChildren(){this.children=[];}
  }]));
  const events={};
  let finish;
  const controller=mountPhotos({getElementById:id=>el[id]}, {addEventListener:(name,fn)=>{events[name]=fn;}},
    async (_doc,_view,file)=>file==='pending' ? new Promise(resolve=>{finish=resolve;}) : file);
  el.bqScope.value='panel';el.bqRepair.value='2';el.quoted.value='350';
  const observation=el.bqPhotoObservation, carry=el.bqPhotoCarry, gallery=el.bqPhotoGallery;
  observation.value='scuff';observation.events.change();
  assert.equal(carry.disabled,true);
  assert.equal(controller.draftNote(),'');
  gallery.files=['synthetic-private-filename'];await gallery.events.change();
  assert.equal(carry.disabled,false);
  assert.equal(controller.draftNote(),'');
  carry.checked=true;carry.events.change();
  assert.match(controller.draftNote(),/Private owner photo observation.*not AI.*Visible surface scuff.*close-up/);
  assert.doesNotMatch(controller.draftNote(),/synthetic-private-filename/);
  // Owner can refine labour without losing the reviewed observation.
  el.bqRepair.value='2.25';
  assert.match(controller.draftNote(),/Visible surface scuff/);
  el.bqScope.value='blend';el.bqScope.events.change();
  assert.equal(carry.checked,false);
  assert.equal(controller.draftNote(),'');
  assert.match(el.bqPhotoStatus.textContent,/Repair context changed/);
  assert.equal(el.bqPhotoPreviews.children.length,1);
  el.bqScope.value='panel';el.bqScope.events.change();
  assert.equal(controller.draftNote(),'');
  carry.checked=true;carry.events.change();
  assert.match(controller.draftNote(),/Visible surface scuff/);
  el.bqScope.value='blend'; // silent edit before composing the actual handoff
  assert.equal(controller.draftNote(),'');
  assert.equal(carry.checked,false);
  el.bqScope.value='panel';el.bqScope.events.change();
  el.bqRepair.value='2';
  for (const id of ['service','bqPanels','workDescription']) {
    carry.checked=true;carry.events.change();
    assert.match(controller.draftNote(),/Visible surface scuff/);
    el[id].value='synthetic revised context';el[id].events.input();
    assert.equal(controller.draftNote(),'');
    assert.equal(carry.checked,false);
    assert.equal(el.bqPhotoPreviews.children.length,1);
  }
  observation.value='framing';observation.events.change();
  assert.equal(carry.checked,false);
  assert.equal(controller.draftNote(),'');
  carry.checked=true;carry.events.change();
  assert.match(controller.draftNote(),/wider daylight photo/);
  gallery.files=['pending'];const pending=gallery.events.change();
  assert.equal(carry.checked,false);
  assert.equal(carry.disabled,true);
  assert.equal(controller.draftNote(),'');
  events.pagehide();finish('late');await pending;
  assert.equal(carry.disabled,true);
  assert.equal(controller.draftNote(),'');
  assert.equal(el.bqScope.value,'panel');
  assert.equal(el.bqRepair.value,'2');
  assert.equal(el.quoted.value,'350');
});


test('clearing an in-flight photo review permits replacement and old completion cannot unlock it', async () => {
  const ids=['bqPhotoCamera','bqPhotoGallery','bqPhotoPreviews','bqPhotoStatus','bqPhotoObservation','bqPhotoPrompt','bqPhotoClear','bqPhotoCarry'];
  const el=Object.fromEntries(ids.map(id=>[id,{value:'',checked:false,children:[],events:{},
    addEventListener(name,fn){this.events[name]=fn;},
    appendChild(child){this.children.push(child);},replaceChildren(){this.children=[];}
  }]));
  const events={}, pending={};
  const controller=mountPhotos({getElementById:id=>el[id]}, {addEventListener:(name,fn)=>{events[name]=fn;}},
    async (_doc,_view,file,signal)=>new Promise(resolve=>{pending[file]={resolve,signal};}));
  const gallery=el.bqPhotoGallery, observation=el.bqPhotoObservation, carry=el.bqPhotoCarry;
  gallery.files=['old']; const old=gallery.events.change();
  el.bqPhotoClear.events.click();
  assert.equal(pending.old.signal.aborted,true);
  gallery.files=['new']; const next=gallery.events.change();
  assert.equal(pending.new.signal.aborted,false);
  observation.value='scuff'; observation.events.change();
  pending.old.resolve('old preview'); await old;
  assert.deepEqual(el.bqPhotoPreviews.children,[]);
  assert.equal(carry.disabled,true);
  carry.checked=true;carry.events.change();
  assert.equal(controller.draftNote(),'');
  gallery.files=['third']; await gallery.events.change();
  assert.equal(pending.third,undefined);
  pending.new.resolve('new preview'); await next;
  assert.deepEqual(el.bqPhotoPreviews.children,['new preview']);
  assert.equal(carry.disabled,false);
  carry.checked=true;carry.events.change();
  assert.match(controller.draftNote(),/Visible surface scuff/);
  events.pageshow({persisted:false});
  assert.deepEqual(el.bqPhotoPreviews.children,['new preview']);
  events.pageshow({persisted:true});
  assert.deepEqual(el.bqPhotoPreviews.children,[]);
  assert.equal(controller.draftNote(),'');
});

test('clearing actual local decode revokes its object URL and detaches image source', async () => {
  const ids=['bqPhotoCamera','bqPhotoGallery','bqPhotoPreviews','bqPhotoStatus','bqPhotoObservation','bqPhotoPrompt','bqPhotoClear','bqPhotoCarry'];
  const el=Object.fromEntries(ids.map(id=>[id,{value:'',checked:false,children:[],events:{},
    addEventListener(name,fn){this.events[name]=fn;},
    appendChild(child){this.children.push(child);},replaceChildren(){this.children=[];}
  }]));
  let started, img;
  const decoding=new Promise(resolve=>{started=resolve;});
  const revoked=[];
  const view={addEventListener(){}, Blob:globalThis.Blob,
    URL:{createObjectURL:()=> 'blob:synthetic-local',revokeObjectURL:url=>revoked.push(url)},
    Image:class {
      constructor(){img=this;}
      set src(value){this.source=value;started();}
      removeAttribute(name){assert.equal(name,'src');this.source=null;}
    }};
  mountPhotos({getElementById:id=>el[id]},view);
  const gallery=el.bqPhotoGallery;
  gallery.files=[fixture(jpeg,'image/jpeg')];
  const review=gallery.events.change();
  await decoding;
  el.bqPhotoClear.events.click();
  await review;
  assert.deepEqual(revoked,['blob:synthetic-local']);
  assert.equal(img.source,null);
  assert.equal(img.onload,null);
  assert.equal(img.onerror,null);
  assert.deepEqual(el.bqPhotoPreviews.children,[]);
  assert.match(el.bqPhotoStatus.textContent,/cleared/);
});


test('complete owner bounds suggest editable midpoints only for blank applicable stages', () => {
  const {rangePointSuggestions} = require('../static/hq-bodywork-quote.js');
  const fixture={...rangeFixture,bqLines:'0',bqLinesLow:'0',bqLinesHigh:'0',
    bqMatchLow:'.50',bqMatchHigh:'.51',bqReserveLow:'0',bqReserveHigh:'0',
    bqBlend:'8',bqBlendLow:'7',bqBlendHigh:'9'};
  const suggest=values=>rangePointSuggestions(id=>values[id]??'');
  assert.deepEqual(suggest(fixture).map(({id,value})=>[id,value]),[['bqMatch','0.51'],['bqReserve','0.00']]);
  assert.deepEqual(suggest({...fixture,bqScope:'check'}),suggest(fixture));
  assert.throws(()=>suggest({...fixture,bqReserveLow:'',bqReserveHigh:''}),/every applicable stage/);
  assert.throws(()=>suggest({...fixture,bqRepair:'2'}),/outside their bounds/);
  assert.throws(()=>suggest({...fixture,bqScope:'blend',bqPanels:''}),/adjacent panels/);
  assert.deepEqual(suggest({...fixture,bqScope:'blend',bqPanels:'wing',bqBlend:''}).map(x=>[x.id,x.value]),
    [['bqMatch','0.51'],['bqBlend','8.00'],['bqReserve','0.00']]);
  assert.equal(fixture.bqMatch,undefined);
});

test('explicit midpoint fill rechecks current bounds, preserves overrides and leaves quote fields alone', () => {
  const ids=['bqRepair','bqLines','bqMatch','bqPaint','bqBlend','bqReserve'];
  const all=[...ids.flatMap(id=>[id,id+'Low',id+'High']),'bqScope','bqPanels','bqRangeStatus',
    'bqRangeBlend','bqRangeFill','bqRangeFillStatus','hours','tier','quoteMaterials','quoted'];
  const elements=Object.fromEntries(all.map(id=>[id,{value:rangeFixture[id]??'',events:{},
    addEventListener(name,fn){this.events[name]=fn;},
    dispatchEvent(event){return this.events[event.type]?.(event);}
  }]));
  const set=(id,value)=>{elements[id].value=value;};
  for(const [id,value] of Object.entries({bqLinesLow:'0',bqLinesHigh:'0',bqLines:'0',
    bqMatchLow:'.25',bqMatchHigh:'.75',bqReserveLow:'0',bqReserveHigh:'0',
    bqBlend:'9',hours:'8',tier:'trade',quoteMaterials:'38.51',quoted:'350'}))set(id,value);
  mountRange({getElementById:id=>elements[id]});
  const fill=elements.bqRangeFill;
  assert.equal(fill.disabled,false);
  assert.match(elements.bqRangeFillStatus.textContent,/Colour matching and spray-out 0.50h/);
  assert.equal(elements.bqMatch.value,'');
  set('bqReserveHigh',''); // no input event: action must validate again
  fill.events.click();
  assert.equal(elements.bqMatch.value,'');
  assert.equal(elements.bqReserve.value,'');
  set('bqReserveHigh','0');
  fill.events.click();
  assert.equal(elements.bqMatch.value,'0.50');
  assert.equal(elements.bqReserve.value,'0.00');
  assert.equal(elements.bqRepair.value,'1.25');
  assert.equal(elements.bqLines.value,'0');
  assert.equal(elements.bqPaint.value,'2');
  assert.equal(elements.bqBlend.value,'9');
  assert.equal(elements.bqScope.value,'panel');
  assert.equal(elements.hours.value,'8');
  assert.equal(elements.tier.value,'trade');
  assert.equal(elements.quoteMaterials.value,'38.51');
  assert.equal(elements.quoted.value,'350');
  assert.equal(fill.disabled,true);
  set('bqMatch','0.60');elements.bqMatch.events.input();
  fill.events.click();
  assert.equal(elements.bqMatch.value,'0.60');
  assert.equal(estimate(Object.fromEntries(all.map(id=>[id,elements[id].value]))).total,3.85);
});


test('private draft range evidence retains the earlier midpoint separately from chosen hours', () => {
  const ids=['bqRepair','bqLines','bqMatch','bqPaint','bqBlend','bqReserve'];
  const all=[...ids.flatMap(id=>[id,id+'Low',id+'High']),'bqScope','bqPanels','bqRangeStatus',
    'bqRangeBlend','bqRangeFill','bqRangeFillStatus','service','tier','workDescription','hours','quoted','quoteMaterials'];
  const values={bqScope:'panel',bqRepairLow:'4',bqRepairHigh:'5',
    bqLines:'0',bqMatch:'0',bqPaint:'0',bqReserve:'0',
    bqLinesLow:'0',bqLinesHigh:'0',bqMatchLow:'0',bqMatchHigh:'0',
    bqPaintLow:'0',bqPaintHigh:'0',bqReserveLow:'0',bqReserveHigh:'0',
    bqBlend:'8',bqBlendLow:'7',bqBlendHigh:'9',service:'Door Repair & Paint',
    tier:'trade',workDescription:'Panel-only repair',hours:'6',quoted:'350',quoteMaterials:'30'};
  const el=Object.fromEntries(all.map(id=>[id,{value:values[id]??'',events:{},
    addEventListener(name,fn){this.events[name]=fn;},
    dispatchEvent(event){return this.events[event.type]?.(event);}
  }]));
  const ctl=mountRange({getElementById:id=>el[id]});
  assert.doesNotMatch(ctl.draftNote(),/earlier midpoint/i);
  el.bqRangeFill.events.click();
  assert.equal(el.bqRepair.value,'4.50');
  el.bqRepair.value='4.75';el.bqRepair.events.input();
  const note=ctl.draftNote();
  assert.match(note,/planning bounds \(panel\): 4.00–5.00h/);
  assert.match(note,/Panel repair and preparation: 4.00–5.00h \(earlier midpoint 4.50h\); chosen 4.75h/);
  assert.match(note,/Body-line reconstruction: 0.00–0.00h; chosen 0.00h/);
  assert.match(note,/not recommendations or approved hours/);
  assert.doesNotMatch(note,/Adjacent-panel blending/);
  assert.equal(el.hours.value,'6');assert.equal(el.quoted.value,'350');assert.equal(el.quoteMaterials.value,'30');
  el.bqRepairHigh.value='6';el.bqRepairHigh.events.input();
  el.bqRepairHigh.value='5';el.bqRepairHigh.events.input();
  assert.match(ctl.draftNote(),/origin invalidated/);
  assert.doesNotMatch(ctl.draftNote(),/earlier midpoint 4.50h/);
  el.bqRepair.value='';el.bqRepair.events.input();
  el.bqRangeFill.events.click();
  assert.match(ctl.draftNote(),/earlier midpoint 4.50h/);
  el.bqScope.value='check'; // silent context change must also invalidate on handoff
  assert.match(ctl.draftNote(),/origin invalidated/);
  assert.doesNotMatch(ctl.draftNote(),/earlier midpoint 4.50h/);
  el.bqScope.value='panel';el.bqScope.events.input();
  el.bqRepair.value='';el.bqRepair.events.input();
  el.bqRangeFill.events.click();
  assert.match(ctl.draftNote(),/earlier midpoint 4.50h/);
  assert.match(ctl.draftNote(),/Older midpoint origin invalidated.*only the newly filled stages/);
  assert.doesNotMatch(ctl.draftNote(),/current hours are not attributed/);
  el.workDescription.value='Different panel repair';el.workDescription.events.input();
  el.workDescription.value='Panel-only repair';el.workDescription.events.change();
  assert.match(ctl.draftNote(),/origin invalidated/);
  assert.doesNotMatch(ctl.draftNote(),/earlier midpoint 4.50h/);
  assert.match(ctl.draftNote(),/chosen 4.50h/);
  el.bqRepair.value='';el.bqRepair.events.input();
  el.bqRangeFill.events.click();
  el.workDescription.value='Revised repair description'; // silent change on handoff
  assert.match(ctl.draftNote(),/origin invalidated/);
  assert.doesNotMatch(ctl.draftNote(),/earlier midpoint 4.50h/);
  assert.equal(el.hours.value,'6');assert.equal(el.quoted.value,'350');assert.equal(el.quoteMaterials.value,'30');

});


test('stalled local image decode times out, cleans up and permits a replacement without carrying stale observations', async () => {
  const ids=['bqPhotoCamera','bqPhotoGallery','bqPhotoPreviews','bqPhotoStatus','bqPhotoObservation','bqPhotoPrompt','bqPhotoClear','bqPhotoCarry','bqScope','bqRepair','quoted'];
  const el=Object.fromEntries(ids.map(id=>[id,{value:'',checked:false,children:[],events:{},
    addEventListener(name,fn){this.events[name]=fn;},
    appendChild(child){this.children.push(child);},replaceChildren(){this.children=[];}
  }]));
  el.bqScope.value='panel'; el.bqRepair.value='4.75'; el.quoted.value='350';
  const revoked=[], cancelled=[], timers=new Map(), images=[];
  let notify, next=0;
  const view={addEventListener(){},Blob:globalThis.Blob,
    setTimeout(fn,ms){assert.equal(ms,15000);const id=++next;timers.set(id,fn);return id;},
    clearTimeout(id){cancelled.push(id);timers.delete(id);},
    URL:{createObjectURL:()=> 'blob:synthetic-'+(images.length+1),revokeObjectURL:url=>revoked.push(url)},
    Image:class {
      constructor(){images.push(this);this.naturalWidth=800;this.naturalHeight=600;}
      set src(value){this.source=value;notify();}
      removeAttribute(name){assert.equal(name,'src');this.source=null;}
    }};
  const controller=mountPhotos({getElementById:id=>el[id],createElement:()=>({
    style:{},setAttribute(){},getContext:()=>({drawImage(){}})})},view);
  const gallery=el.bqPhotoGallery, observation=el.bqPhotoObservation, carry=el.bqPhotoCarry;
  observation.value='scuff'; observation.events.change();
  let started=new Promise(resolve=>{notify=resolve;});
  gallery.files=[fixture(jpeg,'image/jpeg')]; const first=gallery.events.change();
  await started;
  const lateLoad=images[0].onload;
  assert.equal(carry.disabled,true);
  timers.get(1)();
  await first;
  assert.match(el.bqPhotoStatus.textContent,/Photo 1.*timed out.*JPEG export/);
  assert.equal(images[0].source,null);
  assert.equal(images[0].onload,null);
  assert.equal(controller.draftNote(),'');
  assert.deepEqual(revoked,['blob:synthetic-1']);
  assert.deepEqual(cancelled,[1]);
  started=new Promise(resolve=>{notify=resolve;});
  gallery.files=[fixture(jpeg,'image/jpeg')];const second=gallery.events.change();
  await started;
  lateLoad();
  assert.equal(carry.disabled,true);
  assert.equal(el.bqPhotoPreviews.children.length,0);
  images[1].onload(); await second;
  assert.equal(el.bqPhotoPreviews.children.length,1);
  assert.equal(carry.disabled,false);
  assert.equal(carry.checked,false);
  assert.equal(controller.draftNote(),'');
  carry.checked=true;carry.events.change();assert.match(controller.draftNote(),/Visible surface scuff/);
  assert.deepEqual(revoked,['blob:synthetic-1','blob:synthetic-2']);
  assert.deepEqual(cancelled,[1,2]);
  assert.equal(timers.size,0);
  assert.equal(el.bqScope.value,'panel');
  assert.equal(el.bqRepair.value,'4.75');
  assert.equal(el.quoted.value,'350');
});


test('owner-entered offer handoff is opt-in private text, invalidated by changed inputs or leaving', () => {
  const {mountOwnerOffer}=require('../static/hq-bodywork-quote.js');
  const ids=['bqCarryOffer','bqCarryOfferStatus','quoted','tier','service','bqScope','bqRepair','hours','quoteMaterials'];
  const el=Object.fromEntries(ids.map(id=>[id,{value:'',checked:false,events:{},
    addEventListener(name,fn){this.events[name]=fn;}}]));
  const events={},docEvents={};
  const doc={getElementById:id=>el[id],addEventListener:(name,fn)=>{docEvents[name]=fn;},
    defaultView:{addEventListener:(name,fn)=>{events[name]=fn;}}};
  Object.assign(el.quoted,{value:'350'});
  el.tier.value='trade';el.bqScope.value='panel';el.bqRepair.value='4.75';
  el.hours.value='4.75';el.quoteMaterials.value='34.51';
  const ctl=mountOwnerOffer(doc),review=el.bqCarryOffer;
  assert.equal(ctl.draftNote(),'');
  assert.match(el.bqCarryOfferStatus.textContent,/£350.00/);
  review.checked=true;review.events.change();
  assert.match(ctl.draftNote(),/Private owner-entered proposed selling amount: £350.00.*VAT basis not recorded.*Not saved as a price or approved/);
  el.bqRepair.value='5';el.bqRepair.events.input();
  assert.equal(review.checked,false);assert.equal(ctl.draftNote(),'');
  assert.equal(el.quoted.value,'350');assert.equal(el.hours.value,'4.75');
  assert.equal(el.quoteMaterials.value,'34.51');assert.equal(el.bqScope.value,'panel');
  review.checked=true;review.events.change();
  el.quoted.value='360'; // silent context change before handoff
  assert.equal(ctl.draftNote(),'');assert.equal(review.checked,false);
  review.checked=true;review.events.change();
  assert.match(ctl.draftNote(),/£360.00/);
  doc.hidden=true;docEvents.visibilitychange();
  assert.equal(ctl.draftNote(),'');
  review.checked=true;review.events.change();events.pagehide();
  assert.equal(ctl.draftNote(),'');
  for(const value of ['','0','-1','1.234','1e3','1000000']){
    el.quoted.value=value;el.quoted.events.input();
    assert.equal(review.disabled,true);assert.equal(ctl.draftNote(),'');
  }
});


test('private note preview uses the actual draft submit composer, never saves and rechecks the budget', () => {
  const {mount}=require('../static/hq-bodywork-quote.js');
  const stages=['bqRepair','bqLines','bqMatch','bqPaint','bqBlend','bqReserve'];
  const ids=[...stages.flatMap(id=>[id,id+'Low',id+'High']),
    'bodyworkQuote','bqScope','bqPanels','bqBlendFields','bqEstimate','bqCustomerScope',
    'bqApply','bqOpenDraft','service','bqHistory','bqReference','hours','quoteUseJobFigures',
    'bqFeedback','bqDraft','bqDraftTier','bqDraftNotes','tier','workDescription',
    'bqRangeStatus','bqRangeBlend','bqRangeFill','bqRangeFillStatus',
    'bqPreviewDraft','bqDraftPreview','bqDraftPreviewStatus',
    'bqCarryOffer','bqCarryOfferStatus','quoted','quoteMaterials','bqMatchCards','bqMatchTimeLimit'];
  const listen=function(name,fn){(this.events[name]??=[]).push(fn);};
  const fire=(target,name,event={})=>{for(const fn of target.events[name]??[])fn(event);};
  const el=Object.fromEntries(ids.map(id=>[id,{value:'',checked:false,events:{},addEventListener:listen,
    dispatchEvent(event){fire(this,event.type,event);}}]));
  const view={events:{},addEventListener:listen};
  const doc={events:{},addEventListener:listen,getElementById:id=>el[id],defaultView:view};
  const set=(id,value)=>{el[id].value=value;fire(el[id],'input');fire(doc,'input');};
  const submit=()=>{let blocked=false;fire(el.bqDraft,'submit',{preventDefault(){blocked=true;}});return blocked;};
  Object.assign(el.bqScope,{value:'panel'});
  el.bqRepair.value='2';el.bqPaint.value='1.5';el.tier.value='trade';
  el.hours.value='7';el.quoted.value='350';el.quoteMaterials.value='34.51';
  mount(doc,()=>{throw Error('No remote fetch expected');});
  fire(el.bqPreviewDraft,'click');
  const first=el.bqDraftPreview.value;
  assert.match(first,/Partial entered-stage subtotal: 3.50 hours/);
  assert.match(first,/Pending \(not reviewed as zero\)/);
  assert.match(first,/Quick Quote hours field: 7.00h; entered-stage subtotal: 3.50h/);
  assert.match(el.bqEstimate.textContent,/Different figures; pricing basis not verified/);
  assert.doesNotMatch(el.bqCustomerScope.value,/Quick Quote hours field/);
  assert.match(el.bqDraftPreviewStatus.textContent,new RegExp(Array.from(first).length+' / 1500'));
  assert.equal(el.bqDraftNotes.value,'');assert.equal(el.bqDraftTier.value,'');
  assert.equal(submit(),false);assert.equal(el.bqDraftNotes.value,first);
  assert.equal(el.bqDraftTier.value,'trade');
  set('bqMatch','.50'); el.bqMatchTimeLimit.checked=true;
  fire(el.bqMatchTimeLimit,'change'); fire(doc,'change');
  fire(el.bqPreviewDraft,'click');
  assert.match(el.bqDraftPreview.value,/30 minutes of active matching\./);
  assert.equal(submit(),false);
  assert.match(el.bqDraftNotes.value,/that time limit is reached/);
  assert.equal(el.quoted.value,'350');
  el.bqMatchTimeLimit.checked=false;
  fire(el.bqMatchTimeLimit,'change'); fire(doc,'change');
  assert.equal(el.bqDraftPreview.hidden,true);
  assert.equal(submit(),false);
  assert.doesNotMatch(el.bqDraftNotes.value,/that time limit is reached/);
  set('bqMatch','');
  fire(el.bqApply,'click');
  assert.equal(el.hours.value,'3.50');
  assert.equal(el.bqDraftPreview.hidden,true);
  assert.equal(el.bqDraftPreview.value,'');
  fire(el.bqPreviewDraft,'click');
  assert.doesNotMatch(el.bqDraftPreview.value,/Different figures/);
  set('hours','7');
  set('bqRepair','2.25');
  assert.equal(el.bqDraftPreview.hidden,true);assert.equal(el.bqDraftPreview.value,'');
  fire(el.bqPreviewDraft,'click');
  el.bqRepair.value='2.5'; // silent programmatic edit; never submit the stale preview
  assert.equal(submit(),false);assert.match(el.bqDraftNotes.value,/4.00 hours/);
  fire(view,'pagehide');assert.equal(el.bqDraftPreview.value,'');
  // Real preview and submit path, not just the range controller in isolation.
  set('workDescription','Panel-only repair');
  for(const id of ['bqRepair','bqLines','bqMatch','bqPaint','bqReserve']){
    set(id,id==='bqRepair'?'':'0');
    set(id+'Low',id==='bqRepair'?'4':'0');
    set(id+'High',id==='bqRepair'?'5':'0');
  }
  fire(el.bqRangeFill,'click');
  assert.equal(el.bqRepair.value,'4.50');
  set('bqRepair','4.75');
  fire(el.bqPreviewDraft,'click');
  assert.match(el.bqDraftPreview.value,/earlier midpoint 4.50h\); chosen 4.75h/);
  assert.match(el.bqDraftPreview.value,/Historical calculator snapshot/);
  assert.doesNotMatch(el.bqCustomerScope.value,/midpoint|planning bounds|Extra time allowance/);
  assert.equal(submit(),false);
  assert.equal(el.bqDraftNotes.value,el.bqDraftPreview.value);
  el.workDescription.value='Revised panel-only repair'; // silent edit at handoff
  assert.equal(submit(),false);
  assert.match(el.bqDraftNotes.value,/origin invalidated/);
  assert.match(el.bqDraftNotes.value,/chosen 4.75h/);
  assert.doesNotMatch(el.bqDraftNotes.value,/earlier midpoint 4.50h/);
  assert.match(el.bqDraftNotes.value,/Historical calculator snapshot/);
  assert.doesNotMatch(el.bqDraftNotes.value,/Adjacent-panel blending/);
  assert.equal(el.bqLines.value,'0');
  assert.equal(el.hours.value,'7');assert.equal(el.quoted.value,'350');assert.equal(el.quoteMaterials.value,'34.51');
  // A long, fully bounded scope plus an explicitly reviewed offer exceeds the existing limit.
  set('bqScope','blend');set('bqPanels','x'.repeat(100));set('workDescription','y'.repeat(300));
  for(const id of stages){set(id,'1');set(id+'Low','.50');set(id+'High','1.50');}
  el.bqCarryOffer.checked=true;fire(el.bqCarryOffer,'change');
  fire(el.bqPreviewDraft,'click');
  assert.ok(Array.from(el.bqDraftPreview.value).length>1500);
  assert.match(el.bqDraftPreviewStatus.textContent,/Too long/);
  assert.equal(submit(),true);assert.equal(el.bqDraftNotes.value,'');
  assert.match(el.bqFeedback.textContent,/exceed 1500 characters/);
  set('workDescription','');
  el.bqCarryOffer.checked=false;fire(el.bqCarryOffer,'change');
  fire(el.bqPreviewDraft,'click');
  assert.ok(Array.from(el.bqDraftPreview.value).length<=1500);
  assert.equal(submit(),false);assert.equal(el.bqDraftNotes.value,el.bqDraftPreview.value);
  assert.equal(el.hours.value,'7');assert.equal(el.quoted.value,'350');assert.equal(el.quoteMaterials.value,'34.51');
});


test('calculator hours comparison distinguishes zero, blank, invalid and differing hours without inferring price', () => {
  const {quoteHoursNote}=require('../static/hq-bodywork-quote.js');
  const partial={total:3.5,pending:['Colour matching']};
  assert.match(quoteHoursNote(partial,'0'),/0.00h; entered-stage subtotal: 3.50h/);
  assert.match(quoteHoursNote(partial,'7'),/7.00h; entered-stage subtotal: 3.50h/);
  assert.match(quoteHoursNote(partial,'2'),/2.00h; entered-stage subtotal: 3.50h/);
  assert.match(quoteHoursNote(partial,''),/blank; pricing basis not verified/);
  assert.match(quoteHoursNote(partial,'1e2'),/needs review/);
  assert.equal(quoteHoursNote(partial,'3.50'),'');
  assert.match(quoteHoursNote({total:4.75,pending:[]},'4.50'),/entered-stage total: 4.75h/);
});


test('remove a single local preview, retain other pixels and quote figures, and require fresh review', async () => {
  const ids=['bqPhotoCamera','bqPhotoGallery','bqPhotoPreviews','bqPhotoStatus','bqPhotoObservation','bqPhotoPrompt','bqPhotoClear','bqPhotoCarry','bqPhotoRemoveChoice','bqPhotoRemove','bqScope','bqRepair','quoted'];
  const el=Object.fromEntries(ids.map(id=>[id,{value:'',checked:false,children:[],events:{},
    addEventListener(name,fn){this.events[name]=fn;},
    appendChild(child){this.children.push(child);},
    removeChild(child){this.children.splice(this.children.indexOf(child),1);},
    replaceChildren(...children){this.children=children;}
  }]));
  const canvas=()=>({width:800,height:600,setAttribute(name,value){this[name]=value;}});
  const first=canvas(), second=canvas(), third=canvas();
  let finish;
  const ctl=mountPhotos({getElementById:id=>el[id],createElement:tag=>{assert.equal(tag,'option');return {};}},
    {addEventListener(){}},async (_doc,_view,file)=>file==='pending'?new Promise(resolve=>{finish=resolve;}):file);
  const gallery=el.bqPhotoGallery, carry=el.bqPhotoCarry, choice=el.bqPhotoRemoveChoice, remove=el.bqPhotoRemove;
  el.bqScope.value='panel';el.bqRepair.value='4.75';el.quoted.value='350';
  el.bqPhotoObservation.value='scuff';el.bqPhotoObservation.events.change();
  assert.equal(remove.disabled,true);
  gallery.files=[first,second,third];await gallery.events.change();
  assert.deepEqual(choice.children.map(x=>x.textContent),['Photo 1','Photo 2','Photo 3']);
  carry.checked=true;carry.events.change();assert.match(ctl.draftNote(),/Visible surface scuff/);
  choice.value='2';remove.events.click();
  assert.deepEqual(el.bqPhotoPreviews.children,[first,third]);
  assert.equal(second.width,0);assert.equal(second.height,0);
  assert.equal(first.width,800);assert.equal(third.width,800);
  assert.equal(third['aria-label'],'Private damage photo 2');
  assert.equal(carry.checked,false);assert.equal(ctl.draftNote(),'');
  carry.checked=true;carry.events.change();assert.match(ctl.draftNote(),/Visible surface scuff/);
  choice.value='99';remove.events.click();assert.equal(el.bqPhotoPreviews.children.length,2);
  gallery.files=['pending'];const pending=gallery.events.change();
  assert.equal(remove.disabled,true);choice.value='1';remove.events.click();
  assert.equal(el.bqPhotoPreviews.children.length,2);
  const replacement=canvas();finish(replacement);await pending;
  assert.equal(remove.disabled,false);assert.equal(el.bqPhotoPreviews.children.length,3);
  for(let i=0;i<3;i++){choice.value='1';remove.events.click();}
  assert.equal(remove.disabled,true);assert.equal(carry.disabled,true);assert.equal(ctl.draftNote(),'');
  assert.equal(el.bqScope.value,'panel');assert.equal(el.bqRepair.value,'4.75');assert.equal(el.quoted.value,'350');
});

test('unclear damage evidence remains optional private text through actual preview and draft composer', async () => {
  const {mount}=require('../static/hq-bodywork-quote.js');
  const ids=['bqRepair','bqLines','bqMatch','bqPaint','bqBlend','bqReserve',
    'bodyworkQuote','bqScope','bqPanels','bqBlendFields','bqEstimate','bqCustomerScope',
    'bqApply','bqOpenDraft','service','bqHistory','bqReference','hours','quoteUseJobFigures',
    'bqFeedback','bqDraft','bqDraftTier','bqDraftNotes','tier','workDescription',
    'bqPreviewDraft','bqDraftPreview','bqDraftPreviewStatus','quoted','quoteMaterials',
    'bqPhotoCamera','bqPhotoGallery','bqPhotoPreviews','bqPhotoStatus','bqPhotoObservation',
    'bqPhotoPrompt','bqPhotoClear','bqPhotoCarry'];
  const listen=function(name,fn){(this.events[name]??=[]).push(fn);};
  const fire=async(target,name,event={})=>{for(const fn of target.events[name]??[])await fn(event);};
  const el=Object.fromEntries(ids.map(id=>[id,{value:'',checked:false,children:[],events:{},
    addEventListener:listen,appendChild(child){this.children.push(child);},
    replaceChildren(){this.children=[];}}]));
  const urls=[];
  const view={events:{},addEventListener:listen,Blob:globalThis.Blob,
    URL:{createObjectURL:()=> 'blob:synthetic-local',revokeObjectURL:url=>urls.push(url)},
    Image:class {constructor(){this.naturalWidth=800;this.naturalHeight=600;}
      set src(value){this.onload();} removeAttribute(){} }};
  const doc={events:{},addEventListener:listen,getElementById:id=>el[id],defaultView:view,
    createElement:()=>({style:{},setAttribute(){},getContext:()=>({drawImage(){}})})};
  const submit=async()=>{let blocked=false;await fire(el.bqDraft,'submit',{preventDefault(){blocked=true;}});return blocked;};
  Object.entries({bqScope:'panel',bqRepair:'2',bqPaint:'1.5',hours:'3.50',tier:'trade',quoted:'350',
    quoteMaterials:'34.51'}).forEach(([id,value])=>el[id].value=value);
  mount(doc,()=>{throw Error('No remote fetch expected');});
  const obs=el.bqPhotoObservation,carry=el.bqPhotoCarry,gallery=el.bqPhotoGallery;
  obs.value='unclear';await fire(obs,'change');
  assert.match(el.bqPhotoPrompt.textContent,/sharp close-up and whole-panel daylight view/);
  assert.match(el.bqPhotoPrompt.textContent,/Do not infer damage-specific stages, hours, materials or blending/);
  assert.equal(carry.disabled,true);
  gallery.files=[new Blob([jpeg],{type:'image/jpeg'})];await fire(gallery,'change');
  assert.deepEqual(urls,['blob:synthetic-local']);
  assert.equal(carry.disabled,false);assert.equal(carry.checked,false);
  await fire(el.bqPreviewDraft,'click');
  assert.doesNotMatch(el.bqDraftPreview.value,/Damage extent unverified/);
  carry.checked=true;await fire(carry,'change');
  await fire(el.bqPreviewDraft,'click');
  const preview=el.bqDraftPreview.value;
  assert.match(preview,/Private owner photo observation.*Damage extent unverified — photo detail inadequate/);
  assert.match(preview,/Partial entered-stage subtotal: 3.50 hours/);
  assert.doesNotMatch(preview,/blob:|synthetic-local/);
  assert.doesNotMatch(el.bqCustomerScope.value,/Damage extent unverified|photo detail inadequate|sharp close-up/);
  assert.equal(el.bqDraftNotes.value,'');
  assert.equal(await submit(),false);assert.equal(el.bqDraftNotes.value,preview);
  obs.value='scuff';await fire(obs,'change');
  assert.equal(carry.checked,false);
  assert.equal(await submit(),false);assert.doesNotMatch(el.bqDraftNotes.value,/Damage extent unverified|Visible surface scuff/);
  await fire(el.bqPhotoClear,'click');
  assert.equal(await submit(),false);assert.doesNotMatch(el.bqDraftNotes.value,/Private owner photo observation/);
  assert.equal(el.bqScope.value,'panel');assert.equal(el.bqBlend.value,'');
  assert.equal(el.hours.value,'3.50');assert.equal(el.quoted.value,'350');assert.equal(el.quoteMaterials.value,'34.51');
});

test('spray-out allowance uses booked matching time only once and stops at either limit', () => {
  const input = {...base, bqScope:'check', bqMatch:'.50'};
  const standard = estimate(input), limited = estimate({...input,bqMatchCards:'2'});
  assert.equal(standard.total, limited.total);
  assert.deepEqual(standard.lines, limited.lines);
  assert.doesNotMatch(standard.customerScope, /either limit/);
  assert.match(limited.customerScope, /30 minutes of active matching and 2 spray-out cards/);
  assert.match(limited.customerScope, /either limit.*pause and agree any extra matching or change of scope/);
  assert.match(limited.customerScope, /blending is not included/);
});

test('spray-out card limit requires positive reviewed time and an integer count', () => {
  for (const raw of ['0','1.5','100','-1','1e1']) {
    assert.throws(()=>estimate({...base,bqScope:'panel',bqMatchCards:raw}), /whole spray-out cards/);
  }
  for (const hours of ['', '0']) {
    assert.throws(()=>estimate({...base,bqScope:'panel',bqMatch:hours,bqMatchCards:'2'}), /included colour-matching hours/);
  }
  assert.match(estimate({...base,bqScope:'panel',bqMatchCards:'1'}).customerScope, /1 spray-out card\./);
});


test('a time-only stop point is optional, works in all paint scopes and costs no extra hours', () => {
  for (const bqScope of ['panel','blend','check']) {
    const values = {...base,bqScope,bqMatch:'.50',bqPanels:'wing',bqBlend:'1'};
    const standard = estimate(values);
    assert.doesNotMatch(standard.customerScope,/30 minutes|that time limit/);
    const timed = estimate({...values,bqMatchTimeLimit:'yes'});
    assert.equal(timed.total,standard.total);
    assert.match(timed.customerScope,/30 minutes of active matching\./);
    assert.match(timed.customerScope,/that time limit is reached/);
    assert.doesNotMatch(timed.customerScope,/spray-out cards\./);
    assert.match(estimate({...values,bqMatchTimeLimit:'yes',bqMatchCards:'2'}).customerScope,/either limit/);
  }
  assert.throws(()=>estimate({...base,bqScope:'panel',bqMatch:'0',bqMatchTimeLimit:'yes'}),/included colour-matching hours/);
});
