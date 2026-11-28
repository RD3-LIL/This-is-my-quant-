#!/usr/bin/env python3
"""
backtest.py - the Factor Backtester.

What it does, in plain English:
1. Downloads prices (yfinance) and annual financials (SEC EDGAR)
   for a universe of large US stocks. Both are free, both are cached.
2. Once a month, scores every stock 1-5 on Ron's five Evaluator
   factors (Quality, Growth, Valuation, Moat, Risk) using ONLY data
   that was public by that date: the latest filed 10-K, and prices
   up to that day. No peeking at the future.
3. Buys the top 20 stocks by Model Score, equal weight, holds them
   for a month, then re-scores and rebalances.
4. Charges 10 basis points (0.10%) on every dollar traded, and
   reports turnover, so the result is net of the cost of trading.
5. Compares against just holding SPY, and reports the in-sample
   window (2017-2021) and the out-of-sample window (2022 onward)
   separately. The verdict is judged on out-of-sample only: that is
   the part the scoring rules were not tuned on.

Usage:
    pip install -r requirements.txt
    python3 backtest.py                 # full run, cached data
    python3 backtest.py --fresh         # refetch prices + EDGAR
    python3 backtest.py --top-n 10      # hold the top 10 instead
    python3 backtest.py --cost-bps 25   # harsher trading costs
    python3 backtest.py --tickers AAPL MSFT JPM   # small test run

Outputs (in results/):
    equity_curve.csv  - month-end portfolio value vs SPY, both = 100 at start
    monthly_returns.csv - portfolio and SPY monthly returns, holdings count
    summary.json      - every number below, machine-readable
"""

import argparse
import json
import math
from datetime import date
from pathlib import Path

import numpy as np
import pandas as pd

from data import fetch_companyfacts, fetch_prices, yfinance_fundamentals_fallback
from factors import (clamp, composite_score, extract_annual_facts,
                     quintile_score, score_leverage,
                     score_moat, score_quality, score_revenue_growth)

HERE = Path(__file__).parent
RESULTS = HERE / "results"
RESULTS.mkdir(exist_ok=True)

# --- Locked settings. Change these and you are running a different
# backtest: say so in the output, do not quietly re-tune. ---
DEFAULT_UNIVERSE = (
    "universe.txt"  # one ticker per line, see the file for the list
)
BENCHMARK = "SPY"
TOP_N = 20
COST_BPS = 10            # 10 basis points per dollar traded
IN_SAMPLE_END = "2021-12-31"   # fit / look window ends here
OOS_START = "2022-01-01"       # out-of-sample starts here
MIN_PRICE_HISTORY_MONTHS = 14  # need 12-1 momentum + 1 skipped month
RISK_FREE = 0.0                # Sharpe uses 0% risk-free, stated plainly


def load_universe(path):
    tickers = [l.strip().upper() for l in Path(path).read_text().splitlines()
               if l.strip() and not l.strip().startswith("#")]
    return tickers


# ---------------------------------------------------------------------------
# Scoring at one rebalance date. This is the point-in-time heart.
# ---------------------------------------------------------------------------

def score_all(prices, fundamentals, asof, tickers):
    """Score every ticker as of `asof` (a month-end date).

    Returns {ticker: {"q":..,"g":..,"v":..,"m":..,"r":..,"score":..}}
    for tickers that are eligible that month. A ticker is eligible
    only if it has a filed 10-K by `asof` and 14+ months of prices.
    """
    monthly = prices.resample("M").last()
    monthly = monthly[monthly.index <= asof]
    if len(monthly) < MIN_PRICE_HISTORY_MONTHS:
        return {}

    # Price signals, computed once per month for the whole universe.
    # Momentum: return from 13 months ago to 1 month ago (skip the
    # most recent month, the standard 12-1 definition, because the
    # last month tends to reverse). Low-vol: 12-month daily vol.
    mom, vol, ep = {}, {}, {}
    for t in tickers:
        s = monthly[t].dropna()
        if len(s) < MIN_PRICE_HISTORY_MONTHS:
            continue
        mom[t] = s.iloc[-2] / s.iloc[-13] - 1
        daily = prices[t].dropna()
        daily = daily[daily.index <= asof].tail(252)
        if len(daily) > 20:
            vol[t] = daily.pct_change().std() * math.sqrt(252)
        # Earnings yield: latest filed net income / today's market cap.
        # Shares outstanding come from EDGAR; if missing, skip value.
        rows = [r for r in fundamentals.get(t, [])
                if r.get("filed") and r["filed"] <= asof.strftime("%Y-%m-%d")]
        if rows and rows[-1].get("net_income") and rows[-1].get("shares"):
            mktcap = float(prices[t].asof(asof)) * rows[-1]["shares"]
            if mktcap > 0:
                ep[t] = rows[-1]["net_income"] / mktcap

    out = {}
    for t in tickers:
        rows = [r for r in fundamentals.get(t, [])
                if r.get("filed") and r["filed"] <= asof.strftime("%Y-%m-%d")]
        if not rows or t not in mom:
            continue
        latest = rows[-1]
        if latest.get("net_income") is None or latest.get("assets") is None:
            continue  # Cannot score Quality/Moat without these.
        hist = rows[-4:]  # up to 4 years, for growth + moat averages
        q = score_quality(latest.get("ocf"), latest.get("net_income"),
                          latest.get("assets"))
        g_rev = score_revenue_growth([r.get("revenue") for r in hist])
        g_mom = quintile_score(mom[t], list(mom.values()))
        g = clamp((g_rev + g_mom) / 2)  # revenue growth + momentum
        v = quintile_score(ep.get(t), list(ep.values())) if ep else 3
        m = score_moat([r.get("net_income") for r in hist],
                       [r.get("revenue") for r in hist],
                       [r.get("assets") for r in hist])
        r_lev = score_leverage(latest.get("liabilities"),
                               latest.get("assets"), latest.get("ocf"))
        r_vol = quintile_score(-vol[t], [-v_ for v_ in vol.values()]) \
            if t in vol else 3  # low vol -> high score
        r = clamp((r_lev + r_vol) / 2)  # leverage + low volatility
        out[t] = {"q": q, "g": g, "v": v, "m": m, "r": r,
                  "score": composite_score(q, g, v, m, r)}
    return out


# ---------------------------------------------------------------------------
# Metrics
# ---------------------------------------------------------------------------

def metrics(monthly_returns, label):
    """Total return, CAGR, Sharpe, max drawdown, volatility."""
    r = pd.Series(monthly_returns, dtype=float).dropna()
    if len(r) < 3:
        return {"label": label, "months": len(r), "total_return": None,
                "cagr": None, "sharpe": None, "max_drawdown": None,
                "volatility": None}
    equity = (1 + r).cumprod()
    total = float(equity.iloc[-1] - 1)
    years = len(r) / 12
    cagr = float(equity.iloc[-1] ** (1 / years) - 1)
    vol = float(r.std() * math.sqrt(12))
    sharpe = float((r.mean() - RISK_FREE / 12) / r.std() * math.sqrt(12)) \
        if r.std() > 0 else None
    dd = float(((equity / equity.cummax()) - 1).min())
    return {"label": label, "months": len(r),
            "total_return": round(total, 4), "cagr": round(cagr, 4),
            "sharpe": round(sharpe, 2) if sharpe is not None else None,
            "max_drawdown": round(dd, 4), "volatility": round(vol, 4)}


def verdict(oos, oos_bench, in_sample, in_sample_bench):
    """Plain-English verdict, judged on out-of-sample only."""
    if oos["cagr"] is None:
        return "No out-of-sample months ran, so there is no verdict."
    beat = oos["cagr"] - oos_bench["cagr"]
    lines = []
    if beat > 0.02:
        lines.append(f"Out of sample it beat the S&P 500 by {beat:.1%} a "
                     f"year after trading costs. That is a real signal, "
                     f"not just a good backtest chart.")
    elif beat > 0:
        lines.append(f"Out of sample it beat the S&P 500 by {beat:.1%} a "
                     f"year after costs. Positive, but small enough that "
                     f"one bad year could erase it.")
    else:
        lines.append(f"Out of sample it lagged the S&P 500 by {-beat:.1%} "
                     f"a year after costs. On fresh data the factor did "
                     f"not work, whatever the in-sample window said.")
    if in_sample["cagr"] is not None and oos["cagr"] is not None:
        gap = in_sample["cagr"] - oos["cagr"]
        if gap > 0.05 and beat <= 0:
            lines.append(f"The in-sample CAGR was {gap:.1%} a year higher "
                         f"than out-of-sample, and out-of-sample it did "
                         f"not beat the market at all. That is the classic "
                         f"overfit shape: rules that fit the past and do "
                         f"not predict the future.")
        elif gap > 0.05:
            lines.append(f"The in-sample CAGR was {gap:.1%} a year higher "
                         f"than out-of-sample. Some of that is normal: "
                         f"2017-2021 was a stronger bull market than "
                         f"2022 onward, and the out-of-sample result still "
                         f"held up, so this is a regime gap more than "
                         f"proof of overfitting. Watch it, do not ignore it.")
        else:
            lines.append("In-sample and out-of-sample CAGRs were close, "
                         "which is what you want to see: the result did "
                         "not fall apart on fresh data.")
    # Drawdowns are negative: -15% is BETTER (smaller fall) than -20%.
    if oos["max_drawdown"] > oos_bench["max_drawdown"]:
        lines.append("It also fell less than the market at its worst, "
                     "so the risk side of the score did some work.")
    else:
        lines.append("It fell further than the market at its worst, so "
                     "the portfolio was bumpier than holding the index.")
    return " ".join(lines)


# ---------------------------------------------------------------------------
# Main run
# ---------------------------------------------------------------------------

def run(args):
    tickers = args.tickers or load_universe(HERE / DEFAULT_UNIVERSE)
    start = args.start or "2016-01-01"
    end = args.end or date.today().isoformat()

    prices = fetch_prices(tickers, start, end, fresh=args.fresh)

    print("Fetching fundamentals from SEC EDGAR "
          "(cached in data/cache/, ~0.15s per ticker) ...")
    fundamentals, coverage = {}, {}
    for t in tickers:
        facts = fetch_companyfacts(t, fresh=args.fresh)
        rows = extract_annual_facts(facts) if facts else []
        if len(rows) < 2:  # EDGAR thin or failed: try yfinance, 5 years
            fb = yfinance_fundamentals_fallback(t)
            if len(fb) > len(rows):
                rows, coverage[t] = fb, "yfinance-fallback"
            else:
                coverage[t] = "edgar" if rows else "NONE"
        else:
            coverage[t] = "edgar"
        fundamentals[t] = sorted(rows, key=lambda r: r["fy"])
        n_years = len(fundamentals[t])
        fy_range = (f"{fundamentals[t][0]['fy']}-{fundamentals[t][-1]['fy']}"
                    if n_years else "none")
        print(f"  {t:<6} {coverage[t]:<18} {n_years:>2} fiscal years ({fy_range})")

    # Monthly rebalance at each month-end, starting once we have
    # 14 months of prices for momentum.
    month_ends = prices.resample("M").last().index
    month_ends = [d for d in month_ends
                  if d >= pd.Timestamp("2017-03-01")
                  and d <= pd.Timestamp(end)]
    bench_monthly = prices[BENCHMARK].resample("M").last().pct_change()

    equity, bench_equity = 100.0, 100.0
    holdings = {}          # ticker -> weight, from last rebalance
    curve, monthly_rows = [], []
    total_turnover = 0.0
    n_rebalances = 0

    for i, asof in enumerate(month_ends[:-1]):
        nxt = month_ends[i + 1]
        scored = score_all(prices, fundamentals, asof, tickers)
        if not scored:
            continue
        # Top N by Model Score; ties broken by Valuation, then ticker,
        # so the pick is deterministic, not random.
        ranked = sorted(scored.items(),
                        key=lambda kv: (-kv[1]["score"], -kv[1]["v"], kv[0]))
        top = [t for t, _ in ranked[:args.top_n]]
        new_weights = {t: 1.0 / len(top) for t in top}
        # Turnover: dollars that changed hands at this rebalance.
        turnover = sum(abs(new_weights.get(t, 0) - holdings.get(t, 0))
                       for t in set(new_weights) | set(holdings)) / 2
        total_turnover += turnover
        n_rebalances += 1
        cost = turnover * args.cost_bps / 10_000  # cost as a fraction
        holdings = new_weights

        # Next month's return: equal-weighted holdings, minus costs.
        rets = []
        for t in top:
            p0 = prices[t].asof(asof)
            p1 = prices[t].asof(nxt)
            if p0 and p1:
                rets.append(p1 / p0 - 1)
        if not rets:
            continue
        port_ret = float(np.mean(rets)) - cost
        bench_ret = float(bench_monthly.loc[nxt]) \
            if nxt in bench_monthly.index else float("nan")
        equity *= (1 + port_ret)
        bench_equity *= (1 + bench_ret) if not math.isnan(bench_ret) else 1
        curve.append({"date": nxt.strftime("%Y-%m-%d"),
                      "portfolio": round(equity, 2),
                      "spy": round(bench_equity, 2),
                      "holdings": ",".join(top)})
        monthly_rows.append({"date": nxt.strftime("%Y-%m-%d"),
                             "portfolio": port_ret, "spy": bench_ret,
                             "n_holdings": len(top),
                             "turnover": round(turnover, 4),
                             "cost": round(cost, 5)})

    if not monthly_rows:
        print("No months ran. Check the price download and the date range.")
        return {}

    curve_df = pd.DataFrame(curve)
    monthly_df = pd.DataFrame(monthly_rows)
    curve_df.to_csv(RESULTS / "equity_curve.csv", index=False)
    monthly_df.to_csv(RESULTS / "monthly_returns.csv", index=False)

    months = monthly_df.set_index("date")
    in_s = months[months.index <= IN_SAMPLE_END]
    oos = months[months.index >= OOS_START]
    summary = {
        "universe": tickers,
        "top_n": args.top_n,
        "cost_bps_per_dollar_traded": args.cost_bps,
        "months": len(months),
        "rebalances": n_rebalances,
        "avg_monthly_turnover": round(float(monthly_df["turnover"].mean()), 4),
        "annual_turnover_pct": round(
            float(monthly_df["turnover"].mean() * 12 * 100), 1),
        "avg_holdings": round(float(monthly_df["n_holdings"].mean()), 1),
        "coverage": coverage,
        "full": metrics(months["portfolio"], "full"),
        "full_benchmark": metrics(months["spy"], "full SPY"),
        "in_sample": metrics(in_s["portfolio"], "in-sample 2017-2021"),
        "in_sample_benchmark": metrics(in_s["spy"], "in-sample SPY"),
        "out_of_sample": metrics(oos["portfolio"], "out-of-sample 2022+"),
        "out_of_sample_benchmark": metrics(oos["spy"], "out-of-sample SPY"),
    }
    summary["verdict"] = verdict(summary["out_of_sample"],
                                 summary["out_of_sample_benchmark"],
                                 summary["in_sample"],
                                 summary["in_sample_benchmark"])
    (RESULTS / "summary.json").write_text(json.dumps(summary, indent=2))

    # --- Print the result, plain English first, numbers second. ---
    print("\n" + "=" * 68)
    print("FACTOR BACKTESTER: top-{} by Model Score, monthly rebalance"
          .format(args.top_n))
    print(f"Universe: {len(tickers)} large caps, "
          f"{months.index[0]} to {months.index[-1]}")
    print(f"Costs: {args.cost_bps} bps per dollar traded. "
          f"Avg turnover: {summary['annual_turnover_pct']}% of the "
          f"portfolio a year.")
    for key in ["full", "in_sample", "out_of_sample"]:
        m, b = summary[key], summary[key + "_benchmark"] \
            if key != "full" else summary["full_benchmark"]
        print(f"\n{key.replace('_', ' ').title()}:")
        print(f"  Portfolio: {m['total_return']:.1%} total, "
              f"{m['cagr']:.1%} CAGR, Sharpe {m['sharpe']}, "
              f"max drawdown {m['max_drawdown']:.1%}")
        print(f"  SPY:       {b['total_return']:.1%} total, "
              f"{b['cagr']:.1%} CAGR, Sharpe {b['sharpe']}, "
              f"max drawdown {b['max_drawdown']:.1%}")
    print("\nVERDICT (out-of-sample only):")
    print("  " + summary["verdict"])
    print("\nFiles: results/equity_curve.csv, results/monthly_returns.csv, "
          "results/summary.json")
    return summary


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--tickers", nargs="*", default=None)
    ap.add_argument("--start", default=None)
    ap.add_argument("--end", default=None)
    ap.add_argument("--top-n", type=int, default=TOP_N)
    ap.add_argument("--cost-bps", type=float, default=COST_BPS)
    ap.add_argument("--fresh", action="store_true",
                    help="Refetch prices and EDGAR instead of using cache")
    run(ap.parse_args())
