'use strict';
const test = require('node:test');
const assert = require('node:assert/strict');
const {reply} = require('../static/tommy-bot.js');

test('specific parts disambiguate wheel scuffs and residential tint', () => {
  assert.match(reply('Can you repair my scuffed alloy wheel?'), /alloy wheel refurbishment/);
  assert.doesNotMatch(reply('Can you repair my scuffed alloy wheel?'), /dents/);
  assert.match(reply('Tinting a conservatory'), /residential window film/);
  assert.doesNotMatch(reply('Tinting a conservatory'), /vehicle window/);
});
test('only offers public service guidance and review', () => {
  assert.match(reply('How much is a wrap?'), /can’t confirm a price/);
  assert.match(reply('Can I book a tint today?'), /isn’t a confirmed appointment/);
  assert.match(reply('Are microfibre towels in stock?'), /can’t confirm stock/);
});
test('private data, payment, and trade requests use human handoff', () => {
  for(const s of ['trade prices for tint', 'track my order number', 'I want a refund', 'credit card payments'])
    assert.match(reply(s), /can’t look up/);
});
test('raw input never appears in answers and unsupported questions abstain', () => {
  assert.doesNotMatch(reply('<script>not-a-service</script>'), /<script>/);
  assert.match(reply('Can the app diagnose warning lights?'), /not sure/);
  assert.equal(reply('a'.repeat(281)), null);
  assert.equal(reply('  '), null);
});

test('upcoming fitting gets no quote or booking handoff',()=>{
  for (const query of ['How much for a dash cam?', 'Can I book a Ghost?', 'Ghost immobiliser quote']) {
    const response=reply(query);
    assert.match(response,/coming soon/i);
    assert.match(response,/not available to quote or book/i);
    assert.doesNotMatch(response,/use.*request/i);
  }
});

test('guides contact problems and combinations without inventing bookings', () => {
  assert.match(reply('Missing or oversized form field'), /phone number/);
  assert.match(reply('I want a deep clean, machine polish and two windows tinted'), /one enquiry.*Additional details/);
  assert.match(reply('Can you fix scratches?'), /Which panel is damaged/);
  assert.match(reply('And how much?', ['Wheel refurbishment']), /alloy wheel refurbishment.*can’t confirm a price/);
  assert.match(reply('Thanks'), /welcome/);
  assert.match(reply('Can I book a Ghost and a deep clean?'), /not available to quote or book/);
});
