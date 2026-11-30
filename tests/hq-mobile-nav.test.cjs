const { test } = require("node:test");
const assert = require("node:assert/strict");
const { readFileSync } = require("node:fs");
const vm = require("node:vm");

const shellSource = readFileSync("static/hq-shell-navigation.js", "utf8");
const moreSource = readFileSync("static/hq-mobile-nav.js", "utf8");

function shell(path) {
  const history = [new URL(path, "https://hq.example").href];
  const listeners = {};
  const activated = [];
  const redirects = [];
  let index = 0;
  const browser = {
    location: {
      get href() { return history[index]; },
      assign: url => redirects.push(["assign", url]),
      replace: url => redirects.push(["replace", url]),
    },
    history: {
      pushState(_state, _title, url) {
        history.splice(index + 1, Infinity, url);
        index++;
      },
    },
    addEventListener(name, handler) { listeners[name] = handler; },
  };
  const navigation = vm.runInNewContext(shellSource + "\nhqShellNavigation", {URL})(
    browser, {overview: "Home", jobs: "Jobs", calculator: "Quote", timer: "Timer", settings: "Settings"},
    (page, params) => activated.push([page, params.get("job_id"), params.get("source")])
  );
  navigation.restore();
  return {navigation, activated, redirects, history, browser, listeners,
    back() { index--; listeners.popstate(); }, forward() { index++; listeners.popstate(); }};
}

test("direct job card, tools and Back/Forward keep the right selection without duplicate entries", () => {
  const ui = shell("/?page=jobs&job_id=123");
  ui.navigation.go("calculator");
  assert.equal(new URL(ui.browser.location.href).search, "?page=calculator");
  ui.navigation.go("calculator");
  assert.equal(ui.history.length, 2);
  ui.back();
  ui.forward();
  ui.navigation.go("overview");
  assert.equal(new URL(ui.browser.location.href).search, "");
  assert.deepEqual(ui.activated, [
    ["jobs", "123", null], ["calculator", null, null], ["jobs", "123", null],
    ["calculator", null, null], ["overview", null, null],
  ]);
});

test("history restores the Sheets shortcut, and the Jobs sidebar opens the ordinary list", () => {
  const ui = shell("/?page=jobs&source=sheets");
  ui.navigation.go("jobs");
  assert.equal(new URL(ui.browser.location.href).search, "?page=jobs");
  ui.back();
  assert.deepEqual(ui.activated, [
    ["jobs", null, "sheets"], ["jobs", null, null], ["jobs", null, "sheets"],
  ]);
});

test("direct and hash tool links restore, unsupported panes fall back and timer uses its main route", () => {
  const hash = shell("/#settings");
  hash.listeners.hashchange();
  assert.deepEqual(hash.activated, [["settings", null, null]]);
  assert.deepEqual(shell("/?page=__proto__").activated, [["overview", null, null]]);
  assert.deepEqual(shell("/?page=timer").redirects, [["replace", "/hq/timer"]]);
  hash.navigation.go("timer");
  assert.deepEqual(hash.redirects, [["assign", "/hq/timer"]]);
});

test("More closes on Escape with focus restored, on an outside tap and on a returned page", () => {
  let focused = false;
  const link = {closest: () => true};
  const menu = {open: true, contains: el => el === link, querySelector: () => ({focus() { focused = true; }})};
  const events = {};
  vm.runInNewContext(moreSource, {
    window: {addEventListener(name, handler) { events[name] = handler; }},
    document: {querySelector: () => menu, addEventListener(name, handler) { events[name] = handler; }},
  });
  events.keydown({key: "Escape"});
  assert.equal(menu.open, false);
  assert.equal(focused, true);
  menu.open = true;
  events.click({target: {}});
  assert.equal(menu.open, false);
  menu.open = true;
  events.click({target: link});
  assert.equal(menu.open, false);
  menu.open = true;
  events.pageshow();
  assert.equal(menu.open, false);
});
