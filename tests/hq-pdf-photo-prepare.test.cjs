'use strict';
const assert=require('node:assert/strict');
const fs=require('node:fs');
const vm=require('node:vm');
const source=fs.readFileSync('static/hq-pdf-photo-prepare.js','utf8');
const run=async (reject=false)=>{
 let got, dims, revoked=false;
 const status={textContent:''}, button={}, exports={}, clear={}, input={files:[],addEventListener:(name,fn)=>events[name]=fn,set value(v){if(v==='')this.files=[];}};
 clear.addEventListener=(name,fn)=>events.clear=fn;
 const events={};
 const form={addEventListener:(name,fn)=>events[name]=fn, querySelector:s=>s.includes('file')?input:s.includes('submit')?button:s.includes('clear')?clear:status};
 const canvas={getContext:()=>({fillRect(){},drawImage(){dims=[canvas.width,canvas.height];}}),
                toBlob:cb=>cb({size:64000,type:'image/jpeg'})};
 const ctx={document:{querySelector:s=>s.includes('export')?exports:form,createElement:()=>canvas},window:{addEventListener(){}},
  URL:{createObjectURL:()=> 'blob:local', revokeObjectURL:()=>revoked=true},setTimeout,clearTimeout,
  DataTransfer:class {constructor(){this.files=[];this.items={add:x=>this.files.push(x)};}},
  File:class {constructor(blobs,name,meta){Object.assign(this,{blobs,name,...meta});}},
  Image:class {constructor(){this.naturalWidth=8000;this.naturalHeight=6000;} removeAttribute(){}
   async decode(){if(reject)throw Error('unsupported');}},
  HTMLFormElement:class {submit(){got=this.querySelector('file').files;}}};
 vm.runInNewContext(source,ctx);
 assert.equal(exports.hidden,false);
 input.files=[{size:11*1024*1024}]; events.change();
 assert.equal(exports.hidden,true);
 const submission=events.submit({preventDefault(){}});
 assert.equal(exports.hidden,true);
 await submission;
 assert.equal(exports.hidden,true);
 assert(revoked);
 if(reject){assert.equal(got,undefined);assert.match(status.textContent,/JPEG copy or screenshot/); events.clear(); assert.equal(exports.hidden,false); assert.equal(clear.hidden,true);}
 else {assert.equal(got[0].name,'damage-photo-1.jpg');assert.equal(got[0].type,'image/jpeg');
       assert.equal(dims.join('x'),'1440x1080');}
};
(async()=>{await run();await run(true);console.log('PASS: native form receives downscaled JPEG only; decode failure has no upload');})().catch(e=>{console.error(e);process.exitCode=1});
