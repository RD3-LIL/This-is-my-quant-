#!/usr/bin/env python3
"""
decay.py - Signal decay: how fast does the factor signal fade?

Question a trading floor actually asks: if I buy the top 20 today
and do NOT rebalance, how long does the edge last? That sets the
right rebalance speed. Monthly rebalancing is only right if the
signal dies fast; if it lasts 6-12 months, monthly trading is just
paying costs for nothing.

Method (honest, no lookahead):
- Every month-end from 2017 to 2025, form the top 20 (sector-neutral
  score) and the bottom 20, using only data filed by that date.
- Hold them WITHOUT rebalancing and measure forward total returns
  at 1, 3, 6 and 12 months, minus the same-horizon SPY return.
- Report the mean spread (top minus bottom, and top minus SPY),
  its t-stat (Newey-West), and the hit rate (share of months where
  top beat bottom / SPY). A fading signal shows a spread that
  shrinks, or turns negative, as the horizon lengthens.
- Horizons need future prices, so the 12-month sample ends in
  Nov 2025 and is smaller than the 1-month sample. N is reported
  per horizon, not hidden.

Usage:
    python3 decay.py            # full run, cached data (a few minutes)
    python3 decay.py --fresh

Outputs: results/decay.csv, results/decay_summary.json
"""

import argparse
import json
import math
from datetime import date
from pathlib import Path

import numpy as np
import pandas as pd
from scipy import stats as st

from backtest_v2 import load_universe, newey_west_se, score_all
from data_v2 import fetch_companyfacts, fetch_prices, yfinance_fundamentals_fallback
from factors_v2 import extract_annual_facts

HERE = Path(__file__).parent
RESULTS = HERE / "results"
RESULTS.mkdir(exist_ok=True)

HORIZONS = [1, 3, 6, 12]


def _t(x):
    x = np.asarray(x, dtype=float)
    x = x[~np.isnan(x)]
    if len(x) < 3:
        return None, None
    se = newey_west_se(x)
    t = float(x.mean() / se) if se and se > 0 else float("nan")
    p = float(2 * st.t.sf(abs(t), df=len(x) - 1)) if np.isfinite(t) else None
    return (round(t, 2) if np.isfinite(t) else None,
            round(p, 4) if p is not None else None)


def run(args):
    tickers, sectors = load_universe(HERE / "universe_v2.txt")
    end = date.today().isoformat()
    prices = fetch_prices(tickers, "2016-01-01", end, fresh=args.fresh)
    fundamentals = {}
    for t in tickers:
        facts = fetch_companyfacts(t, fresh=args.fresh)
        rows = extract_annual_facts(facts) if facts else []
        if len(rows) < 2:
            fb = yfinance_fundamentals_fallback(t)
            if len(fb) > len(rows):
                rows = fb
        fundamentals[t] = sorted(rows, key=lambda r: r["fy"])
    month_ends = prices.resample("M").last().index
    month_ends = [d for d in month_ends
                  if d >= pd.Timestamp("2017-03-01")
                  and d <= pd.Timestamp(end)]
    monthly = prices.resample("M").last()
    bench = prices["SPY"].resample("M").last()

    def fwd_ret(ticker, start, months):
        """Buy-and-hold total return for `ticker` over `months` months
        starting at month-end `start`. None if prices are missing."""
        try:
            idx = monthly.index.get_loc(start)
        except KeyError:
            return None
        if idx + months >= len(monthly):
            return None
        p0 = monthly[ticker].iloc[idx]
        p1 = monthly[ticker].iloc[idx + months]
        if pd.isna(p0) or pd.isna(p1) or p0 == 0:
            return None
        return float(p1 / p0 - 1)

    rows = []
    for i, asof in enumerate(month_ends[:-1]):
        scored = score_all(prices, fundamentals, asof, tickers, sectors)
        if len(scored) < 40:
            continue
        ranked = sorted(scored.items(),
                        key=lambda kv: (-kv[1]["sn"], -kv[1]["v"], kv[0]))
        top = [t for t, _ in ranked[:20]]
        bottom = [t for t, _ in ranked[-20:]]
        for h in HORIZONS:
            def mean_fwd(names):
                rs = [fwd_ret(t, asof, h) for t in names]
                rs = [r for r in rs if r is not None]
                return float(np.mean(rs)) if rs else None
            rt, rb, rs = mean_fwd(top), mean_fwd(bottom), fwd_ret("SPY", asof, h)
            if rt is None or rb is None or rs is None:
                continue
            rows.append({"date": asof.strftime("%Y-%m-%d"), "horizon_m": h,
                         "top": rt, "bottom": rb, "spy": rs,
                         "spread_top_bottom": rt - rb,
                         "excess_top_spy": rt - rs})
    df = pd.DataFrame(rows)
    df.to_csv(RESULTS / "decay.csv", index=False)

    summary = {}
    print("\nSIGNAL DECAY: buy top 20, hold, do not rebalance")
    print(f"{'Horizon':<10}{'N':>5}{'Top-Bottom':>13}{'t':>7}{'p':>8}"
          f"{'Top-SPY':>10}{'Hit%':>7}")
    for h in HORIZONS:
        sub = df[df["horizon_m"] == h]
        spread = sub["spread_top_bottom"].values
        excess = sub["excess_top_spy"].values
        t_sp, p_sp = _t(spread)
        t_ex, p_ex = _t(excess)
        # Annualise the spread for comparability across horizons:
        # a 12-month spread is a 12-month number, a 1-month spread is not.
        ann = float(np.mean(spread) * (12 / h))
        summary[str(h)] = {
            "n_months": int(len(sub)),
            "mean_spread_top_minus_bottom": round(float(np.mean(spread)), 4),
            "spread_annualised": round(ann, 4),
            "spread_t_stat_nw": t_sp, "spread_p_value": p_sp,
            "mean_excess_top_minus_spy": round(float(np.mean(excess)), 4),
            "excess_t_stat_nw": t_ex, "excess_p_value": p_ex,
            "hit_rate_top_beats_bottom": round(float(np.mean(spread > 0)), 3),
            "hit_rate_top_beats_spy": round(float(np.mean(excess > 0)), 3),
        }
        print(f"{str(h) + 'm':<10}{len(sub):>5}"
              f"{np.mean(spread):>12.1%}{str(t_sp):>7}{str(p_sp):>8}"
              f"{np.mean(excess):>9.1%}{np.mean(spread > 0):>6.0%}")
    (RESULTS / "decay_summary.json").write_text(json.dumps(summary, indent=2))
    print("\nRead it as: the spread is the edge per holding period. If the "
          "annualised spread falls as the horizon lengthens, the signal "
          "decays and faster rebalancing earns its costs. If it holds "
          "up at 6-12 months, monthly rebalancing is mostly churn.")
    print("Files: results/decay.csv, results/decay_summary.json")


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--fresh", action="store_true")
    run(ap.parse_args())
