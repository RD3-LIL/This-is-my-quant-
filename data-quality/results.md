# Survivorship bias audit: results

Quant Lab, Phase 1 data fix. Run 2026-11-28. All numbers are computed by
`bias_audit.py` from `delisted.csv` and `results/price_probe.csv`, plus
real yfinance prices. Nothing here is invented. See `README.md` for the
plain-English version.

## The short answer

The bias is real and material, but it does not explain away the factor.

- The v2 factor (sector-neutral) reports 4.67 percentage points per year
  of excess return over SPY.
- Conservative bound on the overstatement: about 0.4 points per year,
  plausible band 0.4 to 1.3.
- Direct bound, using our own measured pre-removal returns: about 1.3
  points per year at a random pick rate, 2.5 at twice the random rate.
- After the bias, the factor would still show roughly 2.1 to 4.3 points
  per year of excess. That is a bound, not a corrected backtest: a full
  re-run with dead companies included is impossible with free data
  (see "What could not be fixed" below).

## 1. How many companies dropped out

Source: Wikipedia, "Historical components of the S&P 500", page crawled
2026-11-23. Every S&P 500 removal from April 2017 through October 2026
is in `delisted.csv` (191 rows).

| | Count | Share |
|---|---:|---:|
| Total removals | 191 | |
| True exits (ticker stopped trading) | 180 | 94.2% |
| Rename or spin-off only (company kept trading) | 11 | 5.8% |

True exits by reason:

| Reason | Count | Share of true exits |
|---|---:|---:|
| Demoted (market cap fell, still trading or later died) | 102 | 56.7% |
| Acquired (bought out, ticker died) | 74 | 41.1% |
| Failed (bankruptcy or FDIC receivership) | 4 | 2.2% |

True exits by year: 2017: 17, 2018: 21, 2019: 21, 2020: 15, 2021: 18,
2022: 19, 2023: 15, 2024: 16, 2025: 19, 2026: 19 (through October).
That is 18.9 exits per year across the roughly 500-name index, or about
2.7 exits per year in a 72-name universe like the v2 factor's.

True exits by sector: Consumer Discretionary 34, Health Care 23,
Industrials 20, Information Technology 19, Energy 19, Financials 19,
Communication Services 18, Consumer Staples 12, Materials 8,
Real Estate 6, Utilities 2. The bias hits Discretionary and Health Care
hardest and Utilities barely at all.

Context: 159 of the 501 names in the S&P 500 on 2016-01-01 (31.7%) were
gone by 2024 (xfinlink, "S&P 500 Deletions", 2026-08-06, based on
2015-2024 index changes). About a third of any 2016 portfolio turned
over in eight years.

## 2. What free price data actually exists for dead names

yfinance probe, run 2026-11-28, 46 tickers (`results/price_probe.csv`).
Controls (AAPL, MSFT, SPY, DVA) all returned full history, so the probe
itself works.

| Group tested | n | Full history | Empty | Notes |
|---|---:|---:|---:|---|
| Acquired (dead) | 22 | 0 real | 18 | INFO and SPLS returned data, but it belongs to a different company that reused the ticker |
| Demoted, still trading | 17 | 12 | 5 | GPS, JWN, CHK, SWN, XEC empty (see below) |
| Failed (banks) | 3 | 0 real | 2 | SBNY returned data, but it belongs to a different company that reused the ticker |

So for acquired and failed names, free data is effectively gone: 26 of
29 tested return nothing, and 3 more return a different company's data
under the same ticker. Only demoted-but-still-trading names are testable
with free prices, and even there 5 of 17 are missing.

Ticker traps found (do not use these as price history for the dead
company):

- INFO: returns 535 rows from 2024-10-10, but IHS Markit was acquired
  in March 2022. The data is a later reuse of the ticker.
- SPLS: returns 218 rows from 2026-01-16, but Staples was taken
  private in September 2017.
- SBNY: returns 574 rows from 2024-08-15, but Signature Bank failed
  in March 2023.
- GPS: returns nothing, but Gap is not dead. It renamed its ticker
  GPS to GAP in August 2024 and trades as NYSE:GAP (about $23.68 on
  2026-11-27, market cap about $8.34B). Recorded as renamed, not dead.
- JWN: demoted June 2020, still trading then, taken private May 2025
  at $24.25 per share cash.
- CHK: Chapter 11 in June 2020, old equity cancelled, new shares
  relisted, renamed Expand Energy (EXE) in 2024.
- SWN: merged into Chesapeake/Expand Energy, last traded October 1, 2024.
- XEC: demoted 2020, later acquired by Devon in 2023.

## 3. The demoted-names return test (real prices)

Equal-weight buy-and-hold basket of the 11 demoted names yfinance
returns, plus GAP, from 2017-04-30 to 2026-10-31. Month-end adjusted
closes (total return). Compared with an equal-weight basket of the 72
survivor names in the v2 universe (from the cached v2 prices file) and
with SPY, over the same window. Full per-name table in
`results/demoted_returns.csv`, prices in `cache/demoted_prices.csv`.

| Basket | Total return, Apr 2017 to Oct 2026 |
|---|---:|
| Demoted names (12 tickers) | -5.9% |
| SPY | +267.9% |
| Survivor 72-name basket | +492.0% |

The demoted basket lost 5.9% over nine and a half years while the market
nearly quadrupled. It lagged SPY by 273.8 percentage points and lagged
the survivor basket by 497.9 points. That is the whole bias in one
picture: the names the index kicked out were terrible holds, and the
backtest never held any of them.

### The 12 months before removal (the window that matters)

A survivorship-free backtest would have held these names while they
fell, in the year before the index removed them. Mean excess return vs
SPY over the 12 months before removal: -57.0%. Median: -53.1%. All 12
names negative, ranging from -33.6% (Whirlpool) to -88.8% (Coty).

| Ticker | Removed | 12m before removal, excess vs SPY |
|---|---|---:|
| M (Macy's) | 2020-04-06 | -73.2% |
| HOG (Harley-Davidson) | 2020-06-22 | -38.7% |
| COTY (Coty) | 2020-09-21 | -88.8% |
| HRB (H&R Block) | 2020-09-21 | -41.7% |
| KSS (Kohl's) | 2020-09-21 | -75.8% |
| GPS (Gap, as GAP) | 2022-02-03 | -56.6% |
| PENN (Penn Entertainment) | 2022-09-19 | -46.5% |
| PVH | 2022-09-19 | -40.8% |
| LUMN (Lumen) | 2023-03-20 | -67.6% |
| WHR (Whirlpool) | 2024-03-18 | -33.6% |
| VFC (VF Corp) | 2024-04-03 | -67.2% |
| EMN (Eastman Chemical) | 2025-11-04 | -53.1% |

### The 12 months after removal (reported, not used in the bound)

Mean excess vs SPY: +34.1%. Median: +31.1%. This looks like it
contradicts the xfinlink finding (removed leg -18.0% mean over 12
months, n=20), and the honest reason is sample composition: five of
our twelve names were removed in 2020 at the COVID trough and then
rebounded hard (Macy's +137% excess, Coty +162%, Kohl's +128% in the
year after removal). Our sample is small (n=12) and dominated by that
one cohort. The after-removal window also does not matter for the bias:
the backtest would not have held these names after removal anyway. The
before-removal window is the mechanism, and it is unambiguous.

Sensitivity: PG&E (PCG) is excluded from the basket because its removal
reason was bankruptcy (Chapter 11, January 2019), not demotion, even
though it later emerged and still trades. Its total return over the
window was -79.4%, so including it would make the basket worse, not
better. The conclusion does not depend on excluding it.

## 4. The bias bound

Method (steady-state flow, all inputs sourced): each year about 2.7
names exit a 72-name universe. The demoted-plus-failed share of exits
is 58.9%. At the factor's pick rate (top 20 of 72, 27.8%), about 0.45
demoted or failed names would be in the top 20 during their exit year.
Each is held at 5% weight and loses `excess` vs SPY over that year, so
the annual drag is 0.45 x 5% x |excess|.

### Conservative bound (borrowed figure)

Uses xfinlink's removed-leg 12-month excess, mean -18.01%, median
-28.45% (n=20, still-trading subset only, 2015-2024 swaps).

| Removed-leg excess | Years held before exit | Pick rate | Annual drag |
|---:|---:|---:|---:|
| -10% | 1 | random | 0.22 pp/yr |
| -18% (mean) | 1 | random | 0.40 pp/yr |
| -18% (mean) | 2 | random | 0.80 pp/yr |
| -28% (median) | 1 | random | 0.63 pp/yr |
| -28% (median) | 2 | random | 1.27 pp/yr |
| -28% (median) | 3 | 2x random | 3.81 pp/yr |

Central case (mean -18%, 1 year held, random pick rate): 0.40 pp/yr.
Plausible band: 0.4 to 1.3 pp/yr.

### Direct bound (our own measured figure)

Uses the measured pre-removal excess from section 3: mean -57.0%,
median -53.1% (n=12, all negative). Single exit year only, because the
-57% is measured over that year and earlier years declined more slowly.

| Pre-removal excess | Pick rate | Annual drag |
|---:|---:|---:|
| -57.0% (mean) | random | 1.27 pp/yr |
| -57.0% (mean) | 2x random | 2.54 pp/yr |
| -53.1% (median) | random | 1.18 pp/yr |
| -53.1% (median) | 2x random | 2.37 pp/yr |

### What it means for the reported factor return

The v2 sector-neutral factor reports 4.67 pp/yr of excess over SPY.
Subtracting the bounds leaves about 3.4 to 4.3 pp/yr (conservative) or
about 2.1 to 3.4 pp/yr (direct). So survivorship bias is worth roughly
a quarter to a half of the reported excess. It is the largest single
known overstatement in the backtest, and it still does not explain the
result away.

Caveats on the bound, stated plainly:

- It assumes the factor picks dying names at the average pick rate.
  If the factor systematically avoids deteriorating names (it scores
  on quality and momentum, which should help), the true drag is
  smaller. If it systematically picks them (value traps look cheap),
  it is larger.
- It ignores the offsetting effect: 41.1% of exits are acquisitions,
  which usually exit at a takeover premium. Excluding those names
  removes premiums the backtest never got, which flatters the
  backtest less, and can even hurt it. We cannot quantify that offset
  with free data because acquired names have no free price history.
- It is a bound, not a corrected backtest. No full re-run was done.

## 5. The project's own EDGAR path cannot see dead names

The v2 data loader resolves ticker to CIK from SEC's current
`company_tickers.json`. That file lists current tickers only. Checking
all 191 removed tickers against the cached copy: 93 are still in the
list, 98 (51.3%) are not. A ticker that is not in the list cannot be
resolved to a CIK by the project's `ticker_to_cik()`, so
`fetch_companyfacts()` returns nothing for it, even though the
company's filings still exist on SEC under its CIK. Fixing this needs
a CIK mapping that survives ticker death (SEC's historical ticker
file, or a CIK-first universe), not a ticker-first one.

## 6. What could not be fixed with free data

- Full re-run with dead names included: impossible. Acquired and
  failed names have no free price history (26 of 29 tested return
  nothing; 3 return a different company's data under a reused ticker).
- Point-in-time fundamentals for dead names: EDGAR has the filings
  by CIK, but the project's ticker-based lookup cannot reach 51.3%
  of removed tickers.
- The acquired-names offset (takeover premiums the backtest missed):
  unquantifiable without prices for acquired names.

What paid data would fix it: CRSP (survivorship-free US stock prices,
including delisting returns, which capture the final exit price of
failed names) plus Compustat point-in-time fundamentals (or the
CRSP/Compustat merged database). With those, the universe could be
rebuilt as of each rebalance date from the names that were in the
index then, dead names included, and the backtest re-run properly.
Stooq or Nasdaq Data Link free tiers do not solve this: they have the
same delisting gaps as yfinance.

## Files

- `delisted.csv`: 191 S&P 500 removals, Apr 2017-Oct 2026, with reason,
  sector, and yfinance price status where tested.
- `bias_audit.py`: everything above, computed from the CSVs. Run with
  the pairs-scanner venv python (has yfinance).
- `results/bias_summary.json`: all numbers in machine-readable form.
- `results/price_probe.csv`: yfinance availability test, 46 tickers.
- `results/demoted_returns.csv`: per-name 12m before/after removal.
- `cache/demoted_prices.csv`: daily adjusted prices for the 12
  demoted-basket tickers, 2016-01-04 to 2026-11-27.
- `price_probe.py`: the yfinance availability probe.

## Sources

- Wikipedia, "Historical components of the S&P 500", crawled
  2026-11-23.
- xfinlink, "S&P 500 Deletions: What Happens to Removed Stocks?",
  2026-08-06 (96 one-for-one swaps 2015-2024, 92 with usable price
  history, 20 clean still-trading pairs).
- yfinance prices, run 2026-11-28. SPY and survivor basket from
  `factor-backtester-v2/data/cache/prices.csv` (not overwritten).
- Gap ticker rename (GPS to GAP, August 2024) and $23.68 price on
  2026-11-27: public market data. JWN take-private ($24.25, May 2025),
  CHK Chapter 11 and EXE rename, SWN merger (last traded October 1,
  2024): PR Newswire / GlobeNewswire via the financebroski Death
  Registry (secondary source, used only for the reason detail, not
  for any return number).
