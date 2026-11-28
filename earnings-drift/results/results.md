# Earnings Drift Backtest: results

Events with a real EPS surprise: 553 (322 in-sample, 231 out-of-sample)
Entry: close of first trading day after earnings. Cost: 20 bps round trip. Hold: 20 trading days.
Correlation, surprise vs next-day reaction: 0.15

## Long-short spread, event level (top decile minus bottom decile)

### In-sample
- 1d spread: -0.86%
- 5d spread: 0.16%
- 20d spread: -0.64%
- 60d spread: 0.06%

### Out-of-sample
- 1d spread: 0.62%
- 5d spread: 1.21%
- 20d spread: 1.93%
- 60d spread: -4.18%

## Daily long-short portfolio (20-day hold)

| Period | Total return | Sharpe | Max drawdown |
|---|---|---|---|
| Full | -14.62% | -0.08 | -32.71% |
| In-sample | -11.42% | -0.14 | -27.39% |
| Out-of-sample | -3.60% | 0.01 | -32.71% |

Benchmark, SPY buy-and-hold over the same period: 72.85%

## Mean forward return by surprise decile (net of costs)

 decile        period  n_events  mean_surprise_pct  mean_ret_1d  n_ret_1d  mean_ret_5d  n_ret_5d  mean_ret_20d  n_ret_20d  mean_ret_60d  n_ret_60d
      1     in-sample        33          -9.116970    -0.000726        33    -0.003617        33      0.022013         33      0.041109         33
      2     in-sample        32           0.028438     0.000753        32    -0.000192        32      0.002948         32     -0.002304         32
      3     in-sample        32           1.303125     0.006372        32     0.006439        32      0.017043         32      0.052567         32
      4     in-sample        32           2.350312     0.008345        32     0.009284        32      0.008860         32      0.041421         32
      5     in-sample        32           3.178438    -0.004588        32     0.001232        32      0.009591         32      0.013301         32
      6     in-sample        32           4.256563    -0.002096        32     0.005497        32      0.011912         32      0.024893         32
      7     in-sample        32           5.840000    -0.000204        32     0.002130        32      0.035850         32      0.040168         32
      8     in-sample        32           7.628438    -0.006192        32    -0.004269        32      0.010789         32     -0.005362         32
      9     in-sample        32          10.762812    -0.004319        32    -0.006215        32      0.010498         32      0.047287         32
     10     in-sample        33          20.782727    -0.009338        33    -0.001974        33      0.015626         33      0.041688         33
      1 out-of-sample        17          -9.238235    -0.004038        17     0.001672        17     -0.001488         16      0.082056         12
      2 out-of-sample        22          -0.183636    -0.002343        22     0.001998        22     -0.019746         20      0.030115         19
      3 out-of-sample        33           1.329697    -0.001497        33     0.010224        33      0.007787         32      0.046310         32
      4 out-of-sample        23           2.177391     0.001639        23     0.005150        22      0.005436         22      0.024350         20
      5 out-of-sample        16           3.248125     0.003827        16     0.029725        16      0.059368         16      0.137939         14
      6 out-of-sample        25           4.292400    -0.010905        25    -0.018317        25     -0.004147         24     -0.022262         23
      7 out-of-sample        23           5.723043    -0.007408        23    -0.013385        23     -0.013598         21      0.067150         19
      8 out-of-sample        20           7.774500    -0.015938        20    -0.006869        20     -0.029038         17      0.026401         17
      9 out-of-sample        18          11.042778     0.005825        18     0.032430        18      0.068499         18      0.150725         16
     10 out-of-sample        34          24.526765     0.002205        34     0.013740        34      0.017787         31      0.040302         31

Caveat: PEAD has decayed over time and is crowded. A positive backtest on large caps is not a promise. See README.md.