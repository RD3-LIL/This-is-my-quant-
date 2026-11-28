# Earnings Drift v2: EPS + Revenue + Guidance

## What is this, in plain English?

v1 tested earnings drift (PEAD) using only the EPS surprise: beat or
miss vs the analyst estimate, then hold for 20 days. It failed.
Long-short lost 14.6%, Sharpe -0.08.

But EPS is a thin signal. A stock can beat EPS and still fall 20%
because revenue missed or guidance was weak. So v2 asks: **does
adding revenue and guidance rescue it?**

## Short answer

**No. Not on these large caps, in this period.**

- Revenue alone does not predict the drift at all (correlation with
  the 20-day return: -0.05).
- EPS + revenue combined is the best of the clean signals, but it is
  weak and inconsistent: long-short +14.8% full period, Sharpe 0.24,
  and it was *negative* in-sample (-3.2%) and positive
  out-of-sample (+18.6%). A signal that flips sign between periods
  is not an edge, it is noise with a good recent run.
- The guidance proxy looks good out-of-sample (+28% to +30%,
  Sharpe 0.65-0.67) but was *negative* in-sample (-20% to -23%).
  Same flip. And the proxy is not really guidance: EPS explains
  only 1% of the earnings-day move, so the proxy is basically "buy
  stocks that went up the day after earnings". Its out-of-sample
  profit came from the short side (losers kept falling), while its
  long side *lost* 26-30% out-of-sample.
- Nothing here beats SPY buy-and-hold (+72.9%) on a risk-adjusted
  basis. The long-only high-revenue-growth portfolio made +101.6%,
  but that is growth-stock beta in a bull market, not drift: its
  Sharpe (0.72) is no better than the market's, and its long-short
  version lost money out-of-sample.

A clean "no" again, but a more informative one: the failure is not
that we measured EPS badly. It is that on 2020s large caps, the
information in earnings is in the price within a day, and what is
left over 20 days is noise.

## How to run it

```bash
cd earnings-drift-v2
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python earnings_drift_v2.py          # full run, about 2 minutes
python earnings_drift_v2.py --quick  # 10 tickers, fast test
```

Outputs go in `results/`:

| File | What it is |
|---|---|
| `events.csv` | One row per event: EPS surprise, revenue YoY, guidance proxy, entry price, forward returns |
| `deciles.csv` | Mean forward return per decile, per signal, in-sample vs out-of-sample |
| `daily_A.csv` ... `daily_E.csv` | Daily long-short portfolio return, one file per signal |
| `summary.json` | Every headline number, machine readable |
| `results.md` | The same numbers in plain text |

## The signals

Same universe and rules as v1 (30 liquid large caps, 2022-01-01 to
2026-11-28, entry at the close of the first trading day after
earnings, no lookahead, decile cutoffs learned in-sample only
2022-2024, 20 bps round-trip costs, 20-day hold, long top decile /
short bottom decile, equal weight):

- **A. EPS only** (v1 baseline, replicated): surprise =
  (Reported EPS - Estimated EPS) / |Estimated EPS|, winsorised at
  +/-30%, events with |EPS estimate| < $0.50 dropped.
- **B. Revenue YoY only**: reported quarterly revenue vs the same
  quarter last year, from SEC EDGAR (see below), winsorised at
  -30% / +60%. This is *reported* revenue growth, **not** a
  surprise vs consensus.
- **C. Combined EPS + Revenue**: average of the in-sample z-scores
  of A and B.
- **D. Guidance proxy, entry at entry close**: residual from
  regressing the entry-day price reaction on the EPS surprise
  (OLS, fitted in-sample only). The residual is everything the
  market learned that EPS does not explain: revenue, guidance,
  the call. Labelled PROXY everywhere.
- **E. Guidance proxy, lagged**: same signal as D, but entry one
  close later. The clean version: it shows how much of the effect
  survives when you do not trade on the reaction itself.

## Revenue: what free data can and cannot do

**True revenue surprise (reported vs analyst estimate) is not
available free, and this project proves it rather than faking it.**
`get_earnings_dates()` returns EPS only. `Ticker.info` has a
`revenueEstimate` field, but it was None on probe for these tickers,
and even when present it is the *current* quarter's estimate, not a
historical series, so it cannot be joined to past earnings.
True revenue-surprise coverage is therefore **0 of 554 events**,
and the script prints that number instead of inventing estimates.

What *is* available free is reported revenue, and getting it took
real work. yfinance's quarterly income statement only keeps ~6
quarters of history: using it, revenue YoY could be computed for
only 12 of 175 events in the quick test. The fix is SEC EDGAR
Company Facts, the same source the factor backtester uses:

- 29 of 30 tickers now have 43-75 quarters of revenue, back to
  2008. Coverage: **535 of 554 events (97%)** have revenue YoY.
  The one gap is XOM: EDGAR returns only 8 revenue entries for
  it, so it falls back to yfinance and only 1 of 20 XOM events has
  revenue YoY.
- EDGAR quirk, handled in the code: each quarter-end appears with
  two values, the standalone quarter and the year-to-date total
  (AAPL Mar 2024: 90.75B standalone, 210.33B YTD). The standalone
  value is the smaller one. Q4 has no standalone entry; it is
  derived as FY total minus Q3 YTD. Values come from the earliest
  filing reporting that quarter, so later restatements do not leak
  into the past.
- Companies switch revenue tags over time (MSFT's `Revenues`
  stops in 2010, JPM's in 2014; banks use
  `RevenuesNetOfInterestExpense`). Tags are merged only where
  they agree on overlapping quarters (median difference under
  2%); a bank's gross and net tags are never mixed. Two real bugs
  were caught and fixed during this work: first-tag-wins truncated
  MSFT to 2010 and JPM to 2014, and single-tag selection then
  truncated AAPL to 2018.
- Validation: EDGAR vs yfinance agree within 2% on 80 of 88
  overlapping quarters.

## Guidance proxy: what it really is

The in-sample regression is:

```
reaction = -0.0002 + 0.0007 * surprise_pct,  R-squared = 0.010
```

EPS surprise explains **1%** of the earnings-day price move.
That is the most important number in v2: the market's reaction to
earnings is almost entirely about things other than the EPS beat.
The guidance proxy (the residual) is therefore 99% "everything
else", and its correlation with revenue YoY is -0.02, so it does
not even capture revenue news specifically. It is best read as
"the market's verdict on the whole release", not as guidance.

Timing warning: the proxy is only fully known at the entry close,
the same close signal D trades at. Signal E (lagged one close)
exists to keep the comparison honest, and it performs almost
identically out-of-sample (+30.1% vs +28.3%), so the effect is
not just the entry-day move. But both versions failed
in-sample, so neither is a stable edge.

## Real results (full 30-ticker run)

- **Events:** 554 with a real EPS surprise (322 in-sample, 232
  out-of-sample; v1 had 553, the extra event is AVGO Sep 2026,
  which yfinance added since v1 ran). 535 with revenue YoY.
- **Signal correlations** (full sample):

  | Signal | Corr vs reaction | Corr vs 20d return |
  |---|---|---|
  | A. EPS | +0.15 | +0.04 |
  | B. Revenue YoY | -0.00 | -0.05 |
  | C. Combined | +0.11 | +0.01 |
  | D/E. Guidance proxy | +0.99 | +0.05 |

  The +0.99 for D/E is mechanical: the proxy is built from the
  reaction. Revenue YoY correlates with *nothing* here.
- **Daily long-short portfolio, 20-day hold:**

  | Signal | Full total | Full Sharpe | OOS total | OOS Sharpe | Max DD |
  |---|---|---|---|---|---|
  | A. EPS only | -19.1% | -0.13 | -10.8% | -0.19 | -36.4% |
  | B. Revenue YoY | +16.4% | +0.25 | -5.2% | +0.01 | -22.1% |
  | C. Combined | +14.8% | +0.24 | +18.6% | +0.51 | -27.5% |
  | D. Guidance proxy | -1.2% | +0.11 | +28.3% | +0.65 | -32.2% |
  | E. Guidance proxy, lagged | +4.4% | +0.15 | +30.1% | +0.67 | -34.8% |

  SPY buy-and-hold over the same period: **+72.9%**.
- **Long-short spread, top minus bottom decile, event level:**

  | Signal | 20d in-sample | 20d out-of-sample |
  |---|---|---|
  | A. EPS | -0.62% | +1.69% |
  | B. Revenue YoY | +0.75% | -3.73% |
  | C. Combined | -0.26% | +0.99% |
  | D/E. Guidance proxy | -2.66% | +3.68% |

  Every signal flips sign between periods at least once. That is
  noise, not an edge.
- **Where the guidance proxy's OOS profit came from:** the short
  side. Long-only top-decile guidance proxy lost 26-30%
  out-of-sample (Sharpe -0.5 to -0.6), while the long-short made
  +28-30%. In 2025-2026, day-after losers kept falling and
  day-after winners reversed. In-sample it was the reverse.
- **Long-only, for context:** revenue YoY top decile +101.6%
  (Sharpe 0.72), combined top decile +77.8% (0.62), EPS top decile
  +4.2% (0.14), SPY +72.9%. High revenue growth stocks went up
  because growth stocks went up, not because of drift.

## Replication note: v1 vs v2 EPS-only

v2's EPS-only portfolio (-19.1% full) is worse than v1's
(-14.6%), with identical code logic. The difference is data
drift, not a code change: yfinance revised a handful of
historical EPS surprises between Nov 28 and this run, changing
decile membership for a few events (one April 2026 short exists
in v1's run and not in v2's), plus one new AVGO event. The
verdict is unchanged: EPS-only PEAD fails. The drift itself is
a warning: yfinance's surprise series is not point-in-time
stable, and any PEAD result on it carries that wobble.

## Honest caveats

- **Large caps are the hardest test.** PEAD was found on small
  caps in the 1960s-80s. On 2020s large caps the move happens in
  minutes, and entering at the next day's close gives it up.
- **Revenue YoY is not a surprise.** It measures growth, not
  growth vs expectations. A company can grow revenue 20% and
  still miss the estimate. The true test needs consensus revenue
  estimates, which are not free.
- **The guidance proxy is not guidance.** It is the residual
  market reaction. It cannot tell you whether guidance was good,
  only that the market moved for reasons EPS does not explain.
- **Small, uneven samples.** About 33 events per decile
  in-sample. One or two big movers swing a decile mean by a
  percent or more. The 60-day out-of-sample spreads rest on as
  few as 12 bottom-decile events.
- **No risk adjustment, no shorting costs.** Returns are raw.
  Real shorting costs would make every long-short number here
  worse, not better.
- **This is research, not a trading recommendation.**

## What would make this stronger (next steps)

1. **Mid caps**, where PEAD is historically stronger and
   coverage is thinner. Same code, bigger universe.
2. **True revenue surprise and guidance**, from a paid source
   or from earnings-call transcripts. That is where free data
   runs out, and v2 documents exactly where.
3. **SUE** (standardised unexpected earnings): surprise divided
   by analyst estimate dispersion. Needs dispersion data, which
   yfinance does not provide.
4. **Enter at the next open** instead of the next close, to see
   how much of the drift is the overnight gap. Legitimate
   sensitivity test, as long as open prices are used.

## Files

- `earnings_drift_v2.py` — the whole backtest, commented for a non-coder
- `README.md` — this file
- `requirements.txt` — yfinance, pandas, numpy
- `results/` — output of the full run (see the tables above)
- `data/cache/` — cached EDGAR Company Facts (gitignored, delete to refetch)
