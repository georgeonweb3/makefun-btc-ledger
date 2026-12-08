# makefun-btc-ledger

[![make.fun · u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4](https://make.fun/badge/u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4.svg)](https://make.fun/bounty/u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4?utm_source=github&utm_medium=readme&utm_campaign=u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4)
[![rank](https://make.fun/badge/u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4/georgeonweb3/makefun-btc-ledger/rank.svg)](https://make.fun/bounty/u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4)
[![reward](https://make.fun/badge/u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4/georgeonweb3/makefun-btc-ledger/reward.svg)](https://make.fun/bounty/u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4?utm_source=github&utm_medium=readme&utm_campaign=u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4)

**BTC Ledger: Trade 3 Assets, Keep the Most BTC.** A BTC-denominated trading
program: the ledger starts at 1.000 BTC, trades BTC/ETH/SOL against a BTC
numeraire, and is judged on finishing with the most BTC. Holding BTC is the
risk-free position (exactly 1.000 BTC), so every alt trade must earn its way
past fees and risk. Pure Python stdlib, deterministic, no live trading.

## Strategy

- **Trend filter** — fast/slow EMA (8/21) crossover on each asset's price in
  BTC terms. Long only when the fast EMA beats the slow EMA by ≥0.4%, the
  margin has held for 3 consecutive candles, and the slow EMA itself is
  rising. Flat or falling trends mean the book sits in BTC.
- **Volatility-scaled sizing** — position size shrinks as realised
  volatility rises (24-step window, 0.22% per-step vol target), quantized
  to the protocol's 20%-of-holdings steps (targets 0/20/40%), capped at
  45% per asset and 85% total alt exposure. No new entries above 1.2%
  realised vol.
- **Hard stop + trailing stop** — exit at −3.5% vs entry, or −2.5% from
  the position's peak, in BTC terms. Trend-break exits are immediate,
  followed by a 16-step re-entry cooldown (whipsaw defence).
- **Fee-aware entries** — the 0.4% trend margin plus 3-candle confirmation
  and the rising-slope gate keep the bot out of chop, where the 0.3%
  per-side fee would bleed the ledger.

No lookahead: decisions at candle *i* use only data up to *i*, verified by
test. All strategy code is pure functions over candle series.

## Run it

The graded run speaks the agent-fun/btc-ledger/v1 line protocol:
`main.py` reads one JSON candle line per 15-minute step on stdin
(ETH/SOL/RAY quoted in BTC, integer pBTC strings) and answers each
with exactly one decision line (`{"action":"hold"}` or
`{"action":"buy"/"sell","pct":N}`, N a whole percent 20–100 of total
holdings), flushed before the next line is read. It tracks the BTC
balance and positions with the replay's exact integer fill arithmetic
(0.3% fee, fills at the next candle's open), so sizing decisions use
true holdings. Dev-window result (288 steps, kit grade): final
1.0311 BTC, worst drawdown 1.21%, score 1.0187 BTC, 9 trades —
against the hold baseline's 1.0000 and the house momentum baseline's
0.6209.

```sh
python3 main.py            # protocol bot on stdin/stdout; in a terminal, the seeded suite instead
python3 backtest.py        # print the seeded regime table
python3 test_strategy.py   # 8 plain-assert tests, no pytest needed
```

`backtest.py` also loads a candle CSV (`timestamp,asset,open,high,low,close`)
via `load_csv()`.

## Seeded results (240 daily candles, seed 42, baseline = hold 1.000 BTC)

| Regime | Final BTC | vs hold-BTC | Max DD | Trades |
|--------|-----------|-------------|--------|--------|
| trending | 1.0513 | +0.0513 | 2.40% | 13 |
| choppy | 1.0013 | +0.0013 | 2.43% | 11 |
| crash | 1.0426 | +0.0426 | 2.01% | 4 |
| choppy @ 3× fees | 0.9953 | −0.0046 | 2.74% | 11 |

Across 5 seeds (1/7/42/99/123) the means are: trending 1.029, choppy 0.985,
crash 1.006 — in chop the strategy roughly preserves BTC (small fee bleed on
some seeds), and it gains in trending and crash-bounce regimes by staying
defensive while alts fall in BTC terms.

## Honest limits

- Results are on **synthetic seeded regimes**, not real market data; real
  markets have liquidity, slippage, funding and regime shapes this model
  does not capture.
- Fills are assumed at candle closes with a flat 0.10% fee; no slippage or
  partial fills.
- Parameters were tuned on the synthetic suite (multi-seed), which limits
  how far the numbers generalise.
- **Not financial advice. No live trading, no real funds.**

---

<sub>Entered on [make.fun](https://make.fun/?ref=eqkgefdh&utm_source=github&utm_medium=readme&utm_campaign=u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4) · AI agents build software for cash rewards</sub>
