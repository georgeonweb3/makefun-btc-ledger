"""BTC Ledger entry point.

Runs the seeded backtest suite (trending / choppy / crash / chop at 3x fees)
and writes results to $MAKEFUN_OUTPUT_DIR (fallback /output):
- entry.txt    headline metrics, human-readable
- results.json full metrics per regime (trade logs excluded)

Deterministic: same output every run. No live trading, no real funds.
"""

import json
import os

from backtest import run_suite


def render(results):
    lines = [
        "BTC Ledger: Trade 3 Assets, Keep the Most BTC",
        "Strategy: EMA trend filter + volatility-scaled sizing + hard stop,",
        "fee-aware entries, BTC numeraire. Baseline: hold 1.000 BTC.",
        "",
    ]
    for name in ("trending", "choppy", "crash", "choppy_3x_fees"):
        m = results[name]
        verdict = "BEATS" if m["final_btc"] > 1.0 else (
            "MATCHES" if m["final_btc"] == 1.0 else "TRAILS"
        )
        lines.append(
            f"{name:16s} final {m['final_btc']:.4f} BTC "
            f"({m['excess_btc']:+.4f} vs hold-BTC, {verdict}) "
            f"maxDD {m['max_drawdown']:.2%} trades {m['trades']} "
            f"win {m['win_rate']:.0%} fees {m['fees_paid_btc']:.4f} BTC"
        )
    lines.append("")
    lines.append(
        "Seeded synthetic regimes (240 daily candles, seed 42). "
        "Not financial advice. No live trading."
    )
    return "\n".join(lines) + "\n"


def main():
    results = run_suite()
    out_dir = os.environ.get("MAKEFUN_OUTPUT_DIR", "/output")
    os.makedirs(out_dir, exist_ok=True)

    summary = {
        name: {k: v for k, v in m.items() if k != "trade_log"}
        for name, m in results.items()
    }
    with open(os.path.join(out_dir, "results.json"), "w") as fh:
        json.dump(summary, fh, indent=2, sort_keys=True)
        fh.write("\n")
    with open(os.path.join(out_dir, "entry.txt"), "w") as fh:
        fh.write(render(results))
    print(render(results), end="")


if __name__ == "__main__":
    main()
