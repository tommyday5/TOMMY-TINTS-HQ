"use strict";

// The shell's existing tools use replaceChildren, including during startup.
if (typeof Element !== "undefined" && !Element.prototype.replaceChildren) {
  Object.defineProperty(Element.prototype, "replaceChildren", {
    configurable: true,
    writable: true,
    value(...nodes) {
      this.textContent = "";
      this.append(...nodes);
    },
  });
}

function hqShellNavigation(browser, titles, activate) {
  let lastAddress;

  function restore(fromClick = false) {
    const url = new URL(browser.location.href);
    if (lastAddress === url.href) return;
    lastAddress = url.href;
    const target = url.searchParams.get("page") || url.hash.slice(1);
    const page = Object.prototype.hasOwnProperty.call(titles, target) ? target : "overview";
    if (page === "timer") {
      browser.location.replace("/hq/timer");
      return;
    }
    activate(page, url.searchParams, fromClick);
  }

  function go(page) {
    if (!Object.prototype.hasOwnProperty.call(titles, page)) return;
    if (page === "timer") {
      browser.location.assign("/hq/timer");
      return;
    }
    const url = new URL(browser.location.href);
    if (page === "overview") url.searchParams.delete("page");
    else url.searchParams.set("page", page);
    url.searchParams.delete("source");
    url.searchParams.delete("sheet_q");
    url.searchParams.delete("job_id");
    url.searchParams.delete("return_to");
    url.hash = "";
    if (url.href !== browser.location.href) browser.history.pushState(null, "", url.href);
    restore(true);
  }

  browser.addEventListener("popstate", () => restore());
  browser.addEventListener("hashchange", () => restore());
  return {go, restore};
}
