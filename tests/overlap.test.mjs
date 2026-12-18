// Overlapping clears: two clears of the same payment, sent back to back by the recipient and the payer while the first
// was still in its round. Both rounds ruled REFUND; only one of them can have moved the money, and the page must never
// tell the other sender "your transaction refunded it". These tests hold the page's reader (docs/own.js) to that.
//
// tests/fixtures/race_receipts.json holds the real Bradbury receipts of clear_blocked_a and clear_blocked_b from
// results/proof.json, and the payment as the contract stored it. Run: node --test tests/overlap.test.mjs
import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'fs';
import { abi } from 'genlayer-js';
import { ownClear, roundOutput } from '../docs/own.js';

const fx = JSON.parse(fs.readFileSync(new URL('./fixtures/race_receipts.json', import.meta.url), 'utf8'));
const decode = abi.calldata.decode;
const ID = fx.payment.id;
const get = async (id) => (id === ID ? fx.payment : { exists: false });
const [winner, loser] = fx.first_settled === 'a' ? [fx.a, fx.b] : [fx.b, fx.a];

test('the payment was settled once, by one of the two clears', () => {
  assert.equal(fx.payment.state, 'REFUNDED');
  assert.equal(fx.payment.paid_to, fx.payment.payer);
});

test('the clear that settled it is told so', async () => {
  const out = await ownClear(winner, ID, get, decode);
  assert.equal(out.mine, true);
  assert.match(out.text, /this transaction REFUNDED it/);
});

test('the overlapping clear is never told it moved the money', async () => {
  const out = await ownClear(loser, ID, get, decode);
  assert.equal(out.mine, false);
  assert.doesNotMatch(out.text, /this transaction/);
});

test('the answer does not depend on reading order or on reading both at once', async () => {
  const [a1, b1] = await Promise.all([ownClear(fx.a, ID, get, decode), ownClear(fx.b, ID, get, decode)]);
  const [b2, a2] = await Promise.all([ownClear(fx.b, ID, get, decode), ownClear(fx.a, ID, get, decode)]);
  assert.deepEqual(a1, a2);
  assert.deepEqual(b1, b2);
  assert.equal([a1, b1].filter((r) => r.mine).length, 1);
});

test('a stored ruling that differs from the round in evidence or action is not claimed', async () => {
  for (const change of [{ evidence: '0'.repeat(64) }, { action: 'RELEASE' }]) {
    const p = { ...fx.payment, ruling: { ...fx.payment.ruling, ...change } };
    const out = await ownClear(winner, ID, async () => p, decode);
    assert.equal(out.mine, false);
  }
});

test('a receipt is read only for the payment its own round names', async () => {
  const out = await ownClear(winner, String(Number(ID) + 1), get, decode);
  assert.equal(out.mine, false);
  assert.match(out.text, /another payment/);
  assert.equal(String(roundOutput(winner, decode).record.payment), ID);
});

test('a failed or missing transaction claims nothing', async () => {
  assert.match((await ownClear(null, ID, get, decode)).text, /not found/);
  assert.match((await ownClear({ ...winner, txExecutionResultName: 'FinishedWithError' }, ID, get, decode)).text, /ended FinishedWithError/);
  const none = await ownClear({ ...winner, eqBlocksOutputs: '0x' }, ID, get, decode);
  assert.equal(none.mine, false);
  assert.match(none.text, /already REFUNDED/);
});

test('the page reads results only through docs/own.js', () => {
  const page = fs.readFileSync(new URL('../docs/index.html', import.meta.url), 'utf8');
  assert.match(page, /from "\.\/own\.js"/);
  assert.match(page, /gen_getTransactionReceipt/);
  assert.doesNotMatch(page, /items\[0\][^\n]*state/);
});
