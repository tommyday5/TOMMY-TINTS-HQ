const test = require("node:test");
const assert = require("node:assert/strict");
const render = require("../static/hq-job-actuals.js");

class Element {
  constructor(tag) {
    this.tag = tag;
    this.children = [];
    this.textContent = "";
    this.ownerDocument = {createElement: tag => new Element(tag)};
  }
  append(...nodes) { this.children.push(...nodes); }
  replaceChildren(...nodes) { this.children = nodes; }
  get childElementCount() { return this.children.length; }
  all() { return [this, ...this.children.flatMap(el => el.all())]; }
}

function summary(actuals) {
  const host = new Element("section");
  render(host, "abc", actuals, "Loading saved time and costs…");
  const elements = host.all();
  return {
    text: elements.map(el => el.textContent).join(" "),
    links: Object.fromEntries(elements.filter(el => el.tag === "a").map(el => [el.textContent, el.href]))
  };
}

test("shows cost of extra saved time separately from the agreed price", () => {
  const result = summary({saved_minutes:150, expected_minutes:120, expected_source:"Workshop plan", timer_allowance_minutes:150,
    variance_minutes:30, labour_cost_pence:6000, overrun_labour_cost_pence:1200,
    approved_price_pence:35000, missing_rate_count:0});
  assert.match(result.text, /Saved labour.*2h 30m.*Workshop plan.*2h.*30m over/);
  assert.match(result.text, /Current timer allowance.*2h 30m/);
  assert.match(result.text, /Internal labour cost.*£60.00.*Labour cost of extra time.*£12.00/);
  assert.match(result.text, /Agreed job price.*£350.00/);
  assert.equal(result.links["Full job costs"], "/hq/work/abc/costs#actual-time-costs");
  assert.equal(result.links["Customer labour PDF"], "/hq/work/abc/labour-breakdown");
});

test("links an unfinished review and unknown cost to the exact source entry", () => {
  const empty = summary({saved_minutes:null, open_timer_state:"review", expected_minutes:120});
  assert.match(empty.text, /No labour time saved/);
  assert.equal(empty.links["Review and save time"], "/hq/work/abc/time");
  assert.doesNotMatch(empty.text, /£0.00/);
  const missing = summary({can_edit_time:true, saved_minutes:120, missing_rate_count:1, known_labour_cost_pence:0, labour_cost_pence:null});
  assert.match(missing.text,/1 time entry needs an internal hourly cost/);
  assert.equal(missing.links["Add missing cost rate"], "/hq/work/abc/time?rates=missing#saved-time-entries");
  assert.doesNotMatch(missing.text, /Internal labour cost.*£/);
});
