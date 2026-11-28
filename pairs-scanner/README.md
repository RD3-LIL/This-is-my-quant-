# Pairs Trading Scanner

A research-grade statistical arbitrage scanner, the kind quant firms run as a first screen, built with free data and honest testing. Not HFT, not a trading bot, and not financial advice.

## What is pairs trading, in plain English?

Some stocks usually move together because they sell similar things to similar customers. Coke and Pepsi. Visa and Mastercard. Exxon and Chevron.

Most days they move together. Sometimes one runs ahead of the other for no good reason, and the gap between them (the **spread**) gets unusually wide. A pairs trader bets the gap will close: buy the cheap one, short the expensive one, wait for them to come back together, then exit.

That bet only works if the gap actually tends to close. If the two stocks have permanently drifted apart (one company changed forever), the gap never closes and the trade loses. So the whole game is finding pairs whose gap reliably closes, and then proving it on data the pair-finder never saw.

## What is cointegration?

Two stocks are **cointegrated** if a combination of them stays stable over time, even though each stock on its own wanders up and down.

Think of two dogs on leashes held by the same person. Each dog wanders, but the distance between them stays roughly bounded. That is cointegration. Two dogs wandering in different parks are not cointegrated, even if they happen to walk the same direction for a week.

The test used here is **Engle-Granger**:

1. Fit a line: `Coke price = hedge ratio x Pepsi price + spread`.
   The hedge ratio says how many Pepsi shares offset one Coke share.
2. Look at the leftover spread. Does it keep returning to its average, or does it wander off? A statistical test (ADF) on the spread gives a **p-value**.
3. p-value under 0.05 means the spread returning to its average is unlikely to be luck. Under 0.01 is stronger. Neither is a promise.

**Half-life** is how many days a stretched spread typically takes to shrink halfway back. Under 30 days is tradeable. Over 100 days means you would wait forever for a trade to close.

Correlation is not cointegration. Two stocks can be highly correlated (both go up in a bull market) and still drift permanently apart. That is why this scanner tests cointegration, not just correlation.

## How to run it

```bash
cd quant-lab/pairs-scanner
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt

.venv/bin/python scan.py              # find the pairs (2023-2024)
.venv/bin/python scan.py --top 10     # show more pairs
.venv/bin/python backtest_pairs.py    # test the top 5 on 2025 data
.venv/bin/python backtest_pairs.py --top 5 --plot
```

## Files

| File | What it does |
|---|---|
| `common.py` | The universe (36 liquid stocks, 6 per sector) and the dates and trading rules |
| `scan.py` | Downloads prices, runs the Engle-Granger test on every same-sector pair, ranks them, saves `results/scan_results.csv` |
| `backtest_pairs.py` | Re-tests the top pairs out-of-sample with no lookahead, costs, and holding limits, saves `results/backtest_summary.csv`, `results/backtest_trades.csv`, and (with `--plot`) `results/equity_curve.png` |
| `requirements.txt` | `yfinance`, `pandas`, `numpy`, `scipy`, `statsmodels`, `matplotlib` |

## The trading rule (backtest only)

- Hedge ratio, spread mean, and spread standard deviation are set **only** on 2023-2024 data.
- Trading happens **only** on 2025 onward data, using those frozen numbers. Nothing from the test period leaks into the setup.
- z-score = (spread - mean) / std dev.
- Enter when |z| > 2. Exit when z comes back to 0. Stop out if |z| > 4 (the relationship may be broken). Exit after 60 days no matter what. After a stop-out or max-hold exit, wait until |z| < 1 before re-entering, so a still-stretched spread cannot churn 1-day trades (this bug was caught and fixed in the first run, see below).
- Cost: 10 bps (0.10%) per round-trip pair trade.
- Position: dollar-neutral, long one leg and short the hedge ratio of the other.

## How to read the results

- **Sharpe ratio** (out-of-sample): above 1.0 is strong for a simple pairs strategy. Around 0 or negative is the common honest result.
- **Max drawdown**: the worst peak-to-trough fall. A strategy can have a good Sharpe and still be painful to hold.
- **Trades**: few trades means the result rests on a small sample. Do not trust a Sharpe built on 3 trades.
- **Win rate** in `backtest_summary.csv` is the share of *active days* (days actually in a position) with a positive return, not the share of winning trades. The per-trade win rate is printed on screen and in `backtest_trades.csv`.

## Honest caveats (read these before getting excited)

1. **Most pairs that look cointegrated in-sample fail out-of-sample.** Companies change strategy, get acquired, or a sector rotates. A p-value of 0.01 in 2023-2024 says nothing about 2025.
2. **Multiple testing.** Testing 90 pairs and picking the best 5 guarantees some winners by luck alone. That is why the out-of-sample test, not the scan, is the verdict.
3. **Costs and shorting are simplified.** Real trading has borrow fees on the short leg, wider spreads on entry and exit, and slippage. The 10 bps used here is optimistic for a retail account.
4. **No corporate actions magic.** Prices are adjusted for splits and dividends by Yahoo Finance, but a merger, spin-off, or index change can break a pair overnight. The stop-loss at |z| > 4 is the only protection here.
5. **This is a research screen, not a strategy to trade with real money.** Quant firms run this kind of scan with far more pairs, intraday data, risk models, and portfolio construction. This project is the honest, learnable version of the first step.

## Real run (2026-11-28)

Run once, live, from this machine, on real Yahoo Finance prices. See `results/scan_results.csv` and `results/backtest_summary.csv` for the full tables.

**Scan (in-sample 2023-2024):** 90 same-sector pairs exist, 49 passed the correlation >= 0.5 screen, and only **1 was significant at p < 0.05: MA/V (Mastercard/Visa), p = 0.033, hedge ratio 1.86, half-life 20.9 days**. The next best, JPM/MA (p = 0.056) and AMZN/META (p = 0.060), were not significant. Notably absent: KO/PEP did not even pass the correlation screen in this window.

**Backtest (out-of-sample 2025-01-01 to 2026-11-27, top 5 pairs, 10 bps costs):**

| Pair | Sharpe | Return | Max drawdown | Trades | Trade win rate |
|---|---|---|---|---|---|
| MA/V | -0.52 | -2.00% | -3.27% | 2 | 0% |
| JPM/MA | 0.01 | -0.06% | -3.33% | 2 | 50% |
| AMZN/META | 0.17 | +2.14% | -14.52% | 8 | 50% |
| AMZN/GOOGL | 0.63 | +7.86% | -4.10% | 3 | 67% |
| JPM/V | -0.75 | -7.95% | -8.52% | 3 | 0% |
| **Equal-weight portfolio** | **0.04** | **+0.13%** | **-3.44%** | **18** | - |

**Verdict:** the scan's only significant pair lost money out-of-sample, and the portfolio as a whole was flat (Sharpe 0.04 on just 18 trades). That is the textbook result this project warns about: in-sample cointegration did not repeat. The AMZN/GOOGL Sharpe of 0.63 rests on 3 trades and is not evidence of an edge.

**Bug caught during this run:** the first backtest version re-entered the day after a stop-out while the spread was still stretched, producing 110-155 churn trades per pair and a misleading portfolio Sharpe of 0.92. A re-entry cooldown (wait for |z| < 1 after a forced exit) fixed it, and the numbers above are the corrected ones.
