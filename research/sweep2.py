#!/usr/bin/env python3
"""Sweep 2: trail x entry x exit_score (+ crash), with reversed-window stress."""
import itertools
from sim import BARS
from strat2 import DEFAULT
from sweep import evaluate, score, REV_BARS

if __name__ == "__main__":
    base = dict(DEFAULT)
    results = []
    for trail, entry, ex, crash in itertools.product(
            [50, 80, 100], [10, 20, 30], [-10**9, -5, -15], [50]):
        p = {**base, "trail": trail, "entry": entry, "exit_score": ex, "crash": crash}
        e = evaluate(p)
        results.append((score(e), trail, entry, ex, e))
    results.sort(key=lambda x: -x[0])
    print(f"{'score':>7} {'trail':>5} {'entry':>5} {'exitsc':>6} | dev  tr  dd | r12mean r12min | r6mean r6min | rev")
    for sc, trail, entry, ex, e in results:
        print(f"{sc:7.2f} {trail:5d} {entry:5d} {str(ex):>6} | "
              f"${e['dev']:+6.2f} {e['dev_tr']:3d} {e['dev_dd']:.3f} | "
              f"${e['r12_mean']:+6.2f} ${e['r12_min']:+6.2f} | ${e['r6_mean']:+6.2f} ${e['r6_min']:+6.2f} | ${e['rev']:+6.2f}")
