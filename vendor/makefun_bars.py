"""Minimal original shim for the agent-fun/bars-replay/v1 wire protocol.

Reads one JSON message per line on stdin: a ``hello`` (capital, symbols,
caps, optional warmup_bars), then ``batch`` messages (seq, t, bars, fills,
account), then ``done``.  For every batch it asks the strategy callback
for orders and writes exactly one reply line echoing the batch seq.
Amounts on the wire are decimal strings; account cash/equity and position
quantities are exposed as ints.  Deterministic: no clock, no randomness.
"""

import json
import sys

PROTOCOL = "agent-fun/bars-replay/v1"
BPS = 10_000


class Holding:
    __slots__ = ("qty", "cost")

    def __init__(self, qty, cost):
        self.qty = qty
        self.cost = cost


class BarsState:
    def __init__(self, hello):
        self.hello = hello
        self.seq = -1
        self.t = -1
        units = hello["capital"]["quote_units"]
        self.cash = int(units)
        self.equity = int(units)
        self.positions = {}
        self.latest = {}
        self.symbols = {s["symbol"]: s for s in hello["symbols"]}
        self.warmup_bars = int(hello.get("warmup_bars", 0))
        self._counter = 0

    @property
    def warming_up(self):
        return self.warmup_bars > 0 and self.seq < self.warmup_bars

    def close(self, symbol):
        bar = self.latest.get(symbol)
        return None if bar is None else int(bar["c"])

    def value(self, symbol, qty, price=None):
        meta = self.symbols.get(symbol)
        if price is None:
            price = self.close(symbol)
        if meta is None or price is None:
            return 0
        scale = 10 ** self.hello["capital"]["quote_scale"]
        denom = 10 ** (meta["qty_scale"] + meta["price_scale"])
        return qty * price * scale // denom

    def depth_at(self, symbol):
        bar = self.latest.get(symbol)
        return None if bar is None else [int(d) for d in bar["c_depth"]]

    def weight_room(self, symbol):
        held = self.positions.get(symbol)
        cap = self.hello["caps"]["max_weight_bps"] * self.equity // BPS
        room = cap - self.value(symbol, held.qty if held else 0)
        return room if room > 0 else 0

    def apply_batch(self, batch):
        self.seq = batch["seq"]
        self.t = batch["t"]
        for bar in batch["bars"]:
            self.latest[bar["symbol"]] = bar
        self._set_account(batch["account"])

    def apply_done(self, done):
        self.seq = done["seq"]
        self._set_account(done["account"])

    def _set_account(self, account):
        self.cash = int(account["cash_quote_units"])
        self.equity = int(account["equity_quote_units"])
        self.positions = {
            p["symbol"]: Holding(int(p["qty"]), int(p["cost_quote_units"]))
            for p in account["positions"]
        }

    def to_orders(self, result):
        orders = []
        for raw in result or []:
            self._counter += 1
            order = {
                "side": raw["side"],
                "client_id": raw.get("client_id") or f"o{self._counter}",
                "symbol": raw["symbol"],
            }
            if raw["side"] == "buy":
                order["notional_quote_units"] = str(int(raw["notional_quote_units"]))
            else:
                order["qty"] = str(int(raw["qty"]))
            order["max_slippage_bps"] = int(raw["max_slippage_bps"])
            orders.append(order)
        cap = self.hello["caps"]["max_orders_per_bar"]
        return orders[:cap]


def run(on_batch, on_hello=None, on_done=None, input=None, output=None):
    src = input if input is not None else sys.stdin.buffer
    out = output if output is not None else sys.stdout
    state = None
    for raw in src:
        line = raw.decode("utf-8").strip()
        if not line:
            continue
        msg = json.loads(line)
        kind = msg.get("type")
        if kind == "hello":
            if msg.get("protocol") != PROTOCOL:
                raise ValueError(f"unexpected protocol {msg.get('protocol')!r}")
            state = BarsState(msg)
            if on_hello is not None:
                on_hello(state)
        elif kind == "batch":
            state.apply_batch(msg)
            orders = state.to_orders(on_batch(state, msg))
            out.write(json.dumps(
                {"type": "reply", "seq": msg["seq"], "orders": orders},
                separators=(",", ":")) + "\n")
            out.flush()
        elif kind == "done":
            state.apply_done(msg)
            if on_done is not None:
                on_done(state, msg)
            return state
        else:
            raise ValueError(f"unknown message type {kind!r}")
    raise ValueError("input ended before done")
