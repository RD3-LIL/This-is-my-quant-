# Earnings Drift v2: EPS + Revenue + Guidance, results

Events with a real EPS surprise: 554 (322 in-sample, 232 out-of-sample)
Events with revenue YoY: 535. True revenue-surprise events: 0 (historical consensus revenue estimates are not available free; see README).
Entry: close of first trading day after earnings, except signal E (one close later). Cost: 20 bps. Hold: 20 trading days.

## Guidance proxy fit (in-sample OLS, reaction ~ EPS surprise)

- R-squared: 0.010 (EPS alone explains this much of the earnings-day move)
- Corr(guidance proxy, revenue YoY): -0.02

## Signal correlations (full sample)

| Signal | n | Corr vs reaction | Corr vs 20d return |
|---|---|---|---|
| A. EPS only (v1 baseline) | 554 | 0.15 | 0.04 |
| B. Revenue YoY only | 535 | -0.00 | -0.05 |
| C. Combined EPS + Revenue YoY | 535 | 0.11 | 0.01 |
| D. Guidance proxy, entry at entry close (uses entry-day price) | 554 | 0.99 | 0.05 |
| E. Guidance proxy, lagged entry +1 close (clean) | 554 | 0.99 | 0.05 |

## Daily long-short portfolio, per signal (20-day hold)

| Signal | Period | Total return | Sharpe | Max drawdown |
|---|---|---|---|---|
| A. A. EPS only (v1 baseline) | Full | -19.06% | -0.13 | -36.37% |
| A. A. EPS only (v1 baseline) | In-sample | -9.30% | -0.10 | -27.30% |
| A. A. EPS only (v1 baseline) | Out-of-sample | -10.76% | -0.19 | -36.37% |
| B. B. Revenue YoY only | Full | 16.36% | 0.25 | -22.10% |
| B. B. Revenue YoY only | In-sample | 22.68% | 0.47 | -12.80% |
| B. B. Revenue YoY only | Out-of-sample | -5.16% | 0.01 | -22.10% |
| C. C. Combined EPS + Revenue YoY | Full | 14.80% | 0.24 | -27.54% |
| C. C. Combined EPS + Revenue YoY | In-sample | -3.19% | 0.05 | -27.54% |
| C. C. Combined EPS + Revenue YoY | Out-of-sample | 18.57% | 0.51 | -19.44% |
| D. D. Guidance proxy, entry at entry close (uses entry-day price) | Full | -1.16% | 0.11 | -32.24% |
| D. D. Guidance proxy, entry at entry close (uses entry-day price) | In-sample | -22.97% | -0.28 | -32.24% |
| D. D. Guidance proxy, entry at entry close (uses entry-day price) | Out-of-sample | 28.31% | 0.65 | -22.10% |
| E. E. Guidance proxy, lagged entry +1 close (clean) | Full | 4.41% | 0.15 | -34.82% |
| E. E. Guidance proxy, lagged entry +1 close (clean) | In-sample | -19.76% | -0.24 | -34.82% |
| E. E. Guidance proxy, lagged entry +1 close (clean) | Out-of-sample | 30.13% | 0.67 | -20.30% |

## Long-short spread, event level (top decile minus bottom decile)

### A. A. EPS only (v1 baseline)
- In-sample: 1d -0.86%, 5d -0.05%, 20d -0.62%, 60d -0.58%
- Out-of-sample: 1d +0.64%, 5d +1.31%, 20d +1.69%, 60d -5.77%

### B. B. Revenue YoY only
- In-sample: 1d -0.25%, 5d -1.01%, 20d +0.75%, 60d -5.97%
- Out-of-sample: 1d -3.16%, 5d -3.70%, 20d -3.73%, 60d +7.15%

### C. C. Combined EPS + Revenue YoY
- In-sample: 1d -0.56%, 5d -0.28%, 20d -0.26%, 60d -5.78%
- Out-of-sample: 1d -0.40%, 5d +0.05%, 20d +0.99%, 60d +1.74%

### D. D. Guidance proxy, entry at entry close (uses entry-day price)
- In-sample: 1d -0.27%, 5d -1.87%, 20d -2.66%, 60d -3.21%
- Out-of-sample: 1d +0.00%, 5d +1.71%, 20d +3.68%, 60d -4.52%

### E. E. Guidance proxy, lagged entry +1 close (clean)
- In-sample: 1d -0.27%, 5d -1.87%, 20d -2.66%, 60d -3.21%
- Out-of-sample: 1d +0.00%, 5d +1.71%, 20d +3.68%, 60d -4.52%

Benchmark, SPY buy-and-hold, same period: 72.85%

Caveat: signals D and E are proxies, not true guidance. Signal D trades on the entry-day price itself. See README.md.