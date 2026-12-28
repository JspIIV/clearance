# Clearance

**Pay through a hold. If ChainPatrol blocks the page that asked you to pay before the hold ends, the GEN goes back to
you; if it does not, the recipient gets it. GenLayer validators read ChainPatrol themselves, nobody settles it by hand,
and no model is asked.**

ChainPatrol · Internet Court · GenLayer.

Most crypto theft is not a hack. It is a payment the victim made on purpose, to a fake job board, a fake support chat,
a fake checkout. Blocklists like ChainPatrol catch those pages, usually within hours, and by then the payment is final.
Clearance moves those hours to the payer's side: the money waits out the list.

- **Live app:** https://jspiiv.github.io/clearance/ (MetaMask, GenLayer Bradbury)
- **Contract (GenLayer Bradbury Phase 3):** [`0x1fad965a27De0E5c27E31b72C8f71CDA218f100E`](https://scan.bradbury.genlayer.com/address/0x1fad965a27De0E5c27E31b72C8f71CDA218f100E)
- **Skill:** [`SKILL.md`](SKILL.md)

```text
payer ──pay(recipient, link, hold_hours) + GEN──▶ Clearance (HELD)
anybody ──clear(id)──▶ a GenLayer round
            ├─ every validator POSTs ChainPatrol's public asset check for the link
            ├─ BLOCKED, since before the hold ended              → REFUND, credited to the payer
            ├─ hold over, not blocked inside it                    → RELEASE, credited to the recipient
            ├─ hold running, not blocked                           → WAIT (check recorded, nothing moves)
            └─ unreadable, rate limited, unknown status, no time   → nothing moves
recipient ──refund(id)──▶ back to the payer at once
payer ──reclaim(id)──▶ 14 days after the hold with nobody clearing, back home
anybody ──withdraw()──▶ sends the caller its own credit; the transaction pays for the transfer
```

## How it rules

`clear` reads `status` and `statusUpdatedAt` from `POST https://app.chainpatrol.io/api/v2/asset/check`, and decides
in code:

| Action | When | Money |
|---|---|---|
| `REFUND` | `BLOCKED`, by a block that began before the hold ended (a page blocked before the payment counts too) | to the payer, final |
| `RELEASE` | the hold is over and the page was not blocked inside it (`ALLOWED`, `UNKNOWN`, or blocked only after the hold) | to the recipient, final |
| `WAIT` | the hold is running and the page is not blocked | nothing |
| `UNREADABLE` | ChainPatrol unreachable, an error code, a cut off or malformed answer, an unknown status, `BLOCKED` with no time | nothing |

The rule uses when the block now on the page began (`statusUpdatedAt`), so a block that starts after the hold cannot
pull a payment back. `firstClassifiedAt` is not used: ChainPatrol may have classified the page as ALLOWED first. A block
that ChainPatrol itself lifted before anybody cleared no longer counts, and the payment releases when its hold is over.

## Why it holds

- **The contract fetches its own evidence.** Nobody hands it a status; each validator reads ChainPatrol itself.
- **The whole decision is bound.** Validators compare payment, link, hold end, time, action, status, the start of
  the block and the evidence digest, so a leader cannot keep the action and change a fact.
- **Money moves once.** A settled payment ignores every later `clear`, `refund` and `reclaim`. Two clears sent at the
  same moment both run; one moves the money, the other finds it settled.
- **Each caller sees its own result.** The page reads what a transaction did from that transaction's own round output
  (`docs/own.js`), never from the newest change on the list, so overlapping clears never claim each other's work.
  `tests/overlap.test.mjs` runs that same file against two real overlapping receipts.
- **Nobody is stuck.** The recipient can refund at once; the payer can reclaim 14 days after the hold if nobody cleared.
- **Settling credits, each party withdraws.** A transfer from a contract runs only if the transaction that emits it
  pays for the message. `clear` is open to anyone, so a stranger's unfunded clear would settle a payment and leave the
  GEN stuck. Settling only credits the payer or the recipient; `withdraw()` sends a wallet its own credit, paid by
  that wallet's own transaction. The contract always holds `held + owed_total()`.
- **Refused calls credit the value back.** Paying yourself, a `javascript:` or query string link, a hold out of range.

## Tests

```bash
python tests/clearance_rules.py          # 81 checks, offline
python tests/clearance_rules.py --live   # also asks ChainPatrol for real
node scripts/fixtures.mjs && node --test tests/overlap.test.mjs
node scripts/verify.mjs                  # deployed code equals contracts/clearance.py
```

## Proven on Bradbury

Run on 2026-12-28 against court `0x1fad965a27De0E5c27E31b72C8f71CDA218f100E` with real testnet GEN: 16 of 17 checks
passed in the run. The other one read the state too early and holds when read again (`node scripts/reread.mjs 2`).
Full log: [results/run.log](results/run.log).

| Check | Result |
|---|---|
| the payment is held | PASS: payment 1, 0.01 GEN |
| the payment is REFUNDED to the payer | PASS: ChainPatrol has blocked base-careers.online since 2026-12-18T14:16:57.836Z, before the hold ended. The payment goes back to the payer. |
| the refund is credited to the payer, not sent by whoever cleared | PASS: 0.04 GEN |
| the refund records the ChainPatrol status and when the block began | PASS |
| two overlapping clears moved the money once | PASS: settled by 0x80519c53f10d731e4ff83a7d9acd69cf98da6258; the other clear found it already settled |
| clearing inside the hold leaves it HELD and records the check | PASS: ChainPatrol does not block metamask.io (ALLOWED) and the hold runs 3577 s more. The payment stays held. |
| the payer cannot refund through the recipient's door | PASS |
| the recipient's refund sends it back to the payer | PASS |
| neither refused payment was stored | PASS: 3 payments stored |
| after the hold the payment is RELEASED to the recipient, cleared by the payer | FAIL in the run, RELEASED when read again: the first read came right after the transaction was accepted and still showed the old state |
| the release is credited to the recipient | PASS: 0.01 GEN |
| the recipient withdraws 0.01 GEN: it leaves the contract and reaches the wallet | PASS: contract -0.01 GEN, wallet +0.009967813639998706 GEN after its own fee, tx 0xbaccaa80af5422b98ed8f1ac13206164d6006d1ca454af1c31ab45695b0272d1 |
| the payer withdraws 0.04 GEN: it leaves the contract and reaches the wallet | PASS: contract -0.04 GEN, wallet +0.039969028219998706 GEN after its own fee, tx 0x3832fa01e829e3fc38e5c66dcdea9a7c96825b05affda1299d726537b7b1bbf1 |
| a second withdraw finds nothing to send | PASS |
| held() equals the sum of the payments still held | PASS: 0.0 GEN held |
| the contract keeps exactly what is held plus what is credited, nothing stranded | PASS: balance 0.0 GEN = held 0.0 GEN + credited 0.0 GEN |
| a settled payment cannot be cleared again | PASS |

## Limits

- ChainPatrol is the only list read. A scam it never classifies is released after the hold.
- The link is the page as the payer names it, a host and an optional path. A payer could name a page that is already
  blocked and take the money back, so a recipient should read the payment's page with `get(id)` and deliver only once
  the payment is RELEASED.
- A page blocked only by an outside list, with no time from ChainPatrol, is not ruled on: the payment stays held until
  the recipient refunds it or the payer reclaims it.
- Testnet GEN on Bradbury.
