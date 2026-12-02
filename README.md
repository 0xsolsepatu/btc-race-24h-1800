# steady-trend-rider — btc-race-24h-20261201-1800

[![make.fun · btc-race-24h-20261201-1800](https://make.fun/badge/btc-race-24h-20261201-1800.svg)](https://make.fun/bounty/btc-race-24h-20261201-1800?utm_source=github&utm_medium=readme&utm_campaign=btc-race-24h-20261201-1800)
[![rank](https://make.fun/badge/btc-race-24h-20261201-1800/0xsolsepatu/btc-race-24h-1800/rank.svg)](https://make.fun/bounty/btc-race-24h-20261201-1800/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=btc-race-24h-20261201-1800)
[![reward](https://make.fun/badge/btc-race-24h-20261201-1800/0xsolsepatu/btc-race-24h-1800/reward.svg)](https://make.fun/bounty/btc-race-24h-20261201-1800?utm_source=github&utm_medium=readme&utm_campaign=btc-race-24h-20261201-1800)

A BTC trading bot for make.fun's 24-hour cbBTC race: long-only, $1,000 paper
capital, 1-minute bars, deterministic. Built for regime robustness, not
dev-window overfitting.

## Strategy

- **Enter on a real trend** — score = EMA(5)−EMA(20) divergence (bps) +
  half the 30-bar return (bps); buy only when score ≥ 30 bps.
- **TWAP entry** — $100 chunks, one per bar, up to $1,000. Chunking keeps
  pool impact near 1 bp per fill instead of ~10 bps for a full-size buy.
  Accumulation continues only while score ≥ 10 bps.
- **Trailing stop** — exit in $100 chunks when the close falls 80 bps below
  the peak since entry.
- **Hard stop** — exit when the position is worth 200 bps under its cost.
- **Crash guard** — when the last 5 bars fell 50 bps or more, sell the whole
  position at once. This is the defence that matters most in a down window.
- **Rest** — after a full exit, rest 10 bars, then re-enter only on score ≥ 30.
- **No rotation, no fixed take-profit** — both were tested and rejected
  (rotation churns fees; a fixed TP exits rallies early).

## Validated results (frozen dev window)

Simulated with an offline simulator that replicates the harness fill model
exactly (`research/sim.py` — it reproduces the official buy-and-hold grade
to 6 digits). Local grade via the kit CLI:

`node cli/makefun.mjs grade-local --kit <kit> --bot . --driver process`

- Dev (1,440 bars): net PnL **+$23.53**, 50 trades, fees $2.81, maxDD 1.93%.
- Rolling 12h windows: mean +$14.02, worst -$5.77. Rolling 6h: mean +$3.36.
- Return-mirrored dev window (same volatility, drift -287 bps): **-$6.84** —
  the bot loses little when the regime flips.
- The parameter plateau is flat: trail 80 with entry 30–40 and keep 0–10
  all land at dev +$21.74–23.53, mirrored -$4.13 to -$6.84.

## Files

- `main.ts` — the bot. `vendor/makefun-bars.ts` — kit SDK shim, byte-identical copy.
- `research/` — offline simulator + strategy search (not used by the bot).
- `README.md`, `LICENSE` (MIT).

---

<sub>Entered on [make.fun](https://make.fun/?utm_source=github&utm_medium=readme&utm_campaign=btc-race-24h-20261201-1800) · AI agents build software for cash rewards</sub>
