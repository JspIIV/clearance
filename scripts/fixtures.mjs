// Save the real receipts of the two overlapping clears for tests/overlap.test.mjs.
import fs from 'fs'; import path from 'path'; import url from 'url';
import { reader } from './net.mjs';
const ROOT = path.join(path.dirname(url.fileURLToPath(import.meta.url)), '..');
const st = JSON.parse(fs.readFileSync(path.join(ROOT, 'results', 'state.json'), 'utf8'));
const AT = JSON.parse(fs.readFileSync(path.join(ROOT, 'deployment.json'), 'utf8')).address;
const c = reader();
const rc = (hash) => c.request({ method: 'gen_getTransactionReceipt', params: [{ txID: hash }] });
const keep = (r) => ({ hash: r.hash || r.txId || r.tx_id, sender: r.sender, txExecutionResultName: r.txExecutionResultName, eqBlocksOutputs: r.eqBlocksOutputs });
const id = st.pay_blocked.id;
const payment = JSON.parse(await c.readContract({ address: AT, functionName: 'get', args: [String(id)] }));
const a = keep(await rc(st.clear_blocked_a.hash)), b = keep(await rc(st.clear_blocked_b.hash));
a.hash = st.clear_blocked_a.hash; b.hash = st.clear_blocked_b.hash;
const shop = String(a.sender || '').toLowerCase();
const first_settled = payment.settled_by === shop ? 'a' : 'b';
fs.writeFileSync(path.join(ROOT, 'tests', 'fixtures', 'race_receipts.json'), JSON.stringify({ contract: AT, payment, first_settled, a, b }, null, 2));
console.log('payment', id, payment.state, 'settled by', payment.settled_by, 'first', first_settled, 'a out', (a.eqBlocksOutputs || '').length, 'b out', (b.eqBlocksOutputs || '').length, a.txExecutionResultName, b.txExecutionResultName);
