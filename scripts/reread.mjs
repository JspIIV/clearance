// Reads one payment again and prints it. No key, no transaction: node scripts/reread.mjs 2
import fs from 'fs'; import path from 'path'; import url from 'url';
import { reader } from './net.mjs';
const ROOT = path.join(path.dirname(url.fileURLToPath(import.meta.url)), '..');
const proof = JSON.parse(fs.readFileSync(path.join(ROOT, 'results', 'proof.json'), 'utf8'));
const p = JSON.parse(await reader().readContract({ address: proof.court, functionName: 'get', args: [Number(process.argv[2])] }));
console.log(`${new Date().toISOString()} payment ${process.argv[2]}: ${p.state}, paid to ${p.paid_to}, settled by ${p.settled_by} | ${p.ruling?.why || ''}`);
