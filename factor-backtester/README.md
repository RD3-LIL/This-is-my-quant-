# Factor Backtester

A research-grade, honest backtester for Ron's five-factor stock
framework, the same one as the Stock Evaluator / Equity Checker
(see `~/workspace/equity-checker/MODEL_V1.md`).

It answers one question: **if you had bought the top 20 stocks by
Model Score every month, using only information that was public at
the time, would you have beaten the S&P 500 after trading costs?**

## How to run it

```bash
cd ~/workspace/quant-lab/factor-backtester
pip install -r requirements.txt
python3 backtest.py            # full run, uses cached data
python3 backtest.py --fresh    # refetch prices + EDGAR from scratch
python3 backtest.py --top-n 10 # hold the top 10 instead of 20
python3 backtest.py --cost-bps 25   # harsher trading costs
python3 backtest.py --tickers AAPL MSFT JPM --top-n 2  # tiny test run
python3 test_factors.py       # unit tests for the scoring (no network)
```

First run takes a few minutes: it downloads prices for 33 tickers
from yfinance and annual financials for 32 tickers from SEC EDGAR.
Everything is cached in `data/cache/` (about 144 MB), so later runs
take seconds. Delete `data/cache/` to force a refetch. The cache is
gitignored, do not commit it.

## The five factors (same as the Evaluator)

Each stock is scored 1 to 5 on each factor, higher is better.
Risk is scored so higher means safer, same as the Evaluator.

| Factor | What it means | How it is measured here |
|---|---|---|
| Quality (Q) | Profit that turns into cash, good return on assets | Cash conversion (operating cash flow / net income) + ROA, same points system as `auto_score.py` |
| Growth (G) | The business is growing, and the market agrees | Average of revenue growth score (3-year CAGR) and 12-1 price momentum score |
| Valuation (V) | Cheap for what you get | Earnings yield (net income / market cap), ranked by percentile across the universe that month |
| Moat (M) | Durably profitable | Average net margin + average ROA over the years on file |
| Risk (R) | Safe to own | Average of leverage score (liabilities / assets) and low-volatility score (calmer price moves score higher) |

Combined exactly as in MODEL_V1, Valuation double-weighted:

```
Model Score = round(((Q + G + 2*V + M + R) / 6 / 5) * 100)
```

Two simplifications vs the Evaluator, both labelled, not hidden:

* Valuation uses **earnings yield (net income / market cap)** instead
  of EBIT / enterprise value. Same idea, fewer moving parts.
* The **bullshit-checker RED-flag veto is not in this backtester**.
  Rebuilding the checks table historically was out of scope. A stock
  with cooked books can score well here and would have been vetoed
  in the Evaluator. That is a real gap.

## The honest methodology

* **Point-in-time only.** A fiscal year counts only after its 10-K
  filing date. A rebalance in March 2020 cannot see FY2019
  financials filed in April 2020. Prices use closes up to the
  rebalance date only. Momentum skips the most recent month
  (the standard 12-1 definition).
* **Out-of-sample split.** In-sample is 2017-2021, out-of-sample is
  2022 onward. The verdict is judged on out-of-sample only.
* **Costs.** 10 basis points (0.10%) charged on every dollar traded.
  Turnover is reported, so you can see what the trading actually cost.
* **Monthly rebalance, top 20, equal weight, long only.** No leverage,
  no shorting, no options.
* **Benchmark is SPY**, total return (dividends included, via
  yfinance adjusted closes). Sharpe uses a 0% risk-free rate,
  stated plainly.
* **Universe is 32 large caps** in `universe.txt` (AAPL, MSFT, NVDA,
  GOOGL, AMZN, META, JPM, BAC, WMT, HD, and 22 more). It is a
  large-cap universe, not the whole market.

## Real results (run Nov 28, 2026, in this sandbox)

115 months, Apr 2017 to Oct 2026, 115 rebalances, average turnover
74.6% of the portfolio a year, costs 10 bps per dollar traded.
Data: yfinance prices + SEC EDGAR annuals (31 of 32 tickers; XOM
fell back to yfinance fundamentals, see caveats).

| Window | Portfolio | SPY |
|---|---|---|
| **Full (2017-2026)** | 584.1% total, 22.2% CAGR, Sharpe 1.34, max drawdown -25.5% | 271.6% total, 14.7% CAGR, Sharpe 0.96, max drawdown -23.9% |
| **In-sample (2017-2021)** | 198.5% total, 25.9% CAGR, Sharpe 1.51, max drawdown -17.1% | 119.2% total, 18.0% CAGR, Sharpe 1.14, max drawdown -19.4% |
| **Out-of-sample (2022-Oct 2026)** | 129.2% total, 18.7% CAGR, Sharpe 1.16, max drawdown -21.7% | 69.5% total, 11.5% CAGR, Sharpe 0.78, max drawdown -20.2% |

**Verdict (out-of-sample only):** it beat the S&P 500 by 7.2% a year
after trading costs, with a better Sharpe and a slightly worse max
drawdown. The in-sample CAGR was 7.2% a year higher than
out-of-sample; some of that is normal (2017-2021 was a stronger bull
market than 2022 onward) and the out-of-sample result still held up,
so this reads as a regime gap more than proof of overfitting. Watch
it, do not ignore it.

Full detail: `results/equity_curve.csv`,
`results/monthly_returns.csv`, `results/summary.json`.

## Honest caveats (read these before believing the numbers)

1. **Survivorship bias.** The universe is 32 stocks that are large
   caps *today*. Companies that blew up, got acquired, or shrank
   out of the large-cap set are not in it. That flatters every
   backtest on this universe, this one included. A real quant shop
   rebuilds the historical universe as of each date.
2. **The scoring rules postdate part of the window.** The factor
   thresholds were locked in `auto_score.py` on Nov 9, 2026, before
   this backtest ran, and they were not tuned on the 2022-2026
   results here. But they were written by someone who had seen
   markets through 2026, so the out-of-sample window is not
   perfectly clean. Treat it as strong evidence, not proof.
3. **Small, concentrated universe.** 32 stocks, top 20 held, so the
   portfolio is 62% of the universe. With a bigger universe the
   top 20 would be a much sharper filter, and the result could look
   different either way.
4. **No RED-flag veto** (see above). No taxes, no slippage beyond
   the 10 bps, no borrow cost, and no allowance for the fact that
   a real fund could not trade these names at month-end closes with
   zero market impact.
5. **Data gaps, all visible in the run output.** XOM has no usable
   EDGAR annuals (its revenue tag does not come back as 10-K rows),
   so it uses yfinance fundamentals for 2022-2025 only. Shares
   outstanding are missing for ACN and META and mostly missing for
   MA and V, so their Valuation score falls back to neutral (3).
   GOOGL history starts 2015 (Alphabet), ABBV 2013, AVGO 2018.
6. **This is not HFT and not a trading system.** It rebalances
   monthly on public filings. It is a research screen, not a buy or
   sell call, and not investment advice.

## Files

* `backtest.py` - the run: monthly loop, costs, metrics, verdict
* `factors.py` - the five-factor scoring + EDGAR extraction
  (pure functions, tested by `test_factors.py`)
* `data.py` - yfinance prices + SEC EDGAR fetcher, both cached
* `universe.txt` - the 32 tickers
* `test_factors.py` - unit tests for the scoring
* `results/` - equity curve, monthly returns, summary JSON
* `data/cache/` - downloaded prices + EDGAR blobs (gitignored)
