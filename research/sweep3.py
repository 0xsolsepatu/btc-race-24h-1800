#!/usr/bin/env python3
"""Sweep 3: fine grid around the winner (trail 80, entry 30)."""
import itertools
from strat2 import DEFAULT
from sweep import evaluate, score

if __name__ == "__main__":
    base = dict(DEFAULT)
    results = []
    for trail, entry, keep, rest, mc, chunk in itertools.product(
            [70, 80, 90], [25, 30, 35, 40], [0, 10], [10, 20], [10], [100_000_000]):
        p = {**base, "trail": trail, "entry": entry, "keep": keep, "rest": rest,
             "max_chunks": mc, "chunk": chunk}
        e = evaluate(p)
        results.append((score(e), trail, entry, keep, rest, e))
    results.sort(key=lambda x: -x[0])
    print(f"{'score':>7} {'trail':>5} {'entry':>5} {'keep':>4} {'rest':>4} | dev  tr  dd | r12mean r12min | r6mean r6min | rev")
    for sc, trail, entry, keep, rest, e in results[:12]:
        print(f"{sc:7.2f} {trail:5d} {entry:5d} {keep:4d} {rest:4d} | "
              f"${e['dev']:+6.2f} {e['dev_tr']:3d} {e['dev_dd']:.3f} | "
              f"${e['r12_mean']:+6.2f} ${e['r12_min']:+6.2f} | ${e['r6_mean']:+6.2f} ${e['r6_min']:+6.2f} | ${e['rev']:+6.2f}")
    print("...worst 3:")
    for sc, trail, entry, keep, rest, e in results[-3:]:
        print(f"{sc:7.2f} {trail:5d} {entry:5d} {keep:4d} {rest:4d} | "
              f"${e['dev']:+6.2f} {e['dev_tr']:3d} {e['dev_dd']:.3f} | "
              f"${e['r12_mean']:+6.2f} ${e['r12_min']:+6.2f} | ${e['r6_mean']:+6.2f} ${e['r6_min']:+6.2f} | ${e['rev']:+6.2f}")
