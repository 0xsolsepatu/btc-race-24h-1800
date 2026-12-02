#!/usr/bin/env python3
"""Proper trade trace: mirrors Sim.run exactly, logs every decision + fill."""
from sim import Sim, BARS, buy_fill, sell_fill, START_CASH


def trace(decide, start=0, end=None):
    bars = BARS
    end = len(bars) if end is None else end
    s = Sim(bars)
    pending = []
    for i in range(start, end):
        bar = bars[i]
        if pending:
            for (side, amt) in pending:
                if side == "buy":
                    r = buy_fill(amt, bar["o"], bar["o_depth"])
                    if r is None:
                        print(f"bar {i:4d} REJECT buy {amt/1e6:.0f}")
                        continue
                    qty, fee = r
                    s.cash -= amt; s.qty += qty; s.cost += amt; s.fees += fee; s.trades += 1
                    print(f"bar {i:4d} FILL buy  ${amt/1e6:6.2f} @ ${bar['o']/1e5:9.2f} qty={qty/1e8:.5f} cash=${s.cash/1e6:8.2f} pos=${(s.qty*bar['c'])//10**7/1e6:8.2f}")
                else:
                    q = min(amt, s.qty)
                    if q <= 0:
                        print(f"bar {i:4d} REJECT sell")
                        continue
                    proceeds, fee = sell_fill(q, bar["o"], bar["o_depth"])
                    s.cash += proceeds
                    if s.qty > 0:
                        s.cost -= (s.cost * q) // s.qty
                    s.qty -= q; s.fees += fee; s.trades += 1
                    print(f"bar {i:4d} FILL sell qty={q/1e8:.5f} @ ${bar['o']/1e5:9.2f} proc=${proceeds/1e6:8.2f} cash=${s.cash/1e6:8.2f} pos=${(s.qty*bar['c'])//10**7/1e6:8.2f}")
            pending = []
        if i == end - 1:
            s.mark(bar["c"]); break
        orders = decide(s, i)
        for o in orders:
            pending.append((o[0], o[1]))
        s.mark(bar["c"])
    last = bars[end - 1]
    if s.qty > 0:
        proceeds, fee = sell_fill(s.qty, last["c"], last["c_depth"])
        print(f"FLATTEN qty={s.qty/1e8:.5f} @ ${last['c']/1e5:.2f} proc=${proceeds/1e6:.2f}")
        s.cash += proceeds; s.fees += fee; s.trades += 1; s.qty = 0
    s.mark(last["c"])
    print(f"RESULT pnl=${(s.cash-START_CASH)/1e6:+.2f} trades={s.trades} fees=${s.fees/1e6:.2f} maxDD={s.max_dd:.4f}")
    return s


if __name__ == "__main__":
    import diag
    d = diag.make_decide("score", {"entry": 10, "trail": 100, "stop": 200, "twap": True})
    trace(d)
