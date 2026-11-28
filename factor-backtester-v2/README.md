# Factor Backtester v2: A Five-Factor Stock Screen, Tested Like a Paper

**Start here if you have 2 minutes:** [results/ONE_PAGE.md](results/ONE_PAGE.md).
**Start here if you want today's picks:** `python3 signals.py`.
Everything below is the full write-up, with the numbers behind the summary.

---

## Abstract

We test whether Ron's five-factor Stock Evaluator (Quality, Growth,
Valuation, Moat, Risk) can beat the S&P 500 on 72 liquid US stocks
(32 large caps + 40 mid caps), Apr 2017-Oct 2026, 115 months, monthly
rebalance, top 20 equal weight, 10 bps per dollar traded. Three
versions are tested: the original cross-market composite, a
sector-neutral composite (factors ranked within sector), and a
six-factor composite (standalone 12-1 momentum added). All three
beat SPY long-only after costs (19.6-20.1% CAGR vs 14.7%), but the
statistical evidence is suggestive rather than decisive: the
sector-neutral excess return has a Newey-West t-stat of 1.89
(p = 0.061 raw, 0.061 BH-adjusted, 0.368 Bonferroni-adjusted), and
after Fama-French 5-factor spanning the leftover alpha is 4.4%/yr
(t = 1.92, p = 0.057). The long-short spread (top 20 minus bottom 20)
does not work at any horizon, which means this is a long-only tilt,
not stock-picking, and part of the excess is plausibly universe
selection: free data cannot supply delisted names, so survivorship
bias is not fixed. Costs do not kill the strategy at any fund size
up to $100M. This is a research screen, not investment advice, and
not a claim of beating any real fund.

## 1. Hypothesis

H1: Stocks scoring high on the five-factor Model Score earn higher
forward returns than the market, after trading costs, out of sample.
H2: Ranking factors within sector (sector-neutral) beats ranking
across the whole market, because cross-market ranking mostly loads
up on whichever sector looks best that month.
H3: Adding standalone momentum as a sixth factor improves the
composite.
H0 (the null we try to kill): the excess return is zero, or is fully
explained by the Fama-French 5 factors, or is an artefact of
multiple testing / survivorship bias.

## 2. Method

**Universe.** 72 liquid US names in `universe_v2.txt`: v1's 32 large
caps plus 40 mid caps (AKAM, TER, CDW, KEYS, NTAP, CRL, DVA, IQV,
TECH, UHS, BRO, CFG, LPLA, RF, RJF, CARR, EXPD, FAST, GWW, ODFL,
ROL, BURL, DECK, LEN, LULU, ULTA, SJM, HRL, KDP, DVN, EQT, OVV,
AVY, EMN, NUE, STLD, AES, AEE, CMS, PPL). No illiquid microcaps.
Sectors are hardcoded GICS labels, so sector-neutral scoring does
not depend on a data vendor.

**Factors.** Each stock is scored 1-5 on Quality, Growth, Valuation
(double-weighted), Moat, Risk, exactly as in v1 and the Evaluator
(`MODEL_V1.md` in the Equity Checker): Model Score =
round(((Q + G + 2V + M + R) / 6 / 5) * 100). Momentum (12-1) is folded
into Growth in v1, and added as a standalone sixth factor in the
6-factor composite (denominator 7). Sector-neutral scores rank each
factor's continuous inputs (ROA, cash conversion, revenue growth,
margin, leverage, momentum, volatility, earnings yield) within the
stock's sector, falling back to cross-market ranking when a sector
has fewer than 5 names with that metric.

**Point-in-time discipline.** A fiscal year counts only after its
10-K filing date. Prices only up to the rebalance date. Momentum
skips the most recent month. No future information anywhere.

**Costs.** 10 bps per dollar traded by default; sensitivity at 0, 25
and 50 bps, plus a square-root market-impact model by fund size
(see Section 6).

**Statistics.** All t-stats use Newey-West standard errors
(Bartlett kernel, Newey-West 1994 lag rule), because monthly returns
are autocorrelated and plain t-stats overstate significance. The
multiple-testing family is 6 tests (3 strategies x excess-mean and
raw-mean); Benjamini-Hochberg and Bonferroni adjustments are both
reported. Bootstrap resamples months (2,000 draws, seed 42).
Permutation tests sign-flip excess returns, and shuffle SPY months
against portfolio months and recompute the excess t-stat. Spanning
regresses portfolio excess returns on the Kenneth French 5 factors
(fetched free from Dartmouth, cached in `data/cache/ff5.csv`),
alpha t-stat also Newey-West.

**Walk-forward and purged thinking.** Rolling 3-year train / 1-year
test windows, 2020-2026. No parameter is refit per window (the rules
are locked), so this is a stability check, not a tuning loop. Train
and test never share a month: test starts the month after train
ends, and scores in the test year use only filings made before each
rebalance date. That is the purge.

## 3. Results

### 3.1 Full period (115 months, Apr 2017-Oct 2026)

| Strategy | Total | CAGR | Sharpe | Max DD | Ann. turnover |
|---|---|---|---|---|---|
| v1 five-factor (72 names) | 453.7% | 19.6% | 1.12 | -20.0% | 144.0% |
| v2 sector-neutral | 466.1% | 19.8% | 1.16 | -21.7% | 150.3% |
| v2 six-factor | 479.9% | 20.1% | 1.15 | -21.4% | 193.0% |
| SPY | 271.6% | 14.7% | 0.96 | -23.9% | - |

For comparison, v1 on its original 32 large caps earned 584.1%
(22.2% CAGR). Expanding the universe to 72 diluted the return by
about 2.6 points of CAGR: the mid caps did not add return, they
added breadth. H2 is weakly supported (sector-neutral beats v1 by
0.3 points of CAGR) and H3 is weakly supported (six-factor beats v1
by 0.6 points), but neither gap is large.

### 3.2 Significance: is the excess real?

| Test (excess vs SPY, monthly) | Mean/yr | NW t | p raw | p BH | p Bonf |
|---|---|---|---|---|---|
| v1 five-factor | 4.5% | 2.15 | 0.034 | 0.041 | 0.203 |
| v2 sector-neutral | 4.7% | 1.89 | 0.061 | 0.061 | 0.368 |
| v2 six-factor | 5.0% | 2.40 | 0.018 | 0.027 | 0.107 |

Read it plainly: the raw and BH-adjusted p-values say the v1 and
six-factor excesses are significant at 5%, the sector-neutral one
only at 10%. After Bonferroni (the strictest correction, 6 tests),
none of them is significant. That is the honest headline: the edge
is suggestive, not proven at the strictest standard. The raw-return
t-stats (4.5-4.9, p < 0.001) only say stocks went up, which nobody
doubts; the excess tests are the ones that matter.

Bootstrap (sector-neutral, 2,000 draws): 95% CI for annualised
excess return -0.5% to +10.0%, p(mean <= 0) = 0.041. The interval
includes zero, barely. Permutation: sign-flip p = 0.036;
pairing-shuffle t-stat p = 0.000. The pairing-shuffle p is
dominated by the portfolio's market beta (beta 0.92; shuffling
destroys the portfolio-SPY covariance), so it confirms the portfolio
tracks the market, it is not independent evidence of alpha. An
earlier shuffle-Sharpe version of this test was removed after we
caught that it was uninformative by construction (shuffling returns
leaves mean and std unchanged, so Sharpe is identical, p was 0.999).

### 3.3 Spanning: is there alpha after Fama-French 5?

| Strategy | Alpha/yr | Alpha t (NW) | p | R2 | Mkt | SMB | HML | RMW | CMA |
|---|---|---|---|---|---|---|---|---|---|
| v1 five-factor | 3.8% | 1.95 | 0.054 | 0.878 | 0.95 | 0.13 | 0.06 | 0.42 | -0.01 |
| v2 sector-neutral | 4.4% | 1.92 | 0.057 | 0.855 | 0.92 | 0.16 | 0.01 | 0.41 | 0.08 |
| v2 six-factor | 4.4% | 2.28 | 0.025 | 0.881 | 0.97 | 0.11 | 0.08 | 0.34 | -0.04 |

The portfolio is mostly a profitability tilt: the RMW (robust minus
weak profitability) beta of 0.41 is the largest factor loading after
the market, and R2 of 0.86-0.88 means the five standard factors
explain most of the return. The leftover alpha is 3.8-4.4%/yr and
borderline significant (only the six-factor alpha clears 5%).
Interpretation: the Evaluator is, in factor language, a quality /
profitability screen with a value tilt. That is a respectable place
to be, but it is not a new factor.

### 3.4 Walk-forward (3yr train / 1yr test, excess CAGR vs SPY)

| Test year | v1 | Sector-neutral | Six-factor |
|---|---|---|---|
| 2020 | +9.6% | +11.3% | +11.7% |
| 2021 | +8.1% | +9.5% | +15.2% |
| 2022 | +8.5% | +5.9% | +8.4% |
| 2023 | +2.6% | +1.2% | +5.7% |
| 2024 | -3.8% | -9.1% | -9.0% |
| 2025 | -1.5% | -8.1% | +1.1% |
| 2026 (10m) | +11.2% | +18.3% | +9.4% |

Sector-neutral excess is positive in 5 of 7 windows and negative in
2024-2025. Subperiods tell the same story: 2017-2019, 22.8% vs SPY
14.2%; 2020-2021, 33.9% vs 23.4%; 2022-2024, 9.0% vs 8.8% (no edge);
2025-2026, 19.5% vs 16.1%. The edge is regime-dependent and it
faded for two straight years before recovering in 2026.

### 3.5 Robustness: where does it break?

24-cell grid (top 10/20/30 x cost 0/10/25/50 bps x monthly/quarterly
rebalance), sector-neutral. Best cell: top 30 monthly at 0 bps,
20.8% CAGR; at 10 bps, 20.6%. Worst cell: top 20 quarterly at
50 bps, 18.4% CAGR, still +3.7% excess vs SPY. **No cell goes
negative on excess.** Quarterly rebalancing is slightly worse for
top 20 (18.8% vs 19.8%) but slightly better for top 10 (20.1% vs
19.1%), and it halves turnover (88% vs 150% a year). Costs do not
break this strategy anywhere in the grid. The fragility is
elsewhere: the spread (Section 4) and the universe (Section 7).

Sector mix of holdings: Technology 20.0%, Healthcare 16.1%,
Industrials 11.7%, Consumer Discretionary 11.2%, Consumer Staples
10.8%, Financials 9.0%, Energy 7.9%, Communication Services 6.8%,
Materials 5.6%, Utilities 0.9%. Utilities are almost never picked:
the screen underweights slow, low-momentum defensives, which is a
real style bias to know about before a utility-led market.

## 4. Signal decay: the result that matters most

Buy the top 20, hold without rebalancing, measure forward returns:

| Horizon | N | Top-Bottom spread | t (NW) | p | Top-SPY | Hit rate |
|---|---|---|---|---|---|---|
| 1 month | 115 | -0.10% | -0.47 | 0.64 | +0.40% | 48% |
| 3 months | 114 | -0.34% | -0.60 | 0.55 | +1.05% | 45% |
| 6 months | 111 | -0.92% | -0.90 | 0.37 | +2.05% | 43% |
| 12 months | 105 | -2.15% | -1.13 | 0.26 | +4.36% | 46% |

The top-minus-bottom spread is negative at every horizon, and it
gets more negative as the horizon lengthens. The bottom 20 beat the
top 20 in a static hold (median spread is negative too, so this is
not one bad month). Meanwhile top-minus-SPY is positive and grows
with horizon. Both halves of the universe beat the market; the
ranking does not separate winners from losers in a static hold.
Conclusion: **do not trade this as a long-short.** The monthly
rebalance is doing the work (dropping names as they deteriorate),
and the long-only excess is partly a tilt shared by the whole
universe. The signal's useful life is about a month, which is why
monthly rebalancing is the right speed, and why the 12-month
windows overlap heavily (flagged: 12m returns share 11 months, so
their t-stats are optimistic even with Newey-West).

## 5. What would falsify it

- Two more consecutive walk-forward years with negative excess:
  the 2024-2025 fade becomes a regime break, not noise.
- A survivorship-free universe (with delisted names) killing the
  excess: the edge was universe selection, not ranking.
- The top-minus-bottom spread staying negative for another year:
  stop calling this stock-picking; it is a long-only tilt.
- Fama-French alpha going to zero on a longer window: the factor
  is fully spanned by profitability.

## 6. Trading-floor usefulness

**Daily signals.** `python3 signals.py` prints today's top 20 with
scores, sector, and why each name scored high, plus risk flags.
As of Nov 27, 2026: top picks DVN, EQT, MRK, MSFT (sector-neutral
score 87); largest sector Energy, 4 of 20; 3 new names vs last
month (15% churn); single-name weight 5.0%, exactly on the 5% cap;
sector Herfindahl 0.15. Full list in `results/signals_today.txt`.

**Risk limits in the signal output.** Single-name 5% cap, sector
exposure flags (amber over 25%, red over 35%), concentration
Herfindahl, and turnover vs last month. A risk manager can read
the flags in 30 seconds.

**Execution realism.** Square-root market impact,
impact = Y x sigma x sqrt(Q/ADV), median ADV $402M a day (smallest
name EMN, $83M), median daily vol 2.13%. At a $100M fund the impact
is 4.2 bps at Y=0.5 (8.4 bps at Y=1.0) and the CAGR moves from
19.8% to 19.7%. At $1M and $10M it is under 1.5 bps. Costs are not
the binding constraint for liquid names at these sizes. The flat
25/50 bps sensitivity agrees: 19.6% / 19.1% CAGR. What would break
execution is trading this in small caps, which this universe does
not do.

**What free data can and cannot do.** It can rank liquid US stocks
on public filings and prices daily. It cannot see intraday prices,
real-time filings, borrow costs, or other funds' flow. There is no
latency edge here and none is claimed. A fund with a real feed will
see the same signal sooner and cheaper. Do not claim this beats
Citadel; it is a monthly screen anyone with a brokerage account can
run.

## 7. Limitations (read before believing the numbers)

1. **Survivorship bias, NOT fixed.** Delisted names were attempted:
   ATVI, TWTR, JNPR, ANSS. Free yfinance returns no price history
   for any of them, so they cannot be included, and the bias cannot
   be measured from this data source. HOLX also returned no history
   in this sandbox (a feed gap, not a delisting) and was replaced by
   DVA. Every return number is flattered by the missing dead
   companies. The decay result (Section 4) is consistent with part
   of the excess being universe selection.
2. **Scoring rules postdate part of the window.** Thresholds were
   locked Nov 9, 2026, by someone who had seen markets through
   2026, so out-of-sample is strong evidence, not proof.
3. **No RED-flag veto.** A stock with cooked books can score well
   here and would have been vetoed in the Evaluator.
4. **Valuation uses earnings yield (net income / market cap),**
   not EBIT / EV. XOM uses yfinance fundamentals (EDGAR annuals
   unusable). Shares missing for ACN/META (Valuation neutral).
5. **No taxes, no borrow costs, no slippage beyond the modelled
   impact.** Overlapping 12-month decay windows overstate
   precision even with Newey-West standard errors.
6. **Not investment advice.** Not HFT, not a trading system.

## 8. How to run it

```bash
cd ~/workspace/quant-lab/factor-backtester-v2
pip install -r requirements.txt
python3 backtest_v2.py            # full run, cached data (~2 min)
python3 backtest_v2.py --fresh    # refetch prices + EDGAR
python3 backtest_v2.py --top-n 30 --cost-bps 25
python3 signals.py                # today's top 20 + risk flags
python3 decay.py                  # signal decay, 1/3/6/12m holds
python3 execution.py              # slippage + market impact by fund size
python3 make_summary.py           # regenerate results/ONE_PAGE.md
```

First run downloads prices for 72 tickers and EDGAR annuals for 40
new mid caps. Everything is cached in `data/cache/` (gitignored,
about 200 MB with the v1 cache copied in). Delete it to refetch.

## 9. Files

* `backtest_v2.py` - the run: scoring, walk-forward, significance,
  bootstrap, permutation, spanning, robustness
* `factors_v2.py` - five-factor + sector-neutral + six-factor scoring
  (v1 functions unchanged, v2 additions appended)
* `data_v2.py` - yfinance prices + SEC EDGAR fetcher, both cached
* `signals.py` - daily top-20 signal + risk-manager flags
* `decay.py` - signal decay, 1/3/6/12 month holds
* `execution.py` - slippage + square-root market impact by fund size
* `make_summary.py` - regenerates `results/ONE_PAGE.md` from the runs
* `universe_v2.txt` - the 72 tickers with sectors
* `results/` - `summary_v2.json`, `ONE_PAGE.md`, `equity_curve_v2.csv`,
  `monthly_returns_*.csv`, `walk_forward.csv`, `robustness.csv`,
  `sector_mix.csv`, `decay.csv`, `decay_summary.json`,
  `execution.csv`, `execution_summary.json`, `signals_today.txt`
* v1 is untouched in `../factor-backtester/` for comparison.
