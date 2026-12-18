'use strict';
const assert=require('node:assert/strict');
const fs=require('node:fs');
const vm=require('node:vm');
const source=fs.readFileSync('static/hq-pdf-photo-prepare.js','utf8');
const run=async (reject=false)=>{
 let got, dims, revoked=false;
 const status={textContent:''}, button={}, input={files:[{size:11*1024*1024}],addEventListener(){}};
 const events={};
 const form={addEventListener:(name,fn)=>events[name]=fn, querySelector:s=>s.includes('file')?input:s.includes('submit')?button:status};
 const canvas={getContext:()=>({fillRect(){},drawImage(){dims=[canvas.width,canvas.height];}}),
                toBlob:cb=>cb({size:64000,type:'image/jpeg'})};
 const ctx={document:{querySelector:()=>form,createElement:()=>canvas},window:{addEventListener(){}},
  URL:{createObjectURL:()=> 'blob:local', revokeObjectURL:()=>revoked=true},setTimeout,clearTimeout,
  DataTransfer:class {constructor(){this.files=[];this.items={add:x=>this.files.push(x)};}},
  File:class {constructor(blobs,name,meta){Object.assign(this,{blobs,name,...meta});}},
  Image:class {constructor(){this.naturalWidth=8000;this.naturalHeight=6000;} removeAttribute(){}
   async decode(){if(reject)throw Error('unsupported');}},
  HTMLFormElement:class {submit(){got=this.querySelector('file').files;}}};
 vm.runInNewContext(source,ctx);
 await events.submit({preventDefault(){}});
 assert(revoked);
 if(reject){assert.equal(got,undefined);assert.match(status.textContent,/JPEG copy or screenshot/);}
 else {assert.equal(got[0].name,'damage-photo-1.jpg');assert.equal(got[0].type,'image/jpeg');
       assert.equal(dims.join('x'),'1440x1080');}
};
(async()=>{await run();await run(true);console.log('PASS: native form receives downscaled JPEG only; decode failure has no upload');})().catch(e=>{console.error(e);process.exitCode=1});
