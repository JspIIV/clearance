"""A stub of the GenLayer runtime, enough to run contracts/clearance.py in plain Python.

ChainPatrol is served from memory, or the real ones when live=True (reads only).
"""

import io
import json
import os
import subprocess
import sys
import types

HERE = os.path.dirname(os.path.abspath(__file__))
CONTRACT = os.path.join(HERE, "..", "contracts", "clearance.py")


class _Store:
    def __init__(self, kind): self.kind = kind
    def __class_getitem__(cls, item): return cls("map" if isinstance(item, tuple) else "list")
    def make(self): return {} if self.kind == "map" else []


class _Address:
    def __init__(self, h): self.as_hex = str(h)


class _Return:
    def __init__(self, calldata): self.calldata = calldata


class RoundFailed(Exception):
    pass


class _Res:
    def __init__(self, status, body): self.status, self.body = status, body


def _curl(url, body=None, headers=None):
    cmd = ["curl", "-s", "-m", "60", "-w", "\n%{http_code}"]
    for k, v in (headers or {}).items():
        cmd += ["-H", k + ": " + v]
    if body is not None:
        cmd += ["-X", "POST", "--data-binary", "@-"]
    out = subprocess.run(cmd + [url], input=body, capture_output=True).stdout
    raw, _, code = out.rpartition(b"\n")
    return _Res(int(code or 0), raw)


class Chain:
    """One RPC's view: a head, transactions (hash -> (block, from)) and block times."""

    def __init__(self, head=1000):
        self.head, self.txs, self.times = head, {}, {}
        self.down, self.broken, self.pending = False, set(), set()

    def answer(self, req):
        method, params = req["method"], req["params"]
        if method in self.broken:
            return {"jsonrpc": "2.0", "id": req["id"], "error": {"code": -32000, "message": "broken"}}
        result = None
        if method == "eth_blockNumber":
            result = hex(self.head)
        elif method == "eth_getTransactionByHash":
            t = self.txs.get(params[0])
            if t is not None:
                result = {"hash": params[0], "from": t[1], "blockNumber": None if params[0] in self.pending else hex(t[0])}
        elif method == "eth_getBlockByNumber":
            n = int(params[0], 16)
            if n in self.times:
                result = {"number": hex(n), "timestamp": hex(self.times[n]),
                          "transactions": [h for h, t in self.txs.items() if t[0] == n]}
        return {"jsonrpc": "2.0", "id": req["id"], "result": result}


class Web:
    def __init__(self, live=False):
        self.live = live
        self.chains = {}       # url -> Chain
        self.patrol = {}       # link -> (status code, doc)
        self.calls = []

    def get(self, url, headers=None):
        self.calls.append(("GET", url))
        return _curl(url, headers=headers) if self.live else _Res(404, b"{}")

    def post(self, url, body=b"", headers=None):
        doc = json.loads(body)
        if self.live:
            self.calls.append(("POST", url))
            return _curl(url, body=body, headers=headers)
        if "chainpatrol" in url:
            self.calls.append(("PATROL", doc["content"]))
            if doc["content"] not in self.patrol:
                return _Res(200, json.dumps({"status": "UNKNOWN", "firstClassifiedAt": None}).encode())
            code, answer = self.patrol[doc["content"]]
            if answer is None:
                raise IOError("unreachable")
            return _Res(code, answer if isinstance(answer, bytes) else json.dumps(answer).encode())
        reqs = doc if isinstance(doc, list) else [doc]
        self.calls.append((url, [r["method"] for r in reqs]))
        chain = self.chains.get(url)
        if chain is None or chain.down:
            raise IOError("unreachable")
        return _Res(200, json.dumps([chain.answer(r) for r in reqs]).encode())


class _VM:
    Return = _Return

    def __init__(self):
        self.validator = None     # optional: a function run between lead and agree, to change the world

    def run_nondet(self, lead, agree):
        leader = lead()
        if self.validator:
            self.validator()
        if not agree(_Return(leader)):
            raise RoundFailed("validators did not agree")
        return leader


def load(live=False):
    gl = types.ModuleType("genlayer")
    write = lambda fn: fn
    write.payable = lambda fn: fn
    gl.public = types.SimpleNamespace(write=write, view=lambda fn: fn)
    gl.message = types.SimpleNamespace(sender_address=_Address("0x" + "1" * 40), value=0)
    gl.transfers = []

    def contract_interface(cls):
        class Bound:
            def __init__(self, address): self.address = address
            def emit_transfer(self, value): gl.transfers.append((self.address.as_hex, int(value)))
        return Bound
    gl.evm = types.SimpleNamespace(contract_interface=contract_interface)
    gl.nondet = types.SimpleNamespace(web=Web(live))
    gl.vm = _VM()
    gl.storage = types.SimpleNamespace(TreeMap=_Store, DynArray=_Store)
    gl.contract = types.SimpleNamespace(Contract=object)
    gl.Address = _Address
    sys.modules["genlayer"] = gl
    module = types.ModuleType("clearance_under_test")
    exec(compile(io.open(CONTRACT, encoding="utf-8").read(), CONTRACT, "exec"), module.__dict__)
    return module, gl


def fresh(module):
    c = module.Clearance.__new__(module.Clearance)
    for field, declared in module.Clearance.__annotations__.items():
        if isinstance(declared, _Store):
            setattr(c, field, declared.make())
    c.__init__()
    return c
