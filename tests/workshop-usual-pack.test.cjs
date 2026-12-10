const {test}=require("node:test");
const assert=require("node:assert/strict");
const vm=require("node:vm");
const template=require("node:fs").readFileSync("templates/hq_workshop_restock.html","utf8");
const source=template.slice(template.indexOf("document.querySelectorAll('[data-usual-pack]')"),template.indexOf("document.getElementById('copy-list').addEventListener"));
function setup(sizeValue="",countValue="",badInput=false){
 const size={value:sizeValue,validity:{badInput}},count={value:countValue,validity:{badInput:false},focus(){this.focused=true;}};
 const status={};
 const form={elements:{pack_size:size,packs:count},querySelector:()=>status,submit(){throw Error("unexpected submit")}};
 const button={dataset:{usualPack:"500.000"},closest:()=>form,addEventListener(name,fn){this[name]=fn;}};
 vm.runInNewContext(source,{document:{querySelectorAll:()=>[button]},fetch(){throw Error("unexpected fetch")}});
 return {size,count,status,button};
}
test("usual pack is local explicit prefill only, no guessed count",()=>{
 const h=setup();
 assert.equal(h.size.value,"");
 h.button.click();
 assert.equal(h.size.value,"500.000");
 assert.equal(h.count.value,"");
 assert.equal(h.count.focused,true);
 h.size.value="1000";
 h.button.click();
 assert.equal(h.size.value,"1000");
});
test("manual size, count or invalid pending input is never replaced",()=>{
 for(const [size,count,bad] of [["1000","1",false],["","2",false],["","",true]]){
  const h=setup(size,count,bad);
  h.button.click();
  assert.equal(h.size.value,size);
  assert.equal(h.count.value,count);
  assert.match(h.status.textContent,/unchanged/);
 }
});
