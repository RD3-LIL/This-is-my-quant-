# Earnings Drift Backtest (PEAD)

## What is PEAD, in plain English?

When a company reports earnings much better than analysts expected, its
stock often does not jump all at once and stop. It keeps drifting up
for weeks. When it reports much worse than expected, it keeps drifting
down. That slow follow-through is called **post-earnings-announcement
drift**, or PEAD.

It was a famous finding in the 1960s, and quant firms have traded
versions of it for decades. The honest question this project asks is:
does it still work on big, well-covered US stocks, if you trade it
carefully, after costs, and without cheating?

## The short answer from this backtest

**No, not in this version, on these stocks, in this period.** The
long-short spread is basically zero, and the daily portfolio loses
money. That is a real result, not a bug, and it is exactly the kind of
answer a quant firm wants before it risks money: a clean "no" is worth
more than a backtest that was tortured until it said "yes".

## How to run it

```bash
cd earnings-drift
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python earnings_drift.py
```

That takes about 45 seconds (most of it is downloading data). A fast
10-ticker test:

```bash
python earnings_drift.py --quick
```

Change the universe, dates or output folder:

```bash
python earnings_drift.py --tickers AAPL,MSFT,NVDA --out my-run
python earnings_drift.py --start 2023-01-01 --end 2026-06-30
```

Outputs go in `results/` (or the folder you pass with `--out`):

| File | What it is |
|---|---|
| `events.csv` | One row per earnings event, with surprise, entry price and forward returns |
| `deciles.csv` | Average forward return per surprise decile, in-sample vs out-of-sample |
| `daily_portfolio.csv` | Daily return of the long-short portfolio |
| `summary.json` | Every headline number, machine readable |
| `results.md` | The same numbers in plain text |

## The method, step by step

1. **Universe:** 30 liquid large caps (AAPL, MSFT, NVDA, JPM, XOM, UNH,
   WMT, and so on), 2022-01-01 to 2026-11-28. Big names are where the
   data is most complete, and where PEAD is supposed to be weakest.
   That makes this a hard test on purpose.
2. **Signal, a true surprise, not a proxy:** from yfinance,
   `Surprise(%) = (Reported EPS - Estimated EPS) / |Estimated EPS|`.
   Two data-quality rules, both written in the code:
   - Drop events with `|EPS estimate| < $0.50`. A few cents on a tiny
     estimate is a huge percent but means nothing. Example in this
     data: NFLX, Jan 2022, estimate $0.08, reported $0.13, "surprise"
     +61%, while the stock fell 22% that day on subscribers and
     guidance. Keeping those events made the signal almost pure noise
     (surprise vs next-day reaction correlation 0.05). Dropping them
     raised it to 0.23 on the 10-ticker test.
   - Winsorise the surprise at +/-30%, so one freak quarter cannot
     dominate a decile. The raw value is kept in `events.csv` as
     `surprise_pct_raw` so you can check this.
3. **No lookahead:** entry is the close of the **first trading day
   after** the earnings date. If a company reports after the close,
   the next day's gap is already in the price by the time we trade,
   and we still wait until that day's close. We deliberately give up
   the first-day jump. Nothing in here trades on news before it existed.
4. **Deciles:** events are sorted into 10 groups by surprise. The
   cutoffs are learned **only from the in-sample years** (2022-2024)
   and then applied to the out-of-sample years (2025-2026). Learning
   cutoffs from the full sample would leak future information into
   the past test.
5. **Forward returns:** measured at 1, 5, 20 and 60 trading days after
   entry, net of a 20 bps round-trip cost (10 bps in, 10 bps out).
6. **Long-short portfolio:** long the top surprise decile, short the
   bottom decile, equal weight, hold 20 trading days. On days with no
   active trades it sits in cash and returns 0%, which dilutes the
   Sharpe honestly instead of hiding empty days.

## Real results (run 28 Nov 2026, full 30-ticker universe)

- **Events:** 553 with a real surprise (322 in-sample, 231
  out-of-sample). Dropped: 1 with no reported EPS/estimate, 41 for
  the tiny-estimate rule, 905 outside the date range (yfinance returns
  up to 40 earnings dates per ticker, going back years).
- **Signal check:** correlation between surprise and the next-day
  price reaction is **0.15**. Positive, as it should be, but weak.
  Earnings surprises alone do not explain most of the move. Revenue,
  guidance and the call matter too, and this data has none of those.
- **Long-short spread, top decile minus bottom decile, event level:**

  | Horizon | In-sample (2022-2024) | Out-of-sample (2025-2026) |
  |---|---|---|
  | 1 day | -0.86% | +0.62% |
  | 5 days | +0.16% | +1.21% |
  | 20 days | -0.64% | +1.93% |
  | 60 days | +0.06% | -4.18% |

  The signs flip between periods and horizons. That is noise, not an
  edge. The 60-day out-of-sample number is based on only 31 top-decile
  and 12 bottom-decile events with a full 60 trading days of prices
  left, so treat it as especially shaky.
- **Daily long-short portfolio, 20-day hold:**

  | Period | Total return | Sharpe | Max drawdown |
  |---|---|---|---|
  | Full (2022-2026) | -14.62% | -0.08 | -32.71% |
  | In-sample | -11.42% | -0.14 | -27.39% |
  | Out-of-sample | -3.60% | +0.01 | -32.71% |

  Long-only top decile, for comparison: -0.51% total, Sharpe +0.09
  over the full period. SPY buy-and-hold over the same period:
  **+72.85%**.
- **Win rates, top decile, in-sample:** 24% at 1 day, 52% at 5 days,
  61% at 20 days, 64% at 60 days. The win rate rises with horizon
  mostly because the whole market rose over this period, so almost
  anything held for 60 days won. The bottom decile won almost as
  often (64% at 20 days), which is why the spread is zero.

## Honest caveats (read these before you believe any PEAD backtest)

- **PEAD has decayed and is crowded.** The original finding is from
  the 1960s-80s, on small and mid caps, when information travelled
  slowly. On 2020s large caps, with instant earnings coverage and
  algos trading the release in milliseconds, most of the move happens
  in the first minutes. Entering at the next day's close, as we do
  here, misses it by design. That is the price of no lookahead.
- **EPS surprise is a thin signal.** It ignores revenue surprise,
  guidance, buybacks and what was said on the call. A stock can beat
  EPS and still fall 20% on guidance (see the NFLX example above).
  Quant firms use analyst forecast dispersion, revenue surprise and
  guidance text. Free yfinance data does not give you those cleanly.
- **Small sample.** 553 events sounds like a lot, but that is about
  33 events per decile in-sample. One or two big movers swing a
  decile's mean by a percent or more. The out-of-sample deciles are
  uneven (17 to 34 events) because the surprise distribution shifted
  in 2025-2026 and the cutoffs were fixed from 2022-2024.
- **No risk adjustment.** Returns here are raw, not adjusted for
  market beta or sector. The long-short portfolio is roughly market
  neutral by construction (long and short the same kind of stocks),
  but the event-level returns are not.
- **Costs are a guess.** 20 bps round trip is reasonable for liquid
  large caps, but shorting costs, borrow availability and market
  impact are not in here. Real costs would be worse, not better.
- **This is research, not a trading recommendation.** Nothing here
  is a signal to buy or sell anything.

## What would make this stronger (next steps, if you want them)

1. **More stocks, especially mid caps**, where PEAD is historically
   stronger and coverage is thinner. That needs a bigger universe
   and longer download time, and yfinance earnings coverage gets
   spottier outside large caps.
2. **A better surprise:** standardised unexpected earnings (SUE),
   surprise divided by the dispersion of analyst estimates, instead
   of a raw percent. That needs estimate dispersion, which yfinance
   does not provide.
3. **Revenue surprise and guidance**, from earnings call transcripts
   or a paid data source. That is the step where free data runs out.
4. **Enter at the next open instead of the next close**, to see how
   much of the drift is just the overnight gap. That is a legitimate
   sensitivity test, as long as you use open prices you could actually
   trade at, not the close before the news.

## Files

- `earnings_drift.py` — the whole backtest, commented for a non-coder
- `README.md` — this file
- `requirements.txt` — yfinance, pandas, numpy
- `results/` — output of the run on 28 Nov 2026 (see the table above)
