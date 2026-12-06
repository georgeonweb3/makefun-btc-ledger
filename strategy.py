"""BTC Ledger strategy: trade BTC/ETH/SOL against a BTC numeraire.

The ledger is denominated in BTC. The goal is to finish with the most BTC,
so holding BTC is the risk-free position (exactly 1.000 BTC per 1.000 BTC),
and every trade into an alt must earn its way past fees and risk.

Design (all pure functions over candle series, no lookahead):
- Trend filter: fast/slow EMA crossover computed on the asset's price in
  BTC terms (asset close / BTC close). Only long when fast > slow.
- Trend-strength gate: fast must exceed slow by a margin, so flat/choppy
  series do not trigger trades (whipsaw defence).
- Volatility-scaled sizing: position fraction shrinks as realised vol rises.
- Hard stop: exit if the position falls a fixed % below entry (BTC terms).
- Fee-aware rebalancing: only enter when the trend margin implies an edge
  larger than the round-trip fee, and enforce a minimum holding period.
"""

from dataclasses import dataclass, field

ASSETS = ("BTC", "ETH", "SOL")
NUMERAIRE = "BTC"

FAST = 8
SLOW = 21
TREND_MARGIN = 0.012      # fast EMA must beat slow EMA by 1.2%
CONFIRM_DAYS = 3          # margin must hold this many consecutive candles
SLOPE_WINDOW = 5          # slow EMA must be rising over this window
SLOPE_MIN = 0.004         # minimum slow-EMA rise over SLOPE_WINDOW (fraction)
VOL_WINDOW = 14
TARGET_VOL = 0.008        # daily vol target for sizing
MAX_VOL_ENTRY = 0.04      # no new entries above this realised vol
MAX_POSITION = 0.45       # per-asset cap (fraction of ledger)
MAX_EXPOSURE = 0.85       # total alt exposure cap; rest stays in BTC
HARD_STOP = 0.04          # exit at -4% vs entry (BTC terms)
TRAIL_STOP = 0.03         # exit at -3% from position peak (BTC terms)
MIN_HOLD = 0              # trend-break exits are immediate; stop always active
COOLDOWN = 20             # candles after an exit before re-entering that asset
FEE_RATE = 0.001          # 0.10% per side
FEE_EDGE_MULT = 3.0       # required edge = 3x round-trip fee


def ema_series(values, period):
    """Exponential moving average; ema[i] uses values[0..i] only."""
    if period <= 0:
        raise ValueError("period must be positive")
    k = 2.0 / (period + 1.0)
    out = []
    prev = None
    for v in values:
        prev = v if prev is None else (v - prev) * k + prev
        out.append(prev)
    return out


def realised_vol(returns):
    """Population stdev of returns; 0.0 for fewer than 2 points."""
    n = len(returns)
    if n < 2:
        return 0.0
    mean = sum(returns) / n
    var = sum((r - mean) ** 2 for r in returns) / n
    return var ** 0.5


def position_fraction(vol, trend_margin):
    """Volatility-scaled position size in [0, MAX_POSITION].

    Returns 0 when the trend margin does not clear the fee-aware edge gate.
    """
    round_trip_fee = 2.0 * FEE_RATE
    if trend_margin < FEE_EDGE_MULT * round_trip_fee:
        return 0.0
    if vol <= 0:
        return MAX_POSITION
    frac = TARGET_VOL / vol * MAX_POSITION
    return max(0.0, min(MAX_POSITION, frac))


@dataclass
class Position:
    asset: str
    units: float          # units of the asset held
    entry_btc_price: float  # BTC-denominated price at entry
    entry_index: int
    peak_btc_price: float = 0.0  # highest BTC-denominated price since entry


@dataclass
class Ledger:
    btc: float = 1.0
    positions: dict = field(default_factory=dict)
    trades: int = 0
    wins: int = 0
    fees_paid: float = 0.0


def _btc_prices(candles):
    """candles: {asset: [close,...]} aligned by index. Returns BTC-denominated closes."""
    btc = candles[NUMERAIRE]
    return {
        a: [c / b for c, b in zip(series, btc)]
        for a, series in candles.items()
    }


def run_strategy(candles, fee_rate=FEE_RATE):
    """Run the strategy over aligned close series.

    candles: dict asset -> list of closes (all same length, oldest first).
    Returns (ledger, equity_curve_in_btc, trade_log).
    Decisions at index i use only data up to and including i; fills happen
    at index i's close (no lookahead into i+1).
    """
    n = len(candles[NUMERAIRE])
    btc_px = _btc_prices(candles)
    emas = {}
    for a in ASSETS:
        if a == NUMERAIRE:
            continue
        emas[a] = (ema_series(btc_px[a], FAST), ema_series(btc_px[a], SLOW))

    ledger = Ledger()
    equity = []
    log = []
    cooldown_until = {a: -1 for a in ASSETS}

    def equity_now(i):
        total = ledger.btc
        for a, pos in ledger.positions.items():
            total += pos.units * btc_px[a][i]
        return total

    for i in range(n):
        # --- exits first: hard stop, then trend break (after min hold) ---
        for a in list(ledger.positions.keys()):
            pos = ledger.positions[a]
            px = btc_px[a][i]
            pnl = px / pos.entry_btc_price - 1.0
            pos.peak_btc_price = max(pos.peak_btc_price, px)
            fast, slow = emas[a]
            stop_hit = pnl <= -HARD_STOP
            trail_hit = px <= pos.peak_btc_price * (1.0 - TRAIL_STOP)
            trend_broken = (fast[i] <= slow[i] or px < fast[i]) and (
                i - pos.entry_index
            ) >= MIN_HOLD
            if stop_hit or trail_hit or trend_broken:
                proceeds = pos.units * px
                fee = proceeds * fee_rate
                ledger.btc += proceeds - fee
                ledger.fees_paid += fee
                ledger.trades += 1
                if pnl > 0:
                    ledger.wins += 1
                log.append({
                    "index": i, "asset": a, "side": "sell",
                    "reason": "stop" if stop_hit else ("trail" if trail_hit else "trend"),
                    "btc_price": px, "pnl_pct": pnl,
                })
                del ledger.positions[a]
                cooldown_until[a] = i + COOLDOWN

        # --- entries: trend + margin + vol sizing + fee gate ---
        if i >= SLOW:
            total_eq = equity_now(i)
            exposure = sum(
                p.units * btc_px[a][i] for a, p in ledger.positions.items()
            )
            for a in ASSETS:
                if a == NUMERAIRE or a in ledger.positions:
                    continue
                if i <= cooldown_until[a]:
                    continue
                fast, slow = emas[a]
                if slow[i] <= 0:
                    continue
                margin = fast[i] / slow[i] - 1.0
                if margin < TREND_MARGIN:
                    continue
                # Confirmation: margin held for CONFIRM_DAYS straight candles,
                # and the slow EMA itself is rising (chop defence).
                confirmed = all(
                    slow[j] > 0 and fast[j] / slow[j] - 1.0 >= TREND_MARGIN
                    for j in range(i - CONFIRM_DAYS + 1, i + 1)
                )
                if not confirmed:
                    continue
                if slow[i] <= slow[i - SLOPE_WINDOW] * (1.0 + SLOPE_MIN):
                    continue
                rets = [
                    btc_px[a][j] / btc_px[a][j - 1] - 1.0
                    for j in range(max(1, i - VOL_WINDOW + 1), i + 1)
                ]
                vol = realised_vol(rets)
                if vol > MAX_VOL_ENTRY:
                    continue
                frac = position_fraction(vol, margin)
                if frac <= 0:
                    continue
                room = MAX_EXPOSURE * total_eq - exposure
                spend = min(frac * total_eq, room, ledger.btc)
                if spend <= 0:
                    continue
                px = btc_px[a][i]
                fee = spend * fee_rate
                units = (spend - fee) / px
                ledger.btc -= spend
                ledger.fees_paid += fee
                ledger.positions[a] = Position(a, units, px, i, px)
                exposure += spend - fee
                log.append({
                    "index": i, "asset": a, "side": "buy",
                    "reason": "trend", "btc_price": px, "spend_btc": spend,
                })

        equity.append(equity_now(i))

    # --- close out at final prices for reporting ---
    final_i = n - 1
    for a in list(ledger.positions.keys()):
        pos = ledger.positions[a]
        px = btc_px[a][final_i]
        proceeds = pos.units * px
        fee = proceeds * fee_rate
        ledger.btc += proceeds - fee
        ledger.fees_paid += fee
        ledger.trades += 1
        if px / pos.entry_btc_price - 1.0 > 0:
            ledger.wins += 1
        log.append({
            "index": final_i, "asset": a, "side": "sell",
            "reason": "final", "btc_price": px,
            "pnl_pct": px / pos.entry_btc_price - 1.0,
        })
        del ledger.positions[a]
    if equity:
        equity[-1] = ledger.btc

    return ledger, equity, log


def max_drawdown(equity):
    """Largest peak-to-trough decline as a fraction (0.0 if none)."""
    peak = None
    worst = 0.0
    for v in equity:
        peak = v if peak is None else max(peak, v)
        if peak and peak > 0:
            worst = max(worst, (peak - v) / peak)
    return worst
