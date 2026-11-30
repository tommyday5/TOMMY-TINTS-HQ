"use strict";

function renderJobActuals(host, jobId, actuals, loadingMessage) {
  const doc = host.ownerDocument;
  function node(tag, value) {
    const el = doc.createElement(tag);
    el.textContent = value;
    return el;
  }
  const money = pence => new Intl.NumberFormat("en-GB", {style: "currency", currency: "GBP"}).format(pence / 100);
  const duration = minutes => {
    const hours = Math.floor(minutes / 60);
    const rest = minutes % 60;
    return hours ? hours + "h" + (rest ? " " + rest + "m" : "") : rest + "m";
  };

  host.replaceChildren(node("h4", "Time and job costs"));
  const stats = doc.createElement("dl");
  function figure(label, value, over) {
    const item = doc.createElement("div");
    if (over) item.className = "job-overrun";
    item.append(node("dt", label), node("dd", value));
    stats.append(item);
  }
  const base = "/hq/work/" + encodeURIComponent(jobId);
  const links = doc.createElement("div");
  links.className = "job-actual-actions";
  function link(label, path) {
    const a = node("a", label);
    a.href = base + path;
    links.append(a);
  }
  const state = actuals && actuals.open_timer_state;
  if (actuals) {
    if (Number.isInteger(actuals.saved_minutes)) figure("Saved labour", duration(actuals.saved_minutes));
    if (Number.isInteger(actuals.expected_minutes)) figure(actuals.expected_source || "Expected time", duration(actuals.expected_minutes));
    if (Number.isInteger(actuals.timer_allowance_minutes) && actuals.timer_allowance_minutes !== actuals.expected_minutes) {
      figure("Current timer allowance", duration(actuals.timer_allowance_minutes));
    }
    if (Number.isInteger(actuals.variance_minutes)) {
      const difference = actuals.variance_minutes;
      const value = difference === 0 ? "On estimate" : duration(Math.abs(difference)) + (difference > 0 ? " over" : " under");
      figure("Time against estimate", value, difference > 0);
    }
    if (Number.isInteger(actuals.labour_cost_pence)) figure("Internal labour cost", money(actuals.labour_cost_pence));
    if (Number.isInteger(actuals.overrun_labour_cost_pence) && actuals.variance_minutes > 0) {
      figure("Labour cost of extra time", money(actuals.overrun_labour_cost_pence), true);
    }
    if (Number.isInteger(actuals.recorded_cost_pence)) figure("Total recorded job costs", money(actuals.recorded_cost_pence));
    if (Number.isInteger(actuals.approved_price_pence)) figure("Agreed job price", money(actuals.approved_price_pence));
    if (Number.isInteger(actuals.recorded_contribution_pence)) {
      figure("Agreed price less recorded costs", money(actuals.recorded_contribution_pence));
    }
    if (stats.childElementCount) host.append(stats);
    if (actuals.saved_minutes === null) host.append(node("p", "No labour time saved to this job yet."));
    if (actuals.missing_rate_count > 0) {
      const count = actuals.missing_rate_count;
      const known = Number.isInteger(actuals.known_labour_cost_pence) ? " • " + money(actuals.known_labour_cost_pence) + " costed so far." : ".";
      host.append(node("p", count + (count === 1 ? " time entry needs" : " time entries need") + " an internal hourly cost" + known));
      link(actuals.can_edit_time ? "Add missing cost rate" : "View saved time entries", "/time?rates=missing#saved-time-entries");
    }
    if (state === "review") host.append(node("p", "A finished timer session is waiting to be saved to this job."));
    if (state === "running" || state === "paused") host.append(node("p", "The current timer is " + state + ". Its time will appear here when saved."));
  } else {
    host.append(node("p", loadingMessage));
  }
  const timerLabel = actuals && actuals.can_edit_time === false ? "View job time" : "Job timer";
  link(state === "review" ? "Review and save time" : timerLabel, "/time");
  link("Full job costs", "/costs#actual-time-costs");
  link("Customer labour PDF", "/labour-breakdown");
  host.append(links);
}

if (typeof module !== "undefined" && module.exports) module.exports = renderJobActuals;
