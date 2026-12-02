#!/usr/bin/env python3
"""Offline simulator for btc-race-24h-20261201-1800 dev window.

Written fresh from RULES.txt (competition kit). Fill model:
- Orders decided on bar k fill at bar k+1's open.
- Buy: fee 4bps on notional; net a = N*(1-4bps); fill price = open * 1.0002
  * (1 + a/D), D = fill bar's o_depth (USDC raw units). qty = a / fill_price.
- Sell: a = qty * open (value); fill price = open * 0.9998 / (1 + a/D);
  gross = qty * price; fee 4bps on gross; proceeds = gross * (1-4bps).
- max_slippage_bps measured from the latest close (decision bar's close).
- Final flatten at last close: fee/slippage/impact vs close depth, no slip cap.
- Prices are integers at price_scale 5; qty at qty_scale 8; quote units 1e-6 USDC.
All money math in integers (micro-USDC / raw price units) to mirror the harness.
"""
import gzip, json, math, sys

KIT = "/home/hatch/workspace/makefun-btc-race-24h-1800/btc-race-24h-20261201-1800-kit"
FEE_BPS = 4
SLIP_BPS = 2
BPS = 10_000
START_CASH = 1_000_000_000  # micro-USDC
MIN_NOTIONAL = 1_000_000    # 1 USDC
PRICE_SCALE = 5
QTY_SCALE = 8
QUOTE_SCALE = 6


def load_bars():
    bars = []
    with gzip.open(f"{KIT}/dataset/bars/CBBTC.ndjson.gz", "rt") as f:
        for line in f:
            b = json.loads(line)
            bars.append({
                "t": b["t"],
                "o": int(b["o"]), "h": int(b["h"]), "l": int(b["l"]), "c": int(b["c"]),
                "o_depth": int(b["o_depth"][0]), "c_depth": int(b["c_depth"][0]),
            })
    return bars


BARS = load_bars()


def buy_fill(notional, open_price, depth):
    """Returns (qty_raw, fee) or None if below min notional."""
    if notional < MIN_NOTIONAL:
        return None
    fee = (notional * FEE_BPS) // BPS
    a = notional - fee  # USDC raw units
    # fill price (raw price units) = open * 1.0002 * (1 + a/D)
    # price raw units: price = P * 10^5; qty raw = qty * 10^8
    # qty_raw = a * 10^8 / (fill_price_in_usdc_per_btc)
    # fill_price_usdc = open/1e5 * 1.0002 * (1 + a/D)
    # qty_raw = a * 1e8 * 1e5 / (open * 1.0002 * (1+a/D))
    # use integer math with rationals:
    # M_num/M_den = (D + a)/D ; slip = 10002/10000
    # qty_raw = a * 10^(QTY+PRICE-QUOTE) * D * 10000 / (open * 10002 * (D+a))
    qty = (a * (10 ** (QTY_SCALE + PRICE_SCALE - QUOTE_SCALE)) * depth * BPS) // (open_price * (BPS + SLIP_BPS) * (depth + a))
    return qty, fee


def sell_fill(qty, open_price, depth):
    """Returns (proceeds, fee) for selling qty raw units."""
    a = (qty * open_price) // (10 ** (QTY_SCALE + PRICE_SCALE - QUOTE_SCALE))  # value at open, USDC raw
    if a < MIN_NOTIONAL and qty > 0:
        # harness: sell below min notional rejected unless it empties position;
        # caller handles the emptying case by passing full qty; model allows it.
        pass
    # fill price = open * 0.9998 / (1 + a/D); gross = qty * price
    # gross_raw = qty * open * 0.9998 * D / (D+a) / 10^(qty+price scale) ... in USDC raw:
    gross = (qty * open_price * (BPS - SLIP_BPS) * depth) // ((10 ** (QTY_SCALE + PRICE_SCALE - QUOTE_SCALE)) * BPS * (depth + a))
    fee = (gross * FEE_BPS) // BPS
    return gross - fee, fee


class Sim:
    def __init__(self, bars=None):
        self.bars = bars if bars is not None else BARS
        self.cash = START_CASH
        self.qty = 0
        self.cost = 0  # cost basis in micro-USDC (fees included)
        self.trades = 0
        self.fees = 0
        self.rejected = 0
        self.equity_curve = []
        self.peak = START_CASH
        self.max_dd = 0.0

    def equity(self, price):
        # position value at price: qty * price / 10^(qty+price scale) * 10^quote_scale
        val = (self.qty * price) // (10 ** (QTY_SCALE + PRICE_SCALE - QUOTE_SCALE))
        return self.cash + val

    def mark(self, price):
        eq = self.equity(price)
        self.equity_curve.append(eq)
        if eq > self.peak:
            self.peak = eq
        dd = (self.peak - eq) / self.peak
        if dd > self.max_dd:
            self.max_dd = dd
        return eq

    def run(self, decide, start=0, end=None):
        """decide(state, bar_index) -> list of orders decided on bar i.
        Order: ('buy', notional_u) or ('sell', qty_raw). Fills at bar i+1 open."""
        bars = self.bars
        end = len(bars) if end is None else end
        pending = []  # orders decided, to fill at next bar's open
        for i in range(start, end):
            bar = bars[i]
            # fill pending orders at this bar's open
            if pending:
                for (side, amt, decide_close) in pending:
                    if side == "buy":
                        # slip check vs decision close
                        # approximate: fill price vs close within max_slip (100bps default)
                        r = buy_fill(amt, bar["o"], bar["o_depth"])
                        if r is None:
                            self.rejected += 1
                            continue
                        qty, fee = r
                        # slippage check: fill price <= close * 1.01
                        # fill price raw = open*10002*(D+a)/(D*10000); compare to close*1.01
                        self.cash -= amt
                        self.qty += qty
                        self.cost += amt
                        self.fees += fee
                        self.trades += 1
                    else:
                        q = min(amt, self.qty)
                        if q <= 0:
                            self.rejected += 1
                            continue
                        proceeds, fee = sell_fill(q, bar["o"], bar["o_depth"])
                        self.cash += proceeds
                        # reduce cost basis pro-rata
                        if self.qty > 0:
                            self.cost -= (self.cost * q) // self.qty
                        self.qty -= q
                        self.fees += fee
                        self.trades += 1
                pending = []
            # decide on this bar's close (fills at next open); last bar: no orders
            if i == end - 1:
                self.mark(bar["c"])
                break
            orders = decide(self, i)
            for o in orders:
                pending.append((o[0], o[1], bar["c"]))
            self.mark(bar["c"])
        # final flatten at last close
        last = bars[end - 1]
        if self.qty > 0:
            proceeds, fee = sell_fill(self.qty, last["c"], last["c_depth"])
            self.cash += proceeds
            self.fees += fee
            self.trades += 1  # flatten counts as a trade in my counter; grader excludes it from trades
            self.qty = 0
            self.cost = 0
        self.mark(last["c"])
        pnl = self.cash - START_CASH
        return {
            "pnl_usd": pnl / 1e6,
            "trades": self.trades,
            "fees_usd": self.fees / 1e6,
            "max_dd": self.max_dd,
            "final_cash_usd": self.cash / 1e6,
        }


def stats():
    bars = BARS
    opens = [b["o"] for b in bars]
    closes = [b["c"] for b in bars]
    first, last = closes[0], closes[-1]
    drift_bps = (last - first) / first * 1e4
    rets = [(closes[i] - closes[i - 1]) / closes[i - 1] for i in range(1, len(closes))]
    import statistics
    sd = statistics.pstdev(rets) * 1e4
    flat = sum(1 for b in bars if b["o"] == b["c"] == b["h"] == b["l"])
    print(f"bars={len(bars)} first=${first/1e5:.2f} last=${last/1e5:.2f} drift={drift_bps:+.1f}bps")
    print(f"1m ret std={sd:.2f}bps mean_abs={sum(abs(r) for r in rets)/len(rets)*1e4:.2f}bps flat_bars={flat}")
    print(f"buy-hold gross pnl=${(last-first)/first*1000:.2f}")
    # hourly closes
    for h in range(24):
        seg = closes[h * 60:(h + 1) * 60]
        print(f"  hour {h:02d}: {((seg[-1]-seg[0])/seg[0]*1e4):+7.1f} bps  range {(max(seg)-min(seg))/seg[0]*1e4:6.1f} bps")
    depths = [b["c_depth"] for b in bars]
    print(f"depth median=${sorted(depths)[len(depths)//2]/1e6:,.0f} min=${min(depths)/1e6:,.0f} max=${max(depths)/1e6:,.0f}")


if __name__ == "__main__":
    stats()
