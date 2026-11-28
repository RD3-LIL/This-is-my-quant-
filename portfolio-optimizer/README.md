# Portfolio Optimizer

Ron’s Factor Backtester v1 worked out-of-sample, but it held the
top 20 stocks equal weight. A quant firm would not equal-weight:
it would size each position by risk. This project asks, on the
**same stocks, same factor scores, same out-of-sample window**
(2022-Oct 2026), does sizing by risk actually help, after costs?
And then it turns the answer into something a trader can use
every morning.

## ONE-PAGE SUMMARY (the 2-minute read)

**Run it:** `python3 daily_portfolio.py`, then `python3 risk_dashboard.py`.

**Today's target, as of 2026-11-27 (prices through 2026-11-27):**
20 stocks, robust mean-variance sizing (Ledoit-Wolf covariance,
expected returns shrunk 50% to their mean). 100% invested, 0% cash.
Forecast vol 10.4% a year, beta to SPY 0.44, expected return
(score proxy) 14.8% a year. 1-day VaR 95% is -0.96% (-$9,600 on
$1m) and 1-day CVaR 95% is -1.42% (-$14,200 on $1m). Top 3 are
V, JNJ and PEP at 9.7% each (29.0% of the book). Top score is
GOOGL at 87. Sectors: Tech 26%, Staples 19%, Financials 19%,
Health 16%, Comms 10%, Energy 10%. Weighted factor exposures:
Quality 4.23, Growth 3.16, Valuation 3.55, Moat 4.08, Risk 3.67,
Model Score 74.27.

**Limits:** one limit fired on this first run. The trade wanted
32.1% turnover vs equal weight, over the 30% hard limit, so the
trade was scaled to 30.0% and flagged as a violation, not
silently fixed. No other limit was breached: biggest name 9.7%
(limit 10%), biggest sector 26% (limit 30%), no leverage.

**The headline result, out-of-sample:** the factor signal works,
the optimiser does not add much. Equal weight beat SPY by 7.2%
a year (18.7% vs 11.5% CAGR), Sharpe 1.16 vs 0.78, and that gap
is statistically significant (bootstrap p = 0.006). No sizing
method beat equal weight significantly (all p > 0.25). Risk
parity came closest (Sharpe 1.11, p = 0.844 for the gap).
Sizing by risk DID cut the tail: worst monthly CVaR improved
from -8.5% (EQ) to -4.9% (robust MV), and the 2022 drawdown
from -25.5% (EQ) to -14.8% (robust MV), but it cost return to
get there.

**Stress, in one line:** in a 2022 replay the target's MV
family lost -11.9% in H1 2022 vs -20.0% for SPY; if vol doubles,
21-day CVaR goes from -6.6% to -13.5%; if the top 3 holdings
gap down 20% overnight, the book loses -5.8% (-$58,020 on $1m).

**What this is not:** there is no latency edge here, no HFT, and
no claim this beats Citadel. Citadel trades microseconds,
thousands of names, and data you cannot buy for free. This is a
monthly, 20-name, free-data research portfolio. Its edge, if
any, is the factor signal, not the optimiser.

## How to run it daily

```bash
cd ~/workspace/quant-lab/portfolio-optimizer
pip install -r requirements.txt
python3 daily_portfolio.py              # target for the last price date
python3 daily_portfolio.py --asof 2026-10-31   # target as of a past date
python3 daily_portfolio.py --notional 100000   # trade sizes on $100k
python3 risk_dashboard.py               # risk table + stress tests
python3 optimize.py                     # full backtest, all methods
python3 phd.py                          # PhD upgrade (a few minutes)
```

`daily_portfolio.py` writes `results/daily_target.json` (the full
target state) and `results/daily_target.csv` (one row per holding,
with the trade vs the previous target in dollars). That JSON file
is how tomorrow's run knows what "turnover vs yesterday" means.
Do not delete it between runs, or turnover is measured vs equal
weight instead and labelled as such.

## Risk limits and guards

Hard limits, checked on every target, violations printed, never
silently fixed:

| Limit | Value | What happens on breach |
|---|---|---|
| Single name | 10% | Optimiser is constrained to 10%; any breach is a violation |
| Sector | 30% | Optimiser is constrained to 30%; any breach is a violation |
| Turnover | 30% per rebalance | Trade is scaled down to 30% and flagged as a violation |
| Leverage | 1.0x | Long only, exposure never above 100% |
| Volatility target | 15% a year | Hold cash if forecast vol is higher; never lever up |
| Drawdown brake | -15% | Halve exposure until the backtested portfolio recovers to within 5% of its peak |

The turnover guard fired on the first run in this repo (wanted
32.1%, scaled to 30.0%). The drawdown brake has fired 1 time
for robust MV and 2 times for ridge MV across the 115-month
backtest. Average exposures after the vol target: EQ-VT 0.92,
INVOL-VT 0.94, MV-VT 0.96, RP-VT 0.95.

## Risk dashboard (out-of-sample, 2022-Oct 2026, net of costs)

`python3 risk_dashboard.py` prints this table. Beta and alpha are
from an OLS regression of monthly returns on SPY, OOS. VaR and
CVaR are monthly (worst 5% of the 58 OOS months).

| Method | CAGR | Sharpe | Vol | MaxDD | VaR 5% | CVaR 5% | Sortino | Calmar | Beta | Alpha/mo |
|---|---|---|---|---|---|---|---|---|---|---|
| EQ | 18.7% | 1.16 | 16.0% | -25.5% | -5.7% | -8.5% | 1.18 | 0.74 | 0.96 | 0.58% |
| EQ-VT | 12.5% | 1.01 | 12.5% | -22.2% | -5.2% | -7.3% | 0.97 | 0.56 | 0.68 | 0.37% |
| INVOL-VT | 11.6% | 1.02 | 11.4% | -19.7% | -5.0% | -6.2% | 1.00 | 0.59 | 0.60 | 0.37% |
| MV-VT | 9.8% | 0.88 | 11.3% | -16.3% | -4.7% | -5.0% | 0.95 | 0.60 | 0.50 | 0.32% |
| RP-VT | 12.7% | 1.11 | 11.4% | -17.5% | -5.0% | -5.7% | 1.19 | 0.72 | 0.57 | 0.47% |
| SPY | 11.5% | 0.78 | 15.6% | -23.9% | -6.1% | -8.8% | 0.79 | 0.48 | 1.00 | 0.00% |
| MV-sample | 9.7% | 0.87 | 11.4% | -15.7% | -4.3% | -5.0% | 0.95 | 0.62 | 0.50 | 0.32% |
| MV-diag30 | 9.8% | 0.88 | 11.3% | -16.3% | -4.7% | -5.0% | 0.95 | 0.60 | 0.50 | 0.32% |
| MV-LW | 9.7% | 0.87 | 11.3% | -15.8% | -4.4% | -5.0% | 0.95 | 0.61 | 0.50 | 0.31% |
| MV-LW-ridge2 | 11.2% | 0.99 | 11.4% | -19.0% | -5.2% | -6.3% | 1.02 | 0.59 | 0.59 | 0.35% |
| MV-LW-mushrink | 12.9% | 0.99 | 13.2% | -14.8% | -4.4% | -4.9% | 1.16 | 0.87 | 0.60 | 0.47% |
| BL-VT | 11.5% | 1.01 | 11.5% | -16.3% | -4.7% | -5.2% | 1.06 | 0.70 | 0.59 | 0.36% |

Reading it like a risk manager: the lowest beta is MV-VT at 0.50,
so the optimiser genuinely de-linked the book from the market,
but it paid for it in return. The best Sortino is RP-VT at 1.19.
The best tail is MV-LW-mushrink (CVaR -4.9%). SPY has the worst
tail (-8.8%) and the worst Calmar (0.48). No method dominates on
every column, which is the point of the table.

## Stress tests (real numbers, no simulation except where labelled)

| Scenario | Result |
|---|---|
| 2022 replay, Jan-Jun 2022 (realised) | EQ -21.6%, EQ-VT -21.0%, INVOL-VT -17.7%, MV-VT -11.9%, RP-VT -15.6%, SPY -20.0% |
| 2022 replay, full year 2022 (realised) | EQ -16.3%, EQ-VT -18.6%, INVOL-VT -14.8%, MV-VT -9.4%, RP-VT -11.7%, SPY -18.2% |
| Vol doubles, 1-day VaR 95% (target today) | -0.96% goes to -2.0% |
| Vol doubles, 1-day CVaR 95% (target today) | -1.43% goes to -2.94% |
| Vol doubles, 21-day CVaR 95% (target today) | -6.6% goes to -13.5% (square-root-of-time approximation) |
| Top 3 holdings gap down 20% (target today) | -5.8% (-$58,020 on $1m). Top 3 are V, JNJ, PEP, 29.0% of the book |
| Top holding gaps down 20% (target today) | -1.9% (-$19,340 on $1m) |
| Largest sector (Tech, 26%) down 15% | -3.9% (-$39,300 on $1m) |

The 2022 replay is the most useful row: the MV family lost
about half what the market lost in H1 2022, because it was
holding cheaper, calmer names. The vol-spike rows are the
scariest honest numbers here: if vol doubles and stays doubled
for a month, the 21-day tail loss roughly doubles too.

## The four ways to size, in plain English

| Method | What it does | What it trusts |
|---|---|---|
| EQ | Every stock gets 1/20th. The baseline. | Nothing. Simple on purpose. |
| INVOL | Calm stocks get more money, jumpy stocks get less. Weight is 1 / volatility. | Volatility only, which is far more stable than returns. |
| MV | Textbook Markowitz. Most expected return per unit of risk, with hard rules: no stock over 10%, no sector over 30%, long only, no leverage. | The factor Model Score as the expected-return proxy (score 80 = 16% expected a year). That is a ranking device, not a forecast. |
| RP | Every stock contributes the same amount of risk. No stock dominates the bumps. | The covariance matrix, and nothing else. |

Risk controls (on EQ-VT, INVOL-VT, MV-VT, RP-VT): volatility
targeting to 15% a year (hold cash if forecast vol is higher,
never lever above 100%), and a drawdown brake (halve exposure
more than 15% below peak, until recovered to within 5%).

## The PhD upgrade (academic write-up)

### Hypothesis

H1: the five-factor signal beats the market out of sample.
H2: sizing positions by risk improves risk-adjusted return over
equal weight, out of sample. H3: shrinkage, regularisation and
Black-Litterman improve mean-variance out of sample.

### Method

Same 32 large caps, same factor scores, same monthly rebalance,
same 10 bps costs, same OOS window (2022-Oct 2026, 58 months).
Covariances from the trailing 252 trading days. Sharpe uses a 0%
risk-free rate. Statistical tests are paired block bootstraps
(block 3 months, 5,000 resamples, seed 42), which resample the
same months for both methods, so the comparison is paired.

### Results

**H1: supported.** EQ beat SPY by 7.2% a year OOS (18.7% vs
11.5% CAGR). Sharpe difference +0.38, 95% CI [+0.11, +0.76],
p = 0.006. EQ Sharpe 95% CI [0.41, 2.37]; SPY [0.07, 1.76].

**H2: rejected.** No sizing method beat equal weight on Sharpe
significantly, OOS:

| Pair | Sharpe diff | 95% CI | p |
|---|---|---|---|
| EQ-VT - EQ | -0.15 | [-0.43, +0.27] | 0.495 |
| INVOL-VT - EQ | -0.13 | [-0.44, +0.23] | 0.499 |
| MV-VT - EQ | -0.28 | [-0.86, +0.21] | 0.263 |
| RP-VT - EQ | -0.05 | [-0.42, +0.32] | 0.844 |

With 58 months, a Sharpe gap of 0.1 is noise. The CIs are wide
and every one crosses zero. Risk parity came closest, but
"closest" with p = 0.844 is not a win. Sizing by risk bought a
smaller tail and a smaller drawdown, not a better Sharpe.

**H3: partly supported, mostly a null.**
Shrinkage did nothing here: MV with sample covariance (Sharpe
0.87), 30% diagonal shrinkage (0.88) and Ledoit-Wolf (0.87) are
indistinguishable OOS. The data said so itself: the mean
Ledoit-Wolf delta was 0.063, meaning the estimator barely
shrunk at all (0 = trust the sample, 1 = trust the diagonal
only). With 252 days for 20 stocks, the sample covariance was
already fairly reliable.
Robust optimisation helped MV, but not enough: ridge (L2 penalty
to equal weight) lifted MV Sharpe 0.88 to 0.99 and cut turnover
from 127.6% to 91.7% a year; shrinking expected returns 50%
toward their mean also gave 0.99, with the best Calmar of any MV
variant (0.87) and CAGR 12.9%. Combining both gave the same as
ridge alone (0.99, 11.2%), which says the two regularisations
are doing the same job twice.
Weight stability confirms why MV is fragile: bootstrapping the
252-day window 50 times moves MV weights by about 0.05 on the
single most-moved name and turns over about 9% of the book vs
the base weights, and Ledoit-Wolf did not stabilise them (mean
weight std 0.012-0.014 for both sample and LW covariance).
Black-Litterman (market equilibrium plus a factor view: top-5
scoring stocks beat bottom-5 by 4% a year, tau = 0.05 modest
confidence) gave Sharpe 1.01, CAGR 11.5%, but the highest
turnover of any method at 163.5% a year.

**Efficient frontier (ex-post, hindsight, not tradable):** built
from realised OOS returns, the minimum-volatility portfolio is
about 10.7% vol at 17.2% return, and at the methods' vol of
about 11.4% the hindsight frontier reaches 23.8%. The methods
realised 9.8-12.9% at that vol. The gap is mostly hindsight:
the frontier knew which stocks would realise high returns.
Do not read it as an achievable target.

**Sensitivity (one at a time, OOS Sharpe):** estimation window
126 vs 504 days barely moved EQ-VT (1.17 vs 1.18) or RP-VT
(1.03 vs 1.13). Costs 0 vs 25 bps moved Sharpe by about 0.02.
Vol target mattered most: 10% target gave RP-VT its best Sharpe
(1.21) at the cost of return (CAGR 13.2%); no vol target gave
EQ its 18.7% CAGR and its -25.5% drawdown. The vol target is a
return-for-smoothness trade, and the table prices it exactly.

### Limitations

1. **Survivorship bias.** 32 large caps that are large caps
   today. Companies that blew up or shrank out are not in it.
2. **The scoring rules postdate part of the window.** Thresholds
   were locked Nov 9, 2026, before the backtest ran, but they
   were written by someone who had seen markets through 2026.
3. **Small sample.** 58 OOS months. That is why the bootstrap
   CIs are wide and why H2 is a rejection, not a shrug.
4. **No RED-flag veto, no taxes, no slippage beyond 10 bps,**
   no market impact, cash earns 0%. Same gaps as v1.
5. **The frontier is ex-post.** The ex-ante frontier (frontier
   portfolios held forward month by month) is untested.

### What would falsify it

- If, on a fresh window (2027 onward), EQ's Sharpe advantage
  over SPY loses significance (bootstrap CI crossing zero), H1
  falls.
- If a sizing method beats EQ by more than 0.2 Sharpe on a fresh
  window with p < 0.05, H2 as stated falls (it would be
  overturned, which is a good outcome, not a failure).
- If robust MV or BL fail to beat plain MV on a fresh window,
  the H3 regularisation claim falls.
- If turnover-adjusted returns go negative at realistic
  slippage (above 25 bps), the whole exercise is a paper
  backtest, not a strategy.

### Corrections found while building this (Nov 28, 2026)

1. **Max drawdown was understated.** The backtesters built the
   equity curve as (1+r).cumprod() with no starting value, so a
   loss in the first month of a window never counted as a
   drawdown. OOS starts Jan 2022 (-4.7% for EQ), so OOS
   drawdowns were understated by 3-4 points. Corrected: EQ
   -21.7% is now -25.5%, SPY -20.2% is now -23.9%, RP-VT -14.5%
   is now -17.5%, MV-LW-mushrink -13.7% is now -14.8%.
   Full-window figures were unaffected. Rankings did not change.
   The stored result files were patched to the corrected
   definition, and the code was fixed so future runs are correct.
2. **Beta was inflated by n/(n-1).** np.cov uses ddof=1 and
   np.var defaults to ddof=0, so every beta was high by about
   1.8% relative (SPY beta read 1.02, EQ 0.97). Fixed to ddof=1
   on both sides: SPY 1.00, EQ 0.96.

## Honest limits

- This is not HFT and not a trading system. Monthly rebalance
  on public filings. A research screen, not a buy or sell call,
  and not investment advice.
- Free data only: yfinance prices, SEC EDGAR Company Facts.
  yfinance fundamentals are the fallback for XOM only.
- The optimiser can only work with what it is given.
  Covariances are estimated from 252 days and shrunk; the
  expected return is a score proxy, not a forecast. If MV wins
  by a little, that is probably noise.

## Files

* `optimize.py` - the run: monthly loop, four weighting methods,
  vol targeting, drawdown brake, costs, metrics
* `phd.py` - shrinkage, robust optimisation, Black-Litterman,
  risk measures, bootstrap Sharpe tests, frontier, sensitivity
* `daily_portfolio.py` - the target portfolio for today, with
  hard limits and guards
* `risk_dashboard.py` - historical risk table, today's exposures,
  stress tests
* `README.md` - this file
* `requirements.txt` - yfinance, pandas, numpy, scipy
* `results/` - comparison.csv, equity_curves.csv,
  monthly_returns.csv, summary.json, phd_*.csv/json,
  risk_dashboard.csv, stress_tests.csv, daily_target.json/csv
