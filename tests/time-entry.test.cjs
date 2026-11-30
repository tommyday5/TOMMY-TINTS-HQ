const {test}=require('node:test');
const assert=require('node:assert/strict');
const {total}=require('../static/time-entry.js');
test('hours and minutes convert to exact canonical working minutes',()=>{
 assert.equal(total('2','33'),153);assert.equal(total('3','10'),190);
 assert.equal(total('0','1'),1);assert.equal(total('24','0'),1440);
});
test('invalid, fractional, negative and excessive labour stays invalid',()=>{
 for(const [h,m] of [['','0'],['0','0'],['1.2','0'],['-1','30'],['24','1'],['1','60'],['NaN','1']]) assert.equal(total(h,m),null);
});
