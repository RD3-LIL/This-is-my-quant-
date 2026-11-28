# Factor re-run on fixed EDGAR data

Date: Nov 28, 2026. Question: the factor backtests v1 and v2 were run on
contaminated EDGAR data. Phase 1 fixed the extractor. What happens to the
numbers when you re-run the exact same backtests on the fixed data?

Short answer: it depends on the strategy, and the honest answer is mixed.
Fixing the data **hurt** three of the four strategies out of sample and
**helped** one a lot. The picks changed a lot in every case, so the old
numbers were partly measuring bad data, not the model.

## What changed in the data (from data-quality/, the Phase 1 audit)

- Wrong-year keying fixed: Mastercard 2010 revenue was $1.44B (one quarter),
  now $5.54B (full year). Suspect revenue drops fell from 44 to 3, all real.
- Restatement lookahead fixed: earliest-filed value wins (Devon 2016 $12.2B
  as reported, not $6.75B restated).
- Tag conflicts resolved per ticker (CFG 2018, PG 2012, EQT 2022-23).
- XOM was mapped to a subsidiary with zero usable rows and fell back to
  yfinance (about 5 years only). It is now the real Exxon Mobil, CIK 34088,
  with 19 fiscal years.
- Liabilities missing fell 36.3% to 5.3% (nine tickers had no Liabilities tag
  at all); shares missing fell 10.1% to 0.8% (META, ACN, MA, V were nearly
  all missing); revenue missing fell 8.5% to 1.1%.

## Method (so this can be checked)

- Original code untouched: `factor-backtester/backtest.py` and
  `factor-backtester-v2/backtest_v2.py` ran as-is. Scoring, universe,
  monthly rebalance, top 20, equal weight, 10 bps costs, and windows are
  unchanged. Only the extractor was swapped, via `rerun_fixed.py`, which
  patches in `data-quality/factors_fixed.py` with each ticker's calibrated
  revenue tiebreak from `revenue_tag_map.json`.
- Same window as the originals: Apr 2017 to Oct 2026, 115 months.
  End pinned to 2026-10-31 even though the price cache now runs to Nov 27.
- Offline: cached EDGAR blobs (corrected XOM blob first), cached prices,
  cached Fama-French factors. The yfinance fundamentals fallback was
  replaced by a stub that raises if called; it never fired.
- Original `results/` folders untouched (verified by file timestamps).
  New outputs are in `results_v1/` and `results_v2/` here.
- Determinism: the full re-run was executed twice; `summary.json`,
  `summary_v2.json` and `walk_forward.csv` were byte-identical both times.
- SPY is identical old vs new in every window (same prices, same window),
  so every change below comes from fundamentals, not prices.
- `compare.py` rebuilds the comparison table from the result files;
  `comparison.json` is its output.

## Headline comparison (CAGR, Sharpe, max drawdown)

### v1, 32 names, five-factor

| Window | Old total / CAGR / Sharpe / DD | New total / CAGR / Sharpe / DD | Change in CAGR |
|---|---|---|---|
| Full | 584.1% / 22.2% / 1.34 / -25.5% | 528.8% / 21.1% / 1.28 / -26.7% | -1.1 pp |
| In-sample 2017-21 | 198.5% / 25.9% / 1.51 / -17.1% | 194.8% / 25.6% / 1.50 / -15.2% | -0.3 pp |
| Out-of-sample 2022+ | 129.2% / 18.7% / 1.16 / -21.7% | 113.3% / 17.0% / 1.06 / -21.6% | **-1.8 pp** |

Out-of-sample excess over SPY (11.5% CAGR): 7.2 pp/yr old, **5.5 pp/yr new**.
Turnover rose 74.6% to 88.7% a year. Holdings overlap old vs new: Jaccard 0.74.

### v2, 72 names, three variants

| Strategy | Window | Old CAGR / Sharpe | New CAGR / Sharpe | Change |
|---|---|---|---|---|
| v1 five-factor | Full | 19.6% / 1.12 | 21.6% / 1.15 | +2.0 pp |
| v1 five-factor | In-sample | 24.2% / 1.35 | 29.8% / 1.48 | +5.6 pp |
| v1 five-factor | Out-of-sample | 15.2% / 0.90 | 14.0% / 0.81 | **-1.2 pp** |
| **Sector-neutral** | Full | 19.8% / 1.16 | **24.4% / 1.30** | **+4.5 pp** |
| **Sector-neutral** | In-sample | 27.3% / 1.53 | **32.5% / 1.62** | **+5.2 pp** |
| **Sector-neutral** | Out-of-sample | 12.9% / 0.80 | **16.8% / 0.97** | **+4.0 pp** |
| Six-factor | Full | 20.1% / 1.15 | 20.7% / 1.16 | +0.6 pp |
| Six-factor | In-sample | 25.7% / 1.43 | 28.8% / 1.55 | +3.1 pp |
| Six-factor | Out-of-sample | 14.9% / 0.87 | 13.3% / 0.78 | **-1.7 pp** |

Out-of-sample excess over SPY (11.5% CAGR): v1 five-factor 3.7 pp old, 2.5 pp
new; sector-neutral 1.4 pp old, **5.3 pp new**; six-factor 3.4 pp old,
1.8 pp new. Sector-neutral max drawdown improved -21.7% to -17.1% full
period, -18.6% to -16.0% out of sample. The other two variants' drawdowns
got slightly worse.

The pattern to notice: the full-period gains for the 72-name strategies
are mostly in-sample (+3 to +6 pp), while out of sample three of four
strategies fell. Only sector-neutral improved out of sample. Do not read
the full-period jump as proof the factor got stronger; most of it is the
2017-2021 window, where the contaminated rows were concentrated.

## Significance: sector-neutral is now the only one that survives Bonferroni

Excess return vs SPY, full period, Newey-West t-stats (family of 6 tests):

| Strategy | Old mean / t / p / Bonferroni p | New mean / t / p / Bonferroni p |
|---|---|---|
| v1 five-factor (72) | 4.5% / 2.15 / 0.034 / 0.203 | 6.4% / 2.29 / 0.024 / 0.142 |
| Sector-neutral | 4.7% / 1.89 / 0.061 / 0.368 | **8.6% / 2.98 / 0.0035 / 0.021** |
| Six-factor | 5.0% / 2.40 / 0.018 / 0.107 | 5.6% / 2.15 / 0.034 / 0.203 |

Fama-French 5-factor alpha (annualised): v1 five-factor 3.8% (t 1.95,
p 0.054) to 5.2% (t 2.60, p 0.011); sector-neutral 4.4% (t 1.92, p 0.057)
to **7.6% (t 3.40, p 0.001)**, R-squared 0.851, still mostly a profitability
(RMW beta 0.43) tilt; six-factor 4.4% (t 2.28, p 0.025) to 4.5% (t 2.33,
p 0.022). Bootstrap 95% CI for sector-neutral annualised excess: old
-0.5% to +10.0% (p 0.041), new **+2.8% to +14.8% (p 0.002)**.

Walk-forward sector-neutral excess vs SPY by test year, old to new:
2020 +11.3% to +17.5%, 2021 +9.5% to +10.0%, 2022 +5.9% to +18.5%,
2023 +1.2% to +2.9%, 2024 -9.1% to -10.8%, 2025 -8.1% to -6.8%,
2026 +18.3% to +21.8%. Positive in 5 of 7 years, same as before; 2024-25
still negative.

Robustness grid (sector-neutral, top_n 10/20/30 x cost 0/10/25/50 bps x
monthly/quarterly): excess improves in all 16 top-10 and top-20 cells
(+2.1 to +5.8 pp) and is flat at top-30 (-0.4 to +0.4 pp). All 24 cells
stay positive, as before.

## What drove the change (holdings, not hand-waving)

Holdings overlap old vs new is low: Jaccard 0.74 on 32 names, 0.47-0.51
on 72 names. The fix did not nudge scores; it re-picked the portfolio.

Biggest selection-frequency gains (months held, out of 115), sector-neutral:
DECK +84, UHS +82, XOM +60, LEN +50, MA +49, V +45. Biggest losses:
ULTA -57, DVA -54, EXPD -51, UNH -43, BURL -41, GWW -41. In v1-32:
XOM +65, ACN +34, MSFT +28; JPM -46, PEP -37, BAC -34.

Why those names moved:

- **XOM**: old data was a yfinance fallback with about 5 years, so XOM was
  effectively unscorable before ~2021. It now has 19 EDGAR years and is
  held 47 of 58 out-of-sample months in sector-neutral (was 9). Its own
  return while held averaged 3.08% a month in that window, but its direct
  contribution to the new portfolio's out-of-sample total is only about
  +3 pp; the rest of the +32.5 pp total-return gap vs the old portfolio
  comes from the broad reshuffle below, not one lucky stock.
- **MA and V**: shares outstanding were 94% missing, so earnings yield
  (valuation) was a neutral 3 for almost every year. Now 0% missing, so
  valuation is a real score. MA is held all 58 out-of-sample months (was
  23), V 50 of 58 (was 25).
- **DECK, UHS, GWW, EXPD**: liabilities were 100% missing, so the leverage
  half of the Risk score was a neutral 3. Now about 5% missing. DECK is
  held all 58 out-of-sample months (was 19), UHS 40 of 58 (was 1).
- **Revenue drops**: DECK, GWW, EXPD, ULTA, MA and V each had a suspect
  over-50% revenue drop under the old extractor (a quarterly value picked
  by accident, killing the growth score). All are 0 under the fix. DVA
  revenue missing fell 52.9% to 15.8%.
- **The other side**: JPM, PEP, BAC, UNH, PG, GWW and EXPD were favourites
  under the contaminated data and lost 20-60 months of selection each.
  The old data had been flattering them.

Sector mix (sector-neutral): Energy 7.9% to 11.0%, Healthcare 16.1% to
17.4%, Technology 20.0% to 18.3%.

## Caveats, stated plainly

1. **Survivorship bias is still NOT fixed.** This re-run fixes the living
   companies' numbers; dead companies are still absent. The Phase 1 bound
   (data-quality/results.md) is 0.4 to 1.3 pp/yr of overstatement, up to
   2.5 pp/yr worst case, against the old 4.67 pp/yr full-period excess.
   Applied to the new out-of-sample excesses, that leaves roughly 3.0-5.1
   pp/yr for v1-32 (from 5.5) and roughly 2.8-4.9 pp/yr for sector-neutral
   (from 5.3). Still positive, still smaller. The bound was calibrated on
   the old numbers, so treat it as the same ballpark, not a precise
   deduction from the new ones.
2. **Three of four out-of-sample results fell.** The fix removed bad data
   that had been helping as often as hurting. The in-sample improvement
   (+3 to +6 pp) is where most of the full-period gain sits, and
   in-sample is the window the rules were built on, so it is the least
   trustworthy part of the improvement.
3. **Sector-neutral is the one clean win, but it is one variant.** Its
   out-of-sample excess went from 1.4 pp to 5.3 pp, its alpha from 4.4%
   (p 0.057) to 7.6% (p 0.001), and it now survives Bonferroni. That is
   a real strengthening, and it comes with a mechanism (liabilities and
   shares were missing for the names it now picks). It is still one
   strategy on 115 months, and 2024-25 walk-forward is still negative.
4. **Costs are still 10 bps and turnover is similar** (sector-neutral
   150.3% to 143.5% a year; v1-32 rose 74.6% to 88.7%), so the change is
   not a turnover artefact.
5. **EBIT is still 25% missing**, which blocks any future EBIT-based
   factor but does not affect this scoring.

## Verdict

On fixed data the factor is still there, just re-priced. The 32-name
five-factor drops out of sample (18.7% to 17.0% CAGR, 5.5 pp over SPY
before the survivorship haircut). The 72-name sector-neutral version is
materially stronger than reported before (19.8% to 24.4% CAGR full
period, 12.9% to 16.8% out of sample, alpha 7.6% with t 3.4), and it is
the only variant that now clears Bonferroni. The six-factor and
72-name five-factor versions are roughly unchanged out of sample.
If one variant is carried forward, it is sector-neutral, with the
survivorship haircut still applied and the 2024-25 fade watched.

## Files

- `rerun_fixed.py` - the rerun driver (patches the fixed extractor into
  the original backtests, writes to results_v1/ and results_v2/).
- `compare.py` - rebuilds the old-vs-new table from the result files.
- `comparison.json` - machine-readable old vs new (metrics, significance,
  spanning, bootstrap, walk-forward).
- `results_v1/summary.json`, `results_v1/monthly_returns.csv`,
  `results_v1/equity_curve.csv` - v1 rerun outputs.
- `results_v2/summary_v2.json`, `results_v2/monthly_returns_*.csv`,
  `results_v2/equity_curve_v2.csv`, `results_v2/walk_forward.csv`,
  `results_v2/robustness.csv`, `results_v2/sector_mix.csv` - v2 rerun outputs.
- Originals, untouched: `../factor-backtester/results/`,
  `../factor-backtester-v2/results/`.
