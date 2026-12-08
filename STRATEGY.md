# Strategy note — BTC Ledger: Trade 3 Assets, Keep the Most BTC

## Objective

The ledger starts at 1.000 BTC and is judged on finishing with the most BTC.
Everything is measured against a BTC numeraire: each asset's price is taken
in BTC terms (asset close / BTC close), so "profit" means ending with more
BTC than holding BTC outright. Holding BTC is the risk-free position
(exactly 1.000 BTC per 1.000 BTC), which sets the bar every trade must
clear: an alt position has to earn its way past fees and drawdown risk, or
the book is better off sitting in BTC.

## How the strategy was chosen

Six candidate concepts were scored 1–5 on BTC-return potential, drawdown
control, regime robustness, determinism/code quality, and explainability:

| Concept | Total |
|---------|-------|
| EMA crossover trend + vol-scaled sizing + hard stop, fee-aware | 22 |
| Donchian breakout (55/20) + ATR stops | 18 |
| Relative-strength rotation into strongest alt vs BTC | 17 |
| Mean reversion RSI/Bollinger vs BTC | 15 |
| Buy-and-hold equal basket (baseline control) | 15 |
| Grid / DCA ladder in BTC terms | 13 |

The EMA trend design won because it matches the numeraire logic directly:
a trend filter keeps the book in BTC whenever alts are not trending up in
BTC terms, volatility scaling shrinks exposure exactly when drawdowns
happen, a hard stop caps the damage of a single bad leg, and a fee-aware
gate refuses trades whose expected edge does not clear round-trip costs —
the thing that kills naive strategies in chop.

## The strategy (strategy.py)

All decisions are pure functions over candle series with no lookahead:
the signal at candle *i* uses only data up to *i* (verified by test).

- **Trend filter** — fast/slow EMA (8/21) crossover on the asset's BTC
  price. Long only when the fast EMA beats the slow EMA by at least 1.2%
  (`TREND_MARGIN`), the margin has held for 3 consecutive candles
  (`CONFIRM_DAYS`), and the slow EMA itself is rising over a 5-candle
  window (`SLOPE_WINDOW`, `SLOPE_MIN`). Flat or falling trends mean the
  book stays in BTC.
- **Volatility-scaled sizing** — position fraction scales down as 14-day
  realised volatility rises, against a 0.8% daily vol target
  (`TARGET_VOL`). Caps: 45% of the ledger per asset (`MAX_POSITION`),
  85% total alt exposure (`MAX_EXPOSURE`); the remainder always stays in
  BTC. No new entries above 4% realised vol (`MAX_VOL_ENTRY`).
- **Exits** — hard stop at −4% vs entry (`HARD_STOP`), trailing stop at
  −3% from the position peak (`TRAIL_STOP`), immediate exit on trend
  break, then a 20-candle re-entry cooldown per asset (`COOLDOWN`) as
  whipsaw defence.
- **Fee-aware entries** — a trade only fires when the trend margin implies
  an edge at least 3× the round-trip fee (`FEE_EDGE_MULT`, fee 0.10% per
  side, `FEE_RATE`).

## Backtest methodology

`backtest.py` runs seeded synthetic regimes (240 daily candles, seed 42)
for BTC/ETH/SOL: a trending regime, a choppy (mean-reverting, zero-drift)
regime, a crash regime with gap moves, and the choppy regime rerun at 3×
fees. Each regime reports final BTC against the hold-BTC baseline
(1.000 BTC), max drawdown, trade count, win rate, and fees paid. The
suite is deterministic: same seed, same numbers, every run. `backtest.py`
also loads a real candle CSV (`timestamp,asset,open,high,low,close`) via
`load_csv()` for out-of-sample checks. Eight plain-assert tests in
`test_strategy.py` cover no-lookahead, stop behaviour, sizing caps, and
the fee gate.

## Seeded results (240 daily candles, seed 42, baseline = hold 1.000 BTC)

| Regime | Final BTC | vs hold-BTC | Max DD | Trades | Win rate | Fees (BTC) |
|--------|-----------|-------------|--------|--------|----------|------------|
| trending | 1.0513 | +0.0513 | 2.40% | 13 | 38% | 0.0033 |
| choppy | 1.0013 | +0.0013 | 2.43% | 11 | 45% | 0.0030 |
| crash | 1.0426 | +0.0426 | 2.01% | 4 | 50% | 0.0009 |
| choppy @ 3× fees | 0.9953 | −0.0046 | 2.74% | 11 | 45% | 0.0090 |

The strategy beats holding BTC in the trending, choppy, and crash regimes
while keeping max drawdown near 2%. In the crash regime it exits to BTC
early (4 trades) and finishes +4.26% ahead of the baseline. At 3× fees in
chop it trails slightly (−0.46%): the fee gate limits churn (11 trades,
same as at 1× fees) but cannot manufacture edge where none exists, which
is the honest limit of the design.

## Limitations

- Synthetic regimes are a sanity harness, not a market model; real-market
  behaviour (liquidity, slippage beyond the flat fee, exchange outages)
  is out of scope.
- EMA trend following lags turning points by construction; the
  confirmation and slope gates trade some upside for fewer whipsaws.
- Parameters are fixed constants chosen for robustness across regimes,
  not fitted per regime; a live version would re-validate them on real
  candle history via `load_csv()`.

## Run it

```sh
python3 main.py            # seeded suite -> $MAKEFUN_OUTPUT_DIR/entry.txt + results.json
python3 backtest.py        # print the regime table
python3 test_strategy.py   # 8 plain-assert tests
```

Pure Python stdlib. Deterministic. No live trading; not financial advice.
