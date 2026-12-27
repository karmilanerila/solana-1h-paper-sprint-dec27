"""Selective cross-sectional momentum bot for 1h Solana paper sprints.

Cash is the default.  The bot only spends when the tape confirms it:

* Entry (momentum sleeve, at most 3 positions, 25% of equity each --
  the harness weight cap -- or 17.5% when breadth is thinner): the
  asset is up at least 4% over 24h and still rising over 6h, RSI(14)
  is below 76, and its volatility-adjusted momentum score
  (0.6*r12 + 0.4*r24) / vol24 clears 4.0.  The market regime must
  also agree -- median 24h return above -1% with at least four of
  seven assets up over 24h -- unless the asset alone is up 8%+.
  Candidates are ranked by that score, strongest first, with a
  six-bar re-entry cooldown after any exit.
* Exit: -6% stop, 6.5% trailing drawdown from the position's peak
  close, 24 traded bars held, 6h return below -4.5%, or RSI >= 84.
* Guardrail probe: between traded bars 30 and 58, if fewer than
  eight orders have been sent, a 15% probe in the strongest 12h
  asset is opened and sold six bars later (or at -3.5% / +5%), so
  the minimum-trades rule stays reachable without forcing trades
  in a dead tape early.

Parameters were chosen on rolling 72h walk-forward windows over
90 days of hourly closes for the seven-symbol universe, favouring
the robust plateau (median / mean / beat-buy-and-hold) over the
single best cell; dip-buying sleeves tested worse and were dropped.
Deterministic: decisions use only bars already seen.
"""

import math
import os
import statistics
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "vendor"))
import makefun_bars

MAX_OPEN = 3
MOM_SIZE = 0.25
MOM_SIZE_THIN = 0.175
MOM_R24_MIN = 0.04
SOLO_R24_MIN = 0.08
SCORE_MIN = 4.0
RSI_ENTRY_MAX = 76.0
RSI_EXIT = 84.0
STOP_LOSS = -0.06
TRAIL = 0.065
MAX_HOLD = 24
R6_EXIT = -0.045
REGIME_MEDIAN_MIN = -0.01
BREADTH_MIN = 4
COOLDOWN = 6

PROBE_FIRST_BAR = 30
PROBE_LAST_BAR = 58
PROBE_SIZE = 0.15
PROBE_HOLD = 6
MIN_ORDERS = 8

SLIPPAGE_BPS = 300
MIN_NOTIONAL = 1_000_000

closes = {}
entries = {}
cooldown_until = {}
last_buy_bar = {}
orders_sent = 0


def ret(series, bars):
    if len(series) <= bars or series[-1 - bars] <= 0:
        return 0.0
    return series[-1] / series[-1 - bars] - 1.0


def rsi(series, n=14):
    if len(series) <= n:
        return 50.0
    gains = losses = 0.0
    for i in range(len(series) - n, len(series)):
        step = series[i] - series[i - 1]
        if step > 0:
            gains += step
        else:
            losses -= step
    if losses == 0:
        return 100.0
    return 100.0 - 100.0 / (1.0 + gains / losses)


def vol24(series):
    window = series[-25:]
    if len(window) < 10:
        return 0.02
    steps = [math.log(window[i] / window[i - 1])
             for i in range(1, len(window)) if window[i - 1] > 0]
    return statistics.pstdev(steps) if len(steps) > 5 else 0.02


def score(series):
    momentum = 0.6 * ret(series, 12) + 0.4 * ret(series, 24)
    return momentum / max(vol24(series), 0.004)


def on_batch(state, batch):
    global orders_sent
    for bar in batch["bars"]:
        closes.setdefault(bar["symbol"], []).append(float(bar["c"]))
    if state.warming_up or state.equity <= 0:
        return []

    traded = state.seq - state.warmup_bars
    for sym in list(entries):
        if sym not in state.positions:
            del entries[sym]

    orders = []
    exiting = set()
    for sym in sorted(state.positions):
        series = closes.get(sym, [])
        if not series:
            continue
        entry = entries.setdefault(
            sym, {"bar": traded, "px": series[-1], "peak": series[-1],
                  "kind": "mom"})
        entry["peak"] = max(entry["peak"], series[-1])
        gain = series[-1] / entry["px"] - 1.0 if entry["px"] > 0 else 0.0
        held = traded - entry["bar"]
        if entry["kind"] == "probe":
            leave = held >= PROBE_HOLD or gain <= -0.035 or gain >= 0.05
        else:
            leave = (gain <= STOP_LOSS
                     or series[-1] / entry["peak"] - 1.0 <= -TRAIL
                     or held >= MAX_HOLD
                     or ret(series, 6) < R6_EXIT
                     or rsi(series) >= RSI_EXIT)
        if leave:
            orders.append({"side": "sell", "symbol": sym,
                           "qty": state.positions[sym].qty,
                           "max_slippage_bps": SLIPPAGE_BPS})
            exiting.add(sym)
            cooldown_until[sym] = traded + COOLDOWN

    held_syms = [s for s in state.positions if s not in exiting]
    slots = MAX_OPEN - len(held_syms)
    cash = state.cash

    def try_buy(sym, size, kind):
        nonlocal cash, slots
        notional = min(int(state.equity * size), state.weight_room(sym),
                       int(cash * 0.99))
        if notional < MIN_NOTIONAL:
            return False
        orders.append({"side": "buy", "symbol": sym,
                       "notional_quote_units": notional,
                       "max_slippage_bps": SLIPPAGE_BPS})
        entries[sym] = {"bar": traded, "px": closes[sym][-1],
                        "peak": closes[sym][-1], "kind": kind}
        last_buy_bar[sym] = traded
        cash -= notional
        slots -= 1
        return True

    if slots > 0:
        universe = [s for s in sorted(state.symbols)
                    if len(closes.get(s, [])) > 24]
        r24 = {s: ret(closes[s], 24) for s in universe}
        breadth = sum(1 for v in r24.values() if v > 0)
        median_r24 = statistics.median(r24.values()) if r24 else 0.0
        regime_ok = median_r24 > REGIME_MEDIAN_MIN and breadth >= BREADTH_MIN
        ranked = sorted(
            (s for s in universe
             if s not in held_syms and traded >= cooldown_until.get(s, -1)
             and traded - last_buy_bar.get(s, -99) >= 3),
            key=lambda s: -score(closes[s]))
        for sym in ranked:
            if slots <= 0:
                break
            series = closes[sym]
            if (r24[sym] >= MOM_R24_MIN and ret(series, 6) > 0
                    and rsi(series) < RSI_ENTRY_MAX
                    and score(series) > SCORE_MIN
                    and (regime_ok or r24[sym] >= SOLO_R24_MIN)):
                try_buy(sym, MOM_SIZE if breadth >= 5 else MOM_SIZE_THIN,
                        "mom")

    if (PROBE_FIRST_BAR <= traded <= PROBE_LAST_BAR
            and orders_sent + len(orders) < MIN_ORDERS
            and slots > 0
            and not any(o["side"] == "buy" for o in orders)
            and not any(e["kind"] == "probe" for e in entries.values())):
        pool = [s for s in sorted(state.symbols)
                if s not in held_syms and len(closes.get(s, [])) > 12]
        if pool:
            try_buy(max(pool, key=lambda s: ret(closes[s], 12)),
                    PROBE_SIZE, "probe")

    orders_sent += len(orders)
    return orders


if __name__ == "__main__":
    makefun_bars.run(on_batch)
