#!/usr/bin/env python3
"""Strategy candidates for btc-race-24h-20261201-1800, evaluated with sim.py.

Family: long-only trend rider on 1-minute closes.
  - Score = EMA_fast/EMA_slow divergence (bps) + 0.5 * 30-bar return (bps).
  - Enter by TWAP: CHUNK per bar while score >= entry threshold.
  - Trail out: full exit when close falls TRAIL bps below the peak since entry.
  - Hard stop: exit when position value falls STOP bps below cost.
  - Crash guard: exit when the last CRASH_N bars fell CRASH bps.
  - Rotation: while up >= ROT_GAIN and ROT_EVERY bars since last rotation,
    sell half in chunks; buy back on a 10 bps pullback or after 30 bars.
  - Rest after a full exit; re-enter only when score >= re-entry threshold.
All decisions on bar closes; fills at the next bar's open (sim handles that).
"""
from sim import Sim, BARS, START_CASH

CHUNK = 100_000_000  # $100 per chunk


class Rider:
    def __init__(self, p):
        self.p = p
        self.closes = []
        self.ema_f = None
        self.ema_s = None
        self.peak = 0        # peak close since entry (raw price units)
        self.entry_cost = 0  # cost basis when position opened
        self.chunks_in = 0
        self.rest_until = -1
        self.rot_until = -1  # bars until rotation buy-back deadline
        self.rot_qty = 0     # qty sold in rotation, to buy back
        self.last_rot_bar = -10**9
        self.hold_bars = 0
        self.exited_bar = -10**9

    def ema(self, prev, x, n):
        k = 2.0 / (n + 1)
        return x if prev is None else prev + k * (x - prev)

    def score(self):
        p = self.p
        if self.ema_f is None or self.ema_s is None or len(self.closes) < 31:
            return None
        div = (self.ema_f - self.ema_s) / self.ema_s * 1e4
        r30 = (self.closes[-1] - self.closes[-31]) / self.closes[-31] * 1e4
        return div + 0.5 * r30

    def decide(self, s, i):
        p = self.p
        bar = BARS[i]
        c = bar["c"]
        self.closes.append(c)
        self.ema_f = self.ema(self.ema_f, c, p["ema_f"])
        self.ema_s = self.ema(self.ema_s, c, p["ema_s"])
        if len(self.closes) > 400:
            self.closes.pop(0)
        orders = []
        sc = self.score()
        held_qty = s.qty
        held_val = s.equity(c) - s.cash if held_qty else 0

        # --- exits first (while holding) ---
        if held_qty > 0:
            if c > self.peak:
                self.peak = c
            self.hold_bars += 1
            # trailing stop: close TRAIL bps below peak since entry
            trail_hit = c <= self.peak * (1 - p["trail"] / 1e4)
            # hard stop vs cost
            stop_hit = s.cost > 0 and held_val * 1e4 <= s.cost * (1e4 - p["stop"])
            # crash guard: last CRASH_N bars fell CRASH bps
            crash_hit = False
            if len(self.closes) > p["crash_n"]:
                crash_hit = (c - self.closes[-1 - p["crash_n"]]) / self.closes[-1 - p["crash_n"]] * 1e4 <= -p["crash"]
            if trail_hit or stop_hit or crash_hit:
                # exit in chunks of CHUNK value per bar
                n = max(1, held_val // CHUNK)
                q = held_qty // n
                if q > 0:
                    orders.append(("sell", int(q)))
                    self.exited_bar = i
                    if n <= 1:
                        self.peak = 0
                return orders
            # rotation: up >= ROT_GAIN, ROT_EVERY bars since last rotation
            if (held_val * 1e4 >= s.cost * (1e4 + p["rot_gain"]) and i - self.last_rot_bar >= p["rot_every"]
                    and self.rot_qty == 0 and i - self.exited_bar > 5):
                half = held_qty // 2
                if half > 0:
                    orders.append(("sell", int(half)))
                    self.rot_qty = half
                    self.rot_until = i + p["rot_wait"]
                    self.last_rot_bar = i
                    return orders
        # --- rotation buy-back ---
        if self.rot_qty > 0 and held_qty >= 0:
            pulled_back = self.peak > 0 and c <= self.peak * (1 - p["rot_pullback"] / 1e4)
            timed_out = i >= self.rot_until
            if (pulled_back or timed_out) and sc is not None and sc >= p["rot_rescore"]:
                # buy back roughly the rotated value in one chunk per bar
                spend = min(s.cash, CHUNK * max(1, self.rot_qty * c // 10**13 // CHUNK))
                # simpler: spend up to the rotated value, one chunk at a time
                spend = min(s.cash, max(CHUNK, (self.rot_qty * c) // 10**7))
                if spend >= 100_000_000:
                    orders.append(("buy", int(spend)))
                    self.rot_qty = 0
                    return orders
            if timed_out:
                self.rot_qty = 0  # give up the buy-back
        # --- entries (TWAP) ---
        if held_qty == 0 and self.rot_qty == 0 and i >= self.rest_until and sc is not None:
            if sc >= p["entry"]:
                # buy one chunk per bar until full size
                target = min(s.cash, p["max_chunks"] * CHUNK)
                if target >= CHUNK and s.cash >= CHUNK:
                    spend = min(CHUNK, s.cash)
                    orders.append(("buy", int(spend)))
                    if self.peak == 0:
                        self.peak = c
                    return orders
        # after a full exit, rest REST bars before re-entering
        if held_qty == 0 and self.peak == 0 and i - self.exited_bar < p["rest"] and self.exited_bar >= 0:
            self.rest_until = self.exited_bar + p["rest"]
        if held_qty > 0 and self.peak == 0:
            self.peak = c
        return orders


DEFAULT = dict(ema_f=5, ema_s=20, entry=10, trail=60, stop=120, crash=50, crash_n=5,
               rot_gain=10, rot_every=110, rot_wait=30, rot_pullback=10, rot_rescore=-10,
               rest=10, max_chunks=10)


def run(p=None, bars=None, start=0, end=None):
    p = {**DEFAULT, **(p or {})}
    r = Rider(p)
    sim = Sim(bars)
    res = sim.run(r.decide, start=start, end=end)
    res["trades_ex_flatten"] = res["trades"] - (1 if res["trades"] > 0 else 0)
    return res


def rolling(p=None, hours=12, step=2):
    """Run on rolling windows of `hours` hours, starting every `step` hours."""
    n = hours * 60
    out = []
    for st in range(0, 1440 - n + 1, step * 60):
        out.append(run(p, start=st, end=st + n))
    return out


if __name__ == "__main__":
    import sys
    print("DEFAULT full dev:", run())
    print("\nRolling 12h (step 2h):")
    for k, r in enumerate(rolling()):
        print(f"  start {k*2:02d}h: pnl ${r['pnl_usd']:+7.2f} trades {r['trades_ex_flatten']:3d} maxDD {r['max_dd']:.3f}")
    print("\nRolling 6h (step 2h):")
    for k, r in enumerate(rolling(hours=6)):
        print(f"  start {k*2:02d}h: pnl ${r['pnl_usd']:+7.2f} trades {r['trades_ex_flatten']:3d} maxDD {r['max_dd']:.3f}")
