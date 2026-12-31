const {chromium}=require(process.env.PLAYWRIGHT_CORE_PATH || 'playwright-core');
const assert=require('node:assert/strict');
const host=process.env.LOCAL_TT_BASE || 'http://127.0.0.1:18397';
assert.match(host,/^http:\/\/127\.0\.0\.1:\d+$/);
(async()=>{
 if(process.env.TEST_PUBLIC_INTAKE==='true'){
  assert.ok(process.env.LOCAL_TT_BASE,'explicit loopback LOCAL_TT_BASE required for public intake acceptance');
  const statusResponse=await fetch(host+'/api/public/customer-request/status',{redirect:'error',signal:AbortSignal.timeout(5000)});
  assert.equal(statusResponse.ok,true,'local intake status request failed');
  assert.equal((await statusResponse.json()).enabled,true,'local intake must be enabled');
  console.log('PUBLIC_INTAKE_BRANCH: enabled local status verified; browser assertions starting');
 }
 const browser=await chromium.launch({headless:true,executablePath:process.env.CHROMIUM_BIN,args:['--no-sandbox','--disable-gpu']});
 try{
  const p=await browser.newPage({viewport:{width:390,height:844},isMobile:true,hasTouch:true});
  const errors=[],requests=[];
  await p.route('**/*',r=>{const q=r.request();requests.push([q.method(),q.url(),q.postData()]);return q.url().startsWith(host+'/')?r.continue():r.abort()});
  p.on('pageerror',e=>errors.push(e.message));
  await p.goto(host+'/book',{waitUntil:'networkidle'});
  assert.equal(await p.getByRole('dialog').isVisible(),false);
  assert.equal(await p.evaluate(()=>window.bookingsFormState()),'unknown');
  assert.ok(await p.getByRole('heading',{name:'Hi, need a hand?'}).isVisible());
  await p.emulateMedia({reducedMotion:'reduce'});
  assert.equal(await p.locator('.tt-welcome img').evaluate(el=>getComputedStyle(el).animationName),'none');
  await p.getByRole('button',{name:'Open chat',exact:true}).click();
  assert.equal(await p.locator('.tt-welcome').isVisible(),false);
  const bot=p.getByRole('dialog',{name:'Tommy Tints Bot'}),input=bot.getByLabel('Ask about a service');
  assert.ok(await bot.isVisible());
  const count=requests.length, sentinel='test-input-probe@example.invalid';
  await input.fill('How much for a scratched alloy wheel? '+sentinel);
  await bot.getByRole('button',{name:'Ask',exact:true}).click();
  assert.match(await bot.locator('.tt-message').innerText(),/alloy wheel refurbishment.*can’t confirm a price/);
  assert.equal(await input.inputValue(),'');
  await input.fill('And how much?');
  await bot.getByRole('button',{name:'Ask',exact:true}).click();
  assert.match(await bot.locator('.tt-message').innerText(),/alloy wheel refurbishment.*can’t confirm a price/);
  // Existing work takes precedence over service discovery, with actual navigation asserted.
  const routedCases=[
  [
    "waiting on alloys already sent photos of",
    "existing"
  ],
  [
    "bumper photos already sent, did they arrive",
    "existing"
  ],
  [
    "wheels already left",
    "existing"
  ],
  [
    "sent it but now form fails",
    "check_submission"
  ],
  ["I hit Send, then the page went blank","check_submission"],
  ["I am still waiting on the alloys I already sent photos of last week; can you tell me if the photos arrived?","existing"],
  [
    "I submitted my enquiry and lost access to my estimate.",
    "existing"
  ],
  [
    "I already sent my booking request. Is my appointment confirmed?",
    "existing"
  ],
  [
    "I lost the reply and cannot see my reference.",
    "check_submission"
  ],
  [
    "I lost the reply but I have my original reference.",
    "existing"
  ],
  [
    "I have a receipt but the form fails.",
    "existing"
  ]
];
  for(const [question,action] of routedCases){
    await input.fill(question);
    await bot.getByRole('button',{name:'Ask',exact:true}).click();
    const help=bot.locator('#tt-record-help');
    assert.ok(await help.isVisible(),question);
    assert.equal(await bot.locator('.tt-discovery').isVisible(),false,question);
    assert.equal(await bot.getByRole('button',{name:'Request a quote'}).isVisible(),false,question);
    assert.equal(await bot.getByRole('button',{name:'Request a time'}).isVisible(),false,question);
    const text=await help.locator('.tt-record-next').innerText();
    assert.match(text,action==='existing'?/can’t verify the status/:/can’t tell whether that earlier send reached the team/,question);
    assert.match(text,/Do not submit another enquiry to regain access/);
    assert.doesNotMatch(text,/your (?:appointment|booking) is confirmed|estimate was never saved/i);
    assert.equal(await p.evaluate(()=>document.activeElement.id),'tt-record-title');
    assert.equal(requests.length,count);
    await bot.getByRole('button',{name:'Back to service questions'}).click();
  }
  for(const question of ['I have not sent anything yet and the form fails.','How much for a scratched alloy wheel?','Can you fix a paint error on my bumper?']){
    await input.fill(question);
    await bot.getByRole('button',{name:'Ask',exact:true}).click();
    assert.ok(await bot.locator('.tt-discovery').isVisible());
    assert.equal(await bot.locator('#tt-record-help').isVisible(),false);
    assert.match(await bot.locator('.tt-message').innerText(),question.includes('form fails')?/phone number/:question.includes('paint error')?/scuffs, scratches, dents/:/alloy wheel refurbishment.*can’t confirm a price/);
  }
  assert.equal(requests.length,count);
  await input.fill('Missing or oversized form field');
  await bot.getByRole('button',{name:'Ask',exact:true}).click();
  assert.match(await bot.locator('.tt-message').innerText(),/phone number/);
  assert.ok(!(await bot.innerText()).includes(sentinel));
  assert.equal(await p.evaluate(s=>JSON.stringify(localStorage).includes(s)||JSON.stringify(sessionStorage).includes(s),sentinel),false);
  await p.waitForTimeout(200);
  assert.equal(requests.length,count);
  // Explicit existing-record navigation is independent of chat and cannot submit a form.
  await input.fill('Thursday at 10');
  await bot.getByRole('button',{name:'Check an existing request or booking'}).click();
  const recordHelp=bot.locator('#tt-record-help');
  assert.ok(await recordHelp.isVisible());
  assert.equal(await bot.locator('.tt-discovery').isVisible(),false);
  assert.match(await recordHelp.innerText(),/access may be unavailable even when your request was saved/);
  assert.match(await recordHelp.innerText(),/do not submit another enquiry just to regain access/);
  assert.match(await recordHelp.innerText(),/A reference is not an access key/);
  assert.equal(await p.evaluate(()=>document.activeElement.id),'tt-record-title');
  const nativeLinks=recordHelp.locator('a[href^="/customer/"]');
  assert.deepEqual(await nativeLinks.evaluateAll(links=>links.map(a=>[a.getAttribute('href'),a.target,a.rel])),[
    ['/customer/account','_blank','noopener noreferrer'],
    ['/customer/availability','_blank','noopener noreferrer']
  ]);
  assert.equal(requests.length,count);
  for(const path of ['/customer/account','/customer/availability']){
    const response=await p.request.get(host+path,{maxRedirects:0});
    assert.equal(response.status(),302);
    assert.equal(response.headers().location,'/customer/login');
  }
  await bot.getByRole('button',{name:'Back to service questions'}).click();
  assert.equal(await recordHelp.isVisible(),false);
  assert.equal(await input.inputValue(),'Thursday at 10');
  assert.equal(await p.evaluate(()=>document.activeElement.className),'tt-records-open');
  await p.keyboard.press('Escape');
  assert.equal(await bot.isVisible(),false);
  assert.equal(await p.evaluate(()=>document.activeElement.getAttribute('aria-label')),'Open Tommy Tints Bot');
  await p.reload({waitUntil:'networkidle'});
  assert.equal(await p.locator('.tt-welcome').isVisible(),false);
  assert.equal(await p.getByRole('dialog').isVisible(),false);
  await p.getByRole('button',{name:'Open Tommy Tints Bot'}).click();
  await bot.getByRole('button',{name:'Request a quote'}).click();
  assert.match(await p.locator('#step-title').innerText(),/request a service quote/i);
  await p.locator('#services').getByRole('button',{name:'Vehicle wrapping'}).click();
  await p.getByRole('button',{name:'Continue'}).click();
  await p.getByLabel('Make',{exact:true}).fill('TEST ONLY');
  await p.getByRole('button',{name:'Open Tommy Tints Bot'}).click();
  await bot.getByRole('button',{name:'Check an existing request or booking'}).click();
  assert.equal(await p.getByLabel('Make',{exact:true}).inputValue(),'TEST ONLY');
  await bot.getByRole('button',{name:'Back to service questions'}).click();
  await bot.getByRole('button',{name:'Request a time'}).click();
  assert.equal(await p.getByLabel('Make',{exact:true}).inputValue(),'TEST ONLY');
  assert.ok(await p.getByLabel('Make',{exact:true}).isVisible());
  assert.ok(!requests.some(([method,url])=>method!=='GET'&&method!=='HEAD'));
  await p.getByLabel('Model',{exact:true}).fill('Demo wrap');
  await p.locator('#reg').fill('TESTA');
  await p.locator('#year').fill('2019');
  await p.getByRole('button',{name:'Continue'}).click();
  const testDate=await p.locator('#date').getAttribute('min');
  await p.locator('#date').fill(testDate);
  await p.locator('#time').selectOption('11:00');
  await p.getByRole('button',{name:'Full wrap',exact:true}).click();
  await p.getByRole('button',{name:'Review Request'}).click();
  if(process.env.TEST_PUBLIC_INTAKE==='true'){
    // This branch must target a disposable, fictional-data Flask server.
    // The test runner supplies its actual database path; never inspect a
    // mounted production database or create a database from this check.
    const {resolve,dirname,basename,isAbsolute}=require('node:path');
    const {realpathSync,lstatSync}=require('node:fs');
    const dbInput=process.env.TEST_PUBLIC_INTAKE_DB;
    assert.ok(dbInput&&isAbsolute(dbInput),'TEST_PUBLIC_INTAKE_DB must be an absolute isolated fixture database path');
    const fixtureDb=resolve(dbInput);
    assert.equal(basename(fixtureDb),'customer_requests.sqlite3');
    assert.equal(realpathSync(dirname(fixtureDb)),dirname(fixtureDb),'fixture directory must not be a symlink');
    assert.ok(!/^\/(?:data|tmp)(?:\/|$)/.test(fixtureDb),'use the existing disposable workspace, never a production mount or /tmp');
    function fixtureCounts(reference){
      assert.ok(lstatSync(fixtureDb).isFile()&&!lstatSync(fixtureDb).isSymbolicLink());
      const {DatabaseSync}=require('node:sqlite');
      const db=new DatabaseSync(fixtureDb,{readOnly:true});
      try{
        return {
          rows:db.prepare('SELECT count(*) AS n FROM customer_requests').get().n,
          fixture:db.prepare('SELECT count(*) AS n FROM customer_requests WHERE email=?').get('qa@example.invalid').n,
          matched:db.prepare('SELECT count(*) AS n FROM customer_requests WHERE id=? AND email=? AND status=?').get(reference,'qa@example.invalid','new').n,
          retries:db.prepare('SELECT count(*) AS n FROM customer_request_retries WHERE request_id=?').get(reference).n,
          drafts:db.prepare('SELECT count(*) AS n FROM customer_request_drafts WHERE request_id=?').get(reference).n
        };
      }finally{db.close()}
    }
    // Include stale hidden property inputs to exercise both reset paths.
    await p.evaluate(()=>{document.querySelector('#propertyAddress').value='Synthetic property A';document.querySelector('#propertyWindows').value='Synthetic windows A';});
    await p.locator('#customerNotes').fill('Synthetic notes A');
    await p.getByLabel('Full name',{exact:true}).fill('Synthetic test only');
    await p.getByLabel('Email address',{exact:true}).fill('qa@example.invalid');
    await p.locator('#customerPrivacy').check();
    await p.getByRole('button',{name:'Send request for review'}).click();
    assert.equal(await p.locator('#requestResult').innerText(),'Enter your phone number.');
    assert.equal(await p.evaluate(()=>document.activeElement.id),'customerPhone');
    assert.equal(await p.evaluate(()=>window.bookingsFormState()),'validation_rejected');
    assert.equal(requests.filter(([method])=>method==='POST').length,0);
    await p.getByRole('button',{name:'Open Tommy Tints Bot'}).click();
    await input.fill('The form fails');
    await bot.getByRole('button',{name:'Ask',exact:true}).click();
    assert.match(await bot.locator('.tt-message').innerText(),/phone number/);
    await p.keyboard.press('Escape');
    await p.getByLabel('Phone number',{exact:true}).fill('07700 900123');
    // Drop the successful local Flask response after commit; never use a public host.
    let originalReference, originalBody;
    const intake=host+'/api/public/customer-request';
    await p.route(intake,async route=>{
      if(route.request().method()!=='POST')return route.fallback();
      originalBody=route.request().postData();
      const response=await route.fetch();
      assert.ok(response.ok());
      originalReference=(await response.json()).reference;
      assert.ok(originalReference);
      await route.abort('failed');
    },{times:1});
    await p.getByRole('button',{name:'Send request for review'}).click();
    await p.waitForFunction(()=>window.bookingsFormState()==='outcome_unknown'&&!document.querySelector('#submitRequest').disabled);
    assert.ok(originalReference);
    const committedCounts=fixtureCounts(originalReference);
    assert.equal(committedCounts.rows,1,'fresh fixture contains exactly one committed enquiry');
    assert.equal(committedCounts.fixture,1,'one fictional enquiry committed');
    assert.equal(committedCounts.matched,1,'original reference belongs to the unconfirmed request');
    assert.equal(committedCounts.retries,1,'one retry identity');
    assert.equal(committedCounts.drafts,0,'no draft created');
    const beforeHelp=requests.length;
    const pendingReview=await p.locator('#summary').innerText();
    const pendingCopy=await p.locator('#requestResult').innerText();
    assert.ok(await p.locator('#previous').isDisabled(),'unknown outcome disables Previous');
    await p.locator('#previous').dispatchEvent('click');
    assert.ok(await p.locator('#stage4').isVisible(),'unknown outcome preserves the original review');
    assert.equal(await p.locator('#summary').innerText(),pendingReview);
    assert.equal(await p.locator('#requestResult').innerText(),pendingCopy);
    assert.equal(requests.length,beforeHelp);
    assert.ok(await p.locator('#restart').isDisabled(),'unknown outcome disables Start Again');
    await p.locator('#restart').dispatchEvent('click');
    assert.equal(await p.locator('#summary').innerText(),pendingReview,'original review preserved');
    assert.ok(await p.locator('#stage4').isVisible());
    assert.equal(await p.locator('#requestResult').innerText(),pendingCopy,'recovery guidance preserved');
    assert.equal(await p.evaluate(()=>window.bookingsFormState()),'outcome_unknown');
    assert.equal(requests.length,beforeHelp);
    await p.getByRole('button',{name:'Open Tommy Tints Bot'}).click();
    assert.ok(await bot.locator('#tt-record-help').isVisible());
    assert.match(await bot.locator('.tt-record-next').innerText(),/unknown outcome/);
    assert.equal(await bot.getByRole('button',{name:'Request a quote'}).isVisible(),false);
    assert.equal(await bot.getByRole('button',{name:'Back to service questions'}).isVisible(),false);
    await bot.getByRole('button',{name:'Return to original form'}).click();
    assert.equal(await p.getByLabel('Email address',{exact:true}).inputValue(),'qa@example.invalid');
    assert.equal(await p.getByLabel('Phone number',{exact:true}).inputValue(),'07700 900123');
    assert.equal(await p.locator('#customerPrivacy').isChecked(),true);
    assert.equal(requests.length,beforeHelp);
    // A change after an ambiguous send must not mint a fresh attempt or submit.
    const originalNotes=await p.locator('#customerNotes').inputValue();
    await p.locator('#customerNotes').fill(originalNotes+' Synthetic correction');
    await p.getByRole('button',{name:'Send request for review'}).click();
    assert.match(await p.locator('#requestResult').innerText(),/earlier send has an unknown outcome/);
    assert.equal(await p.evaluate(()=>window.bookingsFormState()),'outcome_unknown');
    assert.equal(await p.locator('#customerNotes').inputValue(),originalNotes+' Synthetic correction');
    assert.equal(requests.length,beforeHelp);
    await p.locator('#customerNotes').fill(originalNotes);
    // Real loopback Flask replays commit the same request; corrupt only the
    // browser-facing acknowledgement after the server has responded.
    const ack={reference:originalReference,status:'received',confirmed_booking:false};
    assert.match(originalReference,/^[0-9a-f]{32}$/);
    const malformedBodies=[
      ['blank reference',JSON.stringify({...ack,reference:''})],
      ['whitespace reference',JSON.stringify({...ack,reference:'   '})],
      ['short reference',JSON.stringify({...ack,reference:originalReference.slice(0,10)})],
      ['missing reference',JSON.stringify({status:'received',confirmed_booking:false})],
      ['wrong reference type',JSON.stringify({...ack,reference:123})],
      ['array reference',JSON.stringify({...ack,reference:[originalReference]})],
      ['blank body',''],['whitespace body','   '],['invalid JSON','{'],
      ['wrong status',JSON.stringify({...ack,status:'pending'})],
      ['wrong booking flag',JSON.stringify({...ack,confirmed_booking:true})]
    ];
    for(const [label,body] of malformedBodies){
      await p.route(intake,async route=>{
        assert.equal(route.request().postData(),originalBody,label+' exact payload and retry key');
        const response=await route.fetch();
        assert.ok(response.ok());
        assert.deepEqual(await response.json(),ack,label+' original native receipt');
        await route.fulfill({status:response.status(),contentType:'application/json',body});
      },{times:1});
      await p.getByRole('button',{name:'Send request for review'}).click();
      await p.waitForFunction(()=>window.bookingsFormState()==='outcome_unknown'&&!document.querySelector('#submitRequest').disabled);
      assert.match(await p.locator('#requestResult').innerText(),/couldn’t confirm whether your request was received/,label);
      assert.equal(await p.locator('#requestResult').evaluate(el=>el.classList.contains('request-success')),false,label);
      assert.equal(await p.locator('#customerNotes').inputValue(),originalNotes,label);
      assert.equal(await p.getByLabel('Email address',{exact:true}).inputValue(),'qa@example.invalid',label);
      assert.equal(await p.locator('#customerPrivacy').isChecked(),true,label);
    }
    // Deliberate native exact-form retry; bot neither sends nor creates an enquiry.
    let retryBody;
    await p.route(intake,route=>{retryBody=route.request().postData();return route.fallback()},{times:1});
    await p.getByRole('button',{name:'Send request for review'}).click();
    const receipt=p.getByText(/Request received. Reference:/);
    await receipt.waitFor();
    const originalReceipt=await receipt.innerText();
    assert.ok(originalReceipt.includes(originalReference.slice(0,10)));
    assert.equal(retryBody,originalBody);
    assert.equal(await p.evaluate(()=>window.bookingsFormState()),'receipt');
    assert.ok(await p.locator('#submitRequest').isDisabled());
    const beforeDuplicate=requests.length;
    await p.locator('#submitRequest').dispatchEvent('click');
    assert.equal(requests.length,beforeDuplicate,'receipt blocks duplicate sends');
    assert.deepEqual(fixtureCounts(originalReference),committedCounts,'all malformed acknowledgements and final retry preserve exactly one enquiry and retry identity');
    console.log('PUBLIC_INTAKE_BRANCH: lost reply and 11 malformed acknowledgements recovered original receipt; rows=1');
    const beforeReceiptHelp=requests.length;
    await p.getByRole('button',{name:'Open Tommy Tints Bot'}).click();
    assert.ok(await bot.locator('#tt-record-help').isVisible());
    assert.equal(await receipt.innerText(),originalReceipt);
    assert.equal(await bot.locator('.tt-discovery').isVisible(),false);
    assert.equal(await bot.getByRole('button',{name:'Return to original form'}).isVisible(),false);
    assert.equal(await bot.getByRole('button',{name:'Back to service questions'}).isVisible(),false);
    assert.equal(requests.length,beforeReceiptHelp);
    // Losing the displayed copy alone must not turn a verified receipt into a new request.
    await p.keyboard.press('Escape');
    await p.locator('#requestResult').evaluate(el=>{el.textContent='';});
    assert.equal(await p.evaluate(()=>window.bookingsFormState()),'receipt');
    await p.getByRole('button',{name:'Open Tommy Tints Bot'}).click();
    assert.ok(await bot.locator('#tt-record-help').isVisible());
    assert.equal(await bot.getByRole('button',{name:'Request a quote'}).isVisible(),false);
    assert.equal(await bot.getByRole('button',{name:'Return to original form'}).isVisible(),false);
    assert.equal(requests.length,beforeReceiptHelp);
    await p.keyboard.press('Escape');
    await p.locator('#requestResult').evaluate((el,value)=>{el.textContent=value;},originalReceipt);
    // route.fetch intercepts the first request before the existing request collector;
    // native retry is still asserted via the captured exact request body.
    const postCount=()=>requests.filter(([method,url])=>method==='POST'&&url.endsWith('/api/public/customer-request')).length;
    assert.equal(postCount(),1);
    // Explicit restart after the valid receipt must clear prior personal,
    // vehicle, property, scheduling, consent, and intent state.
    await p.locator('#restart').click();
    assert.ok(await p.locator('#home').isVisible());
    assert.equal(await p.evaluate(()=>window.bookingsFormState()),'unknown');
    for(const id of ['reg','make','model','year','propertyAddress','propertyWindows','date','time','customerName','customerEmail','customerPhone','customerNotes','customerWebsite']){
      assert.equal(await p.locator('#'+id).inputValue(),'',id+' cleared');
    }
    assert.equal(await p.locator('#customerPrivacy').isChecked(),false);
    assert.equal(await p.locator('#summary').innerText(),'');
    assert.equal(await p.locator('#workOptions button').count(),0);
    assert.equal(await p.locator('#requestResult').innerText(),'');
    await p.locator('#begin').click();
    await p.locator('#services').getByRole('button',{name:'Vehicle wrapping'}).click();
    await p.getByRole('button',{name:'Continue'}).click();
    await p.getByRole('button',{name:'Continue'}).click();
    assert.ok(await p.locator('#stage2').isVisible(),'blank vehicle cannot advance');
    assert.equal(postCount(),1);
    await p.locator('#make').fill('Synthetic make B');
    await p.locator('#model').fill('Synthetic model B');
    await p.getByRole('button',{name:'Continue'}).click();
    await p.locator('#date').fill(testDate);
    await p.locator('#time').selectOption('12:00');
    await p.getByRole('button',{name:'Review Request'}).click();
    await p.locator('#submitRequest').click();
    assert.equal(await p.locator('#requestResult').innerText(),'Enter your full name.');
    assert.equal(postCount(),1,'blank contact details cannot submit');
    assert.deepEqual(fixtureCounts(originalReference),committedCounts);
    console.log('PUBLIC_INTAKE_BRANCH: blank restart added zero enquiries; rows=1');
    await p.locator('#customerName').fill('Synthetic guest B');
    await p.locator('#customerEmail').fill('second@example.invalid');
    await p.locator('#customerPhone').fill('07700 900124');
    await p.locator('#customerNotes').fill('Synthetic notes B');
    await p.locator('#customerPrivacy').check();
    const secondResponse=p.waitForResponse(response=>response.url()===intake&&response.request().method()==='POST');
    await p.locator('#submitRequest').click();
    const secondReply=await secondResponse;
    assert.ok(secondReply.ok());
    const secondAck=await secondReply.json();
    await p.waitForFunction(()=>window.bookingsFormState()==='receipt');
    assert.match(secondAck.reference,/^[0-9a-f]{32}$/);
    assert.notEqual(secondAck.reference,originalReference);
    const payloadA=JSON.parse(originalBody),payloadB=secondReply.request().postDataJSON();
    assert.equal(payloadA.kind,'quote');assert.equal(payloadB.kind,'booking');
    assert.notEqual(payloadA.retry_token,payloadB.retry_token);
    assert.equal(postCount(),2);
    const afterB=fixtureCounts(originalReference);
    assert.equal(afterB.rows,2,'fresh fixture must contain exactly two enquiries');
    assert.deepEqual(afterB,{...committedCounts,rows:2});
    const {DatabaseSync}=require('node:sqlite');
    const db=new DatabaseSync(fixtureDb,{readOnly:true});
    try{
      const read=db.prepare('SELECT id,kind,name,email,phone,service,vehicle_make,vehicle_model,vehicle_year,registration,preferred_date,preferred_time,notes,status FROM customer_requests WHERE id=?');
      for(const [ref,body] of [[originalReference,payloadA],[secondAck.reference,payloadB]]){
        assert.deepEqual({...read.get(ref)},{id:ref,kind:body.kind,name:body.name,email:body.email,phone:body.phone,service:body.service,vehicle_make:body.make,vehicle_model:body.model,vehicle_year:body.year,registration:body.registration,preferred_date:body.date,preferred_time:body.time,notes:body.notes,status:'new'});
        assert.equal(db.prepare('SELECT count(*) AS n FROM customer_request_retries WHERE request_id=?').get(ref).n,1);
        assert.equal(db.prepare('SELECT count(*) AS n FROM customer_request_drafts WHERE request_id=?').get(ref).n,0);
      }
    }finally{db.close()}
    assert.equal(payloadB.email,'second@example.invalid');assert.equal(payloadB.registration,'');
    assert.equal(payloadB.notes,'Synthetic notes B');
    assert.equal(payloadB.privacy_acknowledged,true);
    console.log('PUBLIC_INTAKE_BRANCH: PASS; distinct receipt and retry identity; verified saved contents; rows=2');
    // Separate opt-in gate: real same-tab reload after a committed but lost reply.
    // Three fictional requests exhaust the normal new-request IP budget; the
    // fourth intent is observed before transport, never a throttle bypass.
    if(process.env.TEST_PUBLIC_RELOAD_BOUNDARY==='true'){
      const markerKey='tt-bookings-unconfirmed-send-v1';
      const blankIds=['reg','make','model','year','propertyAddress','propertyWindows','date','time','customerName','customerEmail','customerPhone','customerNotes','customerWebsite'];
      async function fillQuote(letter,email,phone){
        await p.locator('#quote').click();
        await p.locator('#services').getByRole('button',{name:'Vehicle wrapping'}).click();
        await p.getByRole('button',{name:'Continue'}).click();
        await p.locator('#make').fill('Synthetic make '+letter);
        await p.locator('#model').fill('Synthetic model '+letter);
        await p.getByRole('button',{name:'Continue'}).click();
        await p.getByRole('button',{name:'Review Request'}).click();
        await p.locator('#customerName').fill('Synthetic guest '+letter);
        await p.locator('#customerEmail').fill(email);
        await p.locator('#customerPhone').fill(phone);
        await p.locator('#customerNotes').fill('Synthetic notes '+letter);
        await p.locator('#customerPrivacy').check();
      }
      await p.locator('#restart').click();
      await fillQuote('C','third@example.invalid','07700 900125');
      let committedBody,committedReference;
      await p.route(intake,async route=>{
        assert.equal(route.request().method(),'POST');
        committedBody=route.request().postDataJSON();
        assert.equal(await p.evaluate(key=>sessionStorage.getItem(key),markerKey),'pending','marker exists before transport');
        const response=await route.fetch();
        assert.equal(response.status(),201);
        const ack=await response.json();
        assert.equal(ack.status,'received');
        assert.equal(ack.confirmed_booking,false);
        committedReference=ack.reference;
        await route.abort('failed');
      },{times:1});
      await p.locator('#submitRequest').click();
      await p.waitForFunction(()=>window.bookingsFormState()==='outcome_unknown'&&!document.querySelector('#submitRequest').disabled);
      assert.match(committedReference,/^[0-9a-f]{32}$/);
      const committedThird=fixtureCounts(committedReference);
      assert.equal(committedThird.rows,3);
      assert.equal(committedThird.retries,1);
      assert.equal(committedThird.drafts,0);
      const verifyStorage=async()=>{
        const stored=await p.evaluate(key=>({marker:sessionStorage.getItem(key),all:JSON.stringify([Object.entries(sessionStorage),Object.entries(localStorage)])}),markerKey);
        assert.equal(stored.marker,'pending');
        for(const secret of [committedBody.email,committedBody.name,committedBody.phone,committedBody.notes,committedBody.retry_token,committedReference]){
          assert.equal(stored.all.includes(secret),false,'status-only storage must not contain request details');
        }
      };
      await verifyStorage();
      let unexpectedPosts=0;
      const blockIntake=async route=>{
        if(route.request().method()!=='POST')return route.fallback();
        unexpectedPosts++;
        await route.abort('failed');
      };
      await p.route(intake,blockIntake);
      await p.reload({waitUntil:'networkidle'});
      assert.ok(await p.locator('#home').isVisible());
      assert.ok(await p.locator('#reloadRecovery').isVisible());
      assert.match(await p.locator('#reloadRecovery').innerText(),/cannot recover the original form or confirm its receipt/);
      assert.equal(await p.evaluate(()=>window.bookingsFormState()),'reload_outcome_unknown');
      assert.equal(await p.evaluate(()=>window.bookingsMayReloadForUpdate()),false);
      assert.equal(await p.locator('#requestResult').textContent(),'');
      assert.ok(await p.locator('#begin').isDisabled());
      assert.ok(await p.locator('#quote').isDisabled());
      await verifyStorage();
      // Even restored valid contact details and direct event dispatch must
      // not allow a send or resume the old flow while recovery is unresolved.
      await p.evaluate(body=>{
        for(const [id,v] of Object.entries({customerName:body.name,customerEmail:body.email,customerPhone:body.phone,customerNotes:body.notes,make:body.make,model:body.model,reg:'SYNTHC',propertyAddress:'Synthetic property C',propertyWindows:'Synthetic windows C'}))document.getElementById(id).value=v;
        document.getElementById('customerPrivacy').checked=true;
      },committedBody);
      for(const id of ['begin','quote','submitRequest'])await p.locator('#'+id).dispatchEvent('click');
      assert.ok(await p.locator('#home').isVisible());
      assert.equal(await p.evaluate(()=>window.bookingsFormState()),'reload_outcome_unknown');
      // A denied marker clear must leave the warning and guard in place.
      await p.evaluate(key=>{
        const original=Storage.prototype.removeItem;
        window.__restoreTestRemoveItem=()=>{Storage.prototype.removeItem=original;delete window.__restoreTestRemoveItem};
        Storage.prototype.removeItem=function(k){if(this===sessionStorage&&k===key)throw new DOMException('Synthetic storage denial','SecurityError');return original.call(this,k)};
      },markerKey);
      try{
        await p.locator('#reloadNewIntent').click();
        assert.ok(await p.locator('#reloadRecovery').isVisible());
        assert.match(await p.locator('#reloadRecoveryError').innerText(),/could not be cleared/);
        assert.ok(await p.locator('#begin').isDisabled());
        assert.equal(await p.evaluate(()=>window.bookingsFormState()),'reload_outcome_unknown');
        await verifyStorage();
      }finally{await p.evaluate(()=>window.__restoreTestRemoveItem())}
      assert.equal(unexpectedPosts,0);
      assert.deepEqual(fixtureCounts(committedReference),committedThird);
      await p.locator('#reloadNewIntent').click();
      assert.equal(await p.locator('#reloadRecovery').isVisible(),false);
      assert.equal(await p.evaluate(key=>sessionStorage.getItem(key),markerKey),null);
      assert.equal(await p.evaluate(()=>window.bookingsFormState()),'unknown');
      assert.ok(await p.locator('#home').isVisible());
      for(const id of blankIds)assert.equal(await p.locator('#'+id).inputValue(),'',id+' cleared after explicit different intent');
      assert.equal(await p.locator('#customerPrivacy').isChecked(),false);
      assert.equal(await p.locator('#summary').innerText(),'');
      assert.equal(await p.locator('#workOptions button').count(),0);
      assert.equal(unexpectedPosts,0);
      assert.deepEqual(fixtureCounts(committedReference),committedThird);
      // Verify a genuinely different intent creates fresh details and token,
      // but intercept it before the server's normal throttle; no fourth row.
      await fillQuote('D','fourth@example.invalid','07700 900126');
      await p.unroute(intake,blockIntake);
      let freshBody;
      await p.route(intake,async route=>{freshBody=route.request().postDataJSON();await route.abort('failed')},{times:1});
      await p.locator('#submitRequest').click();
      await p.waitForFunction(()=>window.bookingsFormState()==='outcome_unknown'&&!document.querySelector('#submitRequest').disabled);
      assert.equal(freshBody.email,'fourth@example.invalid');
      assert.equal(freshBody.notes,'Synthetic notes D');
      assert.equal(freshBody.registration,'');
      assert.notEqual(freshBody.retry_token,committedBody.retry_token);
      assert.deepEqual(fixtureCounts(committedReference),committedThird);
      // Clear this intercepted fixture marker only, before the unrelated shop
      // tests. The app's real warning/clear behaviour was exercised above.
      await p.evaluate(key=>sessionStorage.removeItem(key),markerKey);
      console.log('PUBLIC_RELOAD_BOUNDARY: PASS; committed third enquiry, same-tab reload blocks all sends, failed clear stays blocked, explicit different intent starts blank; fresh fourth intent intercepted before transport; rows=3');
    }else{
      console.log('PUBLIC_RELOAD_BOUNDARY: SKIPPED (TEST_PUBLIC_RELOAD_BOUNDARY not true)');
    }
  }else{
    console.log('PUBLIC_INTAKE_BRANCH: SKIPPED (TEST_PUBLIC_INTAKE not true)');
  }
  assert.deepEqual(errors,[]);
  console.log('390px browser: local answers, no input in network/storage, Escape/focus, quote handoff and untouched form passed');
  await p.goto(host+'/book/shop',{waitUntil:'networkidle'});
  await p.getByRole('button',{name:'Open Tommy Tints Bot'}).click();
  await p.getByRole('dialog').getByLabel('Ask about a service').fill('Which services do you offer for dents?');
  await p.getByRole('dialog').getByRole('button',{name:'Ask',exact:true}).click();
  assert.match(await p.getByRole('dialog').locator('.tt-message').innerText(),/dents/);
  await p.getByRole('dialog').getByRole('button',{name:'Request a time'}).click();
  await p.waitForURL('**/static/customer-booking-preview.html');
  assert.deepEqual(errors,[]);
  console.log('Shop launcher, local answers and Bookings handoff passed');
 }finally{await browser.close()}
})().catch(e=>{console.error(e);process.exitCode=1});
