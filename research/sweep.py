#!/usr/bin/env python3
"""Robustness sweep for Rider v2: full dev + rolling windows + reversed window."""
import math
from sim import Sim, BARS
from strat2 import Rider, DEFAULT


def reverse_bars(bars):
    """Synthetic down-trending window: negate log returns, same vol structure."""
    out = [dict(bars[0])]
    logp = math.log(bars[0]["c"])
    for i in range(1, len(bars)):
        r = math.log(bars[i]["c"] / bars[i - 1]["c"])
        logp -= r
        price = round(math.exp(logp))
        b = dict(bars[i])
        # scale o/h/l/c by the same factor as c
        f = price / bars[i]["c"]
        for k in ("o", "h", "l", "c"):
            b[k] = max(1, round(bars[i][k] * f))
        out.append(b)
    return out


REV_BARS = reverse_bars(BARS)


def run_on(p, bars, start=0, end=None):
    r = Rider(p, bars)
    sim = Sim(bars)
    res = sim.run(r.decide, start=start, end=end)
    res["trades_ex"] = res["trades"] - (1 if res["trades"] else 0)
    return res


def evaluate(p):
    dev = run_on(p, BARS)
    r12 = [run_on(p, BARS, st, st + 720) for st in range(0, 721, 120)]
    r6 = [run_on(p, BARS, st, st + 360) for st in range(0, 1081, 120)]
    rev = run_on(p, REV_BARS)
    return {
        "dev": dev["pnl_usd"], "dev_tr": dev["trades_ex"], "dev_dd": dev["max_dd"],
        "r12_mean": sum(x["pnl_usd"] for x in r12) / len(r12),
        "r12_min": min(x["pnl_usd"] for x in r12),
        "r12_pos": sum(1 for x in r12 if x["pnl_usd"] > 0),
        "r6_mean": sum(x["pnl_usd"] for x in r6) / len(r6),
        "r6_min": min(x["pnl_usd"] for x in r6),
        "r6_pos": sum(1 for x in r6 if x["pnl_usd"] > 0),
        "rev": rev["pnl_usd"], "rev_tr": rev["trades_ex"], "rev_dd": rev["max_dd"],
    }


def score(e):
    """Robustness score: reward dev + rolling means, penalize worst cases and rev loss."""
    return (e["dev"] + e["r12_mean"] + e["r6_mean"]
            + 0.5 * e["r12_min"] + 0.5 * e["r6_min"]
            + 0.5 * e["rev"] - 20 * e["dev_dd"])


if __name__ == "__main__":
    import itertools
    base = dict(DEFAULT)
    results = []
    for trail, entry, ema, exit_all, chunk, mc in itertools.product(
            [80, 100, 120], [10, 20], [(5, 20), (10, 40)], [False, True],
            [100_000_000], [10]):
        p = {**base, "trail": trail, "entry": entry, "ema_f": ema[0], "ema_s": ema[1],
             "exit_all": exit_all, "chunk": chunk, "max_chunks": mc}
        e = evaluate(p)
        results.append((score(e), trail, entry, ema, exit_all, e))
    results.sort(key=lambda x: -x[0])
    print(f"{'score':>7} {'trail':>5} {'entry':>5} {'ema':>9} {'exitall':>7} | dev  tr  dd | r12mean r12min | r6mean r6min | rev")
    for sc, trail, entry, ema, ea, e in results[:15]:
        print(f"{sc:7.2f} {trail:5d} {entry:5d} {str(ema):>9} {str(ea):>7} | "
              f"${e['dev']:+6.2f} {e['dev_tr']:3d} {e['dev_dd']:.3f} | "
              f"${e['r12_mean']:+6.2f} ${e['r12_min']:+6.2f} | ${e['r6_mean']:+6.2f} ${e['r6_min']:+6.2f} | ${e['rev']:+6.2f}")
