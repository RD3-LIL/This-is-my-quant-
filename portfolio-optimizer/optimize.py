#!/usr/bin/env python3
"""
optimize.py - the Portfolio Optimizer.

Ron’s Factor Backtester v1 worked out-of-sample (18.7% CAGR vs
11.5% for SPY, 2022-Oct 2026), but it held the top 20 stocks
equal weight. A quant firm would not equal-weight: it would size
each position by risk. This script asks, on the SAME stocks, the
SAME factor scores, and the SAME out-of-sample window: does
sizing by risk actually help, after trading costs?

In plain English, the four ways of sizing:
  1. EQ (equal weight) - the baseline. Every stock gets 1/20th.
     This should roughly reproduce Factor Backtester v1.
  2. INVOL (inverse volatility) - calm stocks get more money,
     jumpy stocks get less. Weight is 1 / volatility.
  3. MV (mean-variance) - the textbook Markowitz optimiser.
     It tries to get the most expected return per unit of risk,
     with hard rules: no stock over 10%, no sector over 30%,
     long only, no leverage. Expected return here is NOT a
     crystal-ball forecast: it is the factor Model Score itself
     (higher score = higher expected return), so it uses only
     point-in-time information, exactly like v1.
  4. RP (risk parity) - every stock contributes the SAME amount
     of risk to the portfolio. No stock is allowed to dominate
     the portfolio’s bumps, even if it looks cheap.

On top of INVOL, MV and RP (and one EQ version, for a fair
comparison) we add the same risk controls a real desk uses:
  * Volatility targeting: aim for 15% annual volatility. Each
    month we forecast the portfolio’s volatility from the last
    252 trading days. If the forecast is above 15%, we hold
    some cash instead (exposure = 15% / forecast). We NEVER
    lever above 100% - if the forecast is below 15% we just
    stay fully invested. Cash earns 0% here, stated plainly.
  * Drawdown control: if the portfolio is more than 15% below
    its own peak at a rebalance date, we halve exposure for the
    next month, until it recovers to within 5% of the peak.
    This is a blunt brake, not a prediction. The run reports
    how often it actually fired, so you can see if it helped
    or just sat there.

How to run it:
    pip install -r requirements.txt
    python3 optimize.py              # full run, cached factor data
    python3 optimize.py --quick      # 12 OOS months only, fast test
    python3 optimize.py --target-vol 0.12   # aim for 12% vol instead
    python3 optimize.py --cost-bps 25       # harsher trading costs
    python3 optimize.py --no-vol-target     # raw weights, no risk overlay

Outputs (in results/):
    comparison.csv     - CAGR / Sharpe / max drawdown / turnover,
                         per method, per window (full, in-sample, OOS)
    equity_curves.csv  - month-end value of each method vs SPY
    monthly_returns.csv - monthly return of each method, net of costs
    summary.json       - every number above, machine-readable

Honesty rules, same as v1:
  * Point-in-time only. Scores come from score_all() in the
    Factor Backtester, which only sees 10-Ks filed by the
    rebalance date and prices up to that date. Covariances and
    volatilities use the 252 trading days ENDING on the
    rebalance date. Nothing uses next month’s prices except to
    score the return that month, which is the thing being measured.
  * Out-of-sample is 2022-Oct 2026. The verdict is judged there.
    The full window (2017-Oct 2026) is shown for context only.
  * Costs are 10 bps per dollar traded, charged on the actual
    change in each position (weight x exposure), not on the
    headline weight change. Turnover is reported per method.
  * Benchmark is SPY total return. Sharpe uses a 0% risk-free rate.
  * Same survivorship bias as v1: the universe is 32 large caps
    that are large caps TODAY. That flatters every method here.
"""

import argparse
import json
import math
import sys
from datetime import date
from pathlib import Path

import numpy as np
import pandas as pd
from scipy.optimize import minimize

# --- Reuse the Factor Backtester, do not copy-paste its scoring. ---
# That way the stocks, the scores and the point-in-time rules are
# identical to v1, and a fix there flows through here.
FB = Path(__file__).parent.parent / "factor-backtester"
sys.path.insert(0, str(FB))
from backtest import score_all  # noqa: E402
from data import fetch_companyfacts, fetch_prices, yfinance_fundamentals_fallback  # noqa: E402
from factors import extract_annual_facts  # noqa: E402

HERE = Path(__file__).parent
RESULTS = HERE / "results"
RESULTS.mkdir(exist_ok=True)

# --- Locked settings. Change these and you are running a different
# backtest: say so in the output, do not quietly re-tune. ---
TOP_N = 20
COST_BPS = 10            # 10 bps per dollar traded
TARGET_VOL = 0.15        # aim for 15% annual volatility
MAX_WEIGHT = 0.10        # no single stock over 10% (MV only)
SECTOR_CAP = 0.30        # no sector over 30% (MV only)
RP_MAX_WEIGHT = 0.15     # risk parity cap, keeps one calm stock
                         # from taking over the whole portfolio
LOOKBACK_DAYS = 252      # one trading year, for vol / covariance
IN_SAMPLE_END = "2021-12-31"
OOS_START = "2022-01-01"
OOS_END = "2026-10-31"
FULL_START = "2017-04-30"  # first month v1 produced a return for
BENCHMARK = "SPY"
RISK_FREE = 0.0
DD_TRIGGER = -0.15       # drawdown control: halve exposure below this
DD_RELEASE = -0.05       # ... until recovered to within 5% of peak

# Sector map, GICS-style, for the 32-ticker universe. This is a
# hand-written lookup, not fetched data: if a ticker changes
# sector, update it here and say so. It is used ONLY for the MV
# sector cap, never for picking stocks.
SECTORS = {
    "AAPL": "Tech", "MSFT": "Tech", "NVDA": "Tech", "AVGO": "Tech",
    "ORCL": "Tech", "CRM": "Tech", "AMD": "Tech", "CSCO": "Tech",
    "ACN": "Tech", "TXN": "Tech", "QCOM": "Tech",
    "GOOGL": "Comms", "META": "Comms", "NFLX": "Comms",
    "AMZN": "ConsDisc", "HD": "ConsDisc",
    "WMT": "Staples", "COST": "Staples", "PG": "Staples",
    "PEP": "Staples", "KO": "Staples",
    "UNH": "Health", "JNJ": "Health", "ABBV": "Health",
    "LLY": "Health", "MRK": "Health",
    "JPM": "Financials", "BAC": "Financials", "V": "Financials",
    "MA": "Financials",
    "XOM": "Energy", "CVX": "Energy",
}


# ---------------------------------------------------------------------------
# Covariance and volatility: one trading year, shrunk, no lookahead.
# ---------------------------------------------------------------------------

def shrunk_cov(daily_rets):
    """Sample covariance, shrunk 30% toward its own diagonal.

    Why shrink? With 20 stocks and 252 days the sample covariance
    is noisy: the optimiser will chase that noise and put too much
    money on whatever happened to look calm. Shrinking pulls the
    wild off-diagonal guesses back toward "stocks mostly move on
    their own", which is the standard, boring, honest fix.
    Returns (covariance matrix, annualised volatilities).
    """
    cov = np.cov(daily_rets, rowvar=False)
    cov = np.atleast_2d(cov)
    diag = np.diag(np.diag(cov))
    cov = 0.7 * cov + 0.3 * diag
    # A covariance matrix must be positive definite for the
    # optimiser; a tiny ridge guarantees it without moving results.
    cov = cov + np.eye(len(cov)) * 1e-8
    vols = np.sqrt(np.diag(cov)) * math.sqrt(252)
    return cov, vols


def forecast_vol(weights, cov):
    """Annualised volatility the weights imply, from the covariance."""
    return float(math.sqrt(max(float(weights @ cov @ weights), 0.0))
                 * math.sqrt(252))


# ---------------------------------------------------------------------------
# The four weighting methods. Each takes the top-20 tickers, their
# Model Scores, and the shrunk covariance, and returns weights
# that sum to 1. No method sees future returns.
# ---------------------------------------------------------------------------

def equal_weights(n):
    """Baseline: 1/n each. Simple, and hard to beat by accident."""
    return np.full(n, 1.0 / n)


def inverse_vol_weights(vols):
    """Weight = 1/vol, then rescale to sum to 1.

    A stock twice as jumpy as another gets half the money.
    No expected-return guess at all, which is why this method
    is so hard to overfit: it only trusts volatility, and
    volatility is far more stable than returns.
    """
    vols = np.maximum(vols, 0.05)  # never divide by ~zero
    w = 1.0 / vols
    return w / w.sum()


def mean_variance_weights(scores, cov, tickers, gamma=3.0):
    """Maximise (expected return) - gamma * variance.

    Expected return is a proxy, not a forecast: mu = score/100 * 20%
    a year, so a Model Score of 80 means 16% expected, 60 means 12%.
    The exact level matters less than the RANKING, because the
    optimiser mostly cares which stocks score higher than which.
    gamma = 3 is the risk-aversion knob: higher gamma = safer,
    more spread-out portfolio. It was picked once, before seeing
    the OOS result, and is printed in the output so it is not a
    hidden tuning dial.

    Constraints: weights sum to 1, each 0 to 10%, each sector
    at most 30%, long only, no leverage. If the optimiser fails
    (it should not), fall back to inverse-vol and say so.
    """
    n = len(tickers)
    scores = np.array([scores[t] for t in tickers], dtype=float)
    mu = scores / 100.0 * 0.20  # annualised expected-return proxy
    x0 = inverse_vol_weights(np.sqrt(np.diag(cov)) * math.sqrt(252))
    x0 = np.clip(x0, 0, MAX_WEIGHT)
    x0 = x0 / x0.sum()

    def objective(w):
        return -(float(mu @ w) - gamma * float(w @ cov @ w) * 252)
        # Note: cov here is DAILY; w'cov*w*252 is annual variance.

    constraints = [{"type": "eq", "fun": lambda w: w.sum() - 1.0}]
    for sector in sorted(set(SECTORS.get(t, "Other") for t in tickers)):
        idx = [i for i, t in enumerate(tickers)
               if SECTORS.get(t, "Other") == sector]
        constraints.append({
            "type": "ineq",
            "fun": lambda w, idx=idx: SECTOR_CAP - w[idx].sum(),
        })
    res = minimize(objective, x0, method="SLSQP",
                   bounds=[(0.0, MAX_WEIGHT)] * n,
                   constraints=constraints,
                   options={"maxiter": 500, "ftol": 1e-9})
    if not res.success or not np.all(np.isfinite(res.x)):
        return inverse_vol_weights(np.sqrt(np.diag(cov)) * math.sqrt(252)), False
    w = np.clip(res.x, 0, None)
    return w / w.sum(), True


def risk_parity_weights(cov, tickers):
    """Every stock contributes the same risk to the portfolio.

    Risk contribution of stock i is w_i * (cov @ w)_i / (w'cov*w).
    We minimise the squared gaps between contributions, starting
    from inverse-vol (a good, close starting point). Capped at
    15% per stock so one very calm stock cannot take over.
    If the solver fails, fall back to inverse-vol and say so.
    """
    n = len(tickers)
    vols = np.sqrt(np.diag(cov)) * math.sqrt(252)
    x0 = inverse_vol_weights(vols)
    x0 = np.clip(x0, 0, RP_MAX_WEIGHT)
    x0 = x0 / x0.sum()

    def objective(w):
        port_var = float(w @ cov @ w)
        if port_var <= 0:
            return 1e6
        rc = w * (cov @ w) / port_var  # each stock's share of risk
        target = 1.0 / n
        return float(np.sum((rc - target) ** 2))

    res = minimize(objective, x0, method="SLSQP",
                   bounds=[(0.0, RP_MAX_WEIGHT)] * n,
                   constraints=[{"type": "eq", "fun": lambda w: w.sum() - 1.0}],
                   options={"maxiter": 500, "ftol": 1e-10})
    if not res.success or not np.all(np.isfinite(res.x)):
        return inverse_vol_weights(vols), False
    w = np.clip(res.x, 0, None)
    return w / w.sum(), True


# ---------------------------------------------------------------------------
# Metrics, same definitions as Factor Backtester v1.
# ---------------------------------------------------------------------------

def metrics(monthly_returns, label):
    r = pd.Series(monthly_returns, dtype=float).dropna()
    if len(r) < 3:
        return {"label": label, "months": len(r), "total_return": None,
                "cagr": None, "sharpe": None, "max_drawdown": None,
                "volatility": None}
    # Drawdown is measured from the starting value 1.0. An earlier
    # version built the curve as (1+r).cumprod() with no starting
    # point, which understated drawdowns for windows whose first
    # month was negative (OOS starts Jan 2022, -4.7% for EQ).
    # Corrected Nov 28, 2026 while building the risk dashboard.
    equity = pd.concat([pd.Series([1.0]), (1 + r).cumprod()], ignore_index=True)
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


# ---------------------------------------------------------------------------
# Main run
# ---------------------------------------------------------------------------

def run(args):
    tickers = [l.strip().upper() for l in (FB / "universe.txt").read_text()
               .splitlines() if l.strip() and not l.strip().startswith("#")]
    start, end = "2016-01-01", date.today().isoformat()
    prices = fetch_prices(tickers, start, end, fresh=args.fresh)

    print("Fetching fundamentals from SEC EDGAR (cached, as in v1) ...")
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
                  and d <= pd.Timestamp(OOS_END)]
    bench_monthly = prices[BENCHMARK].resample("M").last().pct_change()

    # Methods to track. EQ is raw (replicates v1); EQ-VT is the same
    # weights with the vol-target + drawdown overlay, so the overlay
    # itself gets a fair test instead of being bundled into the
    # other methods and credited with their gains.
    methods = ["EQ", "EQ-VT", "INVOL-VT", "MV-VT", "RP-VT"]
    equity = {m: 100.0 for m in methods}
    equity["SPY"] = 100.0
    peak = {m: 100.0 for m in methods}
    holdings = {m: {} for m in methods}  # ticker -> exposure-adjusted weight
    dd_brake_on = {m: False for m in methods}
    curves, monthly_rows = [], []
    total_turnover = {m: 0.0 for m in methods}
    n_rebalances = 0
    mv_fallbacks = rp_fallbacks = dd_triggers = 0
    vt_exposures = {m: [] for m in methods}

    for i, asof in enumerate(month_ends[:-1]):
        nxt = month_ends[i + 1]
        # OOS-only run in --quick mode: skip in-sample months.
        if args.quick and nxt < pd.Timestamp("2025-11-01"):
            continue
        scored = score_all(prices, fundamentals, asof, tickers)
        if not scored:
            continue
        ranked = sorted(scored.items(),
                        key=lambda kv: (-kv[1]["score"], -kv[1]["v"], kv[0]))
        top = [t for t, _ in ranked[:args.top_n]]
        scores = {t: scored[t]["score"] for t in top}

        # Daily returns for the top 20, last 252 trading days only.
        daily = prices[top].dropna()
        daily = daily[daily.index <= asof].tail(LOOKBACK_DAYS)
        if len(daily) < 60:  # not enough history to estimate risk
            continue
        rets_daily = daily.pct_change().dropna()
        cov, vols = shrunk_cov(rets_daily.values)

        # --- Compute the raw weights for each method. ---
        w_eq = equal_weights(len(top))
        w_invol = inverse_vol_weights(vols)
        w_mv, mv_ok = mean_variance_weights(scores, cov, top)
        if not mv_ok:
            mv_fallbacks += 1
        w_rp, rp_ok = risk_parity_weights(cov, top)
        if not rp_ok:
            rp_fallbacks += 1
        raw = {"EQ": w_eq, "EQ-VT": w_eq, "INVOL-VT": w_invol,
               "MV-VT": w_mv, "RP-VT": w_rp}

        # Next month's stock returns, from month-end closes.
        stock_rets = {}
        for t in top:
            p0, p1 = prices[t].asof(asof), prices[t].asof(nxt)
            if p0 and p1:
                stock_rets[t] = p1 / p0 - 1
        if not stock_rets:
            continue
        n_rebalances += 1
        row = {"date": nxt.strftime("%Y-%m-%d")}

        for m in methods:
            w = raw[m]
            use_overlay = (m != "EQ") if args.vol_target else False
            # Volatility targeting: forecast vol from the covariance,
            # scale down to cash if it is above target, never lever up.
            exposure = 1.0
            if use_overlay:
                fvol = forecast_vol(w, cov)
                exposure = min(1.0, args.target_vol / fvol) if fvol > 0 else 1.0
                vt_exposures[m].append(exposure)
                # Drawdown brake: halve exposure while >15% below peak.
                dd_now = equity[m] / peak[m] - 1
                if dd_now < DD_TRIGGER and not dd_brake_on[m]:
                    dd_brake_on[m] = True
                    dd_triggers += 1
                elif dd_now > DD_RELEASE:
                    dd_brake_on[m] = False
                if dd_brake_on[m]:
                    exposure *= 0.5
            new_pos = {t: float(w[j]) * exposure
                       for j, t in enumerate(top)}
            turnover = sum(abs(new_pos.get(t, 0) - holdings[m].get(t, 0))
                           for t in set(new_pos) | set(holdings[m])) / 2
            total_turnover[m] += turnover
            holdings[m] = new_pos
            cost = turnover * args.cost_bps / 10_000
            # Return on invested money, minus the cost of trading it.
            gross = sum(new_pos[t] / exposure * stock_rets[t]
                        for t in top if t in stock_rets) if exposure > 0 else 0.0
            # gross above is the weighted return at full weight; scale
            # by exposure (cash earns 0%), then subtract trading costs.
            port_ret = float(exposure * gross - cost) if exposure > 0 else -cost
            equity[m] *= (1 + port_ret)
            peak[m] = max(peak[m], equity[m])
            row[m] = port_ret
            row[m + "_turnover"] = round(turnover, 4)
            row[m + "_exposure"] = round(exposure, 3)
        bench_ret = float(bench_monthly.loc[nxt]) \
            if nxt in bench_monthly.index else float("nan")
        equity["SPY"] *= (1 + bench_ret) if not math.isnan(bench_ret) else 1
        row["SPY"] = bench_ret
        monthly_rows.append(row)
        curves.append({"date": nxt.strftime("%Y-%m-%d"),
                       **{m: round(equity[m], 2) for m in methods},
                       "SPY": round(equity["SPY"], 2)})

    if not monthly_rows:
        print("No months ran. Check the price download and date range.")
        return {}

    monthly_df = pd.DataFrame(monthly_rows).set_index("date")
    curves_df = pd.DataFrame(curves)
    monthly_df.to_csv(RESULTS / "monthly_returns.csv")
    curves_df.to_csv(RESULTS / "equity_curves.csv", index=False)

    def window(df, start, end):
        return df[(df.index >= start) & (df.index <= end)] \
            if start else df[df.index <= end]

    summary = {
        "universe": tickers, "top_n": args.top_n,
        "cost_bps_per_dollar_traded": args.cost_bps,
        "target_vol": args.target_vol if args.vol_target else None,
        "vol_target_on": bool(args.vol_target),
        "max_weight_mv": MAX_WEIGHT, "sector_cap_mv": SECTOR_CAP,
        "rp_max_weight": RP_MAX_WEIGHT,
        "lookback_days": LOOKBACK_DAYS,
        "months": len(monthly_df), "rebalances": n_rebalances,
        "mv_fallbacks_to_invol": mv_fallbacks,
        "rp_fallbacks_to_invol": rp_fallbacks,
        "drawdown_brake_triggers_total": dd_triggers,
        "avg_exposure": {m: round(float(np.mean(v)), 3)
                         for m, v in vt_exposures.items() if v},
        "avg_annual_turnover_pct": {
            m: round(float(monthly_df[m + "_turnover"].mean() * 12 * 100), 1)
            for m in methods},
        "comparison": {},
    }
    windows = {
        "full": (FULL_START, OOS_END),
        "in_sample": (FULL_START, IN_SAMPLE_END),
        "out_of_sample": (OOS_START, OOS_END),
    }
    for wname, (s, e) in windows.items():
        sub = window(monthly_df, s, e)
        summary["comparison"][wname] = {
            m: metrics(sub[m], f"{wname} {m}") for m in methods + ["SPY"]
        }

    # Plain-English verdict, judged on out-of-sample only.
    oos = summary["comparison"]["out_of_sample"]
    lines = []
    if oos["EQ"]["months"] < 24:
        lines.append(f"Only {oos['EQ']['months']} months ran, so this is "
                     f"a smoke test, not a verdict. Do not quote the "
                     f"Sharpe gaps below as a real result.")
    best_sharpe = max((m for m in methods), key=lambda m: oos[m]["sharpe"] or -9)
    best_cagr = max(methods, key=lambda m: oos[m]["cagr"] or -9)
    lines.append(
        f"Out of sample, the best Sharpe was {best_sharpe} "
        f"({oos[best_sharpe]['sharpe']}, CAGR {oos[best_sharpe]['cagr']:.1%}, "
        f"max drawdown {oos[best_sharpe]['max_drawdown']:.1%}), "
        f"vs equal weight ({oos['EQ']['sharpe']}, "
        f"CAGR {oos['EQ']['cagr']:.1%}, drawdown "
        f"{oos['EQ']['max_drawdown']:.1%}) and SPY "
        f"({oos['SPY']['sharpe']}, CAGR {oos['SPY']['cagr']:.1%}, "
        f"drawdown {oos['SPY']['max_drawdown']:.1%}).")
    if oos[best_sharpe]["sharpe"] and oos["EQ"]["sharpe"] and \
            oos[best_sharpe]["sharpe"] > oos["EQ"]["sharpe"] + 0.1:
        lines.append("Sizing by risk improved the risk-adjusted return "
                     "by a real margin, not just a rounding error.")
    elif oos[best_sharpe]["sharpe"] and oos["EQ"]["sharpe"] and \
            oos[best_sharpe]["sharpe"] > oos["EQ"]["sharpe"]:
        lines.append("Sizing by risk helped a little on Sharpe, but "
                     "not by enough to call it a clear win.")
    else:
        lines.append("Sizing by risk did NOT beat plain equal weight "
                     "on Sharpe out of sample. The extra complexity "
                     "bought nothing here, which is itself a useful "
                     "result: do not pay for complexity that does not earn.")
    # max_drawdown is negative: the "least bad" is the highest number.
    least_bad_dd = max(methods, key=lambda m: oos[m]["max_drawdown"] or -9)
    lines.append(
        f"The smallest out-of-sample drawdown was {least_bad_dd} "
        f"({oos[least_bad_dd]['max_drawdown']:.1%}); equal weight fell "
        f"{oos['EQ']['max_drawdown']:.1%}. Vol targeting trades return "
        f"for a smoother ride, and the table shows exactly what "
        f"that trade cost.")
    summary["verdict"] = " ".join(lines)
    (RESULTS / "summary.json").write_text(json.dumps(summary, indent=2))

    # --- Print it: plain English first, numbers second. ---
    print("\n" + "=" * 68)
    print("PORTFOLIO OPTIMIZER: same top-20 factor stocks, 4 ways to size")
    print(f"Window: {monthly_df.index[0]} to {monthly_df.index[-1]}, "
          f"{len(monthly_df)} months, {n_rebalances} rebalances")
    print(f"Costs: {args.cost_bps} bps. Vol target: "
          f"{args.target_vol:.0%}" if args.vol_target else
          "Vol target: OFF (raw weights)")
    print(f"MV fallbacks: {mv_fallbacks}, RP fallbacks: {rp_fallbacks}, "
          f"drawdown-brake triggers: {dd_triggers}")
    print("\nOut-of-sample (2022-01-01 to 2026-10-31), net of costs:")
    print(f"{'Method':<10} {'CAGR':>7} {'Sharpe':>7} {'MaxDD':>8} "
          f"{'Vol':>6} {'Turn/yr':>8}")
    for m in methods + ["SPY"]:
        x = oos[m]
        print(f"{m:<10} {x['cagr']:>6.1%} {x['sharpe']:>7} "
              f"{x['max_drawdown']:>7.1%} {x['volatility']:>5.1%} "
              f"{summary['avg_annual_turnover_pct'].get(m, 0):>7.1f}%"
              if m in summary['avg_annual_turnover_pct'] else
              f"{m:<10} {x['cagr']:>6.1%} {x['sharpe']:>7} "
              f"{x['max_drawdown']:>7.1%} {x['volatility']:>5.1%}")
    print("\nVERDICT (out-of-sample only):")
    print("  " + summary["verdict"])
    print("\nFiles: results/comparison.csv (see below), "
          "results/equity_curves.csv, results/monthly_returns.csv, "
          "results/summary.json")

    # comparison.csv: one row per method per window, easy to read.
    rows = []
    for wname in windows:
        for m in methods + ["SPY"]:
            x = summary["comparison"][wname][m]
            rows.append({"window": wname, "method": m,
                         "months": x["months"],
                         "total_return": x["total_return"],
                         "cagr": x["cagr"], "sharpe": x["sharpe"],
                         "max_drawdown": x["max_drawdown"],
                         "volatility": x["volatility"],
                         "turnover_pct_per_year":
                             summary["avg_annual_turnover_pct"].get(m)})
    pd.DataFrame(rows).to_csv(RESULTS / "comparison.csv", index=False)
    return summary


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--top-n", type=int, default=TOP_N)
    ap.add_argument("--cost-bps", type=float, default=COST_BPS)
    ap.add_argument("--target-vol", type=float, default=TARGET_VOL)
    ap.add_argument("--no-vol-target", dest="vol_target",
                    action="store_false",
                    help="Run raw weights with no vol-target / drawdown overlay")
    ap.add_argument("--fresh", action="store_true")
    ap.add_argument("--quick", action="store_true",
                    help="Only the last 12 OOS months, for a fast test")
    ap.set_defaults(vol_target=True)
    run(ap.parse_args())
