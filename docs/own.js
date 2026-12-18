// What ONE clear transaction did, read from its own round output and the payment it names: never "the newest change
// on the list", which may be another caller's clear that landed first. Used by the page and by tests/overlap.test.mjs.
// decode is genlayer-js's abi.calldata.decode; get(id) returns the stored payment.
const hexBytes = (h) => { const s = String(h || '').replace(/^0x/, ''); const o = new Uint8Array(s.length / 2); for (let i = 0; i < o.length; i++) o[i] = parseInt(s.slice(2 * i, 2 * i + 2), 16); return o; };
const plain = (v) => v instanceof Map ? Object.fromEntries([...v].map(([k, x]) => [k, plain(x)])) : Array.isArray(v) ? v.map(plain) : typeof v === 'bigint' ? Number(v) : v;

// The record the round agreed on, or {none} when no round ran or its output cannot be read.
export function roundOutput(rc, decode) {
  if (!rc) return { none: 'the transaction was not found' };
  if (rc.txExecutionResultName && !/^Finished_?With_?Return$/i.test(rc.txExecutionResultName)) return { none: `the transaction ended ${rc.txExecutionResultName}` };
  if (!rc.eqBlocksOutputs || /^(0x)?$/.test(rc.eqBlocksOutputs)) return { none: 'no round ran' };
  try {
    const first = plain(decode(hexBytes(rc.eqBlocksOutputs))).nd_outs?.[0];
    if (!first || first[0] !== 0) return { none: 'the round returned nothing' };
    return { record: plain(decode(first.subarray(1))) };
  } catch { return { none: 'the round output could not be read' }; }
}

// {action, mine, text}: mine is true only when this transaction's own round is the ruling stored on its payment.
export async function ownClear(rc, id, get, decode) {
  const out = roundOutput(rc, decode);
  if (out.none === 'no round ran') {
    const p = await get(String(id));
    return { action: null, mine: false, text: `no round ran: payment ${id} was already ${p.state} when this transaction arrived` };
  }
  if (out.none) return { action: null, mine: false, text: out.none };
  const rec = out.record;
  if (String(rec.payment) !== String(id)) return { action: rec.action, mine: false, text: 'the round output is for another payment' };
  if (rec.action !== 'REFUND' && rec.action !== 'RELEASE') return { action: rec.action, mine: false, text: `${rec.action}: ${rec.why}` };
  const p = await get(String(id));
  const mine = !!p.ruling && p.ruling.evidence === rec.evidence && p.ruling.action === rec.action && p.state === (rec.action === 'REFUND' ? 'REFUNDED' : 'RELEASED');
  return mine
    ? { action: rec.action, mine, text: `this transaction ${rec.action === 'REFUND' ? 'REFUNDED it to the payer' : 'RELEASED it to the recipient'}. ${rec.why}` }
    : { action: rec.action, mine, text: `the round ruled ${rec.action}, but another transaction settled payment ${id} first` };
}
