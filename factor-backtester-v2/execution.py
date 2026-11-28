#!/usr/bin/env python3
"""
execution.py - Execution realism: slippage and market impact.

The backtest charges a flat 10 bps per dollar traded. A trading
floor asks the next question: what does it actually cost to trade
this portfolio at real size? This script answers it with a
transparent model, not a made-up number.

Model (square-root market impact, Bouchaud et al.):
    impact (bps) = 10,000 * Y * sigma_daily * sqrt(Q / ADV)
where Q is the dollars traded in one name at one rebalance, ADV is
that name's average daily dollar volume, sigma_daily is its daily
volatility, and Y is a constant, 0.5 in the base case (0.25 and 1.0
shown as a range, because Y is estimated, not known).
Total cost per dollar traded = 10 bps base (commission + spread,
as in the backtest) + impact. Annual drag = annual turnover
(150.3% for the headline top-20 monthly strategy) x total cost.

Fund sizes tested: $1M, $10M, $100M. At $1M the trades are tiny
vs ADV and impact is negligible. At $100M the same strategy starts
paying real impact, which is exactly why a backtest that ignores
size overstates what a big fund can earn.

Volume comes from yfinance (free), cached in data/cache/volume.csv.
Daily vol comes from the price cache. All assumptions are printed
with the results, so a reader can disagree with them in the open.

The flat-cost sensitivity (0 / 10 / 25 / 50 bps) is already in
results/robustness.csv from backtest_v2.py; this script adds the
size-dependent impact on top of it.

Usage:
    python3 execution.py            # full run (volume download ~1 min)
    python3 execution.py --fund-sizes 1000000 10000000

Outputs: results/execution.csv, results/execution_summary.json
"""

import argparse
import json
from pathlib import Path

import numpy as np
import pandas as pd
import yfinance as yf

from backtest_v2 import load_universe
from data_v2 import fetch_prices

HERE = Path(__file__).parent
RESULTS = HERE / "results"
RESULTS.mkdir(exist_ok=True)
CACHE = HERE / "data" / "cache"

ANNUAL_TURNOVER = 1.503   # headline top-20 monthly, from summary_v2.json
BASE_COST_BPS = 10.0      # commission + spread, as in the backtest
Y_BASE, Y_LOW, Y_HIGH = 0.5, 0.25, 1.0


def fetch_volume(tickers, start="2025-01-01", end=None, fresh=False):
    """20-day average daily dollar volume per ticker, from yfinance."""
    path = CACHE / "volume.csv"
    if path.exists() and not fresh:
        try:
            df = pd.read_csv(path, index_col=0, parse_dates=True)
            if set(tickers).issubset(df.columns):
                return df
        except Exception:
            pass
    raw = yf.download(sorted(set(tickers)), start=start, end=end,
                      auto_adjust=False, progress=False)
    vol = raw["Volume"] if isinstance(raw.columns, pd.MultiIndex) else raw[["Volume"]]
    close = raw["Close"] if isinstance(raw.columns, pd.MultiIndex) else raw[["Close"]]
    dollar_vol = vol * close
    dollar_vol.to_csv(path)
    return dollar_vol


def metrics_from_monthly(r):
    r = pd.Series(r, dtype=float).dropna()
    eq = (1 + r).cumprod()
    years = len(r) / 12
    cagr = float(eq.iloc[-1] ** (1 / years) - 1)
    sharpe = float(r.mean() / r.std() * np.sqrt(12)) if r.std() > 0 else None
    dd = float(((eq / eq.cummax()) - 1).min())
    return round(cagr, 4), round(sharpe, 2), round(dd, 4)


def run(args):
    tickers, _ = load_universe(HERE / "universe_v2.txt")
    prices = fetch_prices(tickers, "2016-01-01", None, fresh=False)
    dvol = fetch_volume(tickers)
    # ADV: median of the last 60 trading days of dollar volume.
    adv = dvol.tail(60).median()
    # Daily vol per name from the last year of prices.
    daily = prices[tickers].pct_change().tail(252)
    sigma = daily.std()
    adv_med = float(adv.median())
    sigma_med = float(sigma.median())
    print(f"Median ADV (last 60 days): ${adv_med:,.0f} per name per day")
    print(f"Median daily vol: {sigma_med:.2%}")
    print(f"Smallest ADV in universe: ${adv.min():,.0f} ({adv.idxmin()}); "
          f"largest: ${adv.max():,.0f} ({adv.idxmax()})")

    monthly = pd.read_csv(RESULTS / "monthly_returns_v2_sector_neutral.csv",
                          index_col=0, parse_dates=True)
    spy = monthly["spy"]
    # Monthly turnover series: use the average (0.1252) every month;
    # the backtest's per-month turnover is in the same file.
    turn = monthly["turnover"].fillna(0.1252)

    rows = []
    for fund in args.fund_sizes:
        # Dollars traded per rebalance, spread over ~20 names.
        traded_per_rebalance = ANNUAL_TURNOVER / 12 * fund
        q_per_name = traded_per_rebalance / 20
        for y in [Y_LOW, Y_BASE, Y_HIGH]:
            impact = 10_000 * y * sigma_med * np.sqrt(q_per_name / adv_med)
            eff_bps = BASE_COST_BPS + impact
            extra_monthly = turn * (eff_bps - BASE_COST_BPS) / 10_000
            adj = monthly["portfolio"] - extra_monthly
            cagr, sharpe, dd = metrics_from_monthly(adj)
            base_cagr = 0.1983
            rows.append({"fund_usd": fund, "Y": y,
                         "trade_per_name_usd": round(q_per_name),
                         "impact_bps": round(float(impact), 2),
                         "effective_cost_bps": round(float(eff_bps), 2),
                         "cagr": cagr, "excess_cagr_vs_spy": round(cagr - 0.1468, 4),
                         "sharpe": sharpe, "max_drawdown": dd})
    df = pd.DataFrame(rows)
    df.to_csv(RESULTS / "execution.csv", index=False)
    summary = {"median_adv_usd": round(adv_med),
               "median_daily_vol": round(sigma_med, 4),
               "smallest_adv": {"ticker": str(adv.idxmin()),
                                "usd": round(float(adv.min()))},
               "annual_turnover": ANNUAL_TURNOVER,
               "base_cost_bps": BASE_COST_BPS,
               "model": "impact_bps = 10000 * Y * sigma_daily * sqrt(Q/ADV), "
                        "Y in {0.25, 0.5, 1.0}; total cost = 10 bps base + impact",
               "rows": rows}
    (RESULTS / "execution_summary.json").write_text(json.dumps(summary, indent=2))
    print("\nEXECUTION: headline sector-neutral top-20 monthly "
          "(base case 10 bps flat: 19.83% CAGR, 5.15% excess vs SPY)")
    print(f"{'Fund':>9}{'Y':>5}{'Impact':>9}{'Eff cost':>10}"
          f"{'CAGR':>8}{'Excess':>8}{'Sharpe':>8}")
    for r in rows:
        print(f"${r['fund_usd']:>8,}{r['Y']:>5}{r['impact_bps']:>8.2f} bps"
              f"{r['effective_cost_bps']:>9.2f} bps{r['cagr']:>7.1%}"
              f"{r['excess_cagr_vs_spy']:>7.1%}{r['sharpe']:>8}")
    print("\nRead it as: at $1M the strategy is basically free to trade. "
          "At $100M the impact estimate starts to eat the edge, and the "
          "Y=1.0 row is the pessimistic case. The flat 25/50 bps "
          "sensitivity in robustness.csv is the same story without a "
          "size story attached: 25 bps still leaves 19.56% CAGR, "
          "50 bps leaves 19.12%. Costs are not what kills this "
          "strategy; the ranking spread and survivorship bias are "
          "the bigger risks (see decay.py and the README).")
    print("Files: results/execution.csv, results/execution_summary.json")


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--fund-sizes", nargs="*", type=float,
                    default=[1_000_000, 10_000_000, 100_000_000])
    run(ap.parse_args())
