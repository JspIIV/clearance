---
name: clearance-scam-hold-payments
description: Pay in GEN through a hold that sends the money back if ChainPatrol blocks the page that asked for it. pay(recipient, link, hold_hours) holds the GEN; clear(id), open to anybody, has GenLayer validators read ChainPatrol's public asset check for that page and rule REFUND (blocked before the hold ended), RELEASE (hold over, not blocked inside it) or WAIT, with no model asked. Use when an agent or a wallet pays a counterparty found through a link and wants the blocklist's next hours on its side, or when a merchant wants payments that clear on a public scam list rather than on trust.
---

# Clearance: payments that wait out a scam list

## Deployed on GenLayer Bradbury Phase 3

| Contract | Address | Source |
|---|---|---|
| Clearance (Intelligent Contract, holds the GEN) | `0x1fad965a27De0E5c27E31b72C8f71CDA218f100E` | `contracts/clearance.py` |

RPC: `https://rpc.bradbury.genlayer.com` (genlayer-js 2.1.0; reads only, sends go to `https://rpc.testnet-chain.genlayer.com`). Page: `https://jspiiv.github.io/clearance/`.

## The calls

| Call | Who | What happens |
|---|---|---|
| `pay(recipient, link, hold_hours)` payable | anybody | holds the GEN sent for 1 to 720 hours and records the page that asked for it; a refused call sends the value straight back |
| `clear(id)` | anybody | a GenLayer round reads ChainPatrol for the link (below) |
| `refund(id)` | the recipient only | sends a held payment back to the payer at once |
| `reclaim(id)` | the payer only | 14 days after the hold ended with nobody clearing, the payment goes home |

`clear` rules from ChainPatrol's `status` and `statusUpdatedAt` (when the block began):

| Action | When | Money |
|---|---|---|
| `REFUND` | BLOCKED, by a block that began before the hold ended (also before the payment was made) | to the payer, final |
| `RELEASE` | the hold is over and the link was not blocked inside it (ALLOWED, UNKNOWN, or blocked only after the hold) | to the recipient, final |
| `WAIT` | the hold is running and the link is not blocked | nothing moves; the check is recorded |
| `UNREADABLE` | ChainPatrol unreachable, rate limited, cut off, an error code, an unknown status, or BLOCKED with no time | nothing moves |

Validators compare the whole decision (payment, link, hold end, time, action, status, start of the block, evidence
digest), so a leader cannot keep the action and change a fact. A settled payment ignores every later call.

## Workflow

```js
const fee = await fees(client);   // see scripts/net.mjs
await client.writeContract({ address: CLEARANCE, functionName: 'pay', args: [shop, 'shop.example/checkout', 24], value: parseEther('0.5'), fees: fee });
await client.writeContract({ address: CLEARANCE, functionName: 'clear', args: [id], fees: await fees(client) });
JSON.parse(await client.readContract({ address: CLEARANCE, functionName: 'get', args: [id] }));   // state, ruling, paid_to
```

To learn what YOUR clear did, read its own receipt's round output (`docs/own.js`), never the newest change on the
list: two clears of one payment can overlap, and only one of them moves the money.

## Limits

- ChainPatrol is the only list read. A scam it never classifies is released after the hold.
- The link is the page as named by the payer, a host with an optional path; a query string is refused. A payer could
  name a page that is already blocked, so a recipient checks it with `get(id)` and delivers only once RELEASED.
- Testnet GEN on Bradbury only.
