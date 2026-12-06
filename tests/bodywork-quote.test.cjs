const test = require('node:test');
const assert = require('node:assert/strict');
const {plan} = require('../static/hq-bodywork-quote.js');
const estimate = values => plan(id => values[id] ?? '');
const base = {bqRepair:'2.25', bqLines:'1.15', bqMatch:'.75', bqPaint:'1.50', bqReserve:'.25'};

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
    if(file==='bad') throw Error('Image could not be decoded.');
    if(file==='pending') return new Promise(resolve=>{release=resolve;});
    return file;
  });
  const gallery=elements.bqPhotoGallery, camera=elements.bqPhotoCamera, previews=elements.bqPhotoPreviews;
  gallery.files=['one','two','bad']; await gallery.events.change();
  assert.deepEqual(previews.children,['one','two']);
  assert.match(elements.bqPhotoStatus.textContent,/could not be decoded/);
  camera.files=['three']; await camera.events.change();
  assert.equal(previews.children.length,3);
  gallery.files=['four','five']; await gallery.events.change();
  assert.equal(previews.children.length,3);
  gallery.files=['pending']; const pending=gallery.events.change();
  events.pagehide(); release('late'); await pending;
  assert.deepEqual(previews.children,[]);
  assert.match(elements.bqPhotoStatus.textContent,/cleared/);
});
