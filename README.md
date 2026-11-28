# Quant Lab

One system, five modules, one daily page. Built for Ron to learn how
quant research actually works, and to compete on a trading floor's
terms: real data, honest backtests, and a verdict you can defend.

This is a research screen, not a trading system and not investment
advice. Nothing here places a trade.

## In plain English

Wall Street quants do one loop, over and over: find an idea, test it
on past data the idea never saw, charge realistic costs, and kill it
if it does not hold up. This lab is that loop, with three ideas tested
and a fourth step that sizes the winner properly.

- **Factor backtester:** grade stocks on quality, growth, value,
  moat, and risk. Buy the top 20 every month. Ask: did that beat
  the S&P 500 after costs?
- **Pairs scanner:** find two stocks that usually move together.
  When they split apart, bet they come back together.
- **Earnings drift:** when a company beats earnings, does the stock
  keep drifting up for weeks after?
- **Portfolio optimizer:** once you have picks, how much money goes
  in each one? Equal weight, or sized by risk?
- **Daily run (`run_daily.py`):** every morning, one page with
  today's factor picks, pairs to watch, earnings due, target
  weights, risk, and what changed since yesterday.

## What worked, and what did not (real numbers, run 28 Nov 2026)

| Module | Out-of-sample verdict | Numbers |
|---|---|---|
| Factor v1 (32 large caps) | **Worked.** Beat SPY out-of-sample. | OOS 2022-Oct 2026: CAGR 18.7%, Sharpe 1.16, max drawdown -21.7%, vs SPY 11.5%, 0.78, -20.2%. Full 2017-Oct 2026: 584% total, CAGR 22.2%, Sharpe 1.34. Costs 10 bps, turnover 74.6%/yr. |
| Factor v2 (72 names, six-factor, sector-neutral) | **Promising, not proven.** | Full-period six-factor: CAGR 20.1%, Sharpe 1.15, max drawdown -21.4%. Fama-French 5 alpha 4.44%/yr, t=2.28, p=0.025. Significant raw, NOT after Bonferroni correction (p=0.107). Bootstrap 95% CI for annualised excess: -0.5% to +10.0%. Walk-forward: excess was negative in 2024 and 2025 for the sector-neutral version. |
| Pairs scanner | **Flat.** | Only 1 of 90 same-sector pairs significant in-sample (MA/V, p=0.033). Out-of-sample portfolio: Sharpe 0.04, +0.13% total, 18 trades. The one significant pair lost money out-of-sample. |
| Earnings drift | **Failed.** | 553 real earnings events, 2022-2026. Long-short: -14.6% total, Sharpe -0.08, max drawdown -32.7%. SPY over the same period: +72.9%. The spread flips sign by period and horizon, which is noise, not an edge. |
| Portfolio optimizer | **Complexity did not earn.** | Out-of-sample Sharpe: equal weight 1.16, risk parity 1.11, inverse-vol 1.02, mean-variance 0.88, Black-Litterman 1.01. Bootstrap: none of the Sharpe gaps vs equal weight is significant (p 0.26-0.84). Equal weight vs SPY IS significant (diff 0.38, p=0.006). Mean-variance had the smallest drawdown (-14.0% vs -21.7%), so risk sizing buys smoothness, not return. |

The lesson, in one line: **one idea worked, two did not, and the
fancy position sizing did not beat simple equal weight.** That is
what a trading floor wants to hear, and it is why the daily report
leads with the factor and treats pairs and earnings as watch only.

## In PhD terms

- **Point-in-time only.** A fiscal year counts only after its 10-K
  filing date. Momentum is 12-1 (skips the last month). No lookahead.
- **Out-of-sample judged, in-sample shown for context.** v1 split:
  2017-2021 in-sample, 2022 onward out-of-sample. v2 adds rolling
  3-year train / 1-year test walk-forward with a 1-month purge gap.
- **Costs charged.** Factor 10 bps per dollar traded, pairs 10 bps
  round trip, earnings 20 bps round trip. Turnover reported.
- **Significance, not just returns.** Newey-West t-stats, bootstrap
  (2,000 resamples) and permutation tests, Benjamini-Hochberg and
  Bonferroni multiple-testing correction, and a Fama-French 5-factor
  spanning regression (alpha, t-stat, R-squared). The v2 six-factor
  alpha is 4.44%/yr, t=2.28, p=0.025, R-squared 0.88: real, but
  fragile under multiple-testing correction.
- **Robustness shown, including where it breaks.** Subperiods,
  sector mix, sensitivity to top-n / costs / rebalance frequency,
  weight stability under covariance perturbation, Ledoit-Wolf
  shrinkage (which did not help here: MV-LW Sharpe 0.87 vs
  MV-sample 0.87 out-of-sample).
- **Known gaps, stated plainly.** Survivorship bias: the universes
  are today's large/mid caps; delisted names (ATVI, TWTR, JNPR,
  ANSS) could not be backtested from free data, so the bias is
  measured and flagged, not fixed. No RED-flag veto in the
  backtester. Valuation uses earnings yield, not EBIT/EV. No taxes,
  no slippage beyond the stated bps, no market impact, cash earns 0%.

## How to run it

```bash
cd ~/workspace/quant-lab
pip install -r requirements.txt

python3 run_daily.py              # the daily run, live data
python3 run_daily.py --quick      # prices only, 6 months, skip the earnings calendar
python3 run_daily.py --full       # daily run PLUS re-runs all five module backtests (minutes)
python3 run_daily.py --sample     # no network: report from the last backtest files, labelled SAMPLE
```

The daily run writes:

- `results/daily_report.md` - the one-page morning report
- `results/daily_signals.json` - the same signals, machine-readable
- `results/daily_state.json` - yesterday's picks and weights, so
  tomorrow's report can say what changed (local only, gitignored)

First run takes a few minutes: it downloads prices for ~90 tickers
and reads the cached EDGAR fundamentals. Later runs reuse the cache.
The earnings calendar step is the slowest part; `--quick` skips it.

## How the daily run works

1. **Factor picks.** The five-factor Model Score is recomputed at
   the last month-end, reusing `factor-backtester/` code and its
   cached EDGAR data. Picks only change monthly, so the daily report
   shows the current month's list. If fundamentals are unavailable,
   it falls back to a price-only momentum + low-vol screen, and the
   report says so. If even that fails, it reuses the holdings from
   the last full backtest run, and the report says they may be stale.
2. **Pairs.** Current z-score for the top 5 scanned pairs, using
   the frozen 2023-24 hedge ratios and spread stds and today's
   closes. Enter at |z| >= 2, exit at 0, stop at |z| >= 4, max 60 days.
3. **Earnings.** Who reports in the next 7 days, plus each name's
   last EPS surprise and next-day reaction.
4. **Target weights.** Default is equal weight on the factor top 20,
   because that won out-of-sample. Inverse-vol weights are shown
   for comparison. Vol targeting (15% target) and the drawdown
   brake (halve exposure more than 15% below peak) set the applied
   exposure, and the cash percentage that implies.
5. **What changed.** Adds/drops in the top 20, weight moves over
   1pp, pairs z-moves over 0.5, vs yesterday's state file.

If live prices cannot be fetched at all, the report is labelled
SAMPLE / STALE, built only from the last backtest result files, and
no new signals are printed. The state file is not updated in that
case, so a failed run can never masquerade as a quiet day.

## Change one file, not five: `config.yaml`

Universe, top-N, costs, pairs entry/exit/stop, earnings lookahead,
target vol, max weight, sector cap, drawdown brake, lookback days.
`run_daily.py` reads it every run. If PyYAML is missing it uses the
built-in defaults (which match `config.yaml`) and warns.

## Modules

| Folder | What it is | Run it |
|---|---|---|
| `factor-backtester/` | v1: five-factor, 32 large caps, 115 months | `python3 backtest.py` |
| `factor-backtester-v2/` | v2: 72 names, sector-neutral, six-factor, PhD stats, walk-forward | `python3 backtest_v2.py` |
| `pairs-scanner/` | Engle-Granger cointegration scan + OOS backtest | `python3 scan.py`, then `python3 backtest_pairs.py --top 5` |
| `earnings-drift/` | PEAD backtest, true EPS surprise, 553 events | `python3 earnings_drift.py` |
| `portfolio-optimizer/` | EQ / inverse-vol / mean-variance / risk parity + PhD upgrade (shrinkage, Black-Litterman, bootstrap, CVaR) | `python3 optimize.py`, `python3 phd.py` |

Each module keeps its own README with its method, results, and
caveats. Read those before believing any number here.

## What is NOT in here

No options system (deliberately not built: no free historical
options data for honest backtesting). No HFT, no intraday trading,
no leverage, no shorting in the factor portfolio. No live trading,
no broker connection. This lab finds and tests ideas; it does not
place trades.
