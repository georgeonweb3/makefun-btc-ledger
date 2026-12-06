"""Backtest runner + seeded synthetic regime generator for BTC Ledger.

Synthetic regimes (seeded, reproducible offline):
- trending: BTC drifts up; ETH/SOL outperform BTC in BTC terms.
- choppy:   mean-reverting noise, no drift — the whipsaw stress test.
- crash:    sharp sustained drawdown with occasional gap moves.

Baseline: hold 1.000 BTC throughout = exactly 1.000 BTC final, 0 drawdown
in BTC terms. The strategy must beat or match it in chop/crash by staying
defensive, and should beat it in the trending regime.
"""

import csv
import math
import random

from strategy import ASSETS, run_strategy, max_drawdown

START_PRICES = {"BTC": 100000.0, "ETH": 3500.0, "SOL": 180.0}
DAYS = 240


def _series(rng, start, drift, vol, days, mean_revert=0.0, gap_prob=0.0, gap_size=0.0):
    px = start
    out = [px]
    anchor = math.log(start)
    for _ in range(days - 1):
        shock = rng.gauss(0.0, vol)
        if gap_prob and rng.random() < gap_prob:
            shock += rng.choice([-1.0, 1.0]) * gap_size
        log_px = math.log(px)
        log_px += drift + shock + mean_revert * (anchor - log_px)
        px = math.exp(log_px)
        out.append(px)
    return out


def generate_regime(name, seed=42, days=DAYS):
    """Return {asset: [closes]} for one seeded regime."""
    offsets = {"trending": 101, "choppy": 202, "crash": 303}
    rng = random.Random(seed + offsets[name])
    if name == "trending":
        return {
            "BTC": _series(rng, START_PRICES["BTC"], 0.0012, 0.018, days),
            "ETH": _series(rng, START_PRICES["ETH"], 0.0028, 0.024, days),
            "SOL": _series(rng, START_PRICES["SOL"], 0.0036, 0.032, days),
        }
    if name == "choppy":
        return {
            "BTC": _series(rng, START_PRICES["BTC"], 0.0, 0.016, days, mean_revert=0.08),
            "ETH": _series(rng, START_PRICES["ETH"], 0.0, 0.022, days, mean_revert=0.08),
            "SOL": _series(rng, START_PRICES["SOL"], 0.0, 0.030, days, mean_revert=0.08),
        }
    if name == "crash":
        return {
            "BTC": _series(rng, START_PRICES["BTC"], -0.004, 0.028, days, gap_prob=0.03, gap_size=0.06),
            "ETH": _series(rng, START_PRICES["ETH"], -0.007, 0.036, days, gap_prob=0.03, gap_size=0.08),
            "SOL": _series(rng, START_PRICES["SOL"], -0.009, 0.045, days, gap_prob=0.04, gap_size=0.10),
        }
    raise ValueError(f"unknown regime: {name}")


def load_csv(path):
    """Load candles from CSV: timestamp,asset,open,high,low,close."""
    by_asset = {a: [] for a in ASSETS}
    with open(path, newline="") as fh:
        for row in csv.DictReader(fh):
            asset = row["asset"].strip().upper()
            if asset in by_asset:
                by_asset[asset].append(float(row["close"]))
    lengths = {len(v) for v in by_asset.values()}
    if len(lengths) != 1 or 0 in lengths:
        raise ValueError("CSV assets must have equal, non-zero candle counts")
    return by_asset


def backtest(candles, fee_rate=None):
    """Run strategy over candles; return a metrics dict."""
    kwargs = {} if fee_rate is None else {"fee_rate": fee_rate}
    ledger, equity, log = run_strategy(candles, **kwargs)
    trades = ledger.trades
    return {
        "final_btc": round(ledger.btc, 6),
        "baseline_btc": 1.0,
        "excess_btc": round(ledger.btc - 1.0, 6),
        "max_drawdown": round(max_drawdown(equity), 6),
        "trades": trades,
        "win_rate": round(ledger.wins / trades, 4) if trades else 0.0,
        "fees_paid_btc": round(ledger.fees_paid, 6),
        "trade_log": log,
    }


def run_suite(seed=42):
    """Seeded suite: three regimes at standard fees + chop at 3x fees."""
    results = {}
    for regime in ("trending", "choppy", "crash"):
        results[regime] = backtest(generate_regime(regime, seed=seed))
    results["choppy_3x_fees"] = backtest(
        generate_regime("choppy", seed=seed), fee_rate=0.003
    )
    return results


if __name__ == "__main__":
    for name, m in run_suite().items():
        print(
            f"{name:16s} final={m['final_btc']:.4f} BTC "
            f"(excess {m['excess_btc']:+.4f}) dd={m['max_drawdown']:.2%} "
            f"trades={m['trades']} win={m['win_rate']:.0%} "
            f"fees={m['fees_paid_btc']:.4f}"
        )
