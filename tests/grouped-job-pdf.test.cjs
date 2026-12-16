const test=require('node:test'),assert=require('node:assert/strict'),vm=require('node:vm'),fs=require('node:fs');
const src=fs.readFileSync('static/grouped-job-pdf.js','utf8');
test('job limit counts choices carried from earlier pages and allows deselection', () => {
  const choices = [{checked: true}, {checked: false}];
  let update;
  const picker = {
    querySelectorAll(selector) {
      return selector.includes('checkbox') ? choices : Array(19);
    },
    addEventListener(event, handler) {
      if (event === 'change') update = handler;
    }
  };
  const nodes = {jobPicker: picker, selectionCount: {}, clearSelected: {}};
  vm.runInNewContext(src, {document: {getElementById: id => nodes[id]}});
  assert.equal(nodes.selectionCount.textContent, '20 of 20 jobs selected.');
  assert.equal(nodes.clearSelected.hidden, false);
  assert.equal(choices[0].disabled, false);
  assert.equal(choices[1].disabled, true);
  choices[0].checked = false;
  update();
  assert.equal(nodes.selectionCount.textContent, '19 of 20 jobs selected.');
  assert.equal(choices[1].disabled, false);
});
