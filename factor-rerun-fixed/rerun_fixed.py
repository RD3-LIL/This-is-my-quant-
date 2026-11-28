#!/usr/bin/env python3
"""rerun_fixed.py - re-run factor backtests v1 and v2 on the FIXED EDGAR data.

What this does, and what it deliberately does NOT do:
- Uses the original, untouched backtest code (factor-backtester/backtest.py
  and factor-backtester-v2/backtest_v2.py). Scoring, universe, rebalance,
  costs (10 bps), and windows are unchanged. Only the fundamentals
  extraction is swapped: the old factors.extract_annual_facts is
  replaced by data-quality/factors_fixed.extract_annual_facts_fixed,
  with each ticker's calibrated revenue tiebreak from
  data-quality/revenue_tag_map.json.
- Original results are NOT overwritten: v1 output goes to
  results_v1/, v2 output to results_v2/ in this folder.
- No network: EDGAR blobs come from the on-disk caches, with the
  corrected XOM blob (CIK 34088) in data-quality/cache/ taking
  precedence over the wrong subsidiary blob in the v1/v2 caches.
  Prices come from the cached prices.csv files. FF5 factors come
  from the cached ff5.csv. The yfinance fundamentals fallback is
  replaced by a stub that raises if ever called (the audit proved
  every ticker has >= 8 fixed rows, so it should never fire; if it
  did, failing loudly beats silently fetching different data).
- Window is pinned to the originals: end 2026-10-31, so both reruns
  cover the same 115 months (Apr 2017 - Oct 2026) as the published
  numbers, even though the price cache now runs to 2026-11-27.

One plumbing detail: backtest.py calls extract_annual_facts(facts)
with no ticker argument, so the patched fetch_companyfacts stashes
the current ticker in a module-level variable that the patched
extractor reads. run() calls fetch then extract back-to-back for
each ticker, in a single thread, so this is deterministic.

Usage:
    ~/workspace/quant-lab/pairs-scanner/.venv/bin/python rerun_fixed.py [--v1-only | --v2-only]
"""

import argparse
import json
import sys
from pathlib import Path

HERE = Path(__file__).parent
QL = HERE.parent

sys.path.insert(0, str(QL / "factor-backtester"))
sys.path.insert(0, str(QL / "factor-backtester-v2"))
sys.path.insert(0, str(QL / "data-quality"))

from factors_fixed import extract_annual_facts_fixed as extract_new  # noqa: E402

TAG_MAP = json.loads((QL / "data-quality" / "revenue_tag_map.json").read_text())

# Blob precedence, identical to data-quality/audit_edgar.py:
# corrected override first (XOM), then the v2 cache, then the v1 cache.
BLOB_DIRS = [
    QL / "data-quality" / "cache",
    QL / "factor-backtester-v2" / "data" / "cache",
    QL / "factor-backtester" / "data" / "cache",
]
BLOB_CACHE = {}


def load_blob(ticker):
    if ticker in BLOB_CACHE:
        return BLOB_CACHE[ticker]
    for d in BLOB_DIRS:
        p = d / f"edgar_{ticker}.json"
        if p.exists():
            blob = json.loads(p.read_text())
            BLOB_CACHE[ticker] = blob
            return blob
    raise FileNotFoundError(f"no cached EDGAR blob for {ticker}")


def tiebreak_for(ticker):
    entry = TAG_MAP.get(ticker) or {}
    return entry.get("per_year_winner") or {}, entry.get("tag_rank") or {}


CURRENT = {"ticker": None}


def make_fetch():
    def fetch_companyfacts(ticker, fresh=False):
        assert not fresh, "rerun is offline-only; fresh fetch refused"
        CURRENT["ticker"] = ticker
        return load_blob(ticker)
    return fetch_companyfacts


def extract_fixed(facts):
    ticker = CURRENT["ticker"]
    assert ticker is not None, "extract called before any fetch"
    tb, tr = tiebreak_for(ticker)
    return extract_new(facts, tb, tr)


def no_fallback(ticker):
    raise AssertionError(
        f"yfinance fundamentals fallback triggered for {ticker}; "
        "fixed EDGAR rows should exist for every ticker (audit proved >= 8). "
        "Refusing to silently substitute different data.")


class Args:
    def __init__(self, **kw):
        self.tickers = kw.get("tickers")
        self.start = kw.get("start", "2016-01-01")
        self.end = kw.get("end", "2026-10-31")
        self.top_n = kw.get("top_n", 20)
        self.cost_bps = kw.get("cost_bps", 10)
        self.fresh = False


def run_v1():
    import backtest
    backtest.fetch_companyfacts = make_fetch()
    backtest.extract_annual_facts = extract_fixed
    backtest.yfinance_fundamentals_fallback = no_fallback
    backtest.RESULTS = HERE / "results_v1"
    backtest.RESULTS.mkdir(exist_ok=True)
    print("=" * 70)
    print("RERUN v1 (32 names, five-factor) on FIXED EDGAR data")
    print("=" * 70)
    summary = backtest.run(Args())
    (HERE / "results_v1" / "rerun_notes.json").write_text(json.dumps({
        "extractor": "data-quality/factors_fixed.py extract_annual_facts_fixed",
        "tiebreak": "data-quality/revenue_tag_map.json (per-ticker)",
        "blob_precedence": [str(d) for d in BLOB_DIRS],
        "end_pinned": "2026-10-31 (same 115 months as original)",
        "scoring_universe_costs": "unchanged from original backtest.py",
    }, indent=2))
    return summary


def run_v2():
    import backtest_v2
    backtest_v2.fetch_companyfacts = make_fetch()
    backtest_v2.extract_annual_facts = extract_fixed
    backtest_v2.yfinance_fundamentals_fallback = no_fallback
    backtest_v2.RESULTS = HERE / "results_v2"
    backtest_v2.RESULTS.mkdir(exist_ok=True)
    print("=" * 70)
    print("RERUN v2 (72 names, sector-neutral + six-factor) on FIXED EDGAR data")
    print("=" * 70)
    summary = backtest_v2.run(Args())
    (HERE / "results_v2" / "rerun_notes.json").write_text(json.dumps({
        "extractor": "data-quality/factors_fixed.py extract_annual_facts_fixed",
        "tiebreak": "data-quality/revenue_tag_map.json (per-ticker)",
        "blob_precedence": [str(d) for d in BLOB_DIRS],
        "end_pinned": "2026-10-31 (same 115 months as original)",
        "scoring_universe_costs": "unchanged from original backtest_v2.py",
    }, indent=2))
    return summary


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--v1-only", action="store_true")
    ap.add_argument("--v2-only", action="store_true")
    args = ap.parse_args()
    if args.v1_only:
        run_v1()
    elif args.v2_only:
        run_v2()
    else:
        run_v1()
        run_v2()
    print("\nRERUN COMPLETE. Original results/ folders untouched.")
