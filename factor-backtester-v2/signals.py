#!/usr/bin/env python3
"""
signals.py - Daily signal output: today's top 20 factor picks.

A human trader should be able to read this in 2 minutes. It prints:
- Today's top 20 by sector-neutral Model Score (v2 headline),
  with the v1 five-factor and 6-factor scores alongside for comparison.
- For each pick: sector, each factor 1-5, and WHY it scored high
  (its top 2 factors, in plain English).
- Risk-manager flags: sector exposure, concentration (Herfindahl),
  single-name weight vs a 5% cap, and turnover vs last month's picks.

Point-in-time rules, same as the backtester: only 10-Ks filed by
today, prices only up to today, momentum skips the most recent
month (12-1). Nothing here is a buy or sell call, and this is not
investment advice. It is a research screen.

What free data can and cannot do (honest label):
- CAN: rank liquid US stocks on public filings and prices, daily.
- CANNOT: see intraday prices, real-time filings, borrow costs,
  or what other funds are doing. There is no latency edge here,
  and no claim of one. A fund with a real data feed and faster
  execution will see the same signal sooner and cheaper.

Usage:
    python3 signals.py              # today's picks, cached data
    python3 signals.py --fresh      # refetch prices + EDGAR first
    python3 signals.py --top-n 10
    python3 signals.py --asof 2026-10-30   # picks as of a past date
"""

import argparse
from datetime import date
from pathlib import Path

import numpy as np
import pandas as pd

from backtest_v2 import load_universe, score_all
from data_v2 import fetch_companyfacts, fetch_prices, yfinance_fundamentals_fallback
from factors_v2 import extract_annual_facts

HERE = Path(__file__).parent

WHY = {
    "q": "Quality (profit turns into cash, good ROA)",
    "g": "Growth (revenue growing, price momentum agrees)",
    "v": "Valuation (cheap on earnings yield vs its sector)",
    "m": "Moat (durable margins and returns)",
    "r": "Risk (low debt, calm price moves)",
}
# Sector-neutral factor keys live in the scored dict as sn_q etc.
SN_WHY = {"sn_q": "q", "sn_g": "g", "sn_v": "v", "sn_m": "m", "sn_r": "r"}


def why_text(d):
    """Top 2 sector-neutral factors for this stock, plain English."""
    parts = sorted(((d.get(k, 3), WHY[v]) for k, v in SN_WHY.items()),
                   reverse=True)
    top = [p for p in parts if p[0] >= 4][:2]
    if not top:
        return "No single factor stands out; it scores solidly across the board."
    return "; ".join(f"{w} ({s}/5)" for s, w in top)


def risk_flags(top, scored, top_n):
    """Risk-manager checks on the picked portfolio. Returns lines."""
    lines = []
    weight = 1.0 / len(top)
    # Single-name cap: 5% is the house cap.
    if weight > 0.05 + 1e-9:
        lines.append(f"RED: single-name weight {weight:.1%} breaches the 5% cap "
                     f"(top {len(top)} equal weight). Cut to top 20 or cap weights.")
    elif weight >= 0.049:
        lines.append(f"AMBER: single-name weight {weight:.1%} sits exactly on the "
                     f"5% cap (top {len(top)} equal weight). No room for a bigger bet.")
    else:
        lines.append(f"OK: single-name weight {weight:.1%}, inside the 5% cap.")
    # Sector exposure.
    sec = {}
    for t in top:
        sec[scored[t]["sector"]] = sec.get(scored[t]["sector"], 0) + 1
    hhi = sum((c / len(top)) ** 2 for c in sec.values())
    top_sec, top_n_sec = max(sec.items(), key=lambda kv: kv[1])
    share = top_n_sec / len(top)
    if share > 0.35:
        lines.append(f"RED: sector concentration: {top_sec} is {share:.0%} of picks "
                     f"(cap 35%). The screen is a sector bet, not a stock bet.")
    elif share > 0.25:
        lines.append(f"AMBER: sector concentration: {top_sec} is {share:.0%} of picks.")
    else:
        lines.append(f"OK: largest sector {top_sec} is {share:.0%} of picks.")
    lines.append(f"Concentration (Herfindahl of sector weights): {hhi:.2f} "
                 f"(1.0 = one sector, 0.10 = perfectly spread across 10 sectors).")
    return lines, sec


def run(args):
    tickers, sectors = load_universe(HERE / "universe_v2.txt")
    if args.tickers:
        tickers = [t.upper() for t in args.tickers]
    end = args.asof or date.today().isoformat()
    prices = fetch_prices(tickers, "2016-01-01", end, fresh=args.fresh)
    asof = prices.index.max()
    print(f"Signal date: {asof.date()} (last trading day in free data)")
    fundamentals = {}
    for t in tickers:
        facts = fetch_companyfacts(t, fresh=args.fresh)
        rows = extract_annual_facts(facts) if facts else []
        if len(rows) < 2:
            fb = yfinance_fundamentals_fallback(t)
            if len(fb) > len(rows):
                rows = fb
        fundamentals[t] = sorted(rows, key=lambda r: r["fy"])
    scored = score_all(prices, fundamentals, asof, tickers, sectors)
    if not scored:
        print("No stocks scored. Check the data download.")
        return
    ranked = sorted(scored.items(),
                    key=lambda kv: (-kv[1]["sn"], -kv[1]["v"], kv[0]))
    top = [t for t, _ in ranked[:args.top_n]]

    # Turnover vs last month's picks (previous month-end scores).
    prev_asof = (asof - pd.offsets.MonthEnd(1))
    prev = score_all(prices, fundamentals, prev_asof, tickers, sectors)
    prev_top = set(t for t, _ in sorted(
        prev.items(), key=lambda kv: (-kv[1]["sn"], -kv[1]["v"], kv[0]))[:args.top_n]) \
        if prev else set()
    churn = len(set(top) - prev_top)
    print(f"Eligible stocks scored: {len(scored)} of {len(tickers)}")
    print(f"Turnover vs last month's top {args.top_n}: {churn} new names "
          f"({churn / len(top):.0%} churn)")

    print(f"\nTOP {len(top)} BY SECTOR-NEUTRAL MODEL SCORE "
          f"(equal weight {1 / len(top):.1%} each)")
    print("-" * 100)
    print(f"{'Ticker':<7}{'Sector':<24}{'SN':>4}{'v1':>4}{'6F':>4}  "
          f"{'Q G V M R (sector-neutral)':<26} Why it scored high")
    for t in top:
        d = scored[t]
        print(f"{t:<7}{d['sector'][:23]:<24}{d['sn']:>4}{d['v1']:>4}{d['six']:>4}  "
              f"{d['sn_q']} {d['sn_g']} {d['sn_v']} {d['sn_m']} {d['sn_r']:<22} "
              f"{why_text(d)}")
    print("-" * 100)
    print("\nRISK MANAGER FLAGS")
    flags, sec = risk_flags(top, scored, args.top_n)
    for f in flags:
        print("  " + f)
    print("  Sector mix of picks: " +
          ", ".join(f"{k} {v}" for k, v in sorted(sec.items(), key=lambda kv: -kv[1])))
    print("\nHow to read this: SN is the sector-neutral score (0-100), "
          "v1 is the original five-factor score, 6F adds standalone "
          "momentum. A stock can rank top 20 on SN and middling on v1 "
          "when its sector as a whole looks expensive; that is the "
          "sector-neutral adjustment doing its job, not an error.")
    print("Not investment advice. Free-data screen, monthly rebalance "
          "in the backtest; these are today's ranks, not a trade list.")


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--top-n", type=int, default=20)
    ap.add_argument("--asof", default=None)
    ap.add_argument("--tickers", nargs="*", default=None)
    ap.add_argument("--fresh", action="store_true")
    run(ap.parse_args())
