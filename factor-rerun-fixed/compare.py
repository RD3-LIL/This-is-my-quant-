#!/usr/bin/env python3
"""compare.py - rebuild the old-vs-new comparison from the result files.

Reads the ORIGINAL summaries/CSVs (factor-backtester/results/,
factor-backtester-v2/results/) and the RERUN outputs in this folder
(results_v1/, results_v2/), recomputes full / in-sample / out-of-sample
metrics from the monthly-return CSVs with the same metric definition
the backtests use, and writes comparison.json. Run with system python3
(pandas 2.1.4); no network, no yfinance.

OOS window is 2022-01-01 onward, in-sample is 2017-2021, exactly as
in the original backtests.
"""

import json
from pathlib import Path

import numpy as np
import pandas as pd

QL = Path(__file__).parent.parent
OUT = Path(__file__).parent


def metrics(r):
    r = pd.Series(r, dtype=float).dropna()
    eq = (1 + r).cumprod()
    return {
        "months": int(len(r)),
        "total_return": round(float(eq.iloc[-1] - 1), 4),
        "cagr": round(float(eq.iloc[-1] ** (12 / len(r)) - 1), 4),
        "sharpe": round(float(r.mean() / r.std() * np.sqrt(12)), 2),
        "max_drawdown": round(float(((eq / eq.cummax()) - 1).min()), 4),
        "volatility": round(float(r.std() * np.sqrt(12)), 4),
    }


def window_metrics(df, col="portfolio"):
    out = {}
    out["full"] = metrics(df[col])
    out["in_sample"] = metrics(df.loc[df.index <= "2021-12-31", col])
    out["out_of_sample"] = metrics(df.loc[df.index >= "2022-01-01", col])
    out["out_of_sample_benchmark"] = metrics(df.loc[df.index >= "2022-01-01", "spy"])
    out["full_benchmark"] = metrics(df["spy"])
    return out


def holdings_overlap(old_df, new_df, old_hold=None, new_hold=None):
    def sets(df, hold):
        src = hold if hold is not None else df
        col = "holdings" if "holdings" in src.columns else None
        return [set(s.split(",")) if isinstance(s, str) else set()
                for s in src[col]] if col else None
    oh, nh = sets(old_df, old_hold), sets(new_df, new_hold)
    if oh is None or nh is None:
        return None
    return round(float(np.mean([len(a & b) / len(a | b)
                                for a, b in zip(oh, nh)])), 3)


def load(p):
    return pd.read_csv(p, parse_dates=["date"]).set_index("date")


STRATEGIES = [
    ("v1_32_five_factor", "factor-backtester/results/monthly_returns.csv",
     "results_v1/monthly_returns.csv",
     "factor-backtester/results/equity_curve.csv",
     "results_v1/equity_curve.csv"),
    ("v2_72_v1_five_factor",
     "factor-backtester-v2/results/monthly_returns_v1_five_factor.csv",
     "results_v2/monthly_returns_v1_five_factor.csv", None, None),
    ("v2_72_sector_neutral",
     "factor-backtester-v2/results/monthly_returns_v2_sector_neutral.csv",
     "results_v2/monthly_returns_v2_sector_neutral.csv", None, None),
    ("v2_72_six_factor",
     "factor-backtester-v2/results/monthly_returns_v2_six_factor.csv",
     "results_v2/monthly_returns_v2_six_factor.csv", None, None),
]

result = {"window_note": "full Apr 2017-Oct 2026 (115 months); "
          "in-sample 2017-2021; out-of-sample 2022-01-01 onward",
          "strategies": {}}
for name, old_rel, new_rel, old_hold_rel, new_hold_rel in STRATEGIES:
    o, n = load(QL / old_rel), load(QL / "factor-rerun-fixed" / new_rel)
    assert (o.index == n.index).all(), name
    entry = {"old": window_metrics(o), "new": window_metrics(n),
             "holdings_jaccard_old_vs_new": holdings_overlap(
                 o, n,
                 load(QL / old_hold_rel) if old_hold_rel else None,
                 load(QL / "factor-rerun-fixed" / new_hold_rel) if new_hold_rel else None),
             "turnover_pct_per_year_old": round(float(o["turnover"].mean() * 12 * 100), 1),
             "turnover_pct_per_year_new": round(float(n["turnover"].mean() * 12 * 100), 1)}
    for window in ("full", "in_sample", "out_of_sample"):
        entry[f"d_cagr_{window}"] = round(
            entry["new"][window]["cagr"] - entry["old"][window]["cagr"], 4)
    result["strategies"][name] = entry

# Significance + spanning, copied verbatim from the summary JSONs
# (they are computed by the original backtest code, not re-derived here).
old_v2 = json.loads((QL / "factor-backtester-v2/results/summary_v2.json").read_text())
new_v2 = json.loads((OUT / "results_v2/summary_v2.json").read_text())
result["significance_excess_vs_spy_full"] = {
    k: {"old": old_v2["significance"]["tests"][i],
        "new": new_v2["significance"]["tests"][i]}
    for i, k in enumerate(["v1_five_factor_excess", "v1_five_factor_raw",
                          "v2_sector_neutral_excess", "v2_sector_neutral_raw",
                          "v2_six_factor_excess", "v2_six_factor_raw"])}
result["spanning_ff5"] = {"old": old_v2["spanning_fama_french_5"],
                          "new": new_v2["spanning_fama_french_5"]}
result["bootstrap_headline_sector_neutral"] = {
    "old": old_v2["bootstrap_headline"], "new": new_v2["bootstrap_headline"]}
result["walk_forward_sector_neutral_excess"] = {
    "old": {r["test_year"]: r["v2_sector_neutral_excess_cagr"]
            for r in old_v2["walk_forward"]},
    "new": {r["test_year"]: r["v2_sector_neutral_excess_cagr"]
            for r in new_v2["walk_forward"]}}

(OUT / "comparison.json").write_text(json.dumps(result, indent=2))
print(json.dumps({k: {w: (v["old"][w]["cagr"], v["new"][w]["cagr"])
                      for w in ("full", "in_sample", "out_of_sample")}
                 for k, v in result["strategies"].items()}, indent=2))
print("wrote comparison.json")
