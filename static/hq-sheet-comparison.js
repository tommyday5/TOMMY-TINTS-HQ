"use strict";

function createSheetComparison(doc, job) {
  const panel = doc.createElement("details");
  const heading = doc.createElement("summary");
  heading.textContent = "Compare with Jobs sheet";
  const body = doc.createElement("div");
  body.className = "sheet-compare-body";
  body.setAttribute("aria-live", "polite");
  panel.append(heading, body);
  let fetched = false;
  let loading = false;

  function tip(text) {
    const p = doc.createElement("p");
    p.textContent = text;
    body.append(p);
  }
  function addLink(label, href) {
    const a = doc.createElement("a");
    a.textContent = label;
    a.href = href;
    body.append(a);
  }
  function findInSheets() {
    const query = job.job_ref || job.registration || job.make || "";
    addLink("Browse older Sheets jobs", "/?" + new URLSearchParams({page:"jobs", source:"sheets", sheet_q:query}));
  }
  const money = pence => Number.isInteger(pence)
    ? new Intl.NumberFormat("en-GB", {style:"currency",currency:"GBP"}).format(pence / 100) : "Unrecorded";
  function minutes(value) {
    if (!Number.isInteger(value)) return "Unrecorded";
    const hours = Math.floor(value / 60);
    const rest = value % 60;
    return (hours ? hours + "h" : "") + (rest || !hours ? (hours ? " " : "") + rest + "m" : "");
  }
  function sheetTime(hours) {
    if (hours == null || hours === "" || !Number.isFinite(Number(hours))) return "Unrecorded";
    return minutes(Math.round(Number(hours) * 60));
  }
  function show(result) {
    body.replaceChildren();
    if (result.state !== "verified") {
      const explanations = {
        unlinked: "This job has no verified link to a worksheet row.",
        duplicate: "This reference appears on more than one worksheet row. Open the original rows to check them.",
        moved: "The original job reference has moved to another worksheet row.",
        missing: "The original job reference could not be found on its saved worksheet row.",
        identity_changed: "The customer, vehicle or work details no longer match the saved source.",
        unverified: "HQ could not verify this worksheet row."
      };
      tip(explanations[result.state] || explanations.unverified);
      findInSheets();
      return;
    }
    const row = result.sheet_job;
    const sheet = row.worksheet;
    tip("Verified source · " + row.job_id + " · Jobs worksheet row " + row.sheet_row);
    const table = doc.createElement("table");
    table.setAttribute("aria-label", "Worksheet and HQ job figures");
    const tr = table.createTHead().insertRow();
    for (const label of ["", "Jobs sheet", "HQ job"]) {
      const th = doc.createElement("th");
      th.scope = "col";
      th.textContent = label || "Measure";
      tr.append(th);
    }
    const rows = table.createTBody();
    function metric(label, fromSheet, fromHQ) {
      const r = rows.insertRow();
      const h = doc.createElement("th");
      h.scope = "row";
      h.textContent = label;
      r.append(h);
      r.insertCell().textContent = fromSheet;
      r.insertCell().textContent = fromHQ;
    }
    metric("Expected time", sheetTime(sheet.quoted_hours), minutes(result.hq.expected_minutes));
    metric("Actual time", sheetTime(sheet.actual_hours), minutes(result.hq.saved_minutes));
    metric("Quoted / agreed price", money(sheet.quoted_price_pence), money(result.hq.approved_price_pence));
    body.append(table);
    tip("The worksheet shows its quoted price. The HQ column uses the approved job price and time saved to this job.");
    addLink("Open worksheet job figures", "/?" + new URLSearchParams({page:"jobs", source:"sheets", sheet_q:row.job_id}));
  }
  async function load() {
    if (!panel.open || loading || fetched) return;
    loading = true;
    body.replaceChildren();
    tip("Checking the original worksheet row…");
    try {
      const response = await fetch("/api/hq/work-records/" + encodeURIComponent(job.id) + "/sheet-comparison", {
        credentials:"same-origin", headers:{"Accept":"application/json"}
      });
      if (response.status === 401) {
        body.replaceChildren();
        tip("Google Sheets needs to be connected to read this job.");
        addLink("Connect Google Sheets", "/auth/sheets/connect");
        return;
      }
      if (!response.ok) throw Error("unavailable");
      show(await response.json());
      fetched = true;
    } catch {
      body.replaceChildren();
      tip("Couldn’t load the comparison.");
      const retry = doc.createElement("button");
      retry.type = "button";
      retry.textContent = "Try again";
      retry.addEventListener("click", load);
      body.append(retry);
    } finally {
      loading = false;
    }
  }
  panel.addEventListener("toggle", load);
  return panel;
}
