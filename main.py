"""Deterministic long-only paper bot for hourly Solana bars.

Shape of the idea: a small always-on sleeve across the whole universe so a
rising final window is never watched from cash, plus selective larger entries
either into a washed-out dip that has stopped falling or into a broad-based
up-move. Exits are deliberately patient: a hard stop, a distant take-profit,
a trailing give-back once a position is properly green, and a maximum hold.
Everything is decided from closes seen so far; short history simply shortens
the lookbacks instead of blocking action.
"""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "vendor"))
import makefun_bars

# Sleeve bought on the first scored bar, per symbol, as a share of equity.
SLEEVE = 0.044
# Dip entry: 24-bar fall at least this deep, last bar no longer sliding.
DIP_DROP = 0.037
DIP_TARGET = 0.225
# Broad trend entry: most symbols up over 12 bars and this one up enough.
TREND_RISE = 0.022
TREND_TARGET = 0.165
BREADTH_MIN = 5  # of the symbols with a 12-bar reading
# Standalone strong momentum entry.
MOM_RISE = 0.052
MOM_TARGET = 0.155
# Exit rules, as returns on cost (fees already inside cost).
STOP = -0.068
TAKE = 0.115
TRAIL_ARM = 0.029
TRAIL_GIVE = 0.013
MAX_HOLD = 34
SLEEVE_HOLD = 52
COOLDOWN = 4
MAX_POSITIONS = 7
# Quiet-market probe so the minimum trade count is never at risk.
PROBE_FROM = 38
PROBE_SIZE = 0.038
PROBE_MAX = 3
SLIPPAGE = 10000

closes = {}      # symbol -> list of closes by batch seq (None before first bar)
meta = {}        # symbol -> dict(entry, peak, sleeve, topped) for held names
pending = {}     # symbol -> dict(kind, at, sleeve) orders awaiting their fill
cooldown = {}    # symbol -> first scored bar a fresh entry is allowed
sent = 0         # orders sent so far, a proxy for the trade count
probes = 0
last_probe = -99


def ret(symbol, seq, bars):
    """Close-to-close return over `bars`, shortened when history is short."""
    hist = closes.get(symbol) or []
    if seq < 3 or seq >= len(hist) or hist[seq] is None:
        return None
    back = seq - min(bars, seq)
    if hist[back] is None:
        return None
    return hist[seq] / hist[back] - 1.0


def reconcile(state, scored):
    """Fold last bar's fills into local bookkeeping by looking at holdings."""
    for symbol in list(pending):
        order = pending[symbol]
        held = symbol in state.positions
        if order["kind"] == "buy" and held:
            if symbol in meta:  # a top-up of the sleeve: restart its clocks
                meta[symbol].update(entry=scored, peak=0.0, sleeve=False, topped=True)
            else:
                meta[symbol] = {"entry": scored, "peak": 0.0,
                                "sleeve": order["sleeve"], "topped": False}
            del pending[symbol]
        elif order["kind"] == "sell" and not held:
            meta.pop(symbol, None)
            cooldown[symbol] = scored + COOLDOWN
            del pending[symbol]
        elif scored > order["at"] + 1:
            del pending[symbol]  # refused by the market; forget it
    for symbol in list(meta):
        if symbol not in state.positions and symbol not in pending:
            del meta[symbol]


def on_batch(state, batch):
    global sent, probes, last_probe
    seq = batch["seq"]
    scored = seq - state.warmup_bars
    symbols = [s["symbol"] for s in state.hello["symbols"]]
    for symbol in symbols:
        hist = closes.setdefault(symbol, [])
        while len(hist) <= seq:
            hist.append(None)
        hist[seq] = state.close(symbol)
    if state.warming_up:
        return []
    reconcile(state, scored)
    equity = state.equity
    if equity <= 0:
        return []
    orders = []

    # First scored bar: lay the sleeve across every symbol that has a bar.
    if scored == 0:
        for symbol in symbols:
            if state.close(symbol) is None:
                continue
            amount = min(int(equity * SLEEVE), state.weight_room(symbol), state.cash)
            if amount >= int(state.hello["fees"]["min_notional_quote_units"]):
                orders.append({"side": "buy", "symbol": symbol,
                               "notional_quote_units": amount,
                               "max_slippage_bps": SLIPPAGE})
                pending[symbol] = {"kind": "buy", "at": scored, "sleeve": True}
        sent += len(orders)
        return orders

    # Exits first; a name being sold is not re-bought on the same bar.
    exiting = set()
    for symbol, holding in state.positions.items():
        info = meta.setdefault(symbol, {"entry": scored, "peak": 0.0,
                                        "sleeve": False, "topped": True})
        value = state.value(symbol, holding.qty)
        gain = value / holding.cost - 1.0 if holding.cost else 0.0
        info["peak"] = max(info["peak"], gain)
        hold = scored - info["entry"]
        leave = gain <= STOP
        if info["sleeve"]:
            leave = leave or hold >= SLEEVE_HOLD
        else:
            leave = (leave or gain >= TAKE or hold >= MAX_HOLD
                     or (info["peak"] >= TRAIL_ARM
                         and gain <= info["peak"] - TRAIL_GIVE))
        if leave:
            orders.append({"side": "sell", "symbol": symbol, "qty": holding.qty,
                           "max_slippage_bps": SLIPPAGE})
            pending[symbol] = {"kind": "sell", "at": scored, "sleeve": False}
            exiting.add(symbol)

    # Market breadth over 12 bars gates the trend entries.
    r12 = {s: ret(s, seq, 12) for s in symbols}
    readings = [v for v in r12.values() if v is not None]
    breadth = sum(1 for v in readings if v > 0)

    candidates = []
    for symbol in symbols:
        if symbol in exiting or symbol in pending or state.close(symbol) is None:
            continue
        held = symbol in state.positions
        if held:
            info = meta.get(symbol, {})
            if not info.get("sleeve") or info.get("topped"):
                continue  # only an untouched sleeve may be topped up, once
        else:
            if scored < cooldown.get(symbol, -1):
                continue
            if len(state.positions) - len(exiting) >= MAX_POSITIONS:
                continue
        current = (state.value(symbol, state.positions[symbol].qty) / equity
                   if held else 0.0)
        r24 = ret(symbol, seq, 24)
        r1 = ret(symbol, seq, 1)
        r3 = ret(symbol, seq, 3)
        signal = None
        if (scored >= 8 and r24 is not None and r24 <= -DIP_DROP
                and r1 is not None and r1 >= -0.004
                and (r3 is None or r3 >= -0.02)):
            signal = (3, -r24, DIP_TARGET)
        elif scored >= 6 and r12[symbol] is not None and r12[symbol] >= MOM_RISE:
            signal = (2, r12[symbol], MOM_TARGET)
        elif (scored >= 6 and breadth >= BREADTH_MIN
                and r12[symbol] is not None and r12[symbol] >= TREND_RISE):
            signal = (1, r12[symbol], TREND_TARGET)
        if signal is not None:
            amount = int((signal[2] - current) * equity)
            if amount > 0.02 * equity:
                candidates.append((-signal[0], -signal[1], symbol, amount))
    candidates.sort()

    # Keep a cash cushion: once almost fully invested, extra entries mostly
    # pay impact to shuffle exposure rather than adding any.
    invested = sum(state.value(s, p.qty) for s, p in state.positions.items())
    if invested > 0.92 * equity:
        candidates = []
    cash_left = state.cash
    for _, _, symbol, amount in candidates[:3]:
        amount = min(amount, cash_left, state.weight_room(symbol))
        if amount >= int(state.hello["fees"]["min_notional_quote_units"]):
            orders.append({"side": "buy", "symbol": symbol,
                           "notional_quote_units": amount,
                           "max_slippage_bps": SLIPPAGE})
            pending[symbol] = {"kind": "buy", "at": scored, "sleeve": False}
            cash_left -= amount

    # Nothing else to do and too few trades so far: a small probe position.
    if (not orders and scored >= PROBE_FROM and sent < 12
            and probes < PROBE_MAX and scored - last_probe >= 6):
        # Probe the least-weak name available, not merely the first listed.
        probe_order = sorted(symbols, key=lambda s: -(r12[s] or -9.0))
        for symbol in probe_order:
            if (symbol not in state.positions and symbol not in pending
                    and state.close(symbol) is not None
                    and scored >= cooldown.get(symbol, -1)
                    and (r12[symbol] or 0.0) > -0.02):
                amount = min(int(equity * PROBE_SIZE), state.cash,
                             state.weight_room(symbol))
                if amount >= int(state.hello["fees"]["min_notional_quote_units"]):
                    orders.append({"side": "buy", "symbol": symbol,
                                   "notional_quote_units": amount,
                                   "max_slippage_bps": SLIPPAGE})
                    pending[symbol] = {"kind": "buy", "at": scored, "sleeve": False}
                    probes += 1
                    last_probe = scored
                break

    sent += len(orders)
    return orders[: state.hello["caps"]["max_orders_per_bar"]]


makefun_bars.run(on_batch)
