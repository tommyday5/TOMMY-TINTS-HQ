/* Isolated private-device worker; no cache, fetch interception or payload text. */
"use strict";
const notices = Object.freeze({
  timer: Object.freeze({body: "Open HQ to review a private workshop alert.", tag: "hq-private-workshop-alert", route: "/hq/timer/alerts"}),
  today: Object.freeze({body: "Open HQ to review your Today checklist.", tag: "hq-private-today-reminder", route: "/hq/today"}),
  today_test: Object.freeze({body: "This is a test notification. No action is needed.", tag: "hq-private-push-test", route: "/hq/timer/alerts/push/"})
});
self.addEventListener("push", event => {
  // Preserve the legacy payload-free timer notice. Typed payloads must be allowlisted.
  let kind = "timer";
  if (event.data) {
    try { kind = event.data.json()?.kind; } catch (_) { return; }
  }
  if (kind !== "timer" && kind !== "today" && kind !== "today_test") return;
  const notice = notices[kind];
  event.waitUntil(self.registration.showNotification("Tommy Tints HQ", {
    body: notice.body, tag: notice.tag, icon: "/hq-icon-180.png"
  }));
});
self.addEventListener("notificationclick", event => {
  event.notification.close();
  const tag = event.notification.tag;
  const notice = tag === notices.today.tag ? notices.today :
    tag === notices.timer.tag ? notices.timer :
    tag === notices.today_test.tag ? notices.today_test : null;
  if (notice) event.waitUntil(self.clients.openWindow(notice.route));
});
