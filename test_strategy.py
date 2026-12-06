"""Plain-assert tests for BTC Ledger. Run: python3 test_strategy.py"""

from strategy import (
    ema_series, position_fraction, run_strategy, max_drawdown,
    MAX_POSITION, HARD_STOP, FEE_RATE,
)
from backtest import generate_regime, backtest, run_suite


def test_ema_no_lookahead():
    values = [1.0, 2.0, 3.0, 4.0, 5.0, 6.0]
    full = ema_series(values, 3)
    prefix = ema_series(values[:4], 3)
    assert full[:4] == prefix, "EMA must not use future values"


def test_strategy_no_lookahead():
    candles = generate_regime("trending")
    _, eq_full, _ = run_strategy(candles)
    cut = 120
    truncated = {a: s[:cut] for a, s in candles.items()}
    _, eq_cut, _ = run_strategy(truncated)
    # Equity path up to the cut (excluding the forced final close) is identical.
    assert eq_full[: cut - 1] == eq_cut[: cut - 1], "future data changed past decisions"


def test_stop_loss_triggers():
    # ETH rises enough to trigger entry, then collapses > HARD_STOP.
    btc = [100.0] * 60
    eth = [10.0] * 25 + [10.0 * (1.01 ** i) for i in range(1, 11)] + [8.0] * 25
    sol = [5.0] * 60
    candles = {"BTC": btc, "ETH": eth, "SOL": sol}
    _, _, log = run_strategy(candles)
    stops = [t for t in log if t["side"] == "sell" and t["reason"] == "stop"]
    assert stops, "hard stop never fired on a >8% collapse"
    assert all(t["pnl_pct"] <= -HARD_STOP + 0.05 for t in stops)


def test_sizing_respects_caps():
    for vol in (0.0, 0.005, 0.02, 0.05, 0.2, 1.0):
        frac = position_fraction(vol, trend_margin=0.05)
        assert 0.0 <= frac <= MAX_POSITION, f"cap violated at vol={vol}"
    # Fee gate: tiny margin must not trade.
    assert position_fraction(0.02, trend_margin=0.0001) == 0.0
    # Higher vol -> smaller or equal size.
    assert position_fraction(0.05, 0.05) <= position_fraction(0.01, 0.05)


def test_fees_reduce_balance():
    candles = generate_regime("trending")
    free = backtest(candles, fee_rate=0.0)
    paid = backtest(candles, fee_rate=FEE_RATE)
    assert paid["fees_paid_btc"] > 0, "expected fees to be charged"
    assert paid["final_btc"] < free["final_btc"], "fees must reduce final BTC"


def test_determinism():
    a = run_suite()
    b = run_suite()
    for regime in a:
        assert a[regime]["final_btc"] == b[regime]["final_btc"]
        assert a[regime]["trades"] == b[regime]["trades"]


def test_defensive_regimes():
    results = run_suite()
    for regime in ("choppy", "crash", "choppy_3x_fees"):
        assert results[regime]["final_btc"] >= 0.99, (
            f"{regime}: strategy bled BTC ({results[regime]['final_btc']}) "
            "instead of staying defensive"
        )


def test_max_drawdown():
    assert abs(max_drawdown([1.0, 1.2, 0.9, 1.1]) - 0.25) < 1e-9
    assert max_drawdown([1.0, 1.0, 1.0]) == 0.0


if __name__ == "__main__":
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_")]
    for t in tests:
        t()
        print(f"PASS {t.__name__}")
    print(f"ALL {len(tests)} TESTS PASS")
