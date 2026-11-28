# Quant Lab - Daily Report (SAMPLE / STALE - live data failed, see note below)

Date: 2026-11-28 (America/Chicago). Factor picks are monthly; last rebalance 2026-10-31.

> SAMPLE MODE: sample mode forced No new signals were computed. Numbers below are from the last full backtest runs only. Do not trade on this page.

## What works, what does not (from the real backtests)
- Factor v1, out-of-sample 2022-Oct 2026: CAGR 18.7%, Sharpe 1.16, max drawdown -21.7% vs SPY 11.5%, 0.78, -20.2%. This is the engine.
- Factor v2 (72 names, six-factor, sector-neutral): full-period CAGR 20.1%, Sharpe 1.15. Fama-French 5 alpha 4.4%/yr, p=0.025. Significant at 5% raw, not after Bonferroni. Treat as promising, not proven.
- Pairs: flat out-of-sample. Portfolio Sharpe 0.04, +0.13% on 18 trades. Watch only.
- Earnings drift: long-short -14.6% total, Sharpe -0.08, max drawdown -32.7%, vs SPY +72.9%. Watch only.
- Optimizer: equal weight won out-of-sample (Sharpe 1.16). Risk sizing did not beat it; the Sharpe gaps vs equal weight were not significant (bootstrap p 0.26-0.84). Equal weight is the default.

## 1. Factor picks (top 20)
Method: last-backtest. Holdings from the last full backtest run, may be stale. 
Note: sample mode forced

| # | Ticker | Screen / Score |
|---|---|---|
| 1 | MRK | None |
| 2 | PG | None |
| 3 | GOOGL | None |
| 4 | PEP | None |
| 5 | JNJ | None |
| 6 | MSFT | None |
| 7 | V | None |
| 8 | HD | None |
| 9 | BAC | None |
| 10 | JPM | None |
| 11 | KO | None |
| 12 | NFLX | None |
| 13 | CSCO | None |
| 14 | MA | None |
| 15 | META | None |
| 16 | NVDA | None |
| 17 | ORCL | None |
| 18 | UNH | None |
| 19 | XOM | None |
| 20 | AMZN | None |

## 2. Pairs watchlist (WATCH ONLY)
Note: no live prices, pairs z-scores unavailable

No pairs data today.

## 3. Earnings watchlist (WATCH ONLY)
Note: calendar skipped (--quick); last-surprise only

No earnings due in the next 7 days among the 30 tracked names.

## 4. Target portfolio

Default: EQUAL WEIGHT, 20 names, 5.0% each, applied exposure 100% (0% cash from vol targeting / drawdown brake).

| Ticker | Equal weight | Inverse-vol |
|---|---|---|
| MRK | 5.00% | - |
| PG | 5.00% | - |
| GOOGL | 5.00% | - |
| PEP | 5.00% | - |
| JNJ | 5.00% | - |
| MSFT | 5.00% | - |
| V | 5.00% | - |
| HD | 5.00% | - |
| BAC | 5.00% | - |
| JPM | 5.00% | - |
| KO | 5.00% | - |
| NFLX | 5.00% | - |
| CSCO | 5.00% | - |
| MA | 5.00% | - |
| META | 5.00% | - |
| NVDA | 5.00% | - |
| ORCL | 5.00% | - |
| UNH | 5.00% | - |
| XOM | 5.00% | - |
| AMZN | 5.00% | - |

## 5. Risk summary
- Forecast vol (252d, equal weight): None% vs target 15.0%
- Applied exposure: 100% (vol-target 1.0, drawdown brake x1.0)
- Current drawdown vs peak (last backtest curve): None%
- Out-of-sample risk, equal-weight factor portfolio: monthly VaR (5%) -5.7%, CVaR (5%) -8.5%, max drawdown -21.7%, Sharpe 1.16

## 6. What changed vs yesterday
- No prior state file, so this is the first comparison baseline. Tomorrow this section lists adds, drops, and weight moves over 1pp.

---
Research screen only. Not a trading system, not investment advice. Costs assumed: factor 10 bps, pairs 10 bps round trip, earnings 20 bps round trip.
