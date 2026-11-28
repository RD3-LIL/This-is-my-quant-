#!/usr/bin/env python3
"""
Earnings Drift v2: EPS + Revenue + Guidance
=============================================

Plain English: v1 tested earnings drift using only the EPS surprise
(reported EPS vs the analyst estimate). It failed: long-short -14.6%,
Sharpe -0.08. But EPS is a thin signal. A stock can beat EPS and still
fall 20% because revenue missed or guidance was weak (the NFLX Jan 2022
example in v1). So v2 asks: does adding revenue and guidance rescue it?

What v2 adds, and what it honestly cannot add
----------------------------------------------
1. REVENUE, reported, from SEC EDGAR Company Facts (the same free
   source the factor backtester uses), with yfinance quarterly
   income statements only as a fallback. EDGAR is needed because
   yfinance's quarterly income statement only keeps ~6 quarters of
   history, so revenue YoY could only be computed for 12 of 175
   events in the quick test. EDGAR goes back to ~2009.
   Revenue YoY growth = this quarter's revenue / same quarter last
   year - 1. Revenue acceleration = YoY growth minus the median YoY
   growth of the prior 4 quarters (is growth speeding up or slowing?).

   EDGAR quirk, handled in the code: each quarter-end appears with
   TWO values in the 10-Q, the standalone quarter and the
   year-to-date total (e.g. AAPL Mar 2024: 90.75B standalone,
   210.33B YTD). The standalone value is the smaller one. Q4 has
   no standalone entry; it is derived as FY total minus Q3 YTD.
   Values are taken from the EARLIEST filing that reports the
   quarter, so restatements published later do not leak into the
   past. The extracted series is cross-checked against yfinance
   quarterly revenue where both exist, and the match rate is printed.

2. TRUE REVENUE SURPRISE (reported vs analyst estimate): ATTEMPTED,
   NOT AVAILABLE. yfinance gives no historical revenue estimates.
   `get_earnings_dates()` returns EPS Estimate / Reported EPS only.
   `Ticker.info['revenueEstimate']` is None for these tickers, and
   even when present it is the *current* quarter's estimate, not a
   historical series, so it cannot be used for a backtest. No free
   source in this script provides historical consensus revenue
   estimates, and none are invented. True revenue-surprise coverage
   is therefore 0 events, and the script reports that number instead
   of pretending otherwise. Revenue YoY growth and acceleration are
   the honest substitutes: they measure what the company actually
   did, not what analysts expected.

3. GUIDANCE, as a labelled PROXY, not true guidance. There is no free
   historical series of "guidance vs consensus". What the market
   learns from guidance shows up in the price on earnings day. So
   the guidance proxy is the *residual* reaction: regress the
   entry-day price reaction on the EPS surprise (in-sample OLS), and
   take the residual. That residual is everything the market learned
   that EPS alone does not explain: revenue, guidance, and the call.
   It is labelled PROXY everywhere it appears.

   Honest timing warning, read this: the residual is only fully
   known at the entry close, the same close we trade at. The
   EPS/revenue signals are known *before* that close (the earnings
   were released earlier). So the guidance-proxy portfolio is NOT
   directly comparable to the EPS portfolio: it trades on the
   entry-day move itself, implementable only as a market-on-close
   order. To keep the comparison clean, v2 runs TWO guidance
   versions: (a) trade at the entry close (labelled "uses entry-day
   price"), and (b) trade at the NEXT close (entry + 1, labelled
   "lagged, clean"), which gives up one more day and shows how much
   of the effect survives when you do not trade on the reaction.

Everything else follows v1 exactly, so the comparison is fair:
entry = close of first trading day after earnings, no lookahead,
decile cutoffs learned in-sample only (2022-2024) and applied
out-of-sample (2025-2026), 20 bps round-trip costs, 20-day hold,
long top decile / short bottom decile, equal weight.

Signals tested, all on the same events and prices:
  A. EPS only            (v1 replication, the baseline)
  B. Revenue YoY only
  C. Combined: EPS + Revenue YoY (average of in-sample z-scores)
  D. Guidance proxy, entry at entry close (uses entry-day price)
  E. Guidance proxy, lagged entry at entry + 1 close (clean)

Run it:
    pip install -r requirements.txt
    python earnings_drift_v2.py
    python earnings_drift_v2.py --quick     # 10 tickers, fast test

Outputs (in results/):
    events.csv      one row per event, all signals + forward returns
    deciles.csv     mean forward return per decile, per signal, per period
    daily_*.csv     daily long-short portfolio return, per signal
    summary.json    all headline numbers
    results.md      the same numbers in plain text

Costs: 20 bps round trip. No options, no leverage, no invented data.
"""

from __future__ import annotations

import argparse
import gzip
import json
import math
import sys
import time
import urllib.request
from dataclasses import dataclass
from datetime import date
from pathlib import Path

import numpy as np
import pandas as pd
import yfinance as yf

# ---------------------------------------------------------------------------
# Settings
# ---------------------------------------------------------------------------

TICKERS = [
    "AAPL", "MSFT", "NVDA", "AMZN", "GOOGL", "META", "AVGO", "AMD",
    "JPM", "BAC", "XOM", "CVX",
    "UNH", "JNJ", "LLY", "MRK", "ABBV", "PFE",
    "WMT", "HD", "COST", "PG", "KO", "PEP",
    "NFLX", "CRM", "ORCL", "ADBE", "CSCO", "QCOM",
]

QUICK_TICKERS = ["AAPL", "MSFT", "NVDA", "JPM", "XOM",
                 "UNH", "WMT", "PG", "NFLX", "CRM"]

BENCHMARK = "SPY"
START = "2022-01-01"
END = "2026-11-28"
SPLIT_DATE = "2025-01-01"
HORIZONS = [1, 5, 20, 60]
HOLD_DAYS = 20
COST_BPS = 20
N_DECILES = 10

# Revenue YoY winsorisation: large-cap quarterly revenue growth outside
# this range is almost always M&A, a divestiture, or a data error, not
# an operating surprise. Raw values are kept in events.csv.
REV_YOY_CLIP = (-30.0, 60.0)
EPS_CLIP = (-30.0, 30.0)

# SEC EDGAR access (same pattern as the factor backtester): at most
# 10 requests/second, and a User-Agent that names the project.
# example.com is a placeholder: on your own machine put a real email.
EDGAR_HEADERS = {"User-Agent": "QuantLab research@example.com"}
EDGAR_SLEEP = 0.15
EDGAR_CACHE = Path(__file__).parent / "data" / "cache"
EDGAR_CACHE.mkdir(parents=True, exist_ok=True)


# ---------------------------------------------------------------------------
# Small helpers (same as v1)
# ---------------------------------------------------------------------------

def sharpe_ratio(daily_returns: pd.Series) -> float:
    daily_returns = daily_returns.dropna()
    if len(daily_returns) < 10 or daily_returns.std() == 0:
        return float("nan")
    return float(daily_returns.mean() / daily_returns.std() * math.sqrt(252))


def max_drawdown(cumulative: pd.Series) -> float:
    if len(cumulative) == 0:
        return float("nan")
    peak = cumulative.cummax()
    return float(((cumulative - peak) / peak).min())


def describe_returns(returns: pd.Series) -> dict:
    r = returns.dropna()
    if len(r) == 0:
        return {"n": 0, "mean": None, "median": None, "win_rate": None}
    return {"n": int(len(r)), "mean": float(r.mean()),
            "median": float(r.median()), "win_rate": float((r > 0).mean())}


# ---------------------------------------------------------------------------
# Data fetching
# ---------------------------------------------------------------------------

def fetch_earnings(tickers: list[str], start: str, end: str) -> pd.DataFrame:
    """Same as v1: one row per event with a real EPS surprise."""
    rows = []
    dropped_no_surprise = 0
    dropped_out_of_range = 0
    dropped_tiny_estimate = 0
    for sym in tickers:
        try:
            table = yf.Ticker(sym).get_earnings_dates(limit=40)
        except Exception as exc:
            print(f"  warning: {sym} earnings fetch failed ({exc}), skipped",
                  file=sys.stderr)
            continue
        if table is None or table.empty:
            continue
        for ts, row in table.iterrows():
            try:
                earn_date = pd.Timestamp(ts).tz_convert("America/New_York").date()
            except Exception:
                earn_date = pd.Timestamp(ts).date()
            if earn_date < date.fromisoformat(start) or earn_date > date.fromisoformat(end):
                dropped_out_of_range += 1
                continue
            surprise = row.get("Surprise(%)")
            reported = row.get("Reported EPS")
            estimate = row.get("EPS Estimate")
            if pd.isna(surprise) or pd.isna(reported) or pd.isna(estimate):
                dropped_no_surprise += 1
                continue
            if abs(float(estimate)) < 0.50:
                dropped_tiny_estimate += 1
                continue
            rows.append({
                "ticker": sym,
                "earnings_date": earn_date,
                "eps_estimate": float(estimate),
                "eps_reported": float(reported),
                "surprise_pct_raw": float(surprise),
                "surprise_pct": float(np.clip(surprise, *EPS_CLIP)),
            })
    events = pd.DataFrame(rows)
    print(f"  earnings events with a real EPS surprise: {len(events)}")
    print(f"  dropped (no reported EPS / no estimate): {dropped_no_surprise}")
    print(f"  dropped (|EPS estimate| < $0.50): {dropped_tiny_estimate}")
    print(f"  dropped (outside {start} to {end}): {dropped_out_of_range}")
    return events


def fetch_revenue_estimates_attempt(tickers: list[str]) -> dict:
    """
    Attempt the true revenue surprise, and document the failure
    honestly. yfinance has no historical revenue-estimate series.
    Ticker.info['revenueEstimate'] is the current quarter only (and
    None for these tickers when probed). We check a few tickers and
    record the result; the backtest does NOT use this.
    Returns {"tickers_checked": n, "with_revenue_estimate": n,
    "note": ...}. Coverage of true revenue surprise is 0 by
    construction: there is no historical series to join to.
    """
    checked = 0
    with_est = 0
    for sym in tickers[:5]:
        try:
            info = yf.Ticker(sym).info
            checked += 1
            if info.get("revenueEstimate") is not None:
                with_est += 1
        except Exception:
            checked += 1
    return {
        "tickers_checked": checked,
        "with_revenue_estimate": with_est,
        "true_revenue_surprise_events": 0,
        "note": ("yfinance provides no historical consensus revenue "
                 "estimates (get_earnings_dates is EPS-only; "
                 "info['revenueEstimate'] is current-quarter only and "
                 "None on probe). True revenue surprise is therefore "
                 "unavailable, not estimated. Revenue YoY growth and "
                 "acceleration are used instead, and labelled as such."),
    }


def _edgar_get_json(url: str) -> dict:
    """GET JSON from SEC, handling gzip. SEC needs a named User-Agent."""
    req = urllib.request.Request(url, headers=EDGAR_HEADERS)
    with urllib.request.urlopen(req, timeout=60) as r:
        raw = r.read()
        if r.headers.get("Content-Encoding") == "gzip":
            raw = gzip.decompress(raw)
        return json.loads(raw)


def _edgar_ticker_to_cik() -> dict[str, str]:
    """Ticker -> 10-digit CIK, from SEC's own list. Cached locally."""
    path = EDGAR_CACHE / "company_tickers.json"
    if path.exists():
        try:
            return json.loads(path.read_text())
        except Exception:
            pass
    data = _edgar_get_json("https://www.sec.gov/files/company_tickers.json")
    mapping = {v["ticker"]: str(v["cik_str"]).zfill(10) for v in data.values()}
    path.write_text(json.dumps(mapping))
    return mapping


def _edgar_quarterly_revenue(ticker: str) -> pd.Series | None:
    """
    Standalone quarterly revenue from SEC EDGAR Company Facts.

    How it works (see probe notes in README): for each quarter-end
    date, the 10-Q reports both the standalone quarter and the
    year-to-date total; the standalone value is the smaller one.
    Q4 is derived as FY total minus Q3 YTD. Values come from the
    EARLIEST filing reporting that quarter, so later restatements
    do not leak into the past. Returns a Series indexed by
    quarter-end date, or None if EDGAR has nothing usable.
    Tags tried in order: Revenues,
    RevenueFromContractWithCustomerExcludingAssessedTax, SalesRevenueNet.
    """
    cache_path = EDGAR_CACHE / f"edgar_{ticker}.json"
    if cache_path.exists():
        try:
            facts = json.loads(cache_path.read_text())
        except Exception:
            facts = None
    else:
        facts = None
    if facts is None:
        try:
            cik = _edgar_ticker_to_cik().get(ticker)
            if not cik:
                return None
            time.sleep(EDGAR_SLEEP)
            facts = _edgar_get_json(
                f"https://data.sec.gov/api/xbrl/companyfacts/CIK{cik}.json")
            cache_path.write_text(json.dumps(facts))
        except Exception as exc:
            print(f"  warning: {ticker} EDGAR fetch failed ({exc})",
                  file=sys.stderr)
            return None
    us_gaap = facts.get("facts", {}).get("us-gaap", {})
    # Companies switch revenue tags over time (MSFT's 'Revenues'
    # stops in 2010, JPM's in 2014; banks report
    # 'RevenuesNetOfInterestExpense' instead). Tags are therefore
    # merged per quarter-end, but ONLY when the tags agree where
    # they overlap (median relative difference < 2%): 'Revenues'
    # and 'RevenueFromContract...' both measure total revenue for
    # most companies, so they agree, while a bank's gross 'Revenues'
    # and net-of-interest 'RevenuesNetOfInterestExpense' do not,
    # and must never be mixed in one series. The base tag is the
    # one with the most quarter-end dates; other tags only fill
    # gaps where they agree.
    tag_priority = ("Revenues",
                    "RevenueFromContractWithCustomerExcludingAssessedTax",
                    "SalesRevenueNet",
                    "RevenuesNetOfInterestExpense")
    per_tag = {}
    for tag in tag_priority:
        units = us_gaap.get(tag, {}).get("units", {})
        usd = units.get("USD", [])
        if not usd:
            continue
        by_end = {}
        for e in usd:
            try:
                end = date.fromisoformat(e["end"])
            except Exception:
                continue
            if e.get("fp") not in ("Q1", "Q2", "Q3", "Q4", "FY"):
                continue
            by_end.setdefault(end, []).append(e)
        if not by_end:
            continue
        standalone = {}
        ytd = {}
        fy_total = {}
        for end, es in by_end.items():
            first_filed = min(e.get("filed", "9999") for e in es)
            first = [e for e in es if e.get("filed", "9999") == first_filed]
            fps = {e.get("fp") for e in first}
            vals = [float(e["val"]) for e in first if e.get("val") is not None]
            if not vals:
                continue
            if "FY" in fps:
                fy_total[end] = max(vals)
            else:
                standalone[end] = min(vals)
                ytd[end] = max(vals)
        # Q4 = FY total - Q3 YTD (Q3 end ~3 months before the FY end).
        for fy_end, total in fy_total.items():
            q3_candidates = [d for d in ytd if d < fy_end
                             and (fy_end - d).days <= 120]
            if not q3_candidates:
                continue
            q3_end = max(q3_candidates)
            q4 = total - ytd[q3_end]
            if q4 > 0:
                standalone.setdefault(fy_end, q4)
        if len(standalone) >= 5:
            per_tag[tag] = standalone
    if not per_tag:
        return None
    # Base = tag with the most quarter-ends; fill gaps from other
    # tags only where overlapping quarters agree within 2%.
    base_tag = max(per_tag, key=lambda t: len(per_tag[t]))
    merged = dict(per_tag[base_tag])
    for tag in tag_priority:
        if tag == base_tag or tag not in per_tag:
            continue
        overlap = [d for d in per_tag[tag] if d in merged]
        if overlap:
            diffs = [abs(per_tag[tag][d] - merged[d]) / abs(merged[d])
                     for d in overlap if merged[d]]
            import statistics
            if diffs and statistics.median(diffs) >= 0.02:
                continue  # different definition: do not mix
        for d, v in per_tag[tag].items():
            merged.setdefault(d, v)
    if len(merged) < 5:
        return None
    series = pd.Series(merged).sort_index()
    series.index = pd.to_datetime(series.index).date
    return series


def _yfinance_quarterly_revenue(ticker: str) -> pd.Series | None:
    """Fallback: yfinance quarterly income statement, Total Revenue.
    Only ~6 quarters of history, so YoY coverage will be thin.
    Kept only for tickers EDGAR misses."""
    try:
        q = yf.Ticker(ticker).quarterly_income_stmt
    except Exception:
        return None
    if q is None or q.empty or "Total Revenue" not in q.index:
        return None
    rev = q.loc["Total Revenue"].dropna()
    rev.index = pd.to_datetime(rev.index).date
    rev = rev.sort_index()
    return rev if len(rev) >= 5 else None


def fetch_quarterly_revenue(tickers: list[str]) -> dict[str, pd.Series]:
    """
    Reported quarterly Total Revenue per ticker, indexed by
    quarter-end date. Primary source SEC EDGAR Company Facts
    (long history); fallback yfinance quarterly income statement.
    A ticker with no usable revenue series is recorded as missing,
    never filled in with a guess. Also cross-checks the EDGAR
    series against yfinance where both exist and prints the match rate.
    """
    out: dict[str, pd.Series] = {}
    missing = []
    n_checked = 0
    n_match = 0
    for sym in tickers:
        series = _edgar_quarterly_revenue(sym)
        source = "EDGAR"
        if series is None:
            series = _yfinance_quarterly_revenue(sym)
            source = "yfinance"
        if series is None:
            missing.append(sym)
            continue
        out[sym] = series
        # Cross-check vs yfinance for recent quarters where both exist.
        try:
            yf_rev = _yfinance_quarterly_revenue(sym)
            if yf_rev is not None:
                common = series.index.intersection(yf_rev.index)
                for d in common:
                    n_checked += 1
                    a, b = float(series.loc[d]), float(yf_rev.loc[d])
                    if b and abs(a - b) / abs(b) < 0.02:
                        n_match += 1
        except Exception:
            pass
        print(f"  {sym}: {len(series)} quarters via {source}, "
              f"{series.index.min()} to {series.index.max()}")
    print(f"  tickers with usable quarterly revenue: {len(out)} / {len(tickers)}"
          + (f" (missing: {missing})" if missing else ""))
    if n_checked:
        print(f"  EDGAR vs yfinance cross-check: {n_match}/{n_checked} quarters "
              f"agree within 2%")
    return out


def fetch_prices(tickers: list[str], start: str, end: str) -> pd.DataFrame:
    """Adjusted daily closes, one column per ticker. Same as v1."""
    all_syms = list(dict.fromkeys(tickers + [BENCHMARK]))
    raw = yf.download(all_syms, start="2021-12-01", end=end,
                      auto_adjust=True, progress=False)
    if isinstance(raw.columns, pd.MultiIndex):
        closes = raw["Close"]
    else:
        closes = raw[["Close"]].rename(columns={"Close": all_syms[0]})
    closes = closes.dropna(how="all")
    closes.index = pd.to_datetime(closes.index).date
    print(f"  price history: {len(closes)} trading days, "
          f"{closes.index.min()} to {closes.index.max()}")
    return closes


# ---------------------------------------------------------------------------
# Building the event table
# ---------------------------------------------------------------------------

def attach_revenue(events: pd.DataFrame,
                   revenue: dict[str, pd.Series]) -> pd.DataFrame:
    """
    Match each earnings event to reported revenue.

    Quarter matched: the latest quarter-end on or before the earnings
    date, within 120 days. (Earnings usually land ~30 days after the
    quarter ends.) Revenue YoY = revenue[q] / revenue[q - 4 quarters]
    - 1, in percent. Revenue acceleration = YoY minus the median YoY
    of the prior 4 quarters, i.e. is growth speeding up or slowing
    down relative to its own recent trend?

    Both are winsorised; raw values are kept in the output CSV.
    Events with no matching revenue quarter are kept for the EPS
    signal but get NaN revenue signals, and are counted.
    """
    rev_yoy, rev_yoy_raw, rev_accel, rev_accel_raw = [], [], [], []
    n_no_rev = 0
    for row in events.itertuples(index=False):
        series = revenue.get(row.ticker)
        yoy = np.nan
        accel = np.nan
        if series is not None:
            # Latest quarter-end <= earnings date, within 120 days.
            past = [d for d in series.index if d <= row.earnings_date]
            if past:
                q_end = max(past)
                if (row.earnings_date - q_end).days <= 120:
                    pos = list(series.index).index(q_end)
                    if pos >= 4 and series.iloc[pos - 4] not in (0, None) \
                            and not pd.isna(series.iloc[pos - 4]):
                        yoy = float(series.iloc[pos] / series.iloc[pos - 4] - 1) * 100
                        # Prior 4 YoY values for the acceleration baseline.
                        prior_yoys = []
                        for k in range(1, 5):
                            j = pos - k
                            if j >= 4 and not pd.isna(series.iloc[j]) \
                                    and not pd.isna(series.iloc[j - 4]) \
                                    and series.iloc[j - 4] != 0:
                                prior_yoys.append(
                                    float(series.iloc[j] / series.iloc[j - 4] - 1) * 100)
                        if prior_yoys:
                            accel = float(yoy - np.median(prior_yoys))
        if pd.isna(yoy):
            n_no_rev += 1
        rev_yoy_raw.append(yoy)
        rev_yoy.append(float(np.clip(yoy, *REV_YOY_CLIP)) if not pd.isna(yoy) else np.nan)
        rev_accel_raw.append(accel)
        rev_accel.append(float(np.clip(accel, -30, 30)) if not pd.isna(accel) else np.nan)
    events = events.copy()
    events["rev_yoy_raw"] = rev_yoy_raw
    events["rev_yoy_pct"] = rev_yoy
    events["rev_accel_raw"] = rev_accel_raw
    events["rev_accel_pct"] = rev_accel
    print(f"  events with revenue YoY: {int(events['rev_yoy_pct'].notna().sum())} / "
          f"{len(events)} (missing: {n_no_rev})")
    return events


def build_events(events: pd.DataFrame, prices: pd.DataFrame) -> pd.DataFrame:
    """
    Entry = close of first trading day AFTER the earnings date
    (same no-lookahead rule as v1). Forward returns at 1/5/20/60
    trading days, net of 20 bps. Reaction = close before earnings
    -> entry close; it is what the market did on earnings day.
    """
    trading_days = list(prices.index)
    cost = COST_BPS / 10_000.0
    out = []
    dropped_no_price = 0
    for row in events.itertuples(index=False):
        earn_date = row.earnings_date
        entry_pos = None
        for i, d in enumerate(trading_days):
            if d > earn_date:
                entry_pos = i
                break
        if entry_pos is None:
            dropped_no_price += 1
            continue
        series = prices[row.ticker]
        if pd.isna(series.iloc[entry_pos]):
            dropped_no_price += 1
            continue
        entry_price = float(series.iloc[entry_pos])
        prior_pos = entry_pos - 1
        reaction = None
        if prior_pos >= 0 and not pd.isna(series.iloc[prior_pos]):
            reaction = float(series.iloc[entry_pos] / series.iloc[prior_pos] - 1)
        record = dict(row._asdict())
        record["entry_date"] = trading_days[entry_pos]
        record["entry_pos"] = entry_pos
        record["entry_price"] = entry_price
        record["reaction_1d"] = reaction
        record["in_sample"] = earn_date < date.fromisoformat(SPLIT_DATE)
        for h in HORIZONS:
            pos = entry_pos + h
            if pos < len(trading_days) and not pd.isna(series.iloc[pos]):
                record[f"ret_{h}d"] = float(series.iloc[pos] / entry_price - 1 - cost)
            else:
                record[f"ret_{h}d"] = np.nan
        out.append(record)
    print(f"  events with a usable entry price: {len(out)} "
          f"(dropped for missing prices: {dropped_no_price})")
    return pd.DataFrame(out)


def add_guidance_proxy(events: pd.DataFrame) -> tuple[pd.DataFrame, dict]:
    """
    Guidance proxy = residual from regressing the entry-day reaction
    on the EPS surprise, fitted on IN-SAMPLE events only.

    reaction = a + b * surprise_pct + residual

    The residual is the market's verdict on everything EPS does not
    explain: revenue, guidance, the call. It is a PROXY, labelled as
    such everywhere. Fit on in-sample only so the out-of-sample
    residuals are genuinely out-of-sample.

    Also returns the fit diagnostics, including how much of the
    reaction EPS alone explains (R-squared) and the correlation of
    the residual with revenue YoY, a check that the residual really
    picks up non-EPS news rather than noise.
    """
    events = events.copy()
    ins = events[events["in_sample"]].dropna(subset=["reaction_1d", "surprise_pct"])
    x = ins["surprise_pct"].to_numpy(dtype=float)
    y = ins["reaction_1d"].to_numpy(dtype=float)
    # OLS with intercept, no extra dependency.
    a_mat = np.vstack([np.ones_like(x), x]).T
    coef, *_ = np.linalg.lstsq(a_mat, y, rcond=None)
    intercept, slope = float(coef[0]), float(coef[1])
    # Predicted reaction = intercept + slope * surprise, for every event.
    y_hat = intercept + slope * events["surprise_pct"].to_numpy(dtype=float)
    events["guidance_proxy"] = events["reaction_1d"] - y_hat
    events["guidance_proxy_pct"] = events["guidance_proxy"] * 100
    y_pred_ins = intercept + slope * x
    ss_res = float(((y - y_pred_ins) ** 2).sum())
    ss_tot = float(((y - y.mean()) ** 2).sum())
    r2 = 1 - ss_res / ss_tot if ss_tot else float("nan")
    resid = events["guidance_proxy"].dropna()
    corr_resid_rev = float(
        events[["guidance_proxy", "rev_yoy_pct"]].corr().iloc[0, 1])
    corr_resid_eps = float(
        events[["guidance_proxy", "surprise_pct"]].corr().iloc[0, 1])
    diag = {
        "method": ("OLS reaction ~ EPS surprise, fitted in-sample only; "
                   "residual = guidance proxy (PROXY, not true guidance)"),
        "intercept": intercept, "slope": slope,
        "r_squared_in_sample": r2,
        "corr_guidance_proxy_vs_revenue_yoy": corr_resid_rev,
        "corr_guidance_proxy_vs_eps_surprise": corr_resid_eps,
        "n_events_with_proxy": int(resid.notna().sum()),
    }
    print(f"  guidance proxy fit (in-sample): reaction = {intercept:.4f} + "
          f"{slope:.4f} * surprise, R2 = {r2:.3f}")
    print(f"  corr(guidance proxy, revenue YoY) = {corr_resid_rev:.2f} "
          f"(if the proxy captures revenue/guidance news, this should be positive)")
    return events, diag


def add_combined_signal(events: pd.DataFrame) -> pd.DataFrame:
    """
    Combined signal = average of the in-sample z-scores of EPS
    surprise and revenue YoY growth. Z-scores use in-sample mean/std
    only, so out-of-sample scores are genuinely out-of-sample.
    Events missing revenue get NaN combined score and are excluded
    from the combined portfolio (counted in the summary).
    """
    events = events.copy()
    ins = events[events["in_sample"]]
    eps_mu, eps_sd = float(ins["surprise_pct"].mean()), float(ins["surprise_pct"].std())
    rev_mu, rev_sd = float(ins["rev_yoy_pct"].mean()), float(ins["rev_yoy_pct"].std())
    z_eps = (events["surprise_pct"] - eps_mu) / eps_sd
    z_rev = (events["rev_yoy_pct"] - rev_mu) / rev_sd
    events["combined_score"] = (z_eps + z_rev) / 2
    events["combined_score"] = events["combined_score"].where(
        events["rev_yoy_pct"].notna(), np.nan)
    return events


def assign_deciles(events: pd.DataFrame, signal: str) -> tuple[pd.DataFrame, list[float]]:
    """
    Decile cutoffs learned ONLY from in-sample values of `signal`,
    applied to every event. Events with NaN signal get no decile
    and are excluded from that signal's portfolio.
    """
    in_sample = events.loc[events["in_sample"], signal].dropna()
    if len(in_sample) < 20:
        # Too few scored events in-sample to learn deciles from.
        # Return the frame unchanged (no decile column); the caller
        # treats this signal as skipped and records it in the summary.
        return events, []
    cuts = list(np.quantile(in_sample, [i / N_DECILES for i in range(1, N_DECILES)]))
    events = events.copy()
    col = f"decile_{signal}"
    events[col] = np.nan
    mask = events[signal].notna()
    events.loc[mask, col] = np.digitize(events.loc[mask, signal], cuts) + 1
    events[col] = events[col].clip(1, N_DECILES)
    return events, cuts


# ---------------------------------------------------------------------------
# Long-short portfolio (generalised from v1: any decile column, any entry lag)
# ---------------------------------------------------------------------------

def daily_portfolio(events: pd.DataFrame, prices: pd.DataFrame,
                    decile_col: str, entry_lag: int = 0,
                    hold_days: int = HOLD_DAYS) -> pd.DataFrame:
    """
    Long top decile, short bottom decile, equal weight, hold 20 days.
    entry_lag = 0: enter at the event's entry close (v1 rule).
    entry_lag = 1: enter at the NEXT close after the entry close
    (used for the lagged, clean guidance-proxy test).
    Costs 10 bps on entry day, 10 bps on exit day, per position.
    Days with no active trades return 0 (cash), diluting Sharpe honestly.
    """
    trading_days = list(prices.index)
    day_index = {d: i for i, d in enumerate(trading_days)}
    cost_each_way = (COST_BPS / 2) / 10_000.0

    trades = []
    for row in events.itertuples(index=False):
        dec = getattr(row, decile_col)
        if pd.isna(dec):
            continue
        if dec == N_DECILES:
            side = 1
        elif dec == 1:
            side = -1
        else:
            continue
        entry_pos = day_index[row.entry_date] + entry_lag
        if entry_pos >= len(trading_days):
            continue
        exit_pos = min(entry_pos + hold_days, len(trading_days) - 1)
        trades.append((row.ticker, side, entry_pos, exit_pos))

    rows = []
    for i, day in enumerate(trading_days):
        active = [(t, s, e, x) for (t, s, e, x) in trades if e <= i <= x]
        if not active:
            rows.append({"date": day, "ls_return": 0.0, "long_return": 0.0,
                         "n_long": 0, "n_short": 0})
            continue
        longs = [a for a in active if a[1] == 1]

        def position_return(trade):
            ticker, side, entry, exit_ = trade
            if i == entry:
                return -cost_each_way
            series = prices[ticker]
            if pd.isna(series.iloc[i]) or pd.isna(series.iloc[i - 1]):
                return 0.0
            r = float(series.iloc[i] / series.iloc[i - 1] - 1)
            out = side * r
            if i == exit_:
                out -= cost_each_way
            return out

        ls_rets = [position_return(a) for a in active]
        long_rets = [position_return(a) for a in longs]
        rows.append({
            "date": day,
            "ls_return": float(np.mean(ls_rets)) if ls_rets else 0.0,
            "long_return": float(np.mean(long_rets)) if long_rets else 0.0,
            "n_long": len(longs),
            "n_short": len([a for a in active if a[1] == -1]),
        })
    return pd.DataFrame(rows).set_index("date")


def portfolio_stats(daily: pd.DataFrame, start: str | None = None,
                    end: str | None = None) -> dict:
    sub = daily.copy()
    if start:
        sub = sub[sub.index >= date.fromisoformat(start)]
    if end:
        sub = sub[sub.index < date.fromisoformat(end)]
    cum = (1 + sub["ls_return"]).cumprod()
    long_cum = (1 + sub["long_return"]).cumprod()
    return {
        "trading_days": int(len(sub)),
        "days_with_positions": int((sub["n_long"] + sub["n_short"] > 0).sum()),
        "ls_total_return": float(cum.iloc[-1] - 1) if len(cum) else None,
        "ls_sharpe": sharpe_ratio(sub["ls_return"]),
        "ls_max_drawdown": max_drawdown(cum),
        "long_only_total_return": float(long_cum.iloc[-1] - 1) if len(long_cum) else None,
        "long_only_sharpe": sharpe_ratio(sub["long_return"]),
        "long_only_max_drawdown": max_drawdown(long_cum),
    }


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

@dataclass
class Config:
    tickers: list[str]
    start: str
    end: str
    out: Path


# signal name -> (signal column, decile column, entry lag, label for reports)
SIGNALS = [
    ("surprise_pct", "decile_surprise_pct", 0, "A. EPS only (v1 baseline)"),
    ("rev_yoy_pct", "decile_rev_yoy_pct", 0, "B. Revenue YoY only"),
    ("combined_score", "decile_combined_score", 0, "C. Combined EPS + Revenue YoY"),
    ("guidance_proxy_pct", "decile_guidance_proxy_pct", 0,
     "D. Guidance proxy, entry at entry close (uses entry-day price)"),
    ("guidance_proxy_pct", "decile_guidance_proxy_pct", 1,
     "E. Guidance proxy, lagged entry +1 close (clean)"),
]


def run(cfg: Config) -> dict:
    print(f"Fetching earnings for {len(cfg.tickers)} tickers...")
    raw_events = fetch_earnings(cfg.tickers, cfg.start, cfg.end)
    if raw_events.empty:
        raise SystemExit("No earnings events with a surprise were found.")

    print("Attempting true revenue surprise (expected: unavailable)...")
    rev_est = fetch_revenue_estimates_attempt(cfg.tickers)
    print(f"  tickers checked: {rev_est['tickers_checked']}, "
          f"with a revenue estimate: {rev_est['with_revenue_estimate']}, "
          f"true revenue-surprise events: {rev_est['true_revenue_surprise_events']}")

    print("Fetching reported quarterly revenue...")
    revenue = fetch_quarterly_revenue(cfg.tickers)
    print("Fetching prices...")
    prices = fetch_prices(cfg.tickers, cfg.start, cfg.end)

    print("Building the event table (entry = next trading day close)...")
    events = attach_revenue(raw_events, revenue)
    events = build_events(events, prices)
    events, guidance_diag = add_guidance_proxy(events)
    events = add_combined_signal(events)

    # Deciles per signal, cutoffs learned in-sample only.
    cuts_by_signal: dict[str, list[float]] = {}
    skipped_signals: list[str] = []
    for signal, dec_col, _lag, _label in SIGNALS:
        # Guidance shares one decile column for D and E; assign once.
        if dec_col in cuts_by_signal:
            continue
        events, cuts = assign_deciles(events, signal)
        if not cuts:
            skipped_signals.append(_label)
            continue
        cuts_by_signal[dec_col] = [float(c) for c in cuts]
    if skipped_signals:
        print(f"  skipped signals (too few scored in-sample events): "
              f"{skipped_signals}")

    # Signal check: correlation of each signal with the next-day
    # reaction and with the 20-day forward return.
    corr_table: dict[str, dict] = {}
    for signal, _dec, _lag, label in dict.fromkeys(
            [(s, d, l, lab) for s, d, l, lab in SIGNALS]):
        sub = events.dropna(subset=[signal])
        corr_table[label] = {
            "n": int(len(sub)),
            "corr_vs_reaction_1d": float(sub[[signal, "reaction_1d"]].corr().iloc[0, 1])
            if len(sub) > 3 else None,
            "corr_vs_ret_20d": float(sub[[signal, "ret_20d"]].corr().iloc[0, 1])
            if len(sub) > 3 else None,
        }

    # Decile spreads and daily portfolios, per signal.
    spread: dict[str, dict] = {}
    portfolios: dict[str, dict] = {}
    daily_by_signal: dict[str, pd.DataFrame] = {}
    for signal, dec_col, lag, label in SIGNALS:
        key = label.split(".")[0].strip()  # "A", "B", ...
        if dec_col not in events.columns:
            continue  # skipped signal, recorded in skipped_signals
        # Event-level spread, top minus bottom decile.
        sp: dict = {}
        for period, plabel in [(True, "in_sample"), (False, "out_of_sample")]:
            sub = events[events["in_sample"] == period]
            top = sub[sub[dec_col] == N_DECILES]
            bot = sub[sub[dec_col] == 1]
            sp[plabel] = {}
            for h in HORIZONS:
                sp[plabel][f"top_decile_ret_{h}d"] = describe_returns(top[f"ret_{h}d"])
                sp[plabel][f"bottom_decile_ret_{h}d"] = describe_returns(bot[f"ret_{h}d"])
                t, b = top[f"ret_{h}d"].dropna(), bot[f"ret_{h}d"].dropna()
                sp[plabel][f"ls_spread_ret_{h}d"] = (
                    float(t.mean() - b.mean()) if len(t) and len(b) else None)
        spread[key] = {"label": label, "spread": sp,
                       "n_events_scored": int(events[signal].notna().sum())}

        print(f"Building daily portfolio: {label}...")
        daily = daily_portfolio(events, prices, dec_col, entry_lag=lag)
        daily_by_signal[key] = daily
        portfolios[key] = {
            "label": label,
            "full": portfolio_stats(daily),
            "in_sample": portfolio_stats(daily, end=SPLIT_DATE),
            "out_of_sample": portfolio_stats(daily, start=SPLIT_DATE),
        }

    spy = prices[BENCHMARK].dropna()
    spy_total = float(spy.iloc[-1] / spy.iloc[0] - 1)
    corr_eps = float(events[["surprise_pct", "reaction_1d"]].corr().iloc[0, 1])

    summary = {
        "universe": cfg.tickers,
        "benchmark": BENCHMARK,
        "start": cfg.start, "end": cfg.end,
        "split_date": SPLIT_DATE,
        "hold_days": HOLD_DAYS, "cost_bps_round_trip": COST_BPS,
        "horizons_trading_days": HORIZONS,
        "n_events_with_eps_surprise": int(len(events)),
        "n_events_in_sample": int(events["in_sample"].sum()),
        "n_events_out_of_sample": int((~events["in_sample"]).sum()),
        "n_events_with_revenue_yoy": int(events["rev_yoy_pct"].notna().sum()),
        "n_events_with_combined_score": int(events["combined_score"].notna().sum()),
        "n_events_with_guidance_proxy": int(events["guidance_proxy"].notna().sum()),
        "true_revenue_surprise": rev_est,
        "skipped_signals": skipped_signals,
        "mean_eps_surprise_pct": float(events["surprise_pct"].mean()),
        "mean_revenue_yoy_pct": float(events["rev_yoy_pct"].mean()),
        "median_revenue_yoy_pct": float(events["rev_yoy_pct"].median()),
        "corr_eps_surprise_vs_next_day_reaction": corr_eps,
        "guidance_proxy_fit": guidance_diag,
        "signal_correlations": corr_table,
        "decile_cutoffs_in_sample": cuts_by_signal,
        "long_short_spread_event_level": spread,
        "daily_portfolios": portfolios,
        "benchmark_spy_buy_and_hold_total_return": spy_total,
        "data_source": ("yfinance (free): get_earnings_dates (EPS only) + "
                        "SEC EDGAR Company Facts quarterly revenue + daily prices"),
        "signals": {
            "A": "EPS surprise only (v1 baseline)",
            "B": "Revenue YoY growth only (reported revenue, NOT vs consensus)",
            "C": "Combined: mean of in-sample z-scores, EPS surprise + revenue YoY",
            "D": "Guidance PROXY (residual reaction after EPS), entry at entry close",
            "E": "Guidance PROXY, lagged entry at entry+1 close (clean)",
        },
        "entry_rule": ("close of first trading day after earnings date "
                       "(no lookahead); signal E enters one close later"),
    }

    # --- Save everything ---
    cfg.out.mkdir(parents=True, exist_ok=True)
    events.sort_values(["earnings_date", "ticker"]).to_csv(
        cfg.out / "events.csv", index=False)
    for key, daily in daily_by_signal.items():
        daily.to_csv(cfg.out / f"daily_{key}.csv")
    # Decile table per signal.
    dec_rows = []
    for signal, dec_col, _lag, label in SIGNALS:
        if dec_col not in events.columns:
            continue
        for (decile, in_sample), group in events.groupby([dec_col, "in_sample"]):
            if pd.isna(decile):
                continue
            row = {"signal": label, "decile": int(decile),
                   "period": "in-sample" if in_sample else "out-of-sample",
                   "n_events": int(len(group))}
            for h in HORIZONS:
                row[f"mean_ret_{h}d"] = describe_returns(group[f"ret_{h}d"])["mean"]
                row[f"n_ret_{h}d"] = int(group[f"ret_{h}d"].notna().sum())
            dec_rows.append(row)
    pd.DataFrame(dec_rows).to_csv(cfg.out / "deciles.csv", index=False)
    (cfg.out / "summary.json").write_text(json.dumps(summary, indent=2))
    (cfg.out / "results.md").write_text(render_results_md(summary))
    return summary


def render_results_md(summary: dict) -> str:
    lines = ["# Earnings Drift v2: EPS + Revenue + Guidance, results",
             "",
             f"Events with a real EPS surprise: {summary['n_events_with_eps_surprise']} "
             f"({summary['n_events_in_sample']} in-sample, "
             f"{summary['n_events_out_of_sample']} out-of-sample)",
             f"Events with revenue YoY: {summary['n_events_with_revenue_yoy']}. "
             f"True revenue-surprise events: "
             f"{summary['true_revenue_surprise']['true_revenue_surprise_events']} "
             f"(historical consensus revenue estimates are not available free; "
             f"see README).",
             f"Entry: close of first trading day after earnings, except signal E "
             f"(one close later). Cost: {summary['cost_bps_round_trip']} bps. "
             f"Hold: {summary['hold_days']} trading days.",
             "",
             "## Guidance proxy fit (in-sample OLS, reaction ~ EPS surprise)",
             "",
             f"- R-squared: {summary['guidance_proxy_fit']['r_squared_in_sample']:.3f} "
             f"(EPS alone explains this much of the earnings-day move)",
             f"- Corr(guidance proxy, revenue YoY): "
             f"{summary['guidance_proxy_fit']['corr_guidance_proxy_vs_revenue_yoy']:.2f}",
             "",
             "## Signal correlations (full sample)",
             "",
             "| Signal | n | Corr vs reaction | Corr vs 20d return |",
             "|---|---|---|---|"]
    for label, c in summary["signal_correlations"].items():
        lines.append(f"| {label} | {c['n']} | {c['corr_vs_reaction_1d']:.2f} | "
                     f"{c['corr_vs_ret_20d']:.2f} |")
    lines += ["",
              "## Daily long-short portfolio, per signal (20-day hold)",
              "",
              "| Signal | Period | Total return | Sharpe | Max drawdown |",
              "|---|---|---|---|---|"]
    for key, p in summary["daily_portfolios"].items():
        for period, title in [("full", "Full"), ("in_sample", "In-sample"),
                              ("out_of_sample", "Out-of-sample")]:
            s = p[period]
            lines.append(f"| {key}. {p['label']} | {title} | "
                         f"{s['ls_total_return'] * 100:.2f}% | {s['ls_sharpe']:.2f} | "
                         f"{s['ls_max_drawdown'] * 100:.2f}% |")
    lines += ["",
              "## Long-short spread, event level (top decile minus bottom decile)",
              ""]
    for key, entry in summary["long_short_spread_event_level"].items():
        lines.append(f"### {key}. {entry['label']}")
        for period, title in [("in_sample", "In-sample"),
                              ("out_of_sample", "Out-of-sample")]:
            parts = []
            for h in summary["horizons_trading_days"]:
                v = entry["spread"][period][f"ls_spread_ret_{h}d"]
                parts.append(f"{h}d {v * 100:+.2f}%" if v is not None else f"{h}d n/a")
            lines.append(f"- {title}: " + ", ".join(parts))
        lines.append("")
    lines += [f"Benchmark, SPY buy-and-hold, same period: "
              f"{summary['benchmark_spy_buy_and_hold_total_return'] * 100:.2f}%",
              "",
              "Caveat: signals D and E are proxies, not true guidance. "
              "Signal D trades on the entry-day price itself. See README.md."]
    return "\n".join(lines)


def print_summary(summary: dict) -> None:
    print("\n" + "=" * 68)
    print("EARNINGS DRIFT v2: EPS + REVENUE + GUIDANCE, HEADLINE RESULTS")
    print("=" * 68)
    print(f"Events: {summary['n_events_with_eps_surprise']} EPS, "
          f"{summary['n_events_with_revenue_yoy']} with revenue YoY, "
          f"{summary['true_revenue_surprise']['true_revenue_surprise_events']} "
          f"with a true revenue surprise (unavailable free)")
    print(f"Guidance proxy fit R2 (in-sample): "
          f"{summary['guidance_proxy_fit']['r_squared_in_sample']:.3f}, "
          f"corr(proxy, revenue YoY): "
          f"{summary['guidance_proxy_fit']['corr_guidance_proxy_vs_revenue_yoy']:.2f}")
    for key, p in summary["daily_portfolios"].items():
        f = p["full"]
        o = p["out_of_sample"]
        print(f"{key}. {p['label']}: full total {f['ls_total_return'] * 100:+.2f}%, "
              f"Sharpe {f['ls_sharpe']:.2f}, DD {f['ls_max_drawdown'] * 100:.2f}% | "
              f"OOS total {o['ls_total_return'] * 100:+.2f}%, "
              f"Sharpe {o['ls_sharpe']:.2f}")
    print(f"SPY buy-and-hold, same period: "
          f"{summary['benchmark_spy_buy_and_hold_total_return'] * 100:+.2f}%")
    print("Files saved: events.csv, deciles.csv, daily_A-E.csv, summary.json, results.md")
    print("=" * 68)


def main() -> None:
    parser = argparse.ArgumentParser(
        description="PEAD backtest v2: EPS + revenue + guidance proxy")
    parser.add_argument("--quick", action="store_true",
                        help="10 tickers only, for a fast test run")
    parser.add_argument("--tickers", default=None,
                        help="comma-separated tickers to override the default universe")
    parser.add_argument("--start", default=START)
    parser.add_argument("--end", default=END)
    parser.add_argument("--out", default="results",
                        help="output folder")
    args = parser.parse_args()

    if args.tickers:
        tickers = [t.strip().upper() for t in args.tickers.split(",") if t.strip()]
    elif args.quick:
        tickers = QUICK_TICKERS
    else:
        tickers = TICKERS

    summary = run(Config(tickers=tickers, start=args.start,
                         end=args.end, out=Path(args.out)))
    print_summary(summary)


if __name__ == "__main__":
    main()
