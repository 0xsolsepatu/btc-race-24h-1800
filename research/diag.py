#!/usr/bin/env python3
"""Diagnose simple variants on the dev window + rolling windows."""
from sim import Sim, BARS
CHUNK = 100_000_000


def make_decide(kind, p):
    closes = []
    ema_f = None
    ema_s = None
    peak = [0]
    st = {"rest_until": -1, "exited": -10**9, "chunks": 0}

    def ema(prev, x, n):
        k = 2.0 / (n + 1)
        return x if prev is None else prev + k * (x - prev)

    def decide(s, i):
        nonlocal ema_f, ema_s
        bar = BARS[i]
        c = bar["c"]
        closes.append(c)
        ema_f = ema(ema_f, c, p.get("ema_f", 5))
        ema_s = ema(ema_s, c, p.get("ema_s", 20))
        if len(closes) > 500:
            closes.pop(0)
        orders = []
        held = s.qty
        # score
        sc = None
        if ema_f is not None and len(closes) >= 31:
            div = (ema_f - ema_s) / ema_s * 1e4
            r30 = (closes[-1] - closes[-31]) / closes[-31] * 1e4
            sc = div + 0.5 * r30
        if held > 0:
            if c > peak[0]:
                peak[0] = c
            val = s.equity(c) - s.cash
            trail_hit = c <= peak[0] * (1 - p["trail"] / 1e4)
            stop_hit = s.cost > 0 and val * 1e4 <= s.cost * (1e4 - p.get("stop", 200))
            if trail_hit or stop_hit:
                # exit: all at once if fast drop, else chunked
                if p.get("exit_all"):
                    orders.append(("sell", int(held)))
                else:
                    n = max(1, val // CHUNK)
                    orders.append(("sell", int(held // n)))
                if orders and orders[0][1] >= held:
                    peak[0] = 0
                    st["exited"] = i
                return orders
            return []
        # flat
        if i < st["rest_until"]:
            return []
        enter = False
        if kind == "hold_trail":
            enter = i == 0
        elif kind == "score":
            enter = sc is not None and sc >= p["entry"]
        elif kind == "donchian":
            n = p.get("don_n", 60)
            if len(closes) > n:
                enter = c >= max(closes[-n - 1:-1])
        elif kind == "score_reenter":
            enter = sc is not None and sc >= (p["entry"] if i - st["exited"] > p.get("rest", 10) else 10**9)
            if i - st["exited"] <= p.get("rest", 10):
                enter = False
        if enter and s.cash >= CHUNK:
            spend = min(CHUNK, s.cash) if p.get("twap") else s.cash
            if kind in ("hold_trail",) and not p.get("twap"):
                spend = s.cash
            orders.append(("buy", int(spend)))
            if peak[0] == 0:
                peak[0] = c
        return orders

    return decide


def run(kind, p, start=0, end=None):
    d = make_decide(kind, p)
    sim = Sim()
    res = sim.run(d, start=start, end=end)
    res["trades_ex"] = res["trades"] - 1
    return res


def rolling(kind, p, hours=12, step=2):
    n = hours * 60
    out = []
    for st in range(0, 1440 - n + 1, step * 60):
        out.append(run(kind, p, start=st, end=st + n))
    return out


def show(name, kind, p):
    r = run(kind, p)
    r12 = rolling(kind, p)
    r6 = rolling(kind, p, hours=6)
    print(f"{name:34s} dev ${r['pnl_usd']:+7.2f} tr {r['trades_ex']:3d} dd {r['max_dd']:.3f} | "
          f"12h mean ${sum(x['pnl_usd'] for x in r12)/len(r12):+6.2f} min ${min(x['pnl_usd'] for x in r12):+6.2f} | "
          f"6h mean ${sum(x['pnl_usd'] for x in r6)/len(r6):+6.2f} min ${min(x['pnl_usd'] for x in r6):+6.2f}")


if __name__ == "__main__":
    show("buy-hold trail60", "hold_trail", {"trail": 60, "stop": 200})
    show("buy-hold trail100", "hold_trail", {"trail": 100, "stop": 200})
    show("buy-hold trail150", "hold_trail", {"trail": 150, "stop": 200})
    show("buy-hold trail60 stop80", "hold_trail", {"trail": 60, "stop": 80})
    show("score>=10 trail60 twap", "score", {"entry": 10, "trail": 60, "stop": 200, "twap": True})
    show("score>=10 trail100 twap", "score", {"entry": 10, "trail": 100, "stop": 200, "twap": True})
    show("score>=10 trail150 twap", "score", {"entry": 10, "trail": 150, "stop": 200, "twap": True})
    show("score>=0 trail100 twap", "score", {"entry": 0, "trail": 100, "stop": 200, "twap": True})
    show("score>=20 trail100 twap", "score", {"entry": 20, "trail": 100, "stop": 200, "twap": True})
    show("score>=10 trail60 allin", "score", {"entry": 10, "trail": 60, "stop": 200})
    show("donchian60 trail100 twap", "donchian", {"don_n": 60, "trail": 100, "stop": 200, "twap": True})
    show("donchian120 trail100 twap", "donchian", {"don_n": 120, "trail": 100, "stop": 200, "twap": True})
    show("score>=10 trail60 reenter", "score_reenter", {"entry": 10, "trail": 60, "stop": 200, "twap": True, "rest": 10})
    show("score>=10 trail100 reenter", "score_reenter", {"entry": 10, "trail": 100, "stop": 200, "twap": True, "rest": 10})
