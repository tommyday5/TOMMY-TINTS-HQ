const {test} = require("node:test");
const assert = require("node:assert/strict");
const vm = require("node:vm");
const source = require("node:fs").readFileSync("static/hq-today-refresh.js","utf8");
function setup({standalone=true}={}) {
    const state={reads:0,replacements:0,html:"changed",token:"csrf",status:200,cache:"no-store",complete:true,offline:false};
    const nodes={};
    for(const id of ["today-board-content","today-refresh","today-refresh-button","today-refresh-status","today-pull","today-pull-label","today-pull-fill"]){
        nodes[id]={dataset:{},style:{},events:{},hidden:true,addEventListener(k,f){this.events[k]=f;}};
    }
    const board=nodes["today-board-content"], handle=nodes["today-pull"], button=nodes["today-refresh-button"],status=nodes["today-refresh-status"];
    board.innerHTML="original";
    const group={dataset:{group:"waiting"},open:true};
    const date={value:"2026-12-10",defaultValue:"2026-12-10"};
    board.querySelectorAll=selector=>selector==='input[type="date"]'?[date]:[group];
    board.contains=el=>el===inside;
    board.replaceChildren=(...children)=>{state.replacements++;board.innerHTML=children.join("");};
    const inside={}, draft={value:"Unsubmitted task"};
    const document={activeElement:draft,getElementById:id=>nodes[id],querySelector:()=>({value:"csrf"})};
    const window={scrollY:0,matchMedia:()=>({matches:standalone})};
    class DOMParser{
        parseFromString(){
            const fresh={dataset:{boardVersion:"1"},innerHTML:state.html,children:[{tagName:"P"},{tagName:"SECTION"},{tagName:"SECTION"},{}],
                lastElementChild:{hasAttribute:()=>state.complete},childNodes:[state.html]};
            return {getElementById:()=>fresh,querySelector:()=>({value:state.token})};
        }
    }
    const fetch=async(path,opts)=>{
        assert.equal(path,"/hq/today");assert.equal(opts.method,"GET");assert.equal(opts.cache,"no-store");assert.equal(opts.redirect,"error");assert.equal(opts.credentials,"same-origin");
        state.reads++;
        if(state.pause) await state.pause;
        if(state.offline)throw Error("offline");
        return {status:state.status,redirected:state.redirected,headers:{get:k=>k==="Content-Type"?"text/html":state.cache},text:async()=>"<html></html>"};
    };
    vm.runInNewContext(source,{document,window,navigator:{},fetch,DOMParser});
    const touch=y=>({touches:[{clientY:y}]});
    return {state,board,handle,button,status,document,window,draft,inside,group,touch,date};
}
test("button GET updates only board; retains quick-add draft, focus and group; unchanged is Checked",async()=>{
    const h=setup();
    await h.button.events.click();
    assert.equal(h.state.reads,1);assert.equal(h.state.replacements,1);
    assert.equal(h.draft.value,"Unsubmitted task");assert.equal(h.document.activeElement,h.draft);assert.equal(h.group.open,true);
    assert.equal(h.status.textContent,"✓ Updated");
    await h.button.events.click();
    assert.equal(h.state.replacements,1);assert.match(h.status.textContent,/Checked/);
});
test("short pull, cancelled pull, nested scroll and Safari fallback never send extra read",async()=>{
    const h=setup(), end={touches:[]};
    h.handle.events.touchstart(h.touch(10));h.handle.events.touchmove(h.touch(70));await h.handle.events.touchend(end);
    assert.equal(h.state.reads,0);
    h.handle.events.touchstart(h.touch(10));h.handle.events.touchmove(h.touch(100));
    assert.equal(h.handle.dataset.ready,"true");h.handle.events.touchcancel();await h.handle.events.touchend(end);
    assert.equal(h.state.reads,0);
    h.window.scrollY=20;h.handle.events.touchstart(h.touch(10));h.handle.events.touchmove(h.touch(110));await h.handle.events.touchend(end);
    assert.equal(h.state.reads,0);
    h.window.scrollY=0;h.handle.events.touchstart(h.touch(10));h.handle.events.touchmove(h.touch(110));await h.handle.events.touchend(end);
    assert.equal(h.state.reads,1);assert.equal(h.status.textContent,"✓ Updated");
    const safari=setup({standalone:false});assert.equal(safari.handle.hidden,true);assert.equal(safari.handle.events.touchstart,undefined);
    await safari.button.events.click();assert.equal(safari.state.reads,1);
});
test("offline, locked, partial, stale session and cache responses never show success",async()=>{
    for(const failure of [{offline:true},{status:302},{redirected:true},{complete:false},{token:"other"},{cache:"public"}]){
        const h=setup();Object.assign(h.state,failure);await h.button.events.click();
        assert.equal(h.state.replacements,0);assert.match(h.status.textContent,/Couldn't refresh/);
    }
});
test("single in-flight read, and editing mid-fetch prevents replacement",async()=>{
    const h=setup();let finish;h.state.pause=new Promise(r=>finish=r);
    const pending=h.button.events.click();await h.button.events.click();assert.equal(h.state.reads,1);
    h.document.activeElement=h.inside;finish();await pending;
    assert.equal(h.state.replacements,0);assert.match(h.status.textContent,/Finish editing/);
    h.document.activeElement=h.draft;h.date.value="2026-12-11";await h.button.events.click();
    assert.equal(h.state.reads,1);assert.equal(h.date.value,"2026-12-11");
    h.date.value=h.date.defaultValue;await h.button.events.click();
    assert.equal(h.state.reads,2);assert.equal(h.state.replacements,1);
});

test("date changed during read survives blur; restoring original permits another read",async()=>{
    const h=setup();let finish;h.state.pause=new Promise(r=>finish=r);
    const pending=h.button.events.click();h.date.value="2026-12-12";h.document.activeElement=h.draft;
    finish();await pending;assert.equal(h.state.replacements,0);assert.equal(h.date.value,"2026-12-12");
    assert.match(h.status.textContent,/Finish editing/);
    await h.button.events.click();assert.equal(h.state.reads,1);
    h.date.value=h.date.defaultValue;await h.button.events.click();assert.equal(h.state.reads,2);assert.equal(h.state.replacements,1);
});
