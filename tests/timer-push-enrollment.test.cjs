const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const vm = require("node:vm");
const path = require("node:path");

function source(name) {
  return fs.readFileSync(path.join(__dirname, "..", "static", name), "utf8");
}

function fixture({ supported = true, saved = true } = {}) {
  const events = [];
  const scope = "/hq/timer/alerts/push/";
  const origin = "https://hq.example.invalid";
  const elements = {};
  for (const id of ["push-enrollment", "push-prepare", "push-enable", "push-status"]) {
    elements[id] = { disabled: id === "push-enable", textContent: "",
      addEventListener(type, fn) { this[type] = fn; } };
  }
  elements["push-enrollment"].dataset = { key: "BA", csrf: "synthetic-csrf", operationId: "synthetic-operation" };
  const registration = {
    scope: origin + scope,
    pushManager: { subscribe(options) {
      events.push(["subscribe", options]);
      return Promise.resolve({ toJSON() {
        return { endpoint: "https://web.push.apple.com/synthetic", keys: { p256dh: "public", auth: "secret" } };
      } });
    } }
  };
  const context = {
    document: { getElementById: id => elements[id] },
    window: supported ? { isSecureContext: true, PushManager: {}, Notification: {} } : { isSecureContext: false },
    navigator: { serviceWorker: {
      register(url, options) { events.push(["register",url,options]); return Promise.resolve(registration); },
      ready: Promise.resolve(registration)
    } },
    location: { origin, reload() { events.push(["reload"]); } },
    fetch(url, options) { events.push(["post",url,options]); return Promise.resolve({
      ok: saved, json: async () => ({enrolled: saved})
    }); },
    atob, URL, URLSearchParams, Uint8Array
  };
  vm.runInNewContext(source("timer-push-enrollment.js"), context);
  return { events, elements };
}

test("device setup does not subscribe until explicit owner gesture", async () => {
  const { events, elements } = fixture();
  assert.equal(events.length, 0);
  assert.equal(elements["push-enable"].disabled, true);
  await elements["push-prepare"].click();
  assert.equal(events.length, 1);
  assert.equal(events[0][0], "register");
  assert.equal(events[0][1], "/hq/timer/alerts/push/sw.js");
  assert.equal(events[0][2].scope, "/hq/timer/alerts/push/");
  assert.equal(elements["push-enable"].disabled, false);
  await elements["push-enable"].click();
  assert.equal(events[1][0], "subscribe");
  assert.equal(events[1][1].userVisibleOnly, true);
  assert.equal(events[2][0], "post");
  const options = events[2][2];
  assert.equal(options.redirect, "error");
  assert.equal(options.credentials, "same-origin");
  assert.equal(options.body.get("consent"), "yes");
  assert.equal(options.body.get("operation_id"), "synthetic-operation");
  assert.equal(options.body.get("csrf"), "synthetic-csrf");
  assert.equal(events[3][0], "reload");
});

test("unsupported browser and failed private save never claim enrollment", async () => {
  const unsupported = fixture({supported:false});
  await unsupported.elements["push-prepare"].click();
  assert.equal(unsupported.events.length,0);
  assert.match(unsupported.elements["push-status"].textContent,/unavailable/);
  const failed = fixture({saved:false});
  await failed.elements["push-prepare"].click();
  await failed.elements["push-enable"].click();
  assert.equal(failed.events.some(e => e[0] === "reload"),false);
  assert.match(failed.elements["push-status"].textContent,/not confirmed/);
  assert.equal(failed.elements["push-enable"].disabled,false);
});

test("isolated worker accepts only typed notices and legacy timer without payload", async () => {
  const listeners = {}, notifications = [], navigation = [];
  const self = {
    addEventListener: (type, fn) => { listeners[type] = fn; },
    registration: { showNotification: async (title, options) => notifications.push({title,options}) },
    clients: { openWindow: async url => navigation.push(url) }
  };
  vm.runInNewContext(source("timer-push-sw.js"), {self});
  assert.equal(listeners.fetch, undefined);
  const push = async data => {
    let pending;
    listeners.push({data, waitUntil(p) { pending = p; }});
    await pending;
  };
  await push(undefined);
  await push({json: () => ({kind:"timer", body:"Private synthetic", url:"https://evil.invalid/"})});
  await push({json: () => ({kind:"today", body:"Private synthetic", url:"https://evil.invalid/"})});
  await push({json: () => ({kind:"today_test", body:"Private synthetic", url:"https://evil.invalid/"})});
  await push({json: () => ({kind:"unknown"})});
  await push({json: () => ({})});
  await push({json: () => { throw new Error("Invalid"); }});
  assert.equal(notifications.length,4);
  assert.equal(notifications[0].options.tag,"hq-private-workshop-alert");
  assert.equal(notifications[1].options.body,"Open HQ to review a private workshop alert.");
  assert.equal(notifications[2].options.tag,"hq-private-today-reminder");
  assert.equal(notifications[2].options.body,"Open HQ to review your Today checklist.");
  assert.equal(notifications[2].title,"Tommy Tints HQ");
  assert.equal(notifications[3].options.tag,"hq-private-push-test");
  assert.equal(notifications[3].options.body,"This is a test notification. No action is needed.");
  assert.doesNotMatch(JSON.stringify(notifications), /Private synthetic|evil.invalid/);
  for (const tag of ["hq-private-workshop-alert","hq-private-today-reminder","hq-private-push-test","unknown"]) {
    let pending, closed = false;
    listeners.notificationclick({notification:{tag,data:{url:"https://evil.invalid/"},close(){closed=true;}},waitUntil(p){pending=p;}});
    await pending;
    assert.equal(closed,true);
  }
  assert.deepEqual(navigation,["/hq/timer/alerts","/hq/today","/hq/timer/alerts/push/"]);
});
