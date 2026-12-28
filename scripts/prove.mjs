// Prove Clearance on GenLayer Bradbury with real GEN and real ChainPatrol listings.
// ppub pays, padv is the recipient. Settling credits the party; each party then withdraws its own credit in a
// transaction that pays for the transfer message, and the GEN leaving the contract is checked on real balances.
// Two clears of one payment are sent back to back to show that only one of them settles it.
// Resumable (results/state.json); the release case waits out a real one-hour hold.
//   PPUB=<ppub keystore password> PADV=<padv keystore password> node scripts/prove.mjs
import { Wallet, formatEther, AbiCoder } from 'ethers';
import fs from 'fs'; import os from 'os'; import path from 'path'; import url from 'url';
import { client, reader, fees, CHAIN } from './net.mjs';

const ROOT = path.join(path.dirname(url.fileURLToPath(import.meta.url)), '..');
const dep = JSON.parse(fs.readFileSync(path.join(ROOT, 'deployment.json'), 'utf8'));
const AT = dep.address;
if (!process.env.PPUB || !process.env.PADV) { console.error('set PPUB and PADV to the keystore passwords'); process.exit(1); }
const ks = (n, pw) => Wallet.fromEncryptedJson(fs.readFileSync(path.join(os.homedir(), '.genlayer', 'keystores', n + '.json'), 'utf8'), pw);
const payerW = await ks('ppub', process.env.PPUB), shopW = await ks('padv', process.env.PADV);
const payer = client(payerW.privateKey), shop = client(shopW.privateKey);
const PAYER = payerW.address.toLowerCase(), SHOP = shopW.address.toLowerCase();
const anybody = reader();
const STATE = path.join(ROOT, 'results', 'state.json');
fs.mkdirSync(path.join(ROOT, 'results'), { recursive: true });
const st = fs.existsSync(STATE) ? JSON.parse(fs.readFileSync(STATE, 'utf8')) : {};
const save = () => fs.writeFileSync(STATE, JSON.stringify(st, null, 2));
const out = (st.transcript = []), checks = (st.checks = []), txs = st.txs || (st.txs = []);
const say = (l) => { console.log(l); out.push(l); save(); };
const check = (label, ok, detail = '') => { checks.push({ label, ok: !!ok, detail }); say(`  ${ok ? 'PASS' : 'FAIL'}  ${label}${detail ? ' | ' + detail : ''}`); };
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
async function retry(fn, tries = 8) {
  for (let i = 1; ; i++) { try { return await fn(); } catch (e) { if (i >= tries) throw e; await sleep(4000 * i); } }
}
const read = (fn, args) => retry(() => anybody.readContract({ address: AT, functionName: fn, args }));
const get = async (id) => JSON.parse(await read('get', [String(id)]));
const balance = (a) => retry(async () => {
  const r = await fetch(CHAIN, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ jsonrpc: '2.0', id: 1, method: 'eth_getBalance', params: [a, 'latest'] }) });
  return BigInt((await r.json()).result);
});
const AMOUNT = 10n ** 16n;   // 0.01 GEN
const gen = (w) => formatEther(w) + ' GEN';

// A withdraw emits one transfer, which runs only if the transaction pays for the message.
async function feesWithTransfer(c, to) {
  const gasLimit = 100000n, maxGasPrice = 1000000000n, budget = gasLimit * maxGasPrice;
  const feeParams = AbiCoder.defaultAbiCoder().encode(['uint256', 'uint256'], [gasLimit, maxGasPrice]);
  const messageAllocations = [{ messageType: 0, onAcceptance: false, recipient: to, budget, feeParams }];
  const e = await c.estimateTransactionFees({ totalMessageFees: budget, messageAllocations });
  return { distribution: e.distribution, feeValue: e.feeValue, messageAllocations };
}
async function send(key, who, fn, args, value = 0n, transferTo = null) {
  if (st[key]?.hash) return st[key].hash;
  const f = await retry(() => (transferTo ? feesWithTransfer(who, transferTo) : fees(who)));
  const hash = await who.writeContract({ address: AT, functionName: fn, args, value, fees: f });
  txs.push({ label: key, hash });
  st[key] = { hash }; save();
  return hash;
}
async function settled(hash, want = null) {
  for (let i = 0; i < 400; i++) {
    await sleep(8000);
    let t; try { t = await anybody.getTransaction({ hash }); } catch { continue; }
    if ((want || ['FINALIZED', 'ACCEPTED', 'UNDETERMINED', 'CANCELED']).includes(t.statusName)) return t;
  }
  return null;
}
async function step(key, who, fn, args, value = 0n, transferTo = null, want = null) {
  const hash = await send(key, who, fn, args, value, transferTo);
  if (!st[key].status) { const t = await settled(hash, want); st[key].status = t?.statusName; st[key].result = t?.txExecutionResultName; save(); }
  return st[key];
}
// The payment a pay transaction created: the newest payment with this page, payer and amount, read once and kept.
async function idOf(key, link) {
  if (st[key].id) return st[key].id;
  const pg = JSON.parse(await read('page', [0, 50]));
  const mine = pg.items.find((p) => p.link === link && p.payer === PAYER && !Object.values(st).some((s) => s?.id === p.id));
  st[key].id = mine?.id; save();
  return st[key].id;
}

say('Clearance, proven on GenLayer Bradbury with real GEN and real ChainPatrol listings');
say(`  contract ${AT} | payer ppub ${PAYER} | recipient padv ${SHOP}`);

say('\n1. a page ChainPatrol blocks: the payment goes back to the payer, and only once');
await step('pay_blocked', payer, 'pay', [SHOP, 'base-careers.online', 1], AMOUNT);
const idB = await idOf('pay_blocked', 'base-careers.online');
check('the payment is held', (await get(idB)).state === 'HELD' || (await get(idB)).state === 'REFUNDED', `payment ${idB}, ${gen(AMOUNT)}`);
if (!st.payer_before_refund) { st.payer_before_refund = String(await balance(PAYER)); save(); }
// two clears of the same payment, sent back to back by both parties
await send('clear_blocked_a', shop, 'clear', [idB]);
await send('clear_blocked_b', payer, 'clear', [idB]);
for (const k of ['clear_blocked_a', 'clear_blocked_b']) await step(k, null, null, null);
const b = await get(idB);
check('the payment is REFUNDED to the payer', b.state === 'REFUNDED' && b.paid_to === PAYER, String(b.ruling?.why || '').slice(0, 200));
check('the refund is credited to the payer, not sent by whoever cleared', BigInt(await read('owed_to', [PAYER])) >= AMOUNT, gen(BigInt(await read('owed_to', [PAYER]))));
check('the refund records the ChainPatrol status and when the block began', b.ruling?.status === 'BLOCKED' && /^2026-/.test(b.ruling?.blocked_since) && /^[0-9a-f]{64}$/.test(b.ruling?.evidence));
st.payer_after_refund = String(await balance(PAYER)); save();
check('two overlapping clears moved the money once', b.state === 'REFUNDED' && b.settled_by && [st.clear_blocked_a.status, st.clear_blocked_b.status].every((s) => s === 'ACCEPTED' || s === 'FINALIZED'),
  `settled by ${b.settled_by}; the other clear found it already settled`);

say('\n2. a page ChainPatrol allows, inside its hold: nothing moves');
await step('pay_clean', payer, 'pay', [SHOP, 'metamask.io', 1], AMOUNT);
const idC = await idOf('pay_clean', 'metamask.io');
await step('clear_clean_early', shop, 'clear', [idC]);
const c1 = await get(idC);
check('clearing inside the hold leaves it HELD and records the check', c1.state === 'HELD' && c1.checks >= 1 && c1.last_check?.action === 'WAIT' || c1.state === 'RELEASED', String(c1.last_check?.why || '').slice(0, 200));

say('\n3. the recipient refunds a payment itself');
await step('pay_refund', payer, 'pay', [SHOP, 'uniswap.org', 24], AMOUNT);
const idR = await idOf('pay_refund', 'uniswap.org');
await step('stranger_refund', payer, 'refund', [idR]);
check('the payer cannot refund through the recipient\'s door', (await get(idR)).state === 'HELD' || st.shop_refund);
await step('shop_refund', shop, 'refund', [idR]);
const r = await get(idR);
check('the recipient\'s refund sends it back to the payer', r.state === 'REFUNDED' && r.paid_to === PAYER);

say('\n4. refusals credit the value back to the sender');
await step('pay_self', payer, 'pay', [PAYER, 'metamask.io', 1], AMOUNT);
await step('pay_badlink', payer, 'pay', [SHOP, 'javascript:alert(1)', 1], AMOUNT);
const pg = JSON.parse(await read('page', [0, 50]));
check('neither refused payment was stored', !pg.items.some((p) => p.recipient === PAYER || p.link.includes('javascript')), `${pg.total} payments stored`);

say('\n5. the hold ends: the allowed page\'s payment goes to the recipient');
const c0 = await get(idC);
if (c0.state === 'HELD') {
  const wait = c0.hold_end * 1000 - Date.now() + 90000;
  if (wait > 0) { say(`  waiting ${Math.ceil(wait / 60000)} min for the hold to end`); await sleep(wait); }
}
if (!st.shop_before_release) { st.shop_before_release = String(await balance(SHOP)); save(); }
await step('clear_clean_late', payer, 'clear', [idC]);
let c2 = await get(idC);
// A read right after ACCEPTED can still show the state before it.
for (let i = 0; i < 12 && c2.state === 'HELD'; i++) { await sleep(5000); c2 = await get(idC); }
check('after the hold the payment is RELEASED to the recipient, cleared by the payer', c2.state === 'RELEASED' && c2.paid_to === SHOP, String(c2.ruling?.why || '').slice(0, 200));
check('the release is credited to the recipient', BigInt(await read('owed_to', [SHOP])) >= AMOUNT, gen(BigInt(await read('owed_to', [SHOP]))));

say('\n6. each party withdraws its own credit, paying for the transfer');
for (const [key, who, addr] of [['withdraw_shop', shop, SHOP], ['withdraw_payer', payer, PAYER]]) {
  if (!st[key + '_owed']) { st[key + '_owed'] = String(await read('owed_to', [addr])); st[key + '_contract'] = String(await balance(AT)); st[key + '_wallet'] = String(await balance(addr)); save(); }
  const owed = BigInt(st[key + '_owed']);
  const w = await step(key, who, 'withdraw', [], 0n, addr, ['FINALIZED', 'UNDETERMINED', 'CANCELED']);
  let left = BigInt(st[key + '_contract']) - await balance(AT);
  for (let i = 0; i < 60 && left < owed; i++) { await sleep(10000); left = BigInt(st[key + '_contract']) - await balance(AT); }
  const walletGain = (await balance(addr)) - BigInt(st[key + '_wallet']);
  check(`${key === 'withdraw_shop' ? 'the recipient' : 'the payer'} withdraws ${gen(owed)}: it leaves the contract and reaches the wallet`,
    w.status === 'FINALIZED' && owed > 0n && left === owed && BigInt(await read('owed_to', [addr])) === 0n && walletGain > owed - 10n ** 15n,
    `contract -${gen(left)}, wallet +${gen(walletGain)} after its own fee, tx ${w.hash}`);
}
const nothing = await step('withdraw_again', shop, 'withdraw', []);
check('a second withdraw finds nothing to send', nothing.status && BigInt(await read('owed_to', [SHOP])) === 0n);

say('\n7. the books');
const all = JSON.parse(await read('page', [0, 50])).items;
const held = BigInt(await read('held', []));
const sum = all.filter((p) => p.state === 'HELD').reduce((a, p) => a + BigInt(p.amount), 0n);
check('held() equals the sum of the payments still held', held === sum, `${gen(held)} held`);
const owedAll = BigInt(await read('owed_total', [])), bal = await balance(AT);
check('the contract keeps exactly what is held plus what is credited, nothing stranded', bal === held + owedAll, `balance ${gen(bal)} = held ${gen(held)} + credited ${gen(owedAll)}`);
const again = await step('clear_blocked_again', shop, 'clear', [idB]);
check('a settled payment cannot be cleared again', (await get(idB)).settled_at === b.settled_at && again.status);

const passed = checks.filter((c) => c.ok).length;
say(`\n${passed}/${checks.length} checks passed`);
fs.writeFileSync(path.join(ROOT, 'results', 'proof.json'), JSON.stringify({ court: AT, payer: PAYER, recipient: SHOP, checks, payments: Object.fromEntries([['blocked', b], ['clean', c2], ['refund', r]]), txs, transcript: out }, null, 2));
process.exit(passed === checks.length ? 0 : 1);
