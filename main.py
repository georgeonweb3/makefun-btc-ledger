#!/usr/bin/env python3
"""BTC Ledger entrypoint: run the seeded suite, write the results.

The suite (``backtest.run_suite``) trades BTC/ETH/SOL against a BTC
numeraire over seeded synthetic regimes — trending, choppy, crash,
plus choppy at 3x fees (240 daily candles, seed 42) — starting from
1.000 BTC, the hold-BTC baseline. This entrypoint writes two files
to ``$MAKEFUN_OUTPUT_DIR`` (fallback ``/output``):

* ``entry.txt`` — headline metrics, one line per regime;
* ``results.json`` — full metrics per regime, trade logs excluded.

The same headline text is printed to stdout. Output is
deterministic: fixed seeds, sorted JSON keys, no clocks, no
network. No live trading, no real funds; not financial advice.
"""

import json
import os
from pathlib import Path

from backtest import run_suite

REGIME_ORDER = ("trending", "choppy", "crash", "choppy_3x_fees")


def verdict_for(final_btc: float) -> str:
    """Label a regime result against the 1.000 BTC hold baseline."""
    if final_btc > 1.0:
        return "BEATS"
    if final_btc == 1.0:
        return "MATCHES"
    return "TRAILS"


def render(results) -> str:
    """Render the human-readable entry.txt body from suite results."""
    lines = [
        "BTC Ledger: Trade 3 Assets, Keep the Most BTC",
        "Strategy: EMA trend filter + volatility-scaled sizing + hard stop,",
        "fee-aware entries, BTC numeraire. Baseline: hold 1.000 BTC.",
        "",
    ]
    for name in REGIME_ORDER:
        m = results[name]
        lines.append(
            f"{name:16s} final {m['final_btc']:.4f} BTC "
            f"({m['excess_btc']:+.4f} vs hold-BTC, {verdict_for(m['final_btc'])}) "
            f"maxDD {m['max_drawdown']:.2%} trades {m['trades']} "
            f"win {m['win_rate']:.0%} fees {m['fees_paid_btc']:.4f} BTC"
        )
    lines.append("")
    lines.append(
        "Seeded synthetic regimes (240 daily candles, seed 42). "
        "Not financial advice. No live trading."
    )
    return "\n".join(lines) + "\n"


def main() -> None:
    """Run the suite, write both output files, and echo the headline.

    ``results.json`` drops each regime's ``trade_log`` (the full log
    stays available from ``backtest.run_suite`` for auditing) and is
    dumped with sorted keys, so the file bytes are stable across
    runs. ``entry.txt`` and stdout carry the identical rendered
    text, which lets a human check the graded file against the
    console output at a glance.
    """
    results = run_suite()
    out_dir = Path(os.environ.get("MAKEFUN_OUTPUT_DIR") or "/output")
    out_dir.mkdir(parents=True, exist_ok=True)

    summary = {
        name: {k: v for k, v in metrics.items() if k != "trade_log"}
        for name, metrics in results.items()
    }
    (out_dir / "results.json").write_text(
        json.dumps(summary, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    entry_text = render(results)
    (out_dir / "entry.txt").write_text(entry_text, encoding="utf-8")
    print(entry_text, end="")


if __name__ == "__main__":
    main()
