# Survivorship bias audit

Plain-English version. The numbers are in `results.md`; this file
explains what they mean.

## What survivorship bias is

Imagine you want to know whether a stock-picking strategy worked over
the last ten years. You take the 72 stocks you would pick from today,
look at how they did over the last ten years, and the strategy looks
great.

The problem: you picked those 72 stocks because they are alive today.
Companies that went bankrupt, got bought out, or shrank so much they
were kicked out of the index are not in your list, because they are
not around anymore to be picked. You tested your strategy on the
winners only. That makes the past look better than it was. That is
survivorship bias.

It is the same mistake as judging a poker strategy by interviewing
only the players still at the table at 2am.

## What we found

**A lot of companies died.** From April 2017 to October 2026, 180
companies left the S&P 500 and stopped trading under their old ticker.
That is about 19 per year. Over half (102) were kicked out because
their market value shrank. Most of the rest (74) were bought out.
Four failed outright, including the three banks that collapsed in
spring 2023. About a third of the entire index turned over in eight
years.

**The dead ones were terrible investments.** We could still get prices
for 12 of the companies that were kicked out but kept trading (Macy's,
Kohl's, Lumen, Coty, and the rest). An equal-weight basket of those 12
lost 5.9% over nine and a half years, while the S&P 500 gained 268%
and the basket of the 72 surviving names gained 492%. The kicked-out
names did not just underperform a little. They lost money over a
decade when the market nearly quadrupled.

**The year before they were kicked out was brutal.** In the 12 months
before removal, each of those 12 names underperformed the market by
57% on average. Every single one was negative, from 34% behind to
89% behind. That is the window a fair backtest would have held them
in, and it is the window our backtest never saw.

**Free data cannot bring the dead ones back.** We tested 46 dead or
demoted tickers on yfinance. The bought-out and failed ones almost
never return any prices: 26 of 29 tested return nothing. Three more
return prices, but they belong to a different company that later
reused the same ticker symbol, which is a trap if you do not check
the dates. Only the kicked-out-but-still-trading names have usable
free prices, and even there 5 of 17 are missing.

**The project's own data loader cannot see dead names either.** It
looks up a company's SEC filings by its ticker symbol, using the
SEC's current ticker list. Half of the removed tickers (98 of 191)
are not in that list anymore, so the lookup fails before it even
starts, even though the filings still exist.

## How big is the bias, in plain numbers

The factor backtest reports 4.67 percentage points per year of extra
return over the S&P 500. Our best estimate is that survivorship bias
accounts for about 0.4 to 1.3 points of that per year if you use an
outside study's numbers, or about 1.3 to 2.5 points if you use our own
measured returns for the dying names. Either way, the bias is roughly
a quarter to a half of the reported extra return. It is the biggest
known overstatement in the backtest.

But it does not wipe the result out. Even after subtracting the bias,
the factor would still show roughly 2 to 4 points per year of extra
return. The strategy looks real, just less good than the headline
number says.

## What we could and could not fix

**What we could do with free data:**

- List every company that left the index, with why and when
  (`delisted.csv`).
- Measure exactly how badly the kicked-out names did, using the ones
  that still trade (`results/demoted_returns.csv`).
- Put a defensible bound on the bias, with the assumptions written
  out (`bias_audit.py`).
- Show that the project's ticker-based SEC lookup misses half the
  dead names, which is a fixable design flaw (look companies up by
  their permanent SEC number, the CIK, not by ticker).

**What we could not do with free data:**

- Re-run the backtest with the dead companies included. Their prices
  are not available for free. Without prices, there is no re-run,
  only a bound.
- Measure the offsetting effect: 41% of the companies that left were
  bought out, usually at a premium, and the backtest never got those
  premiums either. That pushes the bias the other way, and we cannot
  size it without the dead companies' prices.

**What paid data would fix it:**

CRSP (the standard academic stock price database) keeps prices for
dead companies, including the final exit price when a company fails.
Compustat keeps point-in-time financial statements. With those two,
you rebuild the universe as it actually looked on each rebalance
date, dead companies included, and re-run the backtest properly.
That is what a real quant shop does, and it is the main thing
separating this backtest from theirs. There is no free source that
closes this gap: the free price feeds all have the same delisting
holes.

## Files

- `delisted.csv`: the 191 removals.
- `bias_audit.py`: the script that computes everything in `results.md`.
- `results.md`: the full numbers, tables, and sources.
- `results/bias_summary.json`: the same numbers in machine-readable form.
- `results/price_probe.csv`: which dead tickers still have free prices.
- `results/demoted_returns.csv`: per-name returns before and after removal.
- `price_probe.py`: the price availability probe.

---

# EDGAR point-in-time audit

Plain-English version. The numbers are in `coverage.csv`; this file
explains what they mean. Run the audit with `python3 audit_edgar.py`
and the tests with `python3 -m unittest test_data_quality` (both
offline, from the cached EDGAR blobs; no network).

## What was wrong with the old data

The factor backtester reads company financials from the SEC's EDGAR
database. The old extractor had four bugs, all proven from the cached
filings, not guessed:

**1. It keyed every value by the wrong year.** EDGAR's `fy` field is
the fiscal year of the *filing*, not of the value. A 10-K filed in
2010 contains comparative columns for 2008, 2009 and 2010, plus
quarterly breakdowns, all tagged the same way. Keying by `fy` picked
an arbitrary row out of about 11 candidates, often a quarterly
value: Mastercard's 2010 revenue came out as $1.44B (one quarter)
instead of $5.54B (the full year). The fix keys by period-end date
and keeps only annual rows, identified by duration (300 to 400 days
for a full year, about 90 for a quarter).

**2. It used restated values, which is lookahead.** Later filings
restate earlier years down after divestitures. Devon 2016 revenue is
$12.2B as originally filed in 2017 and $6.75B as restated in 2019;
using the restated number at a 2017 rebalance means using
information nobody had yet. The fix takes the earliest-filed annual
value: the as-reported number the market could have known.

**3. It mixed up tags when filers switched them.** Two tags can both
report an annual revenue for the same year in the same filing and
disagree by more than 5% (168 year-ends across the universe do).
For a bank, the contract-revenue tag is fee income only (Citizens
2018: $1.12B vs a $6.13B total). For EQT the contract tag *is* the
total in 2022-2023 and the "Revenues" tag is wrong; for Citizens the
reverse. No single priority list can be right for everyone, so the
fix resolves same-filing ties in order: a per-ticker calibration
against yfinance Total Revenue (`calibrate_revenue_tags.py`,
committed as `revenue_tag_map.json`), then the tag that supplied
the previous year's revenue, then the calibrated tag ranking.
P&G 2012 ($83.68B net sales, not the $28.4B subtotal) is fixed by
earliest-filed alone.

**4. The SEC's own ticker list maps XOM to the wrong company.**
`company_tickers.json` has exactly one XOM entry and it is CIK
2115436, "ExxonMobil Holdings Corp", a subsidiary whose filings
yield zero usable rows. The real Exxon Mobil is CIK 34088. The fix
overrides it (`TICKER_CIK_OVERRIDES` in `factors_fixed.py`), and the
corrected 3.1 MB blob is saved in `cache/edgar_XOM.json`.

Two more gaps the fix closes: liabilities were missing for 36% of
rows because nine tickers report no "Liabilities" tag at all (they
report current plus noncurrent, or nothing but assets and equity),
and shares were missing for 10% because the cover-page share count
is a point-in-time series, not an annual one. Liabilities now fall
back to current plus noncurrent, then to the accounting identity
(assets minus total equity minus temporary equity, where total
equity includes noncontrolling interests; parent-only equity
overstates liabilities by up to 9%). Shares now fall back to the
latest cover-page value filed before the 10-K, then to
weighted-average basic shares. Every row records which source
supplied it, so no fallback is silent.

Banks get one more treatment: they report no single total-revenue
tag, so total revenue is computed as net interest income plus
noninterest income (verified against yfinance to under 1% for
Regions Financial, 2021-2025). If a standard tag disagrees with
that computed total by more than 20%, the computed total wins
(Regions 2016: the contract tag says $0.06B, the computed total
$5.65B).

## What the fix changed, in numbers

72 tickers, 1,286 fixed rows (up from 1,133; the extra rows are
comparative years recovered by keying on end date). All ten audit
thresholds pass.

| Field | Old missing | Fixed missing |
|---|---|---|
| Revenue | 96/1,133 (8.5%) | 14/1,286 (1.1%) |
| Net income | 0 | 0 |
| Assets | 0 | 67/1,286 (5.2%), but 12/1,142 (1.1%) for fiscal years 2010 and later |
| Liabilities | 411/1,133 (36.3%) | 68/1,286 (5.3%) |
| Shares | 114/1,133 (10.1%) | 10/1,286 (0.8%) |
| Operating cash flow | 0 | 0 |
| EBIT | 293/1,133 (25.9%) | 322/1,286 (25.0%), not used in scoring |

Suspect revenue drops (a year falling to under half the prior year,
which for a large cap is almost always contamination): 44 under the
old extractor, 3 under the fix, and all 3 are real. Nucor and Steel
Dynamics 2009 are the financial-crisis steel collapse ($23.7B to
$11.2B and $8.1B to $4.0B). EQT 2023 is the natural-gas price
collapse after the 2022 spike ($12.1B to $5.0B, confirmed against
yfinance). Net-income drops fell only from 111 to 100; net income is
genuinely volatile, so those are reported, not thresholded.

The liabilities identity check (assets minus equity vs the
"Liabilities" tag, where both exist) agrees within 1% for 767 of
777 comparisons (98.7%) and within 5% for 99.6%. Getting there took
three corrections the audit caught: noncontrolling interests, then
temporary (mezzanine) equity, then a restated equity value that had
to lose to the original filing's value (Keurig Dr Pepper 2017).

Filing lags: no negative lags, no rows with a missing filing date.
Every row carries its filing date and lag, and `rows_asof` excludes
anything not yet filed at a rebalance date.

## What is still missing, honestly

- Revenue: 14 rows. EQT 2007-2015 (9 rows, pre-2016 revenue sits
  under oil-and-gas segment tags that are subtotals, deliberately
  not used), DaVita 2007-2009 (3 rows, the healthcare revenue tag
  starts in 2010), Exxon 2007-2008 (2 rows, pre-XBRL, no tag
  exists in the blob).
- Assets: 67 rows, of which 51 are 2007-2008 comparative income
  years whose 10-Ks carry no balance sheet for those years. That is
  a real gap in old data, reported separately, not hidden.
- Liabilities: 68 rows (5.3%), mostly the same early years.
- Shares: 10 rows (0.8%).
- EBIT is missing for 25% of rows. EBIT is not used in the current
  scoring, so this does not affect the backtest, but it would block
  any future factor that needs it.
- This audit fixes the *living* companies' numbers. It does not
  fix survivorship bias (see the section above): dead companies
  are still absent.

## What was NOT done

The v1 and v2 backtests have **not** been re-run with the fixed
extractor. Their published numbers (factor v1 out-of-sample CAGR
18.7%, Sharpe 1.16; factor v2 sector-neutral 19.8%, Sharpe 1.16)
were computed on the contaminated data and carry that caveat until
a re-run lands. Re-running is the follow-up, not part of this audit.
No fundamentals were fabricated: every value comes from the cached
EDGAR blobs, the corrected XOM blob, or the documented arithmetic
above (bank totals, liabilities identity), and every fallback is
labelled per row in `coverage.csv` (`revenue_sources`,
`liab_sources`, `shares_sources`).

## Files

- `audit_edgar.py`: the audit. Compares the old and fixed
  extractors on every cached blob, writes `coverage.csv`, prints
  PASS/FAIL against the thresholds, exit code 0 on pass.
- `factors_fixed.py`: the corrected extractor. Drop-in replacement
  for the extraction half of `factor-backtester/factors.py`;
  the scoring functions are unchanged.
- `calibrate_revenue_tags.py`: learns each filer's total-revenue
  tag from yfinance Total Revenue. Needs network and yfinance
  (use the pairs-scanner venv); run once, or when the universe
  changes. The audit and tests run offline from the committed map.
- `revenue_tag_map.json`: the calibration output (72 tickers,
  per-year winning tag plus per-ticker tag ranking).
- `test_data_quality.py`: 16 stdlib unittest tests, offline.
  Pins the four tag-conflict bugs (CFG 2018, DVN 2016, PG 2012,
  RF 2016), the XOM CIK fix, the Mastercard quarterly-value bug,
  the thresholds, and the liabilities identity.
- `coverage.csv`: per-ticker coverage table (72 rows), with
  old-vs-fixed missing rates, drops, conflicts, filing lags,
  identity agreement, and the sources actually used.
- `cache/edgar_XOM.json`: corrected Exxon Mobil blob, CIK 34088,
  fetched once by hand from data.sec.gov.
