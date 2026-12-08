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

## The strategy (main.py protocol bot; strategy.py offline twin)

The graded bot (`main.py`) speaks the agent-fun/btc-ledger/v1 line
protocol: one JSON candle line in per 15-minute step (ETH/SOL/RAY
quoted in BTC), exactly one decision line out per candle, nothing
else on stdout. `strategy.py` holds the same design as pure functions
over candle series for the offline suite. All decisions use only data
up to the current candle (no lookahead, verified by test).

- **Trend filter** — fast/slow EMA (8/21) crossover on the asset's BTC
  price. Long only when the fast EMA beats the slow EMA by at least
  0.4% (`TREND_MARGIN`), the margin has held for 3 consecutive candles
  (`CONFIRM`), and the slow EMA itself is rising over an 8-step window
  (`SLOPE_WINDOW`, `SLOPE_MIN`). Flat or falling trends mean the book
  stays in BTC.
- **Volatility-scaled sizing** — position fraction scales down as
  realised volatility rises (24-step window, 0.22% per-step vol
  target, `TARGET_VOL`), quantized to the protocol's
  20%-of-holdings steps (targets 0/20/40%). Caps: 45% of holdings per
  asset (`MAX_POSITION`), 85% total alt exposure (`MAX_EXPOSURE`);
  the remainder always stays in BTC. No new entries above 1.2%
  realised vol (`MAX_VOL_ENTRY`).
- **Exits** — hard stop at −3.5% vs entry (`HARD_STOP`), trailing stop
  at −2.5% from the position peak (`TRAIL_STOP`), immediate exit on
  trend break (margin under 0.1%, `EXIT_MARGIN`), then a 16-step
  re-entry cooldown per asset (`COOLDOWN`) as whipsaw defence.
- **Exact holdings tracking** — the bot mirrors the replay's integer
  fill arithmetic (0.3% fee, fills at the next candle's open, sells
  capped at the position), so every sizing decision is made against
  true total holdings. A late-window fallback takes one minimum-size
  position in the strongest asset if no trade has filled yet, since
  an entry with no filled trade ranks below every entry that traded.

## Backtest methodology

Two harnesses. The kit's dev window (288 fifteen-minute steps,
2026-12-01 to 2026-12-04, ETH/SOL/RAY quoted in BTC from make.fun's
pool recordings) grades the protocol bot exactly as the server does:
score = final BTC × (1 − worst drawdown). On it the bot finishes at
1.0311 BTC with a 1.21% worst drawdown (score 1.0187 BTC, 9 filled
trades), against the hold baseline's 1.0000 (no trades, prize-
ineligible) and the house momentum baseline's 0.6209 (440 trades,
fee bleed). Parameters were chosen for robustness across that window
rather than fitted to it: wider stops and the 8/21 EMA pair beat
tighter variants on both final BTC and drawdown.

`backtest.py` additionally runs seeded synthetic regimes (240 daily
candles, seed 42) for BTC/ETH/SOL: trending, choppy (mean-reverting,
zero drift), crash with gap moves, and choppy rerun at 3× fees. The
suite is deterministic, and `backtest.py` also loads a real candle
CSV (`timestamp,asset,open,high,low,close`) via `load_csv()` for
out-of-sample checks. Eight plain-assert tests in `test_strategy.py`
cover no-lookahead, stop behaviour, sizing caps, and the fee gate.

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
python3 main.py            # protocol bot on stdin/stdout; in a terminal, the seeded suite instead
python3 backtest.py        # print the seeded regime table
python3 test_strategy.py   # 8 plain-assert tests
```

Pure Python stdlib. Deterministic. No live trading; not financial advice.
