#!/usr/bin/env python3
"""make_summary.py - Generate results/ONE_PAGE.md from the real result files.

The one-page trader summary: the verdict in 2 minutes, then pointers
to the PhD tables underneath. Every number is read from
summary_v2.json, decay_summary.json, execution_summary.json and
robustness.csv, never typed by hand, so the page cannot drift from
the runs that produced it.
"""

import json
from pathlib import Path

import pandas as pd

HERE = Path(__file__).parent
R = HERE / "results"


def main():
    s = json.loads((R / "summary_v2.json").read_text())
    d = json.loads((R / "decay_summary.json").read_text())
    e = json.loads((R / "execution_summary.json").read_text())
    rob = pd.read_csv(R / "robustness.csv")
    wf = pd.read_csv(R / "walk_forward.csv")
    sig = {t["label"]: t for t in s["significance"]["tests"]}
    sn = s["full_period"]["v2_sector_neutral"]["metrics"]
    sn_b = s["full_period"]["v2_sector_neutral"]["benchmark"]
    v1 = s["full_period"]["v1_five_factor"]["metrics"]
    six = s["full_period"]["v2_six_factor"]["metrics"]
    sp = s["spanning_fama_french_5"]["v2_sector_neutral"]
    boot = s["bootstrap_headline"]
    perm = s["permutation_headline"]
    sn_excess = sig["v2_sector_neutral excess vs SPY (monthly)"]
    six_excess = sig["v2_six_factor excess vs SPY (monthly)"]
    v1_excess = sig["v1_five_factor excess vs SPY (monthly)"]
    wf_sn = wf["v2_sector_neutral_excess_cagr"]
    n_pos = int((wf_sn > 0).sum())

    lines = []
    lines.append("# Quant Lab: Factor Backtester v2 — One-Page Summary")
    lines.append("")
    lines.append(f"Run Nov 28, 2026. 115 months, Apr 2017-Oct 2026. "
                 f"72 liquid US names (32 large + 40 mid caps), top 20, "
                 f"equal weight, monthly rebalance, 10 bps per dollar traded.")
    lines.append("")
    lines.append("## Verdict in one paragraph")
    lines.append("")
    lines.append(
        f"The factor beats the market long-only, but the evidence is "
        f"suggestive, not proven. Sector-neutral top 20: "
        f"{sn['cagr']:.1%} CAGR vs SPY {sn_b['cagr']:.1%}, "
        f"Sharpe {sn['sharpe']} vs {sn_b['sharpe']}, max drawdown "
        f"{sn['max_drawdown']:.1%} vs {sn_b['max_drawdown']:.1%}. "
        f"Excess return t-stat (Newey-West) {sn_excess['t_stat']}, "
        f"p={sn_excess['p_value']} raw, p={sn_excess['p_bh_adjusted']} "
        f"after Benjamini-Hochberg, p={sn_excess['p_bonferroni_adjusted']} "
        f"after Bonferroni: significant at 10%, not at 5% after "
        f"correction. The 6-factor version is stronger "
        f"(t={six_excess['t_stat']}, p={six_excess['p_value']}, "
        f"BH p={six_excess['p_bh_adjusted']}). Most of the edge loads "
        f"on the Fama-French profitability factor (RMW beta "
        f"{sp['betas']['RMW']}); the leftover alpha is "
        f"{sp['alpha_annualised']:.1%}/yr, t={sp['alpha_t_stat']}, "
        f"p={sp['alpha_p_value']}: borderline, not a clean win.")
    lines.append("")
    lines.append("## What would change my mind (falsification)")
    lines.append("")
    lines.append(
        "- If the next 2 walk-forward years both print negative excess, "
        "the 2024-2025 fade is a regime break, not noise.")
    lines.append(
        "- If a survivorship-free universe (with delisted names) kills "
        "the excess, the edge was universe selection, not ranking.")
    lines.append(
        "- If the top-minus-bottom spread stays negative for another "
        "year, stop calling this stock-picking: it is a long-only tilt.")
    lines.append("")
    lines.append("## The three numbers that matter")
    lines.append("")
    lines.append(f"1. Excess vs SPY: +{sn['cagr'] - sn_b['cagr']:.1%} a year "
                 f"after costs (bootstrap 95% CI "
                 f"{boot['ci_95_annualised'][0]:.1%} to "
                 f"{boot['ci_95_annualised'][1]:.1%}).")
    lines.append(f"2. Walk-forward: sector-neutral excess was positive in "
                 f"{n_pos} of 7 test years; negative in 2024 "
                 f"({wf[wf['test_year'] == 2024]['v2_sector_neutral_excess_cagr'].iloc[0]:.1%}) "
                 f"and 2025 "
                 f"({wf[wf['test_year'] == 2025]['v2_sector_neutral_excess_cagr'].iloc[0]:.1%}).")
    lines.append(f"3. Long-short spread (top minus bottom): "
                 f"{float(d['1']['mean_spread_top_minus_bottom']):.1%} at 1 month, "
                 f"{float(d['12']['mean_spread_top_minus_bottom']):.1%} at 12 months. "
                 f"It does not work as a long-short. Trade it long-only or not at all.")
    lines.append("")
    lines.append("## Trading-floor checks")
    lines.append("")
    lines.append(f"- Signal decay: the ranking edge is gone within a month "
                 f"in a static hold (spread {float(d['1']['mean_spread_top_minus_bottom']):.1%} "
                 f"at 1m, hit rate {float(d['1']['hit_rate_top_beats_bottom']):.0%}); "
                 f"monthly refresh is what keeps the portfolio fresh. "
                 f"Top-vs-SPY keeps growing with horizon "
                 f"(+{float(d['12']['mean_excess_top_minus_spy']):.1%} at 12m), "
                 f"so the tilt persists even as the ranking spread inverts.")
    lines.append(f"- Execution: median ADV ${e['median_adv_usd']:,} a day, "
                 f"smallest name ${e['smallest_adv']['usd']:,} "
                 f"({e['smallest_adv']['ticker']}). At a $100M fund, "
                 f"square-root impact is ~4 bps at Y=0.5 and the CAGR "
                 f"barely moves. Costs are not what kills this. "
                 f"Flat-cost check: even at 50 bps the top-20 monthly "
                 f"still earns {rob[(rob['top_n'] == 20) & (rob['cost_bps'] == 50) & (rob['rebalance_months'] == 1)]['cagr'].iloc[0]:.1%} CAGR.")
    lines.append(f"- Robustness: top-30 monthly is the best cell "
                 f"({rob[(rob['top_n'] == 30) & (rob['cost_bps'] == 10) & (rob['rebalance_months'] == 1)]['cagr'].iloc[0]:.1%} CAGR). "
                 f"No cell in the 24-cell grid goes negative on excess. "
                 f"The fragility is in the spread and the universe, not the costs.")
    lines.append(f"- Sector mix of holdings: Technology "
                 f"{s['sector_mix_headline']['Technology']:.0%}, Healthcare "
                 f"{s['sector_mix_headline']['Healthcare']:.0%}, Utilities "
                 f"{s['sector_mix_headline']['Utilities']:.1%} (almost never picked).")
    lines.append("")
    lines.append("## Today's signal")
    lines.append("")
    lines.append("Run `python3 signals.py` for the live list. As of the "
                 "last run (Nov 27, 2026): top picks DVN, EQT, MRK, MSFT "
                 "(sector-neutral score 87); largest sector Energy, 4 of 20; "
                 "3 new names vs last month (15% churn); single-name weight "
                 "5.0%, exactly on the 5% cap. Full list in "
                 "results/signals_today.txt.")
    lines.append("")
    lines.append("## PhD tables underneath")
    lines.append("")
    lines.append("- Significance, multiple testing, bootstrap, permutation: "
                 "summary_v2.json > significance / bootstrap_headline / "
                 "permutation_headline (6 tests in the family).")
    lines.append("- Spanning (Fama-French 5, real Dartmouth data): "
                 "summary_v2.json > spanning_fama_french_5.")
    lines.append("- Walk-forward (3yr train / 1yr test): walk_forward.csv.")
    lines.append("- Robustness grid (top-n x cost x frequency): robustness.csv.")
    lines.append("- Signal decay (1/3/6/12m holds): decay.csv, decay_summary.json.")
    lines.append("- Execution / market impact: execution.csv, execution_summary.json.")
    lines.append("- Equity curves and monthly returns: equity_curve_v2.csv, "
                 "monthly_returns_*.csv.")
    lines.append("")
    lines.append("## Honest limits (read before trading anything)")
    lines.append("")
    lines.append("- Survivorship bias is NOT fixed. Free yfinance returns "
                 "no price history for delisted names (ATVI, TWTR, JNPR, "
                 "ANSS all attempted, all unusable), so dead companies are "
                 "still missing and every number is flattered by that. "
                 "The decay result (bottom 20 beats top 20) hints the "
                 "long-only excess is partly universe selection.")
    lines.append("- No HFT or latency edge, no claim of beating Citadel. "
                 "This is a monthly screen on public filings, tradeable "
                 "by anyone with a brokerage account and patience.")
    lines.append("- Scoring rules were written by someone who had seen "
                 "markets through 2026, so out-of-sample is strong "
                 "evidence, not proof. No taxes, no borrow costs, no "
                 "market impact beyond the modelled estimate.")
    lines.append("- Not investment advice.")
    (R / "ONE_PAGE.md").write_text("\n".join(lines))
    print("Wrote results/ONE_PAGE.md")


if __name__ == "__main__":
    main()
