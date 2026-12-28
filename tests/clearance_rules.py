"""Unit checks for contracts/clearance.py against a stub of the GenLayer runtime.

  python tests/clearance_rules.py          all checks, offline
  python tests/clearance_rules.py --live   the contract's own ChainPatrol reader against the real ChainPatrol
"""

import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import stub  # noqa: E402

passed = failed = 0


def ok(label, cond):
    global passed, failed
    if cond:
        passed += 1
    else:
        failed += 1
        print("FAIL", label)


PAYER = "0x" + "1" * 40
SHOP = "0x" + "2" * 40
STRANGER = "0x" + "3" * 40
T0 = 1797595200                        # 2026-12-18T12:00:00Z
HOUR = 3600
GEN = 10 ** 18


def iso(t, ms=0):
    from datetime import datetime, timezone
    return datetime.fromtimestamp(t, timezone.utc).strftime("%Y-%m-%dT%H:%M:%S") + ".%03dZ" % ms


class World:
    def __init__(self):
        self.m, self.gl = stub.load()
        self.web = self.gl.nondet.web
        self.now = T0
        self.m._now = lambda: self.now
        self.c = stub.fresh(self.m)

    def as_(self, who, value=0):
        self.gl.message.sender_address = stub._Address(who)
        self.gl.message.value = value

    def patrol(self, link, status, since=None, code=200, first=None):
        self.web.patrol[link] = (code, {"status": status, "statusUpdatedAt": since, "firstClassifiedAt": first or since})

    def pay(self, link="shop.example/checkout", hours=24, value=GEN, who=PAYER, to=SHOP):
        self.as_(who, value)
        return json.loads(self.c.pay(to, link, hours))

    def call(self, fn, pid, who=STRANGER):
        self.as_(who)
        try:
            return json.loads(getattr(self.c, fn)(pid))
        except stub.RoundFailed:
            return {"ok": False, "round": "failed"}

    def get(self, pid):
        return json.loads(self.c.get(pid))

    def paid(self):
        """What settling has handed each party: credits, since settling never sends GEN itself."""
        assert self.gl.transfers == [], "settling must not emit a transfer"
        return [(a, self.c.owed_to(a)) for a in (PAYER, SHOP, STRANGER) if self.c.owed_to(a) > 0]

    def held_sum(self):
        items = json.loads(self.c.page(0, 50))["items"]
        return sum(int(p["amount"]) for p in items if p["state"] == "HELD")


# ------------------------------------------------------------------ paying in
w = World()
r = w.pay("HTTPS://Shop.Example/checkout/")
ok("a payment is held", r["ok"] and r["id"] == "1" and r["hold_end"] == T0 + 24 * HOUR)
p = w.get("1")
ok("it keeps payer, recipient, page and amount", p["payer"] == PAYER and p["recipient"] == SHOP and p["link"] == "shop.example/checkout" and p["amount"] == str(GEN))
ok("held() counts it", w.c.held() == GEN and w.paid() == [])
for label, kwargs, why in (
    ("no value", {"value": 0}, "value"),
    ("a bad recipient", {"to": "0x12"}, "recipient"),
    ("the zero address", {"to": "0x" + "0" * 40}, "recipient"),
    ("paying yourself", {"to": PAYER}, "yourself"),
    ("a bad page", {"link": "javascript:alert(1)"}, "page"),
    ("a zero hold", {"hours": 0}, "720"),
    ("a hold past 30 days", {"hours": 721}, "720"),
):
    w2 = World()
    r = w2.pay(**kwargs)
    ok("pay refuses " + label, r["ok"] is False and why in r["error"])
    ok("pay hands back the value for " + label, w2.paid() == ([(PAYER, kwargs.get("value", GEN))] if kwargs.get("value", GEN) else []))
    ok("pay stores nothing for " + label, json.loads(w2.c.page(0, 5))["total"] == 0 and w2.c.held() == 0)

# ------------------------------------------------------------------ the rule
w = World()
w.pay()
w.patrol("shop.example/checkout", "BLOCKED", iso(T0 + 2 * HOUR))
w.now = T0 + 3 * HOUR
r = w.call("clear", "1")
ok("blocked inside the hold refunds at once", r["action"] == "REFUND" and w.paid() == [(PAYER, GEN)])
p = w.get("1")
ok("the refund records the fact it rests on", p["state"] == "REFUNDED" and p["paid_to"] == PAYER and p["ruling"]["status"] == "BLOCKED" and p["ruling"]["blocked_since"] == iso(T0 + 2 * HOUR))
ok("the evidence digest follows from the ruling", len(p["ruling"]["evidence"]) == 64)
ok("held() drops to zero", w.c.held() == 0)
r = w.call("clear", "1")
ok("a second clear does nothing", r["ok"] is False and "already REFUNDED" in r["error"] and len(w.paid()) == 1)

w = World()
w.pay()
w.patrol("shop.example/checkout", "BLOCKED", iso(T0 - 5 * 86400))
r = w.call("clear", "1")
ok("a page blocked before the payment refunds it", r["action"] == "REFUND" and w.paid() == [(PAYER, GEN)])

w = World()
w.pay()
w.patrol("shop.example/checkout", "BLOCKED", iso(T0 + 24 * HOUR - 1, 999))
w.now = T0 + 30 * HOUR
ok("blocked 1 ms before the hold ends refunds", w.call("clear", "1")["action"] == "REFUND")

w = World()
w.pay()
w.patrol("shop.example/checkout", "BLOCKED", iso(T0 + 24 * HOUR))
w.now = T0 + 30 * HOUR
r = w.call("clear", "1")
ok("blocked exactly when the hold ends releases (the rule is strictly inside the hold)", r["action"] == "RELEASE" and w.paid() == [(SHOP, GEN)])
ok("the release says the block came after the hold", "after the hold ended" in w.get("1")["ruling"]["why"])

# a page ChainPatrol ALLOWED for a long time and blocked only after the hold: its first classification is not a block
w = World()
w.pay()
w.patrol("shop.example/checkout", "BLOCKED", iso(T0 + 25 * HOUR), first=iso(T0 - 90 * 86400))
w.now = T0 + 30 * HOUR
ok("classified early but blocked after the hold releases", w.call("clear", "1")["action"] == "RELEASE" and w.paid() == [(SHOP, GEN)])

for st in ("ALLOWED", "UNKNOWN"):
    w = World()
    w.pay()
    w.patrol("shop.example/checkout", st)
    w.now = T0 + 2 * HOUR
    r = w.call("clear", "1")
    ok(st + " inside the hold waits", r["action"] == "WAIT" and r["ok"] is False and w.paid() == [])
    p = w.get("1")
    ok(st + " wait is recorded but the payment stays held", p["state"] == "HELD" and p["checks"] == 1 and p["last_check"]["action"] == "WAIT" and w.c.held() == GEN)
    w.now = T0 + 24 * HOUR
    r = w.call("clear", "1")
    ok(st + " once the hold is over releases to the recipient", r["action"] == "RELEASE" and w.paid() == [(SHOP, GEN)] and w.c.held() == 0)

# a page that is clean through the hold and blocked later cannot claw a cleared payment back
w = World()
w.pay()
w.patrol("shop.example/checkout", "ALLOWED")
w.now = T0 + 25 * HOUR
w.call("clear", "1")
w.patrol("shop.example/checkout", "BLOCKED", iso(T0 + 26 * HOUR))
r = w.call("clear", "1")
ok("a later block does not reopen a released payment", r["ok"] is False and "already RELEASED" in r["error"] and w.paid() == [(SHOP, GEN)])

# ------------------------------------------------------------------ nothing changes when ChainPatrol cannot be read
for label, answer in (("unreachable", (200, None)), ("rate limited", (429, {"error": "slow"})), ("an HTML page", (200, b"<html>")),
                      ("cut short", (200, b'{"status":"BLO')), ("an error code", (200, {"status": "UNKNOWN", "code": "parse-error", "message": "x"})),
                      ("a status it does not know", (200, {"status": "QUARANTINED"})), ("BLOCKED with no time", (200, {"status": "BLOCKED", "statusUpdatedAt": None, "firstClassifiedAt": iso(T0)}))):
    w = World()
    w.pay()
    w.web.patrol["shop.example/checkout"] = answer
    w.now = T0 + 48 * HOUR
    r = w.call("clear", "1")
    ok("ChainPatrol " + label + ": nothing moves", r["ok"] is False and w.paid() == [] and w.get("1")["state"] == "HELD" and w.c.held() == GEN)

# ------------------------------------------------------------------ the round binds every field
w = World()
w.pay()
w.patrol("shop.example/checkout", "BLOCKED", iso(T0 + HOUR))
leader = w.m.decide("1", "shop.example/checkout", T0 + 24 * HOUR, T0 + 2 * HOUR, w.m.listing("shop.example/checkout"))
for field, value in (("action", "RELEASE"), ("status", "ALLOWED"), ("blocked_since", iso(T0 + 30 * HOUR)), ("payment", "2"),
                     ("now", T0 + 99 * HOUR), ("hold_end", T0), ("evidence", "0" * 64), ("why", "trust me")):
    forged = dict(leader)
    forged[field] = value
    ok("a leader that changes %s is refused" % field, w.m.decide("1", "shop.example/checkout", T0 + 24 * HOUR, T0 + 2 * HOUR, w.m.listing("shop.example/checkout")) != forged)

# a listing that changes between the leader's read and the validators': the round fails, nothing moves
w = World()
w.pay()
w.patrol("shop.example/checkout", "UNKNOWN")
w.now = T0 + 30 * HOUR
w.gl.vm.validator = lambda: w.patrol("shop.example/checkout", "BLOCKED", iso(T0 + HOUR))
r = w.call("clear", "1")
ok("a listing that changes mid-round moves nothing", r.get("round") == "failed" and w.paid() == [] and w.get("1")["state"] == "HELD")

# ------------------------------------------------------------------ the recipient's refund and the payer's reclaim
w = World()
w.pay()
ok("a stranger cannot refund", "only the recipient" in w.call("refund", "1", STRANGER)["error"])
ok("the payer cannot refund to themself", "only the recipient" in w.call("refund", "1", PAYER)["error"])
r = w.call("refund", "1", SHOP)
ok("the recipient refunds at once", r["ok"] and w.paid() == [(PAYER, GEN)] and w.get("1")["state"] == "REFUNDED" and w.c.held() == 0)

w = World()
w.pay()
w.now = T0 + 24 * HOUR + 14 * 86400 - 1
ok("the payer cannot reclaim before the grace ends", "14 days" in w.call("reclaim", "1", PAYER)["error"] and w.paid() == [])
w.now += 1
ok("a stranger cannot reclaim", "only the payer" in w.call("reclaim", "1", STRANGER)["error"])
ok("the recipient cannot reclaim", "only the payer" in w.call("reclaim", "1", SHOP)["error"])
r = w.call("reclaim", "1", PAYER)
ok("the payer reclaims after the grace", r["ok"] and w.paid() == [(PAYER, GEN)] and w.get("1")["state"] == "RETURNED")
ok("nothing can be settled twice", all(w.call(fn, "1", who)["ok"] is False for fn, who in (("clear", STRANGER), ("refund", SHOP), ("reclaim", PAYER))) and len(w.paid()) == 1)
ok("unknown ids are refused", all("no such payment" in w.call(fn, "9")["error"] for fn in ("clear", "refund", "reclaim")))

# ------------------------------------------------------------------ overlapping payments and clears
# Three payments on two pages, cleared in an interleaved order by different callers. Every clear settles only its own
# payment, every transfer goes to the right party once, and held() always equals the sum of what is still held.
w = World()
w.patrol("good.example", "ALLOWED")
w.patrol("bad.example/pay", "BLOCKED", iso(T0 + HOUR))
w.pay("good.example", 2, 3 * GEN)
w.pay("bad.example/pay", 2, 5 * GEN, who=STRANGER, to=SHOP)
w.pay("good.example", 48, 7 * GEN)
invariant = [w.c.held() == w.held_sum() == 15 * GEN]
w.now = T0 + 3 * HOUR
seq = [("clear", "3", PAYER), ("clear", "1", SHOP), ("clear", "2", PAYER), ("clear", "1", STRANGER), ("clear", "2", SHOP), ("clear", "3", SHOP)]
out = []
for fn, pid, who in seq:
    out.append(w.call(fn, pid, who))
    invariant.append(w.c.held() == w.held_sum())
ok("each clear reports its own payment", [o.get("id") for o in out] == ["3", "1", "2", "1", "2", "3"])
ok("the interleaved clears settle once each", [o.get("action") for o in out] == ["WAIT", "RELEASE", "REFUND", None, None, "WAIT"])
ok("each transfer goes to its own party once", w.paid() == [(SHOP, 3 * GEN), (STRANGER, 5 * GEN)])
ok("held() equals the held payments at every step", all(invariant) and w.c.held() == 7 * GEN)

# ------------------------------------------------------------------ withdrawing
# A stranger's clear (who pays no message fee) only credits; the GEN moves when its owner withdraws, and only then.
w = World()
w.patrol("good.example", "ALLOWED")
w.pay("good.example", 1, 2 * GEN)
w.pay("good.example", 1, 3 * GEN)
w.now = T0 + 2 * HOUR
w.call("clear", "1", STRANGER)
ok("a stranger's clear credits the recipient and sends nothing", w.paid() == [(SHOP, 2 * GEN)] and w.c.owed_total() == 2 * GEN)
w.as_(STRANGER)
r = json.loads(w.c.withdraw())
ok("a stranger cannot withdraw another party's credit", r["ok"] is False and w.gl.transfers == [] and w.c.owed_to(SHOP) == 2 * GEN)
w.call("clear", "2", PAYER)
ok("credits add up per party", w.c.owed_to(SHOP) == 5 * GEN and w.c.held() == 0 and w.c.owed_total() == 5 * GEN)
w.as_(SHOP)
r = json.loads(w.c.withdraw())
ok("the owner withdraws the whole credit in one transfer", r["ok"] and r["amount"] == str(5 * GEN) and w.gl.transfers == [(SHOP, 5 * GEN)])
ok("a withdrawn credit is gone", w.c.owed_to(SHOP) == 0 and w.c.owed_total() == 0)
r = json.loads(w.c.withdraw())
ok("a second withdraw sends nothing", r["ok"] is False and len(w.gl.transfers) == 1)
w = World()
w.pay("x.example", 0, GEN)
ok("a refused payment is credited back, not sent", w.c.owed_to(PAYER) == GEN and w.gl.transfers == [] and w.c.held() == 0)
w.as_(PAYER)
ok("and the payer withdraws it", json.loads(w.c.withdraw())["ok"] and w.gl.transfers == [(PAYER, GEN)])

# ------------------------------------------------------------------ reads
w = World()
ok("get of nothing", w.get("1") == {"exists": False})
pol = json.loads(w.c.policy())
ok("policy names no model and the hold range", pol["model"] == "none" and pol["hold_hours"] == [1, 720])
w.pay("a.example")
w.pay("b.example")
pg = json.loads(w.c.page(0, 10))
ok("page lists newest first", pg["total"] == 2 and pg["items"][0]["link"] == "b.example")

# ------------------------------------------------------------------ live
if "--live" in sys.argv:
    m, gl = stub.load(live=True)
    for link in ("metamask.io", "jumper.markets", "base-careers.online"):
        got = m.listing(link)
        print("live listing", link, got)
        ok("live: ChainPatrol answers cleanly for " + link, got is not None)

print("%d of %d checks pass" % (passed, passed + failed))
sys.exit(1 if failed else 0)
