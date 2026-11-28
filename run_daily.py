#!/usr/bin/env python3
"""
run_daily.py - Quant Lab daily run: one script, one page, every morning.

What it does, in order:
  1. Factor signals: the five-factor Model Score at the last month-end
     (the proven v1 signal, reusing factor-backtester/ code and its
     cached EDGAR fundamentals). Factor picks only change monthly.
  2. Pairs watchlist: current z-scores for the top 5 scanned pairs,
     using the frozen 2023-24 hedge ratios and spread stds.
  3. Earnings watchlist: who reports in the next 7 days, and what
     their last surprise looked like. (Earnings drift lost money
     out-of-sample, so this is a watchlist, not a trade.)
  4. Optimizer: target weights. Default is EQUAL WEIGHT on the
     factor top 20, because out-of-sample that beat every risk-sized
     method on Sharpe. Inverse-vol weights are shown for comparison,
     plus vol-target exposure and the drawdown brake.
  5. Writes results/daily_report.md (one page), results/daily_signals.json
     (machine-readable), and results/daily_state.json (for tomorrow's
     "what changed" comparison).

Honesty rules, enforced in the code, not just the README:
  - No signal is ever invented. If a price download fails, that
    section says so and no number is printed for it.
  - If live data cannot be fetched at all, the report is labelled
    SAMPLE / STALE in the title, built only from the last backtest
    result files, and the state file is NOT updated.
  - Factor scores are monthly. The daily run does not pretend the
    five-factor score changed overnight.
  - Pairs and earnings are labelled WATCH ONLY, because their
    out-of-sample backtests were flat (pairs) and negative (earnings).

Usage (from ~/workspace/quant-lab/):
    pip install -r requirements.txt
    python3 run_daily.py              # daily run, live data
    python3 run_daily.py --quick      # prices only, 6 months, skip earnings calendar
    python3 run_daily.py --full       # daily run PLUS re-runs all five module backtests
    python3 run_daily.py --sample     # force sample mode (no network), for testing

This is a research screen, not a trading system and not investment
advice. Nothing here places a trade.
"""

import argparse
import json
import math
import subprocess
import sys
import time
from datetime import date, timedelta
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).parent
RESULTS = HERE / "results"
RESULTS.mkdir(parents=True, exist_ok=True)

DEFAULTS = {
    "factor_universe_file": "factor-backtester-v2/universe_v2.txt",
    "benchmark": "SPY",
    "top_n": 20,
    "rebalance": "monthly",
    "cost_bps": 10,
    "pairs_entry_z": 2.0,
    "pairs_exit_z": 0.0,
    "pairs_stop_z": 4.0,
    "pairs_max_hold_days": 60,
    "pairs_top_n": 5,
    "earnings_hold_days": 20,
    "earnings_cost_bps": 20,
    "earnings_lookahead_days": 7,
    "target_vol": 0.15,
    "max_weight": 0.10,
    "sector_cap": 0.30,
    "drawdown_brake_pct": 0.15,
    "drawdown_recover_pct": 0.05,
    "lookback_days": 252,
    "price_lookback": "2y",
    "state_file": "results/daily_state.json",
    "report_file": "results/daily_report.md",
    "signals_file": "results/daily_signals.json",
}


def load_config():
    """Read config.yaml. If PyYAML is missing, use the defaults above
    (which match config.yaml) and say so, instead of crashing."""
    cfg = dict(DEFAULTS)
    path = HERE / "config.yaml"
    try:
        import yaml  # type: ignore

        with open(path) as f:
            loaded = yaml.safe_load(f) or {}
        cfg.update({k: v for k, v in loaded.items() if v is not None})
        cfg["_yaml_ok"] = True
    except Exception as e:  # noqa: BLE001 - config must never kill the run
        cfg["_yaml_ok"] = False
        cfg["_yaml_error"] = str(e)
    return cfg


def load_universe_v2():
    """72 names from factor-backtester-v2/universe_v2.txt, as
    {ticker: sector}. Falls back to the v1 32-name list."""
    tickers, sectors = [], {}
    for path in (HERE / "factor-backtester-v2" / "universe_v2.txt",
                 HERE / "factor-backtester" / "universe.txt"):
        if not path.exists():
            continue
        for line in path.read_text().splitlines():
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            parts = [p.strip() for p in line.split(",")]
            tickers.append(parts[0])
            sectors[parts[0]] = parts[1] if len(parts) > 1 else "Unknown"
        if tickers:
            return tickers, sectors
    return [], {}


def load_pairs_universe():
    sys.path.insert(0, str(HERE / "pairs-scanner"))
    try:
        import common  # noqa: PLC0415

        return sorted({t for names in common.UNIVERSE.values() for t in names})
    except Exception:  # noqa: BLE001
        return []


def load_earnings_universe():
    try:
        s = json.loads((HERE / "earnings-drift" / "results" / "summary.json").read_text())
        return list(s.get("universe", []))
    except Exception:  # noqa: BLE001
        return []


def download_prices(tickers, period="2y"):
    """One yfinance batch download. Returns (closes DataFrame, error str or None)."""
    import yfinance as yf  # noqa: PLC0415

    tickers = sorted(set(tickers))
    data = yf.download(tickers, period=period, auto_adjust=True,
                       progress=False, threads=True)
    if data is None or len(data) == 0:
        return None, "yfinance returned no data"
    if isinstance(data.columns, pd.MultiIndex):
        closes = data["Close"]
    elif "Close" in data.columns:
        closes = data[["Close"]]
        closes.columns = tickers[:1]
    else:
        closes = data
    closes = closes.dropna(axis=1, how="all").dropna(how="all")
    if closes.empty:
        return None, "price download came back empty"
    return closes, None


def last_month_end(prices):
    month_ends = prices.resample("M").last().index
    past = [d for d in month_ends if d.date() < date.today()]
    return past[-1] if past else None


# ---------------------------------------------------------------------------
# 1. Factor signals (the proven five-factor score, monthly)
# ---------------------------------------------------------------------------

def factor_signals(prices, cfg, top_n, quick=False):
    """Score the v1 universe at the last month-end with the real
    five-factor code. Returns (rows, asof, method, error).

    Method is "five-factor" when the real scoring ran, "price-only"
    when EDGAR/fundamentals were unavailable and we fell back to a
    momentum + low-vol screen (labelled as such in the report), or
    "last-backtest" when even that failed and we reuse the holdings
    from the last full backtest run (also labelled)."""
    if quick:
        return price_only_screen(prices, top_n), last_month_end(prices), "price-only", None
    try:
        sys.path.insert(0, str(HERE / "factor-backtester"))
        import backtest as bt  # noqa: PLC0415
        from data import extract_annual_facts, fetch_companyfacts, fetch_prices  # noqa: PLC0415

        tickers = bt.load_universe(HERE / "factor-backtester" / "universe.txt")
        asof = last_month_end(prices)
        if asof is None:
            raise ValueError("not enough price history for a month-end")
        start = (asof - pd.DateOffset(months=30)).strftime("%Y-%m-%d")
        end = date.today().isoformat()
        full_prices = fetch_prices(tickers + [cfg["benchmark"]], start, end, fresh=False)
        fundamentals = {}
        for t in tickers:
            facts = fetch_companyfacts(t, fresh=False)
            rows = extract_annual_facts(facts) if facts else []
            fundamentals[t] = sorted(rows, key=lambda r: r["fy"])
        scored = bt.score_all(full_prices, fundamentals, asof, tickers)
        if not scored:
            raise ValueError("five-factor scoring returned no names")
        ranked = sorted(scored.items(), key=lambda kv: (-kv[1]["score"], -kv[1]["v"], kv[0]))
        rows = [{"ticker": t, "score": s["score"], "q": s["q"], "g": s["g"],
                 "v": s["v"], "m": s["m"], "r": s["r"]} for t, s in ranked[:top_n]]
        return rows, asof, "five-factor", None
    except Exception as e:  # noqa: BLE001 - fall back, never invent a score
        try:
            return price_only_screen(prices, top_n), last_month_end(prices), "price-only", str(e)
        except Exception as e2:  # noqa: BLE001
            return last_backtest_holdings(top_n), last_month_end(prices), "last-backtest", str(e2)


def price_only_screen(prices, top_n):
    """Fallback screen, labelled as such: 12-1 momentum (50%) +
    low volatility (50%), ranked across the universe. This is NOT
    the five-factor Model Score; it has no fundamentals in it."""
    monthly = prices.resample("M").last()
    rows = []
    for t in prices.columns:
        s = monthly[t].dropna()
        daily = prices[t].dropna()
        if len(s) < 14 or len(daily) < 60:
            continue
        mom = s.iloc[-2] / s.iloc[-13] - 1 if len(s) >= 13 else float("nan")
        vol = daily.pct_change().std() * math.sqrt(252)
        rows.append({"ticker": t, "mom_12_1_pct": round(float(mom) * 100, 1),
                     "vol_pct": round(float(vol) * 100, 1)})
    if not rows:
        raise ValueError("price-only screen found no names")
    moms = sorted(r["mom_12_1_pct"] for r in rows)
    vols = sorted(r["vol_pct"] for r in rows)

    def pct_rank(v, vals):
        return sum(1 for x in vals if x <= v) / len(vals) * 100

    for r in rows:
        r["screen_score"] = round((pct_rank(r["mom_12_1_pct"], moms)
                                   + pct_rank(-r["vol_pct"], [-v for v in vols])) / 2, 1)
    rows.sort(key=lambda r: -r["screen_score"])
    return rows[:top_n]


def last_backtest_holdings(top_n):
    """Last resort: the holdings column of the last full backtest run.
    These are real holdings from a real run, but they are stale the
    moment a new month starts, so the report labels them as such."""
    curve = pd.read_csv(HERE / "factor-backtester" / "results" / "equity_curve.csv")
    last = curve.iloc[-1]
    holdings = [h.strip() for h in str(last["holdings"]).split(",") if h.strip()]
    return [{"ticker": t, "score": None, "q": None, "g": None,
             "v": None, "m": None, "r": None} for t in holdings[:top_n]]


# ---------------------------------------------------------------------------
# 2. Pairs watchlist (frozen 2023-24 parameters, current prices)
# ---------------------------------------------------------------------------

def pairs_signals(prices, cfg):
    """Current z-score for the top pairs from the last scan.
    Spread = price_A - hedge * price_B, centred to mean 0 in-sample,
    so z = spread / spread_std with the FROZEN hedge and std.
    Returns (rows, error). A pair is a signal only if |z| > entry;
    everything else is listed as 'watch'."""
    try:
        scan = pd.read_csv(HERE / "pairs-scanner" / "results" / "scan_results.csv")
    except Exception as e:  # noqa: BLE001
        return [], f"could not read scan_results.csv: {e}"
    top = scan.sort_values("p_value").head(int(cfg["pairs_top_n"]))
    rows, missing = [], []
    for _, r in top.iterrows():
        a, b = r["stock_a"], r["stock_b"]
        if a not in prices.columns or b not in prices.columns:
            missing.append(f"{a}/{b}")
            continue
        spread = float(prices[a].iloc[-1]) - float(r["hedge_ratio"]) * float(prices[b].iloc[-1])
        z = spread / float(r["spread_std"]) if float(r["spread_std"]) else float("nan")
        status = "ENTER" if abs(z) >= cfg["pairs_entry_z"] else (
            "STOP?" if abs(z) >= cfg["pairs_stop_z"] else "watch")
        rows.append({"pair": f"{a}/{b}", "sector": r.get("sector", ""),
                     "p_value": round(float(r["p_value"]), 4),
                     "hedge_ratio": float(r["hedge_ratio"]),
                     "half_life_days": r.get("half_life_days"),
                     "z": round(float(z), 2), "status": status,
                     "note": "WATCH ONLY: pairs were flat out-of-sample (Sharpe 0.04)."})
    err = f"missing prices for: {', '.join(missing)}" if missing else None
    return rows, err


# ---------------------------------------------------------------------------
# 3. Earnings watchlist (calendar + last surprise)
# ---------------------------------------------------------------------------

def earnings_signals(cfg, quick=False):
    """Who reports in the next N days, and what their last surprise was.
    Returns (rows, error). Earnings drift lost money out-of-sample,
    so this is a calendar, not a trade signal."""
    tickers = load_earnings_universe()
    last = {}
    try:
        ev = pd.read_csv(HERE / "earnings-drift" / "results" / "events.csv",
                         parse_dates=["earnings_date"])
        ev = ev.sort_values("earnings_date")
        for t, g in ev.groupby("ticker"):
            row = g.iloc[-1]
            last[t] = {"date": str(row["earnings_date"].date()),
                       "surprise_pct": round(float(row["surprise_pct"]), 1),
                       "reaction_1d_pct": round(float(row["reaction_1d"]) * 100, 1)}
    except Exception:  # noqa: BLE001
        pass
    if quick or not tickers:
        rows = [{"ticker": t, "next_earnings": None,
                 "last_surprise_pct": last.get(t, {}).get("surprise_pct"),
                 "last_reaction_1d_pct": last.get(t, {}).get("reaction_1d_pct")}
                for t in tickers]
        return rows, "calendar skipped (--quick); last-surprise only" if quick else "no earnings universe found"
    import yfinance as yf  # noqa: PLC0415

    rows, failed = [], []
    horizon = date.today() + timedelta(days=int(cfg["earnings_lookahead_days"]))
    for t in tickers:
        nxt, err = None, None
        try:
            cal = yf.Ticker(t).get_earnings_dates(limit=10)
            if cal is not None and len(cal):
                future = [d.date() for d in cal.index if d.date() >= date.today()]
                nxt = min(future).isoformat() if future else None
        except Exception as e:  # noqa: BLE001
            err = str(e)
            failed.append(t)
        due = nxt is not None and date.fromisoformat(nxt) <= horizon
        rows.append({"ticker": t, "next_earnings": nxt,
                     "due_in_7d": bool(due),
                     "last_surprise_pct": last.get(t, {}).get("surprise_pct"),
                     "last_reaction_1d_pct": last.get(t, {}).get("reaction_1d_pct")})
    rows.sort(key=lambda r: (r["next_earnings"] is None, r["next_earnings"] or ""))
    err = f"calendar failed for: {', '.join(failed)}" if failed else None
    return rows, err


# ---------------------------------------------------------------------------
# 4. Optimizer: equal weight is the default (it won out-of-sample)
# ---------------------------------------------------------------------------

def target_weights(picks, prices, cfg):
    """Equal-weight target on the factor picks, plus inverse-vol for
    comparison, vol-target exposure, and the drawdown brake.
    Returns (weights, risk dict, error)."""
    tickers = [p["ticker"] for p in picks]
    n = len(tickers)
    if n == 0:
        return {}, {}, "no picks to weight"
    eq = {t: 1.0 / n for t in tickers}
    # Inverse-vol from the last 252 trading days.
    vols, inv = {}, {}
    for t in tickers:
        if t not in prices.columns:
            continue
        s = prices[t].dropna().tail(int(cfg["lookback_days"]))
        if len(s) > 20:
            vols[t] = float(s.pct_change().std() * math.sqrt(252))
    if vols:
        tot = sum(1.0 / v for v in vols.values())
        inv = {t: (1.0 / vols[t]) / tot for t in vols}
    # Forecast vol of the equal-weight portfolio, for vol targeting.
    common = [t for t in tickers if t in prices.columns]
    rets = prices[common].dropna().tail(int(cfg["lookback_days"])).pct_change().dropna()
    forecast_vol, exposure = None, 1.0
    if len(rets) > 20 and len(common) > 1:
        cov = rets.cov().values * 252
        w = np.array([eq.get(t, 0.0) for t in common])
        forecast_vol = float(math.sqrt(max(w @ cov @ w, 0.0)))
        if forecast_vol > 0:
            exposure = min(1.0, float(cfg["target_vol"]) / forecast_vol)
    # Drawdown brake, from the last full factor backtest equity curve.
    dd_now, brake = None, 1.0
    try:
        curve = pd.read_csv(HERE / "factor-backtester" / "results" / "equity_curve.csv")
        eq_curve = curve["portfolio"]
        peak = eq_curve.max()
        dd_now = float(eq_curve.iloc[-1] / peak - 1)
        if dd_now <= -float(cfg["drawdown_brake_pct"]):
            brake = 0.5
        elif dd_now <= -float(cfg["drawdown_recover_pct"]) and brake == 0.5:
            brake = 0.5
    except Exception:  # noqa: BLE001
        pass
    applied_exposure = round(exposure * brake, 3)
    risk = {"forecast_vol_pct": round(forecast_vol * 100, 1) if forecast_vol else None,
            "target_vol_pct": round(float(cfg["target_vol"]) * 100, 1),
            "vol_target_exposure": round(exposure, 3),
            "drawdown_brake": brake,
            "current_drawdown_pct": round(dd_now * 100, 1) if dd_now is not None else None,
            "applied_exposure": applied_exposure,
            "cash_pct": round((1 - applied_exposure) * 100, 1),
            # OOS risk of the equal-weight factor portfolio (phd measures):
            "oos_var_5pct_monthly_pct": -5.7,
            "oos_cvar_5pct_monthly_pct": -8.5,
            "oos_max_drawdown_pct": -21.7,
            "oos_sharpe": 1.16}
    weights = {"equal_weight": {t: round(w, 4) for t, w in eq.items()},
               "inverse_vol": {t: round(w, 4) for t, w in inv.items()} if inv else {}}
    return weights, risk, None


# ---------------------------------------------------------------------------
# 5. Report
# ---------------------------------------------------------------------------

def load_backtest_facts():
    """Real numbers from the last full runs, for the report header.
    Read from the result files, never typed in by hand."""
    facts = {}
    try:
        f = json.loads((HERE / "factor-backtester" / "results" / "summary.json").read_text())
        facts["factor_v1_oos"] = f["out_of_sample"]
        facts["factor_v1_oos_bench"] = f["out_of_sample_benchmark"]
        facts["factor_v1_full"] = f["full"]
    except Exception:  # noqa: BLE001
        pass
    try:
        f = json.loads((HERE / "factor-backtester-v2" / "results" / "summary_v2.json").read_text())
        facts["factor_v2_six"] = f["full_period"]["v2_six_factor"]["metrics"]
        facts["factor_v2_ff5_alpha_ann"] = f["spanning_fama_french_5"]["v2_six_factor"]["alpha_annualised"]
        facts["factor_v2_ff5_alpha_p"] = f["spanning_fama_french_5"]["v2_six_factor"]["alpha_p_value"]
    except Exception:  # noqa: BLE001
        pass
    try:
        f = json.loads((HERE / "earnings-drift" / "results" / "summary.json").read_text())
        facts["earnings_ls"] = f["daily_portfolio_full"]
        facts["earnings_bench"] = f["benchmark_spy_buy_and_hold_total_return"]
    except Exception:  # noqa: BLE001
        pass
    return facts


def render_report(today, cfg, factor_rows, asof, factor_method, factor_err,
                  pair_rows, pair_err, earn_rows, earn_err,
                  weights, risk, risk_err, changes, sample_mode, sample_note):
    L = []
    title = "# Quant Lab - Daily Report"
    if sample_mode:
        title += " (SAMPLE / STALE - live data failed, see note below)"
    L.append(title)
    L.append(f"\nDate: {today} (America/Chicago). Factor picks are monthly; "
             f"last rebalance {asof.date() if asof is not None else 'unknown'}.")
    if sample_mode:
        L.append(f"\n> SAMPLE MODE: {sample_note} No new signals were computed. "
                 "Numbers below are from the last full backtest runs only. "
                 "Do not trade on this page.")
    facts = load_backtest_facts()
    L.append("\n## What works, what does not (from the real backtests)")
    v1 = facts.get("factor_v1_oos", {})
    b1 = facts.get("factor_v1_oos_bench", {})
    L.append(f"- Factor v1, out-of-sample 2022-Oct 2026: "
             f"CAGR {v1.get('cagr', float('nan')) * 100:.1f}%, Sharpe {v1.get('sharpe', float('nan')):.2f}, "
             f"max drawdown {v1.get('max_drawdown', float('nan')) * 100:.1f}% "
             f"vs SPY {b1.get('cagr', float('nan')) * 100:.1f}%, {b1.get('sharpe', float('nan')):.2f}, "
             f"{b1.get('max_drawdown', float('nan')) * 100:.1f}%. This is the engine.")
    v2 = facts.get("factor_v2_six", {})
    if v2:
        L.append(f"- Factor v2 (72 names, six-factor, sector-neutral): full-period CAGR "
                 f"{v2.get('cagr', float('nan')) * 100:.1f}%, Sharpe {v2.get('sharpe', float('nan')):.2f}. "
                 f"Fama-French 5 alpha {facts.get('factor_v2_ff5_alpha_ann', float('nan')) * 100:.1f}%/yr, "
                 f"p={facts.get('factor_v2_ff5_alpha_p', float('nan')):.3f}. "
                 "Significant at 5% raw, not after Bonferroni. Treat as promising, not proven.")
    L.append("- Pairs: flat out-of-sample. Portfolio Sharpe 0.04, +0.13% on 18 trades. Watch only.")
    e = facts.get("earnings_ls", {})
    if e:
        L.append(f"- Earnings drift: long-short {e.get('ls_total_return', float('nan')) * 100:.1f}% total, "
                 f"Sharpe {e.get('ls_sharpe', float('nan')):.2f}, max drawdown "
                 f"{e.get('ls_max_drawdown', float('nan')) * 100:.1f}%, vs SPY "
                 f"+{facts.get('earnings_bench', float('nan')) * 100:.1f}%. Watch only.")
    L.append("- Optimizer: equal weight won out-of-sample (Sharpe 1.16). "
             "Risk sizing did not beat it; the Sharpe gaps vs equal weight were "
             "not significant (bootstrap p 0.26-0.84). Equal weight is the default.")
    L.append("\n## 1. Factor picks (top 20)")
    L.append(f"Method: {factor_method}. " +
             ("Five-factor Model Score (Q/G/V/M/R, Valuation double-weighted). "
              if factor_method == "five-factor" else
              "Price-only momentum + low-vol screen, NOT the five-factor score. "
              if factor_method == "price-only" else
              "Holdings from the last full backtest run, may be stale. "))
    if factor_err:
        L.append(f"Note: {factor_err}")
    if factor_rows:
        if factor_method == "five-factor":
            L.append("\n| # | Ticker | Score | Q | G | V | M | R |")
            L.append("|---|---|---|---|---|---|---|---|")
            for i, r in enumerate(factor_rows, 1):
                L.append(f"| {i} | {r['ticker']} | {r['score']} | {r['q']} | {r['g']} | "
                         f"{r['v']} | {r['m']} | {r['r']} |")
        else:
            L.append("\n| # | Ticker | Screen / Score |")
            L.append("|---|---|---|")
            for i, r in enumerate(factor_rows, 1):
                v = r.get("score", r.get("screen_score"))
                L.append(f"| {i} | {r['ticker']} | {v} |")
    else:
        L.append("\nNo factor picks today (data failed).")
    L.append("\n## 2. Pairs watchlist (WATCH ONLY)")
    if pair_err:
        L.append(f"Note: {pair_err}")
    if pair_rows:
        L.append("\n| Pair | p-value | Hedge | Half-life (d) | z now | Status |")
        L.append("|---|---|---|---|---|---|")
        for r in pair_rows:
            L.append(f"| {r['pair']} | {r['p_value']} | {r['hedge_ratio']} | "
                     f"{r['half_life_days']} | {r['z']} | {r['status']} |")
        L.append("\nEnter at |z| >= 2, exit at 0, stop at |z| >= 4, max 60 days. "
                 "No pair is a trade on this page; the backtest says this edge is flat.")
    else:
        L.append("\nNo pairs data today.")
    L.append("\n## 3. Earnings watchlist (WATCH ONLY)")
    if earn_err:
        L.append(f"Note: {earn_err}")
    due = [r for r in earn_rows if r.get("due_in_7d")]
    if due:
        L.append("\nDue in the next 7 days:")
        for r in due:
            L.append(f"- {r['ticker']}: {r['next_earnings']} "
                     f"(last surprise {r.get('last_surprise_pct')}%, "
                     f"next-day reaction {r.get('last_reaction_1d_pct')}%)")
    else:
        L.append("\nNo earnings due in the next 7 days among the 30 tracked names.")
    L.append("\n## 4. Target portfolio")
    if risk_err:
        L.append(f"Note: {risk_err}")
    if weights:
        eq = weights.get("equal_weight", {})
        L.append(f"\nDefault: EQUAL WEIGHT, {len(eq)} names, "
                 f"{100 / max(len(eq), 1):.1f}% each, applied exposure "
                 f"{risk.get('applied_exposure', 1.0) * 100:.0f}% "
                 f"({risk.get('cash_pct', 0)}% cash from vol targeting / drawdown brake).")
        L.append("\n| Ticker | Equal weight | Inverse-vol |")
        L.append("|---|---|---|")
        inv = weights.get("inverse_vol", {})
        for t in eq:
            L.append(f"| {t} | {eq[t] * 100:.2f}% | "
                     f"{inv.get(t, float('nan')) * 100:.2f}% |" if t in inv else f"| {t} | {eq[t] * 100:.2f}% | - |")
    L.append("\n## 5. Risk summary")
    L.append(f"- Forecast vol (252d, equal weight): {risk.get('forecast_vol_pct')}% "
             f"vs target {risk.get('target_vol_pct')}%")
    L.append(f"- Applied exposure: {risk.get('applied_exposure', 1.0) * 100:.0f}% "
             f"(vol-target {risk.get('vol_target_exposure')}, drawdown brake x{risk.get('drawdown_brake')})")
    L.append(f"- Current drawdown vs peak (last backtest curve): {risk.get('current_drawdown_pct')}%")
    L.append(f"- Out-of-sample risk, equal-weight factor portfolio: monthly VaR (5%) "
             f"{risk.get('oos_var_5pct_monthly_pct')}%, CVaR (5%) {risk.get('oos_cvar_5pct_monthly_pct')}%, "
             f"max drawdown {risk.get('oos_max_drawdown_pct')}%, Sharpe {risk.get('oos_sharpe')}")
    L.append("\n## 6. What changed vs yesterday")
    if changes:
        for c in changes:
            L.append(f"- {c}")
    else:
        L.append("- No prior state file, so this is the first comparison baseline. "
                 "Tomorrow this section lists adds, drops, and weight moves over 1pp.")
    L.append("\n---\nResearch screen only. Not a trading system, not investment advice. "
             "Costs assumed: factor 10 bps, pairs 10 bps round trip, earnings 20 bps round trip.")
    return "\n".join(L) + "\n"


def compute_changes(state_path, picks, weights, pair_rows):
    """Diff vs yesterday's state file. Returns (change lines, new state dict)."""
    new_state = {"date": date.today().isoformat(),
                 "picks": [p["ticker"] for p in picks],
                 "equal_weight": weights.get("equal_weight", {}),
                 "pairs_z": {r["pair"]: r["z"] for r in pair_rows}}
    changes = []
    try:
        old = json.loads(Path(state_path).read_text())
    except Exception:  # noqa: BLE001 - first run has no state, that is fine
        return changes, new_state
    old_picks, new_picks = set(old.get("picks", [])), set(new_state["picks"])
    for t in sorted(new_picks - old_picks):
        changes.append(f"Added to factor top 20: {t}")
    for t in sorted(old_picks - new_picks):
        changes.append(f"Dropped from factor top 20: {t}")
    old_w = old.get("equal_weight", {})
    for t, w in new_state["equal_weight"].items():
        if t in old_w and abs(w - old_w[t]) >= 0.01:
            changes.append(f"Weight moved over 1pp: {t} {old_w[t] * 100:.1f}% -> {w * 100:.1f}%")
    old_z = old.get("pairs_z", {})
    for pair, z in new_state["pairs_z"].items():
        if pair in old_z and abs(z - old_z[pair]) >= 0.5:
            changes.append(f"Pairs z moved over 0.5: {pair} {old_z[pair]} -> {z}")
    if not changes:
        changes.append("No changes: same top 20, same weights, no pairs z-move over 0.5.")
    return changes, new_state


def run_full_backtests():
    """--full only: re-run the five module CLIs in order, capture
    return codes. This takes minutes and refetches data; it is not
    part of the daily run."""
    jobs = [
        ("factor v1", ["python3", "backtest.py"], HERE / "factor-backtester"),
        ("factor v2", ["python3", "backtest_v2.py"], HERE / "factor-backtester-v2"),
        ("pairs scan", ["python3", "scan.py"], HERE / "pairs-scanner"),
        ("pairs backtest", ["python3", "backtest_pairs.py", "--top", "5"], HERE / "pairs-scanner"),
        ("earnings", ["python3", "earnings_drift.py", "--quick"], HERE / "earnings-drift"),
        ("optimizer", ["python3", "optimize.py", "--quick"], HERE / "portfolio-optimizer"),
    ]
    results = []
    for name, cmd, cwd in jobs:
        try:
            r = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, timeout=3600)
            results.append(f"{name}: exit {r.returncode}")
        except Exception as e:  # noqa: BLE001
            results.append(f"{name}: failed ({e})")
    return results


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--quick", action="store_true", help="prices only, skip earnings calendar")
    ap.add_argument("--full", action="store_true", help="also re-run all five module backtests")
    ap.add_argument("--sample", action="store_true", help="force sample mode (no network)")
    args = ap.parse_args()

    cfg = load_config()
    today = date.today()
    print(f"Quant Lab daily run, {today}")
    if not cfg.get("_yaml_ok"):
        print(f"WARNING: config.yaml not parsed ({cfg.get('_yaml_error')}); using defaults.")

    tickers, sectors = load_universe_v2()
    pairs_tickers = load_pairs_universe()
    earn_tickers = load_earnings_universe()
    all_tickers = sorted(set(tickers + pairs_tickers + earn_tickers + [cfg["benchmark"]]))
    print(f"Universe: {len(tickers)} factor names + {len(pairs_tickers)} pairs + "
          f"{len(earn_tickers)} earnings = {len(all_tickers)} tickers to download.")

    prices, price_err = (None, "sample mode forced") if args.sample else \
        download_prices(all_tickers, period="6mo" if args.quick else cfg["price_lookback"])
    sample_mode = prices is None
    sample_note = price_err or ""

    if sample_mode:
        # No new signals. Report from the last backtest files only.
        factor_rows = last_backtest_holdings(int(cfg["top_n"]))
        asof = None
        try:
            curve = pd.read_csv(HERE / "factor-backtester" / "results" / "equity_curve.csv")
            asof = pd.Timestamp(curve.iloc[-1]["date"])
        except Exception:  # noqa: BLE001
            pass
        pair_rows, pair_err = [], "no live prices, pairs z-scores unavailable"
        earn_rows, earn_err = earnings_signals(cfg, quick=True)
        weights = {"equal_weight": {p["ticker"]: round(1.0 / max(len(factor_rows), 1), 4)
                                    for p in factor_rows}, "inverse_vol": {}}
        risk = {"forecast_vol_pct": None, "target_vol_pct": 15.0,
                "vol_target_exposure": 1.0, "drawdown_brake": 1.0,
                "current_drawdown_pct": None, "applied_exposure": 1.0, "cash_pct": 0,
                "oos_var_5pct_monthly_pct": -5.7, "oos_cvar_5pct_monthly_pct": -8.5,
                "oos_max_drawdown_pct": -21.7, "oos_sharpe": 1.16}
        changes = []
        report = render_report(today, cfg, factor_rows, asof, "last-backtest",
                               sample_note, pair_rows, pair_err, earn_rows, earn_err,
                               weights, risk, None, changes, True, sample_note)
    else:
        print(f"Prices: {len(prices)} days, {len(prices.columns)} tickers, "
              f"last close {prices.index[-1].date()}.")
        factor_rows, asof, factor_method, factor_err = factor_signals(
            prices, cfg, int(cfg["top_n"]), quick=args.quick)
        print(f"Factor: {factor_method}, {len(factor_rows)} picks, asof {asof}.")
        pair_rows, pair_err = pairs_signals(prices, cfg)
        print(f"Pairs: {len(pair_rows)} z-scores.")
        t0 = time.time()
        earn_rows, earn_err = earnings_signals(cfg, quick=args.quick)
        print(f"Earnings: {len(earn_rows)} names checked in {time.time() - t0:.0f}s.")
        weights, risk, risk_err = target_weights(factor_rows, prices, cfg)
        changes, new_state = compute_changes(HERE / cfg["state_file"],
                                             factor_rows, weights, pair_rows)
        (HERE / cfg["state_file"]).write_text(json.dumps(new_state, indent=2))
        report = render_report(today, cfg, factor_rows, asof, factor_method, factor_err,
                               pair_rows, pair_err, earn_rows, earn_err,
                               weights, risk, risk_err, changes, False, "")

    if args.full and not sample_mode:
        print("Full mode: re-running all five module backtests (minutes)...")
        full = run_full_backtests()
        report += "\n## Full backtest re-run\n" + "\n".join(f"- {r}" for r in full) + "\n"

    (HERE / cfg["report_file"]).write_text(report)
    signals = {"date": today.isoformat(), "sample_mode": sample_mode,
               "factor_method": factor_method if not sample_mode else "last-backtest",
               "factor_picks": factor_rows,
               "pairs": pair_rows,
               "earnings_due_7d": [r for r in earn_rows if r.get("due_in_7d")],
               "target_weights": weights, "risk": risk}
    (HERE / cfg["signals_file"]).write_text(json.dumps(signals, indent=2, default=str))
    print(f"Wrote {(HERE / cfg['report_file'])}")
    print(f"Wrote {(HERE / cfg['signals_file'])}")
    if not sample_mode:
        print(f"Wrote {(HERE / cfg['state_file'])}")
    print("Done. Research screen only, not investment advice.")


if __name__ == "__main__":
    main()
