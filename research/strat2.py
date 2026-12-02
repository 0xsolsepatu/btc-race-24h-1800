#!/usr/bin/env python3
"""Rider v2 — explicit phases: FLAT / ACCUMULATING / HOLDING / RESTING.
Fixes the v1 bug where the first filled chunk blocked further TWAP buys.
"""
from sim import Sim, BARS, START_CASH

CHUNK = 100_000_000  # $100


class Rider:
    def __init__(self, p, bars=None):
        self.p = p
        self.bars = bars if bars is not None else BARS
        self.closes = []
        self.ema_f = None
        self.ema_s = None
        self.phase = "flat"      # flat | acc | hold | rest
        self.peak = 0            # peak close since entry
        self.acc_chunks = 0      # chunks bought in this entry
        self.rest_until = -1
        self.last_exit = -10**9
        self.rot_qty = 0
        self.rot_until = -1
        self.last_rot = -10**9

    def _ema(self, prev, x, n):
        k = 2.0 / (n + 1)
        return x if prev is None else prev + k * (x - prev)

    def score(self):
        if self.ema_f is None or self.ema_s is None or len(self.closes) < 31:
            return None
        div = (self.ema_f - self.ema_s) / self.ema_s * 1e4
        r30 = (self.closes[-1] - self.closes[-31]) / self.closes[-31] * 1e4
        return div + 0.5 * r30

    def decide(self, s, i):
        p = self.p
        bar = self.bars[i]
        c = bar["c"]
        self.closes.append(c)
        self.ema_f = self._ema(self.ema_f, c, p["ema_f"])
        self.ema_s = self._ema(self.ema_s, c, p["ema_s"])
        if len(self.closes) > 500:
            self.closes.pop(0)
        sc = self.score()
        orders = []
        held = s.qty
        val = s.equity(c) - s.cash if held else 0

        # --- resting countdown ---
        if self.phase == "rest" and i >= self.rest_until:
            self.phase = "flat"

        # --- exits while holding anything ---
        if held > 0:
            if c > self.peak:
                self.peak = c
            trail_hit = c <= self.peak * (1 - p["trail"] / 1e4)
            stop_hit = s.cost > 0 and val * 1e4 <= s.cost * (1e4 - p["stop"])
            # trend exit: the trend score has turned against the position
            trend_hit = sc is not None and sc <= p["exit_score"]
            crash_hit = False
            if len(self.closes) > p["crash_n"]:
                crash_hit = (c - self.closes[-1 - p["crash_n"]]) / self.closes[-1 - p["crash_n"]] * 1e4 <= -p["crash"]
            if trail_hit or stop_hit or crash_hit or trend_hit:
                if crash_hit or p["exit_all"]:
                    orders.append(("sell", int(held)))
                else:
                    n = max(1, val // p["chunk"])
                    orders.append(("sell", int(held // n)))
                if orders[0][1] >= held:
                    self.phase = "rest"
                    self.rest_until = i + p["rest"]
                    self.last_exit = i
                    self.peak = 0
                    self.acc_chunks = 0
                    self.rot_qty = 0
                return orders
            # rotation: sell half when up >= rot_gain, every rot_every bars
            if (p["rot_gain"] > 0 and self.phase == "hold" and self.rot_qty == 0
                    and val * 1e4 >= s.cost * (1e4 + p["rot_gain"])
                    and i - self.last_rot >= p["rot_every"]):
                half = held // 2
                if half > 0:
                    orders.append(("sell", int(half)))
                    self.rot_qty = half
                    self.rot_until = i + p["rot_wait"]
                    self.last_rot = i
                    return orders
            # rotation buy-back
            if self.rot_qty > 0:
                pulled = c <= self.peak * (1 - p["rot_pullback"] / 1e4)
                if (pulled or i >= self.rot_until) and sc is not None and sc >= p["rot_rescore"]:
                    spend = min(s.cash, max(p["chunk"], (self.rot_qty * c) // 10**7))
                    if spend >= p["chunk"]:
                        orders.append(("buy", int(spend)))
                        self.rot_qty = 0
                        return orders
                if i >= self.rot_until:
                    self.rot_qty = 0
            # accumulating: keep buying chunks while score holds
            if self.phase == "acc":
                if self.acc_chunks < p["max_chunks"] and sc is not None and sc >= p["keep"] and s.cash >= p["chunk"]:
                    orders.append(("buy", int(min(p["chunk"], s.cash))))
                    self.acc_chunks += 1
                    return orders
                self.phase = "hold"
            return orders

        # --- flat / rest: enter ---
        if self.phase in ("flat", "acc") and self.rot_qty == 0 and sc is not None and sc >= p["entry"]:
            if s.cash >= p["chunk"]:
                orders.append(("buy", int(min(p["chunk"], s.cash))))
                self.phase = "acc"
                self.acc_chunks = 1
                if self.peak == 0:
                    self.peak = c
                return orders
        return orders


DEFAULT = dict(ema_f=5, ema_s=20, entry=10, keep=0, trail=100, stop=200, crash=50,
               crash_n=5, exit_score=-10**9, rot_gain=0, rot_every=110, rot_wait=30, rot_pullback=10,
               rot_rescore=-10, rest=10, max_chunks=10, chunk=CHUNK, exit_all=False)


def run(p=None, start=0, end=None, bars=None):
    p = {**DEFAULT, **(p or {})}
    bars = bars if bars is not None else BARS
    r = Rider(p, bars)
    sim = Sim(bars)
    res = sim.run(r.decide, start=start, end=end)
    res["trades_ex"] = res["trades"] - (1 if res["trades"] else 0)
    return res


def rolling(p=None, hours=12, step=2):
    n = hours * 60
    return [run(p, start=st, end=st + n) for st in range(0, 1440 - n + 1, step * 60)]


def summary(name, p):
    r = run(p)
    r12 = rolling(p)
    r6 = rolling(p, hours=6)
    print(f"{name:38s} dev ${r['pnl_usd']:+7.2f} tr {r['trades_ex']:3d} dd {r['max_dd']:.3f} | "
          f"12h mean ${sum(x['pnl_usd'] for x in r12)/len(r12):+6.2f} min ${min(x['pnl_usd'] for x in r12):+6.2f} pos {sum(1 for x in r12 if x['pnl_usd']>0)}/{len(r12)} | "
          f"6h mean ${sum(x['pnl_usd'] for x in r6)/len(r6):+6.2f} min ${min(x['pnl_usd'] for x in r6):+6.2f} pos {sum(1 for x in r6 if x['pnl_usd']>0)}/{len(r6)}")
    return r


if __name__ == "__main__":
    summary("v2 trail100", {})
    summary("v2 trail150", {"trail": 150})
    summary("v2 trail60", {"trail": 60})
    summary("v2 trail100 chunk200", {"trail": 100, "chunk": 200_000_000, "max_chunks": 5})
    summary("v2 trail100 allin", {"trail": 100, "chunk": 1_000_000_000, "max_chunks": 1})
    summary("v2 trail100 exit_all", {"trail": 100, "exit_all": True})
    summary("v2 trail100 stop80", {"trail": 100, "stop": 80})
    summary("v2 trail100 rot10/110", {"trail": 100, "rot_gain": 10})
    summary("v2 trail150 rot10/110", {"trail": 150, "rot_gain": 10})
    summary("v2 trail120", {"trail": 120})
    summary("v2 trail100 entry0", {"trail": 100, "entry": 0})
    summary("v2 trail100 entry20", {"trail": 100, "entry": 20})
    summary("v2 trail100 keep-10", {"trail": 100, "keep": -10})
    summary("v2 trail100 ema10/40", {"trail": 100, "ema_f": 10, "ema_s": 40})
