# Quant Lab: Factor Backtester v2 — One-Page Summary

Run Nov 28, 2026. 115 months, Apr 2017-Oct 2026. 72 liquid US names (32 large + 40 mid caps), top 20, equal weight, monthly rebalance, 10 bps per dollar traded.

## Verdict in one paragraph

The factor beats the market long-only, but the evidence is suggestive, not proven. Sector-neutral top 20: 19.8% CAGR vs SPY 14.7%, Sharpe 1.16 vs 0.96, max drawdown -21.7% vs -23.9%. Excess return t-stat (Newey-West) 1.89, p=0.0613 raw, p=0.0613 after Benjamini-Hochberg, p=0.3678 after Bonferroni: significant at 10%, not at 5% after correction. The 6-factor version is stronger (t=2.4, p=0.0178, BH p=0.0267). Most of the edge loads on the Fama-French profitability factor (RMW beta 0.405); the leftover alpha is 4.4%/yr, t=1.92, p=0.0574: borderline, not a clean win.

## What would change my mind (falsification)

- If the next 2 walk-forward years both print negative excess, the 2024-2025 fade is a regime break, not noise.
- If a survivorship-free universe (with delisted names) kills the excess, the edge was universe selection, not ranking.
- If the top-minus-bottom spread stays negative for another year, stop calling this stock-picking: it is a long-only tilt.

## The three numbers that matter

1. Excess vs SPY: +5.1% a year after costs (bootstrap 95% CI -0.5% to 10.0%).
2. Walk-forward: sector-neutral excess was positive in 5 of 7 test years; negative in 2024 (-9.1%) and 2025 (-8.1%).
3. Long-short spread (top minus bottom): -0.1% at 1 month, -2.1% at 12 months. It does not work as a long-short. Trade it long-only or not at all.

## Trading-floor checks

- Signal decay: the ranking edge is gone within a month in a static hold (spread -0.1% at 1m, hit rate 48%); monthly refresh is what keeps the portfolio fresh. Top-vs-SPY keeps growing with horizon (+4.4% at 12m), so the tilt persists even as the ranking spread inverts.
- Execution: median ADV $402,457,913 a day, smallest name $82,778,643 (EMN). At a $100M fund, square-root impact is ~4 bps at Y=0.5 and the CAGR barely moves. Costs are not what kills this. Flat-cost check: even at 50 bps the top-20 monthly still earns 19.1% CAGR.
- Robustness: top-30 monthly is the best cell (20.6% CAGR). No cell in the 24-cell grid goes negative on excess. The fragility is in the spread and the universe, not the costs.
- Sector mix of holdings: Technology 20%, Healthcare 16%, Utilities 0.9% (almost never picked).

## Today's signal

Run `python3 signals.py` for the live list. As of the last run (Nov 27, 2026): top picks DVN, EQT, MRK, MSFT (sector-neutral score 87); largest sector Energy, 4 of 20; 3 new names vs last month (15% churn); single-name weight 5.0%, exactly on the 5% cap. Full list in results/signals_today.txt.

## PhD tables underneath

- Significance, multiple testing, bootstrap, permutation: summary_v2.json > significance / bootstrap_headline / permutation_headline (6 tests in the family).
- Spanning (Fama-French 5, real Dartmouth data): summary_v2.json > spanning_fama_french_5.
- Walk-forward (3yr train / 1yr test): walk_forward.csv.
- Robustness grid (top-n x cost x frequency): robustness.csv.
- Signal decay (1/3/6/12m holds): decay.csv, decay_summary.json.
- Execution / market impact: execution.csv, execution_summary.json.
- Equity curves and monthly returns: equity_curve_v2.csv, monthly_returns_*.csv.

## Honest limits (read before trading anything)

- Survivorship bias is NOT fixed. Free yfinance returns no price history for delisted names (ATVI, TWTR, JNPR, ANSS all attempted, all unusable), so dead companies are still missing and every number is flattered by that. The decay result (bottom 20 beats top 20) hints the long-only excess is partly universe selection.
- No HFT or latency edge, no claim of beating Citadel. This is a monthly screen on public filings, tradeable by anyone with a brokerage account and patience.
- Scoring rules were written by someone who had seen markets through 2026, so out-of-sample is strong evidence, not proof. No taxes, no borrow costs, no market impact beyond the modelled estimate.
- Not investment advice.