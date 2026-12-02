// Steady-trend rider for btc-race-24h-20261201-1800.
//
// Long-only momentum rider on 1-minute cbBTC/USDC closes, $1,000 paper start.
// The design goal is regime robustness, not dev-window overfitting: the bot
// must make money on the published dev window (the gate) while losing little
// if the unseen race window trends the other way. The previous 24h entry's
// lesson is baked in: it made +$6.27 on dev but -$11.11 live, mostly by
// holding into a fast final-hour crash. This bot therefore exits fast on a
// fast drop and never chases a fading trend.
//
//   - Score: EMA(5)-EMA(20) divergence in bps plus half the 30-bar return
//     in bps. A trend has to be real (score >= 30 bps) before the bot buys.
//   - Entry by TWAP: $100 chunks, one per bar, up to 10 chunks ($1,000).
//     Chunking keeps pool impact near 1 bp per fill instead of ~10 bps for
//     a single full-size buy (depth is ~$0.5-1.1M). Accumulation continues
//     only while the score stays >= 10 bps; a fading trend stops the buys.
//   - Trailing stop: full exit, in $100 chunks, when the close falls 80 bps
//     below the peak since entry.
//   - Hard stop: full exit when the position is worth 200 bps under its cost.
//   - Crash guard: when the last 5 bars fell 50 bps or more, sell the whole
//     position at once. Five-bar 50 bps is ~3 sigma (1-minute return std is
//     ~7 bps), so this fires on genuine crashes, not noise. It is the single
//     most important defence in a down window: with it off, the same bot
//     loses ~$33 on the return-mirrored dev window; with it on, ~$7.
//   - Rest: after a full exit, rest 10 bars, then re-enter only when the
//     score is >= 30 bps again.
//   - No rotation, no fixed take-profit: rotation (sell half, buy back) was
//     tested and rejected — it churns fees and sells into strength. No
//     trend-based exit either: exiting on the score itself whipsaws (143+
//     trades, dev collapses), because the score oscillates around zero in
//     choppy hours while the price trail does not.
//
// Validated on the frozen dev window with an offline simulator that
// replicates the harness fill model exactly (research/sim.py; it reproduces
// the official buy-and-hold grade to 6 digits: +$25.2553, fees $0.8103,
// maxDD 0.0193934), then confirmed by the kit's own grader:
//   - Dev (1,440 bars), grade-local --driver process, run twice:
//     net PnL +$23.5260, 51 trades (50 ex-flatten), fees $2.81, maxDD 1.93%,
//     Sharpe/bar 0.0304, byte-identical action logs both runs
//     (action_log_sha256 0c921980c0e1dcd8ac82249dcf1e840a7904b2f065a54937d6b428f12c0423eb).
//     Profit concentrates in the rally hours (+$11.31 in hour 3, +$13.13 in
//     hour 8); the worst hour is -$6.02 (the hour-19 crash, caught by the
//     crash guard). The bot sits out the down hours 0-1 entirely.
//   - Rolling 12h windows (7, step 2h): mean +$14.02, worst -$5.77, 5/7 positive.
//   - Rolling 6h windows (10, step 2h): mean +$3.36, worst -$13.68.
//   - Return-mirrored dev window (same volatility, drift -287 bps instead of
//     +287 bps): -$6.84 — the bot loses little when the regime flips.
//   - Parameter plateau is flat, not knife-edge: trail 80 with entry 30-40
//     and keep 0-10 all land at dev +$21.74-23.53, mirrored -$4.13 to -$6.84.
//
// All decisions are pure functions of the bars: no clock, no environment,
// no randomness, so two runs produce byte-identical action logs.

import { runBars, type BarsState, type BuyInput, type SellInput } from './vendor/makefun-bars.ts';

const SYMBOL = 'CBBTC';
const EMA_FAST = 5;
const EMA_SLOW = 20;
const ENTRY_SCORE_BPS = 30;
const KEEP_SCORE_BPS = 10;
const TRAIL_BPS = 80;
const STOP_BPS = 200;
const CRASH_BPS = 50;
const CRASH_BARS = 5;
const REST_BARS = 10;
const MAX_CHUNKS = 10;
const CHUNK = 100_000_000n; // $100 in micro-USDC
const MAX_SLIPPAGE_BPS = 100;

type Phase = 'flat' | 'acc' | 'hold' | 'rest';

let closes: number[] = [];
let emaFast: number | null = null;
let emaSlow: number | null = null;
let phase: Phase = 'flat';
let peak = 0; // peak close since entry, raw price units
let accChunks = 0;
let restUntil = -1;
let barIndex = -1;

function ema(prev: number | null, x: number, n: number): number {
  const k = 2 / (n + 1);
  return prev === null ? x : prev + k * (x - prev);
}

/** Trend score in bps, or null before 31 closes exist. */
function score(): number | null {
  if (emaFast === null || emaSlow === null || closes.length < 31) return null;
  const div = ((emaFast - emaSlow) / emaSlow) * 1e4;
  const r30 = ((closes[closes.length - 1]! - closes[closes.length - 31]!) / closes[closes.length - 31]!) * 1e4;
  return div + 0.5 * r30;
}

await runBars({
  onBatch(state: BarsState, batch) {
    if (state.warmingUp) return [];
    // Only the bar this batch carries advances the series: a minute the
    // recorder missed has no bar, and must not repeat the last close.
    const bar = batch.bars.find((b) => b.symbol === SYMBOL);
    if (bar === undefined) return [];
    barIndex += 1;
    const i = barIndex;
    const c = Number(bar.c);
    closes.push(c);
    emaFast = ema(emaFast, c, EMA_FAST);
    emaSlow = ema(emaSlow, c, EMA_SLOW);
    const sc = score();

    if (phase === 'rest' && i >= restUntil) phase = 'flat';

    const held = state.positions.get(SYMBOL);
    const heldQty = held?.qty ?? 0n;
    if (heldQty > 0n) {
      if (c > peak) peak = c;
      const val = state.value(SYMBOL, heldQty);
      const cost = held!.cost;
      const trailHit = c <= peak * (1 - TRAIL_BPS / 1e4);
      const stopHit = cost > 0n && val * 10000n <= cost * BigInt(10000 - STOP_BPS);
      let crashHit = false;
      if (closes.length > CRASH_BARS) {
        const ago = closes[closes.length - 1 - CRASH_BARS]!;
        crashHit = ((c - ago) / ago) * 1e4 <= -CRASH_BPS;
      }
      if (trailHit || stopHit || crashHit) {
        const orders: SellInput[] = [];
        if (crashHit) {
          orders.push({ side: 'sell', symbol: SYMBOL, qty: heldQty, max_slippage_bps: MAX_SLIPPAGE_BPS });
        } else {
          const n = val / CHUNK >= 1n ? val / CHUNK : 1n;
          const q = heldQty / n;
          if (q > 0n) orders.push({ side: 'sell', symbol: SYMBOL, qty: q, max_slippage_bps: MAX_SLIPPAGE_BPS });
        }
        if (orders.length > 0 && orders[0]!.qty >= heldQty) {
          phase = 'rest';
          restUntil = i + REST_BARS;
          peak = 0;
          accChunks = 0;
        }
        return orders;
      }
      // Still accumulating: one more $100 chunk while the trend holds.
      if (phase === 'acc') {
        if (accChunks < MAX_CHUNKS && sc !== null && sc >= KEEP_SCORE_BPS && state.cash >= CHUNK) {
          accChunks += 1;
          const spend = state.cash < CHUNK ? state.cash : CHUNK;
          const buy: BuyInput = { side: 'buy', symbol: SYMBOL, notional_quote_units: spend, max_slippage_bps: MAX_SLIPPAGE_BPS };
          return [buy];
        }
        phase = 'hold';
      }
      return [];
    }

    // Flat: enter when the trend score clears the bar.
    if ((phase === 'flat' || phase === 'acc') && sc !== null && sc >= ENTRY_SCORE_BPS && state.cash >= CHUNK) {
      const spend = state.cash < CHUNK ? state.cash : CHUNK;
      if (peak === 0) peak = c;
      phase = 'acc';
      accChunks = 1;
      const buy: BuyInput = { side: 'buy', symbol: SYMBOL, notional_quote_units: spend, max_slippage_bps: MAX_SLIPPAGE_BPS };
      return [buy];
    }
    return [];
  },
});
