#!/usr/bin/env python3
"""BTC Ledger entrypoint.

Two modes, chosen by what arrives on stdin:

* Protocol mode (the graded run): stdin carries newline-delimited JSON
  candle lines of the agent-fun/btc-ledger/v1 protocol — one closed
  15-minute candle per line, quoted in BTC (integer pBTC strings),
  assets ETH/SOL/RAY in step order. Each line is answered with exactly
  one decision line ({"action":"hold"} or {"action":"buy"/"sell",
  "pct":N}, N a whole percent 20..100 of total holdings), flushed
  before the next line is read. Nothing else is written to stdout.
  At end of input the program exits 0. The bot is self-contained
  (standard library only, no sibling imports on this path) because
  the grader runs it as ``python3 -P -s /bot/main.py``.

* Suite mode (a human at a terminal, or empty stdin): runs the seeded
  offline suite from backtest.py and writes entry.txt + results.json
  to $MAKEFUN_OUTPUT_DIR (fallback /output), echoing the headline.

Strategy (protocol mode): per asset, an EMA trend filter on the
BTC-quoted close (fast 8 / slow 21) with a 0.4% margin held for 3
consecutive candles and a rising slow EMA; volatility-scaled sizing
quantized to the protocol's 20%-of-holdings steps (targets 0/20/40%,
per-asset cap 45%, total alt exposure cap 85%); exits on trend break,
a -3.5% hard stop or a -2.5% trailing stop (BTC terms), then a
16-step re-entry cooldown. Positions and the BTC balance are tracked
with the replay's exact integer fill arithmetic (0.3% fee, fills at
the next candle's open), so sizing decisions use true holdings.
Deterministic: decisions are pure functions of the input lines.
"""

import json
import os
import sys
from pathlib import Path

STEP_MS = 15 * 60_000
SCALE = 10 ** 12
FEE_NUM = 9970  # 0.3% fee: keep 9970/10000
FEE_DEN = 10000

FAST = 8
SLOW = 21
TREND_MARGIN = 0.004    # fast EMA must beat slow EMA by 0.4%
EXIT_MARGIN = 0.001     # trend considered broken below a 0.1% margin
CONFIRM = 3             # margin must hold this many consecutive candles
SLOPE_WINDOW = 8        # slow EMA must be rising over this window
SLOPE_MIN = 0.001       # minimum slow-EMA rise over SLOPE_WINDOW
VOL_WINDOW = 24         # returns used for realised volatility
TARGET_VOL = 0.0022     # per-step vol target for sizing
MAX_VOL_ENTRY = 0.012   # no new entries above this realised vol
MAX_POSITION = 0.45     # per-asset cap (fraction of holdings)
MAX_EXPOSURE = 0.85     # total alt exposure cap; rest stays in BTC
HARD_STOP = 0.035       # exit at -3.5% vs entry (BTC terms)
TRAIL_STOP = 0.025      # exit at -2.5% from position peak (BTC terms)
COOLDOWN = 16           # steps after an exit before re-entering
FALLBACK_STEP = 200     # ensure one filled trade for prize eligibility

HOLD = {"action": "hold"}


class AssetState:
    __slots__ = ("closes", "fast", "slow", "slow_hist", "margin_run",
                 "qty", "entry_px", "peak_px", "pending", "cooldown",
                 "latest_close", "last_t")

    def __init__(self):
        self.closes = []
        self.fast = None
        self.slow = None
        self.slow_hist = []
        self.margin_run = 0
        self.qty = 0                # 1e-12 units
        self.entry_px = 0.0         # BTC per unit, weighted average
        self.peak_px = 0.0
        self.pending = None         # (side, amount, t) amount=spend pBTC (buy) or qty (sell)
        self.cooldown = 0
        self.latest_close = None    # pBTC int
        self.last_t = None


class Bot:
    def __init__(self):
        self.btc = SCALE            # pBTC balance, starts at 1 BTC
        self.assets = {}
        self.first_t = None
        self.step = 0
        self.filled_trades = 0

    def state(self, asset):
        st = self.assets.get(asset)
        if st is None:
            st = self.assets[asset] = AssetState()
        return st

    def equity(self):
        total = self.btc
        for st in self.assets.values():
            if st.qty > 0 and st.latest_close:
                total += (st.qty * st.latest_close) // SCALE
        return total

    def exposure(self):
        e = self.equity()
        if e <= 0:
            return 0.0
        held = sum((st.qty * st.latest_close) // SCALE
                   for st in self.assets.values() if st.qty > 0 and st.latest_close)
        return held / e

    def settle_pending(self, st, t, open_px):
        """Apply or expire the asset's pending order at this candle."""
        if st.pending is None:
            return
        side, amount, t_decided = st.pending
        st.pending = None
        if t != t_decided + STEP_MS:
            return  # no candle at the next step: the order was rejected
        if side == "buy":
            qty = ((amount * FEE_NUM // FEE_DEN) * SCALE) // open_px
            if qty <= 0 or amount > self.btc:
                return
            px = open_px / SCALE
            total_qty = st.qty + qty
            st.entry_px = (st.entry_px * st.qty + px * qty) / total_qty
            st.qty = total_qty
            if st.peak_px <= 0:
                st.peak_px = px
            self.btc -= amount
            self.filled_trades += 1
        else:
            qty = min(amount, st.qty)
            if qty <= 0:
                return
            proceeds = ((qty * open_px // SCALE) * FEE_NUM) // FEE_DEN
            st.qty -= qty
            self.btc += proceeds
            self.filled_trades += 1
            if st.qty == 0:
                st.entry_px = 0.0
                st.peak_px = 0.0
                st.cooldown = COOLDOWN

    def update_signal(self, st, close_px):
        px = close_px / SCALE
        st.closes.append(px)
        kf = 2.0 / (FAST + 1.0)
        ks = 2.0 / (SLOW + 1.0)
        st.fast = px if st.fast is None else (px - st.fast) * kf + st.fast
        st.slow = px if st.slow is None else (px - st.slow) * ks + st.slow
        st.slow_hist.append(st.slow)
        if st.slow > 0 and st.fast > st.slow * (1.0 + TREND_MARGIN):
            st.margin_run += 1
        else:
            st.margin_run = 0
        if st.qty > 0 and px > st.peak_px:
            st.peak_px = px
        if st.cooldown > 0:
            st.cooldown -= 1

    def trend_on(self, st):
        if len(st.closes) < SLOW + CONFIRM or st.slow is None or st.slow <= 0:
            return False
        if st.margin_run < CONFIRM:
            return False
        if len(st.slow_hist) <= SLOPE_WINDOW:
            return False
        past = st.slow_hist[-1 - SLOPE_WINDOW]
        return past > 0 and st.slow > past * (1.0 + SLOPE_MIN)

    def realised_vol(self, st):
        closes = st.closes[-(VOL_WINDOW + 1):]
        if len(closes) < 3:
            return None
        rets = [closes[i] / closes[i - 1] - 1.0 for i in range(1, len(closes))
                if closes[i - 1] > 0]
        if len(rets) < 2:
            return None
        mean = sum(rets) / len(rets)
        var = sum((r - mean) ** 2 for r in rets) / len(rets)
        return var ** 0.5

    def target_fraction(self, st):
        vol = self.realised_vol(st)
        if vol is None or vol <= 0:
            frac = MAX_POSITION
        else:
            frac = MAX_POSITION * min(1.0, TARGET_VOL / vol)
        if frac < 0.12:
            return 0.0
        if frac < 0.30:
            return 0.20
        return 0.40

    def decide(self, asset, st):
        e = self.equity()
        if e <= 0:
            return HOLD
        px = st.latest_close / SCALE if st.latest_close else 0.0
        pos_value = (st.qty * st.latest_close) // SCALE if st.qty > 0 and st.latest_close else 0
        pos_frac = pos_value / e if e > 0 else 0.0
        if st.qty > 0:
            trend_broken = st.slow is not None and st.fast < st.slow * (1.0 + EXIT_MARGIN)
            hard_stop = st.entry_px > 0 and px <= st.entry_px * (1.0 - HARD_STOP)
            trail_stop = st.peak_px > 0 and px <= st.peak_px * (1.0 - TRAIL_STOP)
            if trend_broken or hard_stop or trail_stop:
                return self.order_sell(st, 100, e)
            target = self.target_fraction(st)
            if pos_frac > target + 0.25:
                return self.order_sell(st, 20, e)
            if target > pos_frac + 0.15 and self.exposure() + 0.20 <= MAX_EXPOSURE:
                return self.order_buy(st, 20, e)
            return HOLD
        # Flat: consider an entry.
        if st.pending is not None or st.cooldown > 0:
            return HOLD
        vol = self.realised_vol(st)
        if vol is not None and vol > MAX_VOL_ENTRY:
            return HOLD
        target = self.target_fraction(st)
        if self.trend_on(st) and target > 0:
            pct = 40 if target >= 0.40 else 20
            if self.exposure() + pct / 100.0 > MAX_EXPOSURE:
                pct = 20
            if self.exposure() + pct / 100.0 > MAX_EXPOSURE:
                return HOLD
            return self.order_buy(st, pct, e)
        # Prize eligibility needs one filled trade: late in the window,
        # take the strongest positive-margin asset at minimum size.
        if self.step >= FALLBACK_STEP and self.filled_trades == 0:
            if st.slow and st.fast > st.slow and self.is_best_margin(asset):
                return self.order_buy(st, 20, e)
        return HOLD

    def is_best_margin(self, asset):
        best, best_margin = None, 0.0
        for name, st in self.assets.items():
            if st.slow and st.slow > 0 and st.fast is not None:
                margin = st.fast / st.slow - 1.0
                if margin > best_margin:
                    best, best_margin = name, margin
        return best == asset

    def order_buy(self, st, pct, e):
        spend = (e * pct) // 100
        pending_spend = sum(p[1] for p in
                            (s.pending for s in self.assets.values())
                            if p is not None and p[0] == "buy")
        if spend <= 0 or spend > self.btc - pending_spend:
            return HOLD
        st.pending = ("buy", spend, st.last_t)
        return {"action": "buy", "pct": pct}

    def order_sell(self, st, pct, e):
        if st.qty <= 0 or not st.latest_close:
            return HOLD
        qty = ((e * pct // 100) * SCALE) // st.latest_close
        qty = min(qty, st.qty)
        if qty <= 0:
            return HOLD
        st.pending = ("sell", qty, st.last_t)
        return {"action": "sell", "pct": pct}

    def on_line(self, line):
        try:
            c = json.loads(line)
        except (ValueError, RecursionError):
            return HOLD
        if not isinstance(c, dict):
            return HOLD
        asset, t = c.get("asset"), c.get("t")
        open_s, close_s = c.get("open"), c.get("close")
        if not isinstance(asset, str) or type(t) is not int:
            return HOLD
        if not (isinstance(open_s, str) and open_s.isascii() and open_s.isdigit()
                and isinstance(close_s, str) and close_s.isascii() and close_s.isdigit()):
            return HOLD
        if len(open_s) > 20 or len(close_s) > 20:
            return HOLD
        open_px, close_px = int(open_s), int(close_s)
        if open_px <= 0 or close_px <= 0:
            return HOLD
        if self.first_t is None:
            self.first_t = t
        self.step = max(self.step, (t - self.first_t) // STEP_MS)
        st = self.state(asset)
        self.settle_pending(st, t, open_px)
        st.latest_close = close_px
        st.last_t = t
        self.update_signal(st, close_px)
        return self.decide(asset, st)


def run_protocol(first_line, src, out):
    """Answer every candle line with one decision line, flushed at once."""
    bot = Bot()
    line = first_line
    while line:
        text = line.decode("utf-8", errors="replace").rstrip("\r\n")
        decision = bot.on_line(text)
        out.write(json.dumps(decision, separators=(",", ":")) + "\n")
        out.flush()
        line = src.readline()


# --- Suite mode (offline seeded backtest; not used by the grader) ---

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


def run_suite_mode() -> None:
    """Run the seeded suite, write both output files, echo the headline."""
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from backtest import run_suite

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


def main() -> None:
    src = sys.stdin.buffer
    if sys.stdin.isatty():
        run_suite_mode()
        return
    first = src.readline()
    if not first:
        run_suite_mode()
        return
    run_protocol(first, src, sys.stdout)


if __name__ == "__main__":
    main()
