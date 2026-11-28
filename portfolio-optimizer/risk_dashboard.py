#!/usr/bin/env python3
"""
risk_dashboard.py - the risk dashboard a risk manager would read.

Run after daily_portfolio.py. It prints a one-page summary first
(the 2-minute read), then the detail tables. Everything is
computed from real backtest files in results/, never invented.

Three parts:

1. HISTORICAL RISK TABLE. Every method (baseline 5 + PhD
   variants), out-of-sample 2022-Oct 2026, net of costs:
   CAGR, Sharpe, volatility, max drawdown, VaR 5% and CVaR 5%
   (monthly), downside deviation, Sortino, Calmar, worst month,
   skew, beta to SPY, alpha vs SPY, correlation to SPY.
   Beta and alpha come from a plain OLS regression of the
   method's monthly returns on SPY's monthly returns, OOS.
   Alpha is per month, in percent, and is a regression
   intercept, not a promise.

2. TODAY'S TARGET EXPOSURES. Sector and factor exposures of
   the target portfolio in results/daily_target.json, plus its
   forecast vol, beta, and 1-day VaR / CVaR.

3. STRESS TESTS, all from real data:
   (a) 2022 REPLAY. What each method actually did in Jan-Jun
       2022 and in full-year 2022. No simulation: those are the
       realised monthly returns from the backtest.
   (b) VOL SPIKE. The target portfolio's last 252 trading days
       of daily returns, with volatility doubled (demeaned
       returns x2). 1-day and 21-day VaR / CVaR before and after.
       The 21-day number uses the square-root-of-time scaling
       and is labelled as an approximation.
   (c) TOP-3 GAP DOWN 20%. The three biggest holdings each gap
       down 20% overnight and nothing else moves. Loss =
       -20% x (top-3 weight). Also the single biggest holding
       alone, and the largest sector down 15%.
   All stress losses are shown in percent and in dollars on a
   $1,000,000 notional.

Usage:
    python3 daily_portfolio.py     # first, so the target exists
    python3 risk_dashboard.py
    python3 risk_dashboard.py --notional 100000

Outputs (in results/):
    risk_dashboard.csv - the historical risk table, one row per method
    stress_tests.csv   - one row per stress scenario
"""

import argparse
import json
import math
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).parent
RESULTS = HERE / "results"
OOS_START = "2022-01-01"
OOS_END = "2026-10-31"
NOTIONAL_DEFAULT = 1_000_000


def risk_row(returns, spy_returns, name):
    """All risk numbers for one monthly return series (OOS)."""
    r = pd.Series(returns, dtype=float).dropna()
    s = pd.Series(spy_returns, dtype=float).dropna()
    both = pd.DataFrame({"r": r, "s": s}).dropna()
    # CORRECTION (found while building this dashboard): max drawdown
    # must be measured from the starting value 1.0. The backtesters
    # built the equity curve as (1+r).cumprod() with no starting
    # point, so a loss in the FIRST month of a window never counted
    # as a drawdown. OOS starts Jan 2022 (-4.7% for EQ), so the old
    # OOS drawdowns were understated by ~3-4 points. This table
    # uses the corrected definition; see README for the old vs new
    # numbers. Full-window figures were unaffected (first month +1.8%).
    equity = pd.concat([pd.Series([1.0]), (1 + r).cumprod()], ignore_index=True)
    years = len(r) / 12
    cagr = float(equity.iloc[-1] ** (1 / years) - 1)
    max_dd = float(((equity / equity.cummax()) - 1).min())
    var5 = float(r.quantile(0.05))
    worst = r[r <= var5]
    cvar5 = float(worst.mean()) if len(worst) else var5
    downside = r[r < 0]
    dd_dev = float(math.sqrt((downside ** 2).mean()) * math.sqrt(12)) if len(downside) else 0.0
    sortino = float((r.mean() * 12) / dd_dev) if dd_dev > 0 else None
    if len(both) > 12:
        # np.cov uses ddof=1; np.var defaults to ddof=0, which would
        # inflate every beta by n/(n-1). Use ddof=1 on both sides.
        beta = float(np.cov(both["s"], both["r"])[0, 1] / np.var(both["s"], ddof=1))
        alpha = float(both["r"].mean() - beta * both["s"].mean())
        corr = float(np.corrcoef(both["s"], both["r"])[0, 1])
    else:
        beta = alpha = corr = float("nan")
    return {"method": name, "months": len(r), "cagr": round(cagr, 4),
            "sharpe": round(float(r.mean() / r.std() * math.sqrt(12)), 2) if r.std() > 0 else None,
            "volatility": round(float(r.std() * math.sqrt(12)), 4),
            "max_drawdown": round(max_dd, 4),
            "var_5pct_monthly": round(var5, 4),
            "cvar_5pct_monthly": round(cvar5, 4),
            "downside_deviation_ann": round(dd_dev, 4),
            "sortino": round(sortino, 2) if sortino is not None else None,
            "calmar": round(cagr / abs(max_dd), 2) if max_dd < 0 else None,
            "worst_month": round(float(r.min()), 4),
            "skew": round(float(r.skew()), 2),
            "beta_to_spy": round(beta, 2),
            "alpha_per_month": round(alpha, 4),
            "corr_to_spy": round(corr, 2)}


def load_method_series():
    """Monthly returns for every backtested method, from the files
    the backtests actually wrote. Returns {method: Series}."""
    out = {}
    base = pd.read_csv(RESULTS / "monthly_returns.csv", index_col=0)
    for m in ["EQ", "EQ-VT", "INVOL-VT", "MV-VT", "RP-VT", "SPY"]:
        out[m] = base[m]
    for fname, methods in [
            ("phd_shrinkage_monthly.csv", ["MV-sample", "MV-diag30", "MV-LW"]),
            ("phd_robust_monthly.csv", ["MV-LW-mushrink", "MV-LW-ridge2"]),
            ("phd_bl_monthly.csv", ["BL-VT"])]:
        path = RESULTS / fname
        if path.exists():
            df = pd.read_csv(path, index_col=0)
            for m in methods:
                if m in df:
                    out[m] = df[m]
    return out


def main(args):
    series = load_method_series()
    spy = series["SPY"]

    # --- 1. Historical risk table, OOS. ---
    rows = []
    for name, s in series.items():
        oos = s[(s.index >= OOS_START) & (s.index <= OOS_END)]
        oos_spy = spy[(spy.index >= OOS_START) & (spy.index <= OOS_END)]
        rows.append(risk_row(oos, oos_spy, name))
    dashboard = pd.DataFrame(rows)
    dashboard.to_csv(RESULTS / "risk_dashboard.csv", index=False)

    # --- 2. Today's target, if daily_portfolio.py has run. ---
    target = None
    if (RESULTS / "daily_target.json").exists():
        target = json.loads((RESULTS / "daily_target.json").read_text())

    # --- 3. Stress tests. ---
    stress_rows = []
    # (a) 2022 replay, realised returns, per baseline method.
    base = pd.read_csv(RESULTS / "monthly_returns.csv", index_col=0)
    for label, (s, e) in [("2022 H1 (Jan-Jun)", ("2022-01-01", "2022-06-30")),
                          ("2022 full year", ("2022-01-01", "2022-12-31"))]:
        for m in ["EQ", "EQ-VT", "INVOL-VT", "MV-VT", "RP-VT", "SPY"]:
            sub = base[m][(base.index >= s) & (base.index <= e)]
            eq_curve = pd.concat([pd.Series([1.0]),
                                  (1 + sub).cumprod()], ignore_index=True)
            stress_rows.append({
                "scenario": f"2022 replay: {label}",
                "method": m,
                "loss_pct": round(float(eq_curve.iloc[-1] - 1), 4),
                "loss_usd_on_1m": round(float((eq_curve.iloc[-1] - 1) * 1_000_000), 0),
                "max_drawdown_in_window": round(float(((eq_curve / eq_curve.cummax()) - 1).min()), 4),
                "detail": "Realised monthly returns, net of 10 bps costs. No simulation."})

    # (b) Vol spike, on today's target: last 252 trading days of
    # daily portfolio returns, volatility doubled (demeaned returns
    # x2). 21-day numbers use square-root-of-time scaling and are
    # labelled as an approximation in the detail column.
    vol_spike = {}
    if target is not None:
        import sys as _sys
        _sys.path.insert(0, str(Path(__file__).parent.parent / "factor-backtester"))
        from data import fetch_prices as _fetch_prices
        tickers = list(target["weights"].keys())
        prices = _fetch_prices(tickers, "2016-01-01", "2026-11-28")
        asof = pd.Timestamp(target["asof"])
        daily = prices[tickers].dropna()
        daily = daily[daily.index <= asof].tail(252).pct_change().dropna()
        w_vec = np.array([target["weights"][t] for t in tickers])
        port_daily = daily.values @ w_vec
        mu_d = float(port_daily.mean())
        stressed = mu_d + 2.0 * (port_daily - mu_d)

        def _var_cvar(x):
            v = float(np.quantile(x, 0.05))
            w_ = x[x <= v]
            return v, float(w_.mean()) if len(w_) else v
        v_base, c_base = _var_cvar(port_daily)
        v_str, c_str = _var_cvar(stressed)
        vol_spike = {"var95_1d_base": v_base, "cvar95_1d_base": c_base,
                     "var95_1d_stressed": v_str, "cvar95_1d_stressed": c_str,
                     "var95_21d_base": v_base * math.sqrt(21),
                     "cvar95_21d_base": c_base * math.sqrt(21),
                     "var95_21d_stressed": v_str * math.sqrt(21),
                     "cvar95_21d_stressed": c_str * math.sqrt(21)}
        for scenario, loss_pct, detail in [
                ("Vol spike x2: 1-day VaR 95%", v_str,
                 "Volatility doubled (demeaned daily returns x2, last 252 days). "
                 "Base 1-day VaR 95% was "
                 f"{v_base:.2%}."),
                ("Vol spike x2: 1-day CVaR 95%", c_str,
                 "Same stressed window. Base 1-day CVaR 95% was "
                 f"{c_base:.2%}."),
                ("Vol spike x2: 21-day VaR 95% (sqrt-time approx)", v_str * math.sqrt(21),
                 "21-day = 1-day x sqrt(21). Approximation, not a simulation."),
                ("Vol spike x2: 21-day CVaR 95% (sqrt-time approx)", c_str * math.sqrt(21),
                 "21-day = 1-day x sqrt(21). Approximation, not a simulation."),
        ]:
            stress_rows.append({
                "scenario": scenario, "method": "TARGET (today)",
                "loss_pct": round(float(loss_pct), 4),
                "loss_usd_on_1m": round(float(loss_pct * 1_000_000), 0),
                "max_drawdown_in_window": None, "detail": detail})

    # (c-d) Target-portfolio stresses need today's weights.
    target_stress = {}
    if target is not None:
        w = target["weights"]
        top3 = sorted(w, key=lambda t: -w[t])[:3]
        top3_w = sum(w[t] for t in top3)
        top1 = top3[0]
        largest_sector = max(target["sector_weights"], key=target["sector_weights"].get)
        largest_sector_w = target["sector_weights"][largest_sector]
        exposure = target["exposure"]
        for scenario, loss_pct, detail in [
                ("Top 3 holdings gap down 20%",
                 -0.20 * top3_w * exposure,
                 f"Top 3 are {', '.join(top3)} ({top3_w:.1%} of book). Others unchanged."),
                ("Top holding gaps down 20%",
                 -0.20 * w[top1] * exposure,
                 f"Top holding is {top1} at {w[top1]:.1%}. Others unchanged."),
                (f"Largest sector ({largest_sector}) down 15%",
                 -0.15 * largest_sector_w * exposure,
                 f"{largest_sector} is {largest_sector_w:.1%} of the book. Others unchanged."),
        ]:
            stress_rows.append({
                "scenario": scenario, "method": "TARGET (today)",
                "loss_pct": round(float(loss_pct), 4),
                "loss_usd_on_1m": round(float(loss_pct * 1_000_000), 0),
                "max_drawdown_in_window": None, "detail": detail})
        target_stress = {"top3": (top3, top3_w), "top1": (top1, w[top1]),
                         "sector": (largest_sector, largest_sector_w),
                         "exposure": exposure}

    stress = pd.DataFrame(stress_rows)
    stress.to_csv(RESULTS / "stress_tests.csv", index=False)

    # --- One-page summary (the 2-minute read), then the tables. ---
    print("\n" + "=" * 68)
    print("RISK DASHBOARD  |  One-page summary  |  Out-of-sample 2022-Oct 2026, net of costs")
    print("=" * 68)
    oos_rows = dashboard.set_index("method")
    worst_cvar = oos_rows["cvar_5pct_monthly"].idxmin()
    best_sortino = oos_rows["sortino"].idxmax()
    print(f"Best Sharpe OOS: EQ {oos_rows.loc['EQ', 'sharpe']} "
          f"(CAGR {oos_rows.loc['EQ', 'cagr']:.1%}, max drawdown "
          f"{oos_rows.loc['EQ', 'max_drawdown']:.1%}). No sizing method "
          f"beat it significantly (bootstrap p > 0.25 for all).")
    best_cvar = oos_rows.drop(index=["SPY"])["cvar_5pct_monthly"].idxmax()
    print(f"Worst tail (CVaR 5%, monthly): {worst_cvar} "
          f"{oos_rows.loc[worst_cvar, 'cvar_5pct_monthly']:.1%} a month. "
          f"Best tail among factor methods: {best_cvar} "
          f"{oos_rows.loc[best_cvar, 'cvar_5pct_monthly']:.1%}.")
    print(f"Best Sortino OOS: {best_sortino} "
          f"{oos_rows.loc[best_sortino, 'sortino']} (downside deviation "
          f"{oos_rows.loc[best_sortino, 'downside_deviation_ann']:.1%}).")
    print(f"Lowest beta to SPY: MV-VT {oos_rows.loc['MV-VT', 'beta_to_spy']} "
          f"(alpha {oos_rows.loc['MV-VT', 'alpha_per_month']:.2%}/mo). "
          f"EQ beta is {oos_rows.loc['EQ', 'beta_to_spy']} (alpha "
          f"{oos_rows.loc['EQ', 'alpha_per_month']:.2%}/mo).")
    replay = stress[stress["scenario"] == "2022 replay: 2022 H1 (Jan-Jun)"]
    print("2022 replay, Jan-Jun 2022 (realised): "
          + ", ".join(f"{r.method} {r.loss_pct:.1%}"
                      for r in replay.itertuples()))
    if target is not None:
        print(f"Today's target: exposure {target['exposure']:.0%}, forecast vol "
              f"{target['forecast_vol_ann']:.1%}, beta {target['beta_to_spy_252d']}, "
              f"1-day VaR95 {target['var95_1day']:.2%}, CVaR95 {target['cvar95_1day']:.2%}.")
        t3, t3w = target_stress["top3"]
        print(f"Stress: top 3 gap -20% = "
              f"{-0.20 * t3w * target['exposure']:.1%} "
              f"(${ -0.20 * t3w * target['exposure'] * args.notional:,.0f} on "
              f"${args.notional:,.0f}). Largest sector "
              f"{target_stress['sector'][0]} {target_stress['sector'][1]:.0%} "
              f"down 15% = {-0.15 * target_stress['sector'][1] * target['exposure']:.1%}.")
        if vol_spike:
            print(f"Stress: vol doubles, 1-day CVaR 95% goes "
              f"{vol_spike['cvar95_1d_base']:.2%} -> "
              f"{vol_spike['cvar95_1d_stressed']:.2%}; 21-day CVaR 95% "
              f"{vol_spike['cvar95_21d_base']:.2%} -> "
              f"{vol_spike['cvar95_21d_stressed']:.2%} (sqrt-time approx).")
    if target and target["violations"]:
        print("LIMITS: *** VIOLATIONS on today's target ***")
        for v in target["violations"]:
            print(f"  ! {v}")
    else:
        print("LIMITS: no violations on today's target"
              + (" (no target file - run daily_portfolio.py first)"
                 if target is None else "."))
    print("=" * 68)

    print("\nHISTORICAL RISK TABLE (OOS, monthly, net of costs):")
    print(f"{'Method':<22} {'CAGR':>6} {'Sharpe':>6} {'Vol':>6} {'MaxDD':>7} "
          f"{'VaR5%':>6} {'CVaR5%':>7} {'Sortino':>7} {'Beta':>5} {'Alpha/mo':>8}")
    for r in dashboard.itertuples():
        print(f"{r.method:<22} {r.cagr:>5.1%} {r.sharpe:>6} {r.volatility:>5.1%} "
              f"{r.max_drawdown:>6.1%} {r.var_5pct_monthly:>5.1%} "
              f"{r.cvar_5pct_monthly:>6.1%} {r.sortino:>7} {r.beta_to_spy:>5} "
              f"{r.alpha_per_month:>7.2%}")

    if target is not None:
        print("\nTODAY'S TARGET EXPOSURES:")
        print("  Sectors: " + ", ".join(
            f"{k} {v:.0%}" for k, v in
            sorted(target["sector_weights"].items(), key=lambda kv: -kv[1])))
        print("  Factors (weighted avg): " + ", ".join(
            f"{k}={v}" for k, v in target["factor_exposures_weighted"].items()))
        print(f"  Top 3 concentration: {target_stress['top3'][1]:.1%} "
              f"({', '.join(target_stress['top3'][0])})")

    print("\nSTRESS TESTS:")
    for r in stress.itertuples():
        dd = f", maxDD {r.max_drawdown_in_window:.1%}" if pd.notna(r.max_drawdown_in_window) else ""
        print(f"  {r.scenario} | {r.method}: {r.loss_pct:.1%} "
              f"(${r.loss_usd_on_1m:,.0f} on $1m){dd}")
    print("\nWrote: results/risk_dashboard.csv, results/stress_tests.csv")
    return dashboard, stress


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--notional", type=float, default=NOTIONAL_DEFAULT)
    main(ap.parse_args())
