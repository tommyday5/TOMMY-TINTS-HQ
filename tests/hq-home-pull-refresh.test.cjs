const {readFileSync} = require("node:fs");
const {test} = require("node:test");
const assert = require("node:assert/strict");
const vm = require("node:vm");
const source = readFileSync("static/hq-home-pull-refresh.js","utf8");
function setup({installed=true, reduce=false}={}) {
    const state = {reads:0,reloads:0,pops:0,consumed:0,offline:false,modal:false};
    const doc = {}, win = {}, classes = new Set();
    const make = () => ({hidden:false,dataset:{},style:{setProperty(){}},handlers:{},addEventListener(n,f){this.handlers[n]=f;}});
    const [home,tray,bubble,status,button] = Array.from({length:5},make);
    home.classList = {contains:n=>classes.has(n)};
    const target = {closest:()=>null,scrollHeight:250,clientHeight:250};
    const document = {body:{},documentElement:{classList:{add(){}}},getElementById:id=>({
        overview:home,'hq-home-refresh':tray,'hq-home-refresh-bubble':bubble,'hq-home-refresh-status':status,'hq-home-refresh-button':button
    })[id], querySelector:()=>state.modal?{}:null,addEventListener:(n,f)=>doc[n]=f};
    const window = {scrollY:0,innerWidth:390,matchMedia:q=>({matches:q.includes("standalone")?installed:reduce}),
        getComputedStyle:()=>({overflowY:"auto"}),addEventListener:(n,f)=>win[n]=f,setTimeout:()=>1,clearTimeout(){},
        location:{reload:()=>{state.reloads++;}}};
    const fetch = async(path,opts) => {
        assert.equal(path,"/api/hq/version"); assert.equal(opts.cache,"no-store");
        assert.equal(opts.redirect,"error"); assert.equal(opts.credentials,"omit");
        ++state.reads;
        if(state.wait)await state.wait;
        if(state.offline)throw Error("offline");
        return {ok:true,json:async()=>({version:"any-build"}),redirected:false};
    };
    vm.runInNewContext(source,{document,window,navigator:{vibrate:()=>{state.pops++;return true;}},AbortController,fetch});
    const pt = (y=30,x=125,id=1) => ({clientY:y,clientX:x,identifier:id});
    const start = (t=pt(),el=target) => win.touchstart({touches:[t],target:el});
    const move = (t=pt(130)) => win.touchmove({touches:[t],cancelable:true,preventDefault(){state.consumed++;}});
    const end = () => win.touchend({touches:[],changedTouches:[pt(130)]});
    return {state,doc,win,home,classes,document,window,button,pt,start,move,end,target,status,bubble};
}
test("installed top-of-home pull shows release cue then refreshes exactly once",async()=>{
    const h=setup();
    h.start(); h.move();
    assert.equal(h.bubble.dataset.state,"ready");assert.equal(h.state.reads,0);
    await h.end();await h.end();
    assert.deepEqual([h.state.reads,h.state.reloads,h.state.pops],[1,1,1]);
});
test("partial, reversed, sideways, cancelled, nested, modal, navigation and scrolled pulls never refresh",async()=>{
    const h=setup();
    h.start();h.move(h.pt(70));await h.end();
    h.start();h.move();h.move(h.pt(35));await h.end();
    h.start();h.move(h.pt(42,240));await h.end();
    h.start();h.move();h.win.touchcancel();await h.end();
    h.start(h.pt(),{...h.target,scrollHeight:400});h.move();await h.end();
    h.state.modal=true;h.start();h.move();await h.end();h.state.modal=false;
    h.start();h.move();h.classes.add("hidden");h.move();await h.end();h.classes.delete("hidden");
    h.window.scrollY=35;h.start();h.move();await h.end();
    assert.equal(h.state.reads,0);
});
test("work typed before or during check is never reloaded",async()=>{
    const h=setup();let done;
    h.state.wait=new Promise(resolve=>done=resolve);
    h.start();h.move();
    const pending=h.end();
    h.doc.input({target:{closest:()=>({})}});done();await pending;
    assert.equal(h.state.reloads,0);assert.match(h.status.textContent,/keep your changes/);
    await h.button.handlers.click();assert.equal(h.state.reads,1);
});
test("Safari keeps the native gesture and a usable explicit button; offline is retryable",async()=>{
    const h=setup({installed:false});
    assert.equal(h.win.touchstart,undefined);
    h.state.offline=true;await h.button.handlers.click();
    assert.match(h.status.textContent,/connection/);assert.equal(h.button.disabled,false);
    h.state.offline=false;await h.button.handlers.click();
    assert.equal(h.state.reloads,1);assert.equal(h.state.pops,0);
});

test("read-only sheet search does not block either Home action", async () => {
    for (const gesture of [false,true]) {
        const h=setup();
        h.classes.add("hidden");
        const field={closest:()=>({}),matches:s=>s==='#sheetJobsBrowser #sheetJobsSearch[type="search"]'};
        h.doc.input({target:field});
        h.doc.change({target:field});
        h.classes.delete("hidden");
        if (gesture) {h.start();h.move();await h.end();}
        else await h.button.handlers.click();
        assert.equal(h.state.reloads,1);
    }
});
test("returning Home does not clear an actual quote draft or exempt other searches", async () => {
    for (const field of [{closest:()=>({})},{closest:()=>({}),matches:()=>false}]) {
        const h=setup();
        h.classes.add("hidden");h.doc.input({target:field});
        h.classes.delete("hidden");h.win.popstate();
        await h.button.handlers.click();
        assert.equal(h.state.reads,0);
    }
});
