# v0.4.0
# { "Depends": "py-genlayer:kzybg95x1gn21dw72m7hyg0maaap04n4nx55j9yt6fkdqxtz6bz0" }
"""Clearance: a payment that waits out a hold, and goes back to the payer if the page that asked for it turns out to
be a known scam.

Most crypto theft is a payment the victim made on purpose, to a page that looked right. The blocklists catch those
pages, usually within hours, and by then the money is gone. Clearance puts the hours between the two.

pay(recipient, link, hold_hours) holds the GEN sent and names the page that asked for the payment. Nobody holds the
key to it after that, not the payer and not the recipient:

  clear(id)    anybody, any time. Validators ask ChainPatrol about the link:
                 BLOCKED, by a block that began before the hold ends -> REFUNDED to the payer
                 the hold is over, and no such block               -> RELEASED to the recipient
                 the hold is not over, and no block yet            -> nothing changes, the payment stays held
                 ChainPatrol unreadable, or an answer the contract does not know -> nothing changes
  refund(id)   the recipient only: send the payment back at once (a merchant's own refund)
  reclaim(id)  the payer only, and only 14 days after the hold ended with nobody clearing: the money goes home
               rather than staying stuck if the list cannot be read

The rule is the time the block on the link began (ChainPatrol's statusUpdatedAt), not the moment someone happens to
call: a page blocked only after the hold ended does not claw back a payment that already cleared its hold, and a page
blocked before the payment was made refunds it. firstClassifiedAt is not used: ChainPatrol may have classified the page
as ALLOWED first. A block ChainPatrol itself has lifted no longer counts. The payer names the page, so a recipient
should check it with get(id) and deliver only once the payment is RELEASED. A settled payment is final, and a second clear of it does nothing. No model is asked
anything; Internet Court's ruling here is a fact read from a public list, bound field by field.
"""

import genlayer as gl
import hashlib
import json
import re

CHAINPATROL = "https://app.chainpatrol.io/api/v2/asset/check"
HEADERS = {"Content-Type": "application/json", "Accept": "application/json", "User-Agent": "clearance/1.0"}

LINK = re.compile(r"^[a-z0-9]([a-z0-9-]*[a-z0-9])?(\.[a-z0-9]([a-z0-9-]*[a-z0-9])?)+(/[a-z0-9._~%!$&'()*+,;=:@/-]*)?$")
ISO = re.compile(r"^(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2}):(\d{2})(\.(\d{1,6}))?Z$")


def _now() -> int:
    from datetime import datetime, timezone
    return int(datetime.now(timezone.utc).timestamp())


def link_of(text) -> str:
    """The link as the court keys it: lower case, no scheme, no trailing slash, at most 200 characters; "" if it is
    not a host with an optional path."""
    t = str(text if text is not None else "").strip().lower()
    for scheme in ("https://", "http://"):
        if t.startswith(scheme):
            t = t[len(scheme):]
    t = t.rstrip("/")
    return t if 3 < len(t) <= 200 and LINK.match(t) else ""


def iso_ms(text) -> int:
    """An ISO 8601 UTC time as milliseconds since 1970, or -1. Exact integer arithmetic."""
    m = ISO.match(str(text if text is not None else ""))
    if not m:
        return -1
    y, mo, d, h, mi, s = (int(m.group(i)) for i in range(1, 7))
    if not (1 <= mo <= 12 and 1 <= d <= 31 and h < 24 and mi < 60 and s < 61):
        return -1
    a = (14 - mo) // 12
    yy, mm = y + 4800 - a, mo + 12 * a - 3
    days = d + (153 * mm + 2) // 5 + 365 * yy + yy // 4 - yy // 100 + yy // 400 - 32045 - 2440588
    frac = (m.group(8) or "") + "000"
    return ((days * 86400 + h * 3600 + mi * 60 + s) * 1000) + int(frac[:3])


def _b(value) -> bytes:
    return bytes(value) if isinstance(value, (bytes, bytearray, memoryview)) else str(value).encode("utf-8")


def _json(res):
    status = int(getattr(res, "status", 0) or 0)
    try:
        return status, json.loads(_b(getattr(res, "body", b"") or b"").decode("utf-8"))
    except Exception:
        return status, None


# ------------------------------------------------------------------ the listing

def read_listing(status: int, doc):
    """(status, when the block began as given, its milliseconds) from ChainPatrol's answer, or None if the answer is
    not a clean one: an HTTP error, an error code, a status the court does not know, or a block with no start."""
    if status != 200 or not isinstance(doc, dict) or doc.get("code") or doc.get("message"):
        return None
    st = str(doc.get("status", ""))
    if st not in ("BLOCKED", "ALLOWED", "UNKNOWN"):
        return None
    if st != "BLOCKED":
        return (st, "", -1)
    since = doc.get("statusUpdatedAt")
    ms = iso_ms(since)
    return (st, str(since), ms) if ms > 0 else None


def listing(link: str):
    try:
        res = gl.nondet.web.post(CHAINPATROL, body=json.dumps({"type": "URL", "content": link}).encode("utf-8"), headers=HEADERS)
    except Exception:
        return None
    status, doc = _json(res)
    return read_listing(status, doc)


# ------------------------------------------------------------------ the rule

ADDRESS = re.compile(r"^0x[0-9a-f]{40}$")
HELD, RELEASED, REFUNDED, RETURNED = "HELD", "RELEASED", "REFUNDED", "RETURNED"
REFUND, RELEASE, WAIT, UNREADABLE = "REFUND", "RELEASE", "WAIT", "UNREADABLE"
MIN_HOLD_H, MAX_HOLD_H = 1, 720
GRACE_S = 14 * 86400


def decide(pid: str, link: str, hold_end: int, now: int, listed) -> dict:
    """What a clear of payment pid does, from ChainPatrol's answer and the time. Pure, so validators recompute it."""
    out = {"payment": pid, "link": link, "hold_end": hold_end, "now": now}
    if listed is None:
        out.update({"action": UNREADABLE, "status": "", "blocked_since": "",
                    "why": "ChainPatrol could not be read cleanly. Nothing changed; clear again later."})
        return out
    status, since, ms = listed
    out.update({"status": status, "blocked_since": since})
    if status == "BLOCKED" and ms < hold_end * 1000:
        out.update({"action": REFUND, "why": "ChainPatrol has blocked " + link + " since " + since + ", before the hold ended. The payment goes back to the payer."})
    elif now >= hold_end:
        tail = (" (blocked only since " + since + ", after the hold ended)") if status == "BLOCKED" else (" (" + status + ")")
        out.update({"action": RELEASE, "why": "The hold is over and ChainPatrol did not block " + link + " inside it" + tail + ". The payment goes to the recipient."})
    else:
        out.update({"action": WAIT, "why": "ChainPatrol does not block " + link + " (" + status + ") and the hold runs " + str(hold_end - now) + " s more. The payment stays held."})
    out["evidence"] = evidence(out)
    return out


def evidence(got: dict) -> str:
    keys = ("payment", "link", "hold_end", "now", "action", "status", "blocked_since")
    body = json.dumps({k: got.get(k) for k in keys}, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(body.encode("utf-8")).hexdigest()


def _pay(addr: str, amount: int) -> None:
    # Built inside the call so the module loads without an EVM interface (the E104 lesson).
    @gl.evm.contract_interface
    class _Recipient:
        class View:
            pass

        class Write:
            pass

    _Recipient(gl.Address(addr)).emit_transfer(value=int(amount))


class Clearance(gl.contract.Contract):
    payments: gl.storage.TreeMap[str, str]     # id -> payment JSON
    ids: gl.storage.DynArray[str]
    held_total: gl.storage.TreeMap[str, str]   # "held" -> wei still held, "owed" -> wei settled, not yet withdrawn
    owed: gl.storage.TreeMap[str, str]         # address -> wei it can withdraw, as text

    def __init__(self) -> None:
        self.held_total["held"] = "0"
        self.held_total["owed"] = "0"

    def _held(self) -> int:
        return int(self.held_total.get("held", "0"))

    def _credit(self, addr: str, amount: int) -> None:
        # Settling never sends GEN itself. A transfer only executes when the transaction that emits it pays for the
        # message, so a settlement sent without that fee would mark a payment done and leave the GEN stuck. The
        # amount is credited instead, and only its owner can withdraw it, paying for their own transfer.
        if amount <= 0:
            return
        self.owed[addr] = str(int(self.owed.get(addr, "0")) + amount)
        self.held_total["owed"] = str(int(self.held_total.get("owed", "0")) + amount)

    def _refuse(self, reason: str) -> str:
        """A payable call that cannot proceed credits the value back to the sender and returns normally."""
        value = int(gl.message.value)
        self._credit(gl.message.sender_address.as_hex.lower(), value)
        return json.dumps({"ok": False, "error": reason, "returned": str(value)})

    def _settle(self, p: dict, state: str, to: str, extra: dict) -> None:
        amount = int(p["amount"])
        p.update(extra)
        p.update({"state": state, "paid_to": to, "settled_at": _now(), "settled_by": gl.message.sender_address.as_hex.lower()})
        self.payments[p["id"]] = json.dumps(p)
        self.held_total["held"] = str(self._held() - amount)
        self._credit(to, amount)

    @gl.public.write
    def withdraw(self) -> str:
        """Send the caller everything credited to them. Only the owner of a credit can move it."""
        me = gl.message.sender_address.as_hex.lower()
        amount = int(self.owed.get(me, "0"))
        if amount <= 0:
            return json.dumps({"ok": False, "error": "nothing to withdraw"})
        self.owed[me] = "0"
        self.held_total["owed"] = str(int(self.held_total.get("owed", "0")) - amount)
        _pay(me, amount)
        return json.dumps({"ok": True, "to": me, "amount": str(amount)})

    @gl.public.write.payable
    def pay(self, recipient: str, link: str, hold_hours: int) -> str:
        """Hold the GEN sent for recipient, for the page at link, for hold_hours (1 to 720)."""
        value = int(gl.message.value)
        payer = gl.message.sender_address.as_hex.lower()
        to = str(recipient or "").strip().lower()
        page = link_of(link)
        try:
            hours = int(hold_hours)
        except Exception:
            hours = -1
        if value <= 0:
            return self._refuse("send the payment as the value of this call")
        if not ADDRESS.match(to) or to == "0x" + "0" * 40:
            return self._refuse("give the recipient as a 0x address")
        if to == payer:
            return self._refuse("a payment to yourself needs no hold")
        if not page:
            return self._refuse("give the page that asked for the payment, as a host with an optional path")
        if not (MIN_HOLD_H <= hours <= MAX_HOLD_H):
            return self._refuse("the hold is 1 to 720 hours")
        now = _now()
        pid = str(len(self.ids) + 1)
        p = {"id": pid, "payer": payer, "recipient": to, "link": page, "amount": str(value), "hold_hours": hours,
             "paid_at": now, "hold_end": now + hours * 3600, "state": HELD, "checks": 0}
        self.ids.append(pid)
        self.payments[pid] = json.dumps(p)
        self.held_total["held"] = str(self._held() + value)
        return json.dumps({"ok": True, "id": pid, "hold_end": p["hold_end"]})

    @gl.public.write
    def clear(self, payment_id: str) -> str:
        """Ask ChainPatrol about the payment's page and settle it if the rule says so. Open to anybody."""
        pid = str(payment_id).strip()
        stored = self.payments.get(pid, None)
        if stored is None:
            return json.dumps({"ok": False, "error": "no such payment"})
        p = json.loads(stored)
        if p["state"] != HELD:
            return json.dumps({"ok": False, "id": pid, "error": "payment " + pid + " is already " + p["state"] + "; nothing changed"})
        link, hold_end, now = p["link"], int(p["hold_end"]), _now()

        def lead() -> dict:
            return decide(pid, link, hold_end, now, listing(link))

        def agree(leaders_res) -> bool:
            if not isinstance(leaders_res, gl.vm.Return) or not isinstance(leaders_res.calldata, dict):
                return False
            # the action, the status and the start of the block are all bound: a leader cannot keep the action
            # and change the fact it rests on, or the other way round
            return decide(pid, link, hold_end, now, listing(link)) == leaders_res.calldata

        got = gl.vm.run_nondet(lead, agree)
        action = str(got.get("action", "")) if isinstance(got, dict) else ""
        if action in (REFUND, RELEASE) and got.get("evidence") != evidence(got):
            return json.dumps({"ok": False, "id": pid, "error": "the ruling does not match its evidence; nothing changed"})
        ruling = {"action": action, "status": got.get("status", ""), "blocked_since": got.get("blocked_since", ""),
                  "why": got.get("why", ""), "evidence": got.get("evidence", ""), "checked_at": now}
        if action == REFUND:
            self._settle(p, REFUNDED, p["payer"], {"ruling": ruling})
        elif action == RELEASE:
            self._settle(p, RELEASED, p["recipient"], {"ruling": ruling})
        else:
            p["checks"] = int(p.get("checks", 0)) + 1
            p["last_check"] = ruling
            self.payments[pid] = json.dumps(p)
        return json.dumps({"ok": action in (REFUND, RELEASE), "id": pid, "action": action, "why": ruling["why"]})

    @gl.public.write
    def refund(self, payment_id: str) -> str:
        """The recipient sends a held payment back to the payer."""
        pid = str(payment_id).strip()
        stored = self.payments.get(pid, None)
        if stored is None:
            return json.dumps({"ok": False, "error": "no such payment"})
        p = json.loads(stored)
        if p["state"] != HELD:
            return json.dumps({"ok": False, "id": pid, "error": "payment " + pid + " is already " + p["state"]})
        if gl.message.sender_address.as_hex.lower() != p["recipient"]:
            return json.dumps({"ok": False, "id": pid, "error": "only the recipient can refund"})
        self._settle(p, REFUNDED, p["payer"], {"ruling": {"action": "REFUNDED_BY_RECIPIENT"}})
        return json.dumps({"ok": True, "id": pid, "action": "REFUNDED_BY_RECIPIENT"})

    @gl.public.write
    def reclaim(self, payment_id: str) -> str:
        """The payer takes back a payment nobody cleared within 14 days after its hold ended."""
        pid = str(payment_id).strip()
        stored = self.payments.get(pid, None)
        if stored is None:
            return json.dumps({"ok": False, "error": "no such payment"})
        p = json.loads(stored)
        if p["state"] != HELD:
            return json.dumps({"ok": False, "id": pid, "error": "payment " + pid + " is already " + p["state"]})
        if gl.message.sender_address.as_hex.lower() != p["payer"]:
            return json.dumps({"ok": False, "id": pid, "error": "only the payer can reclaim"})
        if _now() < int(p["hold_end"]) + GRACE_S:
            return json.dumps({"ok": False, "id": pid, "error": "anybody can clear it now; the payer can reclaim 14 days after the hold ends"})
        self._settle(p, RETURNED, p["payer"], {"ruling": {"action": "RECLAIMED_AFTER_GRACE"}})
        return json.dumps({"ok": True, "id": pid, "action": "RECLAIMED_AFTER_GRACE"})

    # ------------------------------------------------------------------ reads

    @gl.public.view
    def get(self, payment_id: str) -> str:
        stored = self.payments.get(str(payment_id).strip(), None)
        return stored if stored is not None else json.dumps({"exists": False})

    @gl.public.view
    def held(self) -> int:
        """Wei held for payments still in their hold. Always the sum of the HELD payments' amounts."""
        return self._held()

    @gl.public.view
    def owed_to(self, address: str) -> int:
        """Wei settled to this address and not yet withdrawn."""
        return int(self.owed.get(str(address).strip().lower(), "0"))

    @gl.public.view
    def owed_total(self) -> int:
        """Wei settled to anybody and not yet withdrawn. held() + owed_total() is all the GEN the contract keeps."""
        return int(self.held_total.get("owed", "0"))

    @gl.public.view
    def policy(self) -> str:
        return json.dumps({
            "listing": "ChainPatrol's public asset check for the payment's page: status, and statusUpdatedAt for a blocked page",
            "refund_when": "BLOCKED, by a block that began before the hold ends (also before the payment was made)",
            "release_when": "the hold is over and the page was not blocked inside it",
            "wait_when": "the hold is not over and the page is not blocked",
            "nothing_when": "ChainPatrol unreadable or an unknown answer",
            "recipient_can": "refund at any time", "settlement": "credited; each party withdraws its own credit", "payer_can": "reclaim 14 days after the hold if nobody cleared",
            "hold_hours": [MIN_HOLD_H, MAX_HOLD_H], "model": "none",
        })

    @gl.public.view
    def page(self, start: int, count: int) -> str:
        total = len(self.ids)
        begin = max(0, int(start))
        want = min(50, max(1, int(count)))
        out = []
        pos = total - 1 - begin
        while pos >= 0 and len(out) < want:
            out.append(json.loads(self.payments[self.ids[pos]]))
            pos -= 1
        return json.dumps({"total": total, "items": out})
