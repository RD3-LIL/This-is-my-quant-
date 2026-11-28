#!/usr/bin/env python3
"""audit_edgar.py - EDGAR point-in-time audit for Quant Lab.

Compares the OLD extractor (factor-backtester/factors.py) with the
FIXED extractor (factors_fixed.py in this folder) on the cached
EDGAR blobs for every ticker in the v1 and v2 universes, and writes
coverage.csv plus a printed PASS/FAIL report.

What it checks, per ticker:
- Did the blob yield any rows at all? (XOM's old blob yields 0:
  SEC maps XOM to a holding subsidiary, CIK 2115436.)
- How many fiscal years, and what end-date range, under each
  extractor? (The old extractor's ``fy`` labels are filing years,
  not value years; the fixed one uses the period-end year.)
- Missing rate per field (revenue, net income, assets,
  liabilities, ebit, ocf, shares) under each extractor.
- Suspect drops: revenue or net income falling to under 50% of
  the prior year. A large cap's annual revenue does not halve in
  a year without a spin-off; under the old extractor these are
  quarterly values picked by accident. After the fix, every
  remaining drop must be in EXPLAINED_REVENUE_DROPS below
  (NUE and STLD 2009: the Great Financial Crisis steel collapse,
  verified against the known totals). Any other drop fails.
- Revenue conflicts: end dates where two tags disagree by more
  than 5%. Counted and listed; the chosen value follows
  earliest-filed, then the calibrated per-ticker tag
  (revenue_tag_map.json), then tag priority.
- Tag switches: how many distinct tags supplied revenue across
  the years (filers switch tags; the old code mixed them).
- Filing lag: (filed - end) in days per row. Median, max, any
  negative lags, any rows with no filed date at all.
- Liabilities validation: where both the "Liabilities" tag and
  Assets-minus-StockholdersEquity exist for the same end date,
  do they agree within 1%? If they do, the Assets-SE fallback
  used for the nine tag-less tickers is trustworthy.

Thresholds (also enforced by test_data_quality.py):
- every ticker: >= 8 fixed rows
- overall missing: revenue <= 5%, net income <= 2%,
  liabilities <= 10%, shares <= 20% of fixed rows
- assets missing <= 2% for fiscal years 2010 and later. The
  overall assets rate is higher because the fix recovers
  comparative income years from 2007-2008 whose 10-Ks carry no
  balance sheet for those years (51 of 67 missing-assets rows);
  that gap is real and reported, not hidden, but it is not a
  defect in recent data.
- unexplained suspect revenue drops == 0, negative lags == 0,
  missing filed == 0

Usage:
    cd ~/workspace/quant-lab/data-quality
    python3 audit_edgar.py              # uses cached blobs, no network
    python3 audit_edgar.py --out DIR    # write coverage.csv elsewhere

Exit code is 0 when every threshold passes, 1 otherwise. No
network is used: XOM's corrected blob (CIK 34088) is read from
cache/edgar_XOM.json in this folder, fetched once by hand (see
README.md). If that file is absent, XOM is reported as a failure
with the reason, not silently skipped.
"""

import argparse
import csv
import json
import statistics
import sys
from pathlib import Path

HERE = Path(__file__).parent
QL = HERE.parent
sys.path.insert(0, str(QL / "factor-backtester"))
sys.path.insert(0, str(HERE))

from factors import extract_annual_facts as extract_old  # noqa: E402
from factors_fixed import (  # noqa: E402
    FIELD_TAGS, _pick_annual, extract_annual_facts_fixed as extract_new,
    ticker_to_cik_fixed,
)

FIELDS = ["revenue", "net_income", "assets", "liabilities", "ebit",
          "ocf", "shares"]

# Thresholds, see module docstring.
MIN_ROWS_PER_TICKER = 8
MAX_MISSING = {"revenue": 0.05, "net_income": 0.02,
               "liabilities": 0.10, "shares": 0.20}
# Assets are thresholded on fiscal years 2010+ only (see docstring).
MAX_MISSING_ASSETS_2010_PLUS = 0.02

# Suspect revenue drops that are real, not contamination. NUE and
# STLD 2009 are the Great Financial Crisis steel collapse,
# verified against the known totals (Nucor 2008 $23.7B -> 2009
# $11.2B; Steel Dynamics 2008 $8.1B -> 2009 $4.0B). EQT 2023 is
# the natural-gas price collapse after the 2022 spike (yfinance
# Total Revenue: 2022 $12.14B -> 2023 $5.07B; the fixed extractor
# agrees: $12.11B -> $5.04B). The audit fails on any drop outside
# this set.
EXPLAINED_REVENUE_DROPS = {("NUE", 2009), ("STLD", 2009), ("EQT", 2023)}

# Per-ticker revenue tag calibration (calibrate_revenue_tags.py,
# learned from yfinance Total Revenue). Absent -> the extractor
# falls back to tag priority order and the audit still runs.
_TAG_MAP_PATH = HERE / "revenue_tag_map.json"
TAG_MAP = {}
if _TAG_MAP_PATH.exists():
    try:
        TAG_MAP = json.loads(_TAG_MAP_PATH.read_text())
    except Exception:
        TAG_MAP = {}


def revenue_tiebreak(ticker):
    """{end_date: preferred_tag} for one ticker, or {} if unmapped."""
    entry = TAG_MAP.get(ticker) or {}
    return entry.get("per_year_winner") or {}


def revenue_tag_rank(ticker):
    """{tag: rank} for one ticker (0 is best), or {} if unmapped."""
    entry = TAG_MAP.get(ticker) or {}
    return entry.get("tag_rank") or {}


def extract_new_for(ticker, blob):
    """Fixed extraction with this ticker's calibrated tiebreak."""
    return extract_new(blob, revenue_tiebreak(ticker),
                       revenue_tag_rank(ticker))


def load_universe():
    """All tickers in v1 + v2, with sectors where v2 has them."""
    tickers = {}
    v1 = (QL / "factor-backtester" / "universe.txt").read_text().splitlines()
    for line in v1:
        line = line.strip()
        if line and not line.startswith("#"):
            tickers[line.upper()] = ""
    v2 = (QL / "factor-backtester-v2" / "universe_v2.txt").read_text().splitlines()
    for line in v2:
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        parts = [p.strip() for p in line.split(",")]
        tickers[parts[0].upper()] = parts[1] if len(parts) > 1 else ""
    return tickers


def load_blob(ticker):
    """Cached EDGAR blob for a ticker, or (None, reason).

    v2 cache first (72 tickers), v1 cache second. XOM is special:
    both caches hold the wrong subsidiary blob, so the corrected
    CIK-34088 blob saved in this folder's cache/ wins.
    """
    override = HERE / "cache" / f"edgar_{ticker}.json"
    if override.exists():
        return json.loads(override.read_text()), "corrected-blob"
    for cache in (QL / "factor-backtester-v2" / "data" / "cache",
                  QL / "factor-backtester" / "data" / "cache"):
        path = cache / f"edgar_{ticker}.json"
        if path.exists():
            return json.loads(path.read_text()), "cache"
    return None, "no cached blob"


def suspect_drops(rows, field):
    """Consecutive-year drops to under 50% of the prior year.

    Returns a list of (fy_prev, val_prev, fy_cur, val_cur). Annual
    revenue / net income for a large cap does not halve without a
    spin-off or a catastrophe; under the old extractor these are
    quarterly values picked by accident.
    """
    out = []
    vals = [(r["fy"], r.get(field)) for r in rows if r.get("fy") is not None]
    for (fy1, v1), (fy2, v2) in zip(vals, vals[1:]):
        if v1 and v2 and v1 > 0 and v2 < 0.5 * v1:
            out.append((fy1, v1, fy2, v2))
    return out


def missing_rates(rows):
    n = len(rows)
    if not n:
        return {f: None for f in FIELDS}
    return {f: sum(1 for r in rows if r.get(f) is None) / n for f in FIELDS}


def audit_ticker(ticker):
    """Audit one ticker. Returns a dict for coverage.csv."""
    blob, blob_source = load_blob(ticker)
    rec = {"ticker": ticker, "blob_source": blob_source,
           "entity": "", "cik": "", "blob_kb": 0}
    if blob is None:
        rec["error"] = blob_source
        return rec
    rec["entity"] = blob.get("entityName", "")
    rec["cik"] = str(blob.get("cik", ""))
    rec["blob_kb"] = round(len(json.dumps(blob)) / 1024)
    old_rows = extract_old(blob)
    new_rows = extract_new_for(ticker, blob)
    rec["rows_old"] = len(old_rows)
    rec["rows_new"] = len(new_rows)
    rec["fy_range_new"] = (f"{new_rows[0]['fy']}-{new_rows[-1]['fy']}"
                           if new_rows else "")
    # Missing rates, old vs new.
    old_miss = missing_rates(old_rows)
    new_miss = missing_rates(new_rows)
    for f in FIELDS:
        rec[f"miss_old_{f}"] = (None if old_miss[f] is None
                                else round(old_miss[f], 3))
        rec[f"miss_new_{f}"] = (None if new_miss[f] is None
                                else round(new_miss[f], 3))
    # Assets missing for fiscal years 2010+ (the thresholded slice;
    # pre-2010 comparative years have no balance sheet, see
    # docstring).
    recent = [r for r in new_rows
              if r.get("fy") is not None and r["fy"] >= 2010]
    rec["miss_new_assets_2010plus"] = (
        round(sum(1 for r in recent if r.get("assets") is None) / len(recent), 3)
        if recent else None)
    # Suspect drops, old vs new (revenue + net income only; banks'
    # OCF is genuinely wild, so it is reported, not thresholded).
    for field in ("revenue", "net_income"):
        rec[f"drops_old_{field}"] = len(suspect_drops(old_rows, field))
        rec[f"drops_new_{field}"] = len(suspect_drops(new_rows, field))
        rec[f"drops_new_{field}_detail"] = "; ".join(
            f"{fy1}:{v1/1e9:.1f}B->{fy2}:{v2/1e9:.1f}B"
            for fy1, v1, fy2, v2 in suspect_drops(new_rows, field))
    # Revenue drops not in the explained set: these fail the audit.
    rec["drops_new_revenue_unexplained"] = sum(
        1 for fy1, _v1, fy2, _v2 in suspect_drops(new_rows, "revenue")
        if (ticker, fy2) not in EXPLAINED_REVENUE_DROPS)
    # Revenue tag conflicts: end dates where two tags disagreed by
    # more than 5% (the chosen value follows earliest-filed, then
    # the calibrated tag, then priority).
    rec["revenue_conflicts"] = sum(
        1 for r in new_rows if r.get("revenue_conflict"))
    rec["revenue_conflicts_detail"] = "; ".join(
        f"{r['end']}: {r['revenue_conflict']}"
        for r in new_rows if r.get("revenue_conflict"))
    # Tag switches: distinct tags supplying revenue under the fix.
    rev_by_end = _pick_annual(blob, FIELD_TAGS["revenue"], "USD", flow=True)
    rec["revenue_tags"] = ";".join(sorted({t for _, t in rev_by_end.values()}))
    rec["n_revenue_tags"] = len({t for _, t in rev_by_end.values()})
    # Filing lag under the fix.
    lags = [r["lag_days"] for r in new_rows if r.get("lag_days") is not None]
    rec["lag_median_days"] = round(statistics.median(lags)) if lags else None
    rec["lag_max_days"] = max(lags) if lags else None
    rec["lag_negative"] = sum(1 for l in lags if l < 0)
    rec["filed_missing"] = sum(1 for r in new_rows if r.get("filed_missing"))
    # Liabilities validation: the identity-only value (Assets -
    # total equity - temporary equity, see _identity_liabilities)
    # vs the "Liabilities" tag where both exist. Agreement within
    # 1% is what makes the identity fallback trustworthy for the
    # nine tag-less tickers.
    from factors_fixed import _identity_liabilities
    identity = _identity_liabilities(blob)
    direct = _pick_annual(blob, ["Liabilities"], "USD", flow=False)
    agree, disagree = 0, 0
    for end, (entry, _tag) in direct.items():
        if end in identity:
            ident = identity[end][0]
            denom = abs(entry["val"]) or 1
            if abs(entry["val"] - ident) / denom <= 0.01:
                agree += 1
            else:
                disagree += 1
    rec["liab_identity_agree"] = agree
    rec["liab_identity_disagree"] = disagree
    # Sources actually used for shares / liabilities / revenue under
    # the fix.
    from collections import Counter
    rec["shares_sources"] = ";".join(
        f"{k}:{v}" for k, v in sorted(Counter(
            r.get("shares_source") for r in new_rows).items()))
    rec["liab_sources"] = ";".join(
        f"{k}:{v}" for k, v in sorted(Counter(
            r.get("liabilities_source") for r in new_rows).items()))
    rec["revenue_sources"] = ";".join(
        f"{k}:{v}" for k, v in sorted(Counter(
            r.get("revenue_source") for r in new_rows).items()))
    return rec


def check_thresholds(records, all_new_rows):
    """Return a list of (check_name, passed, detail) tuples."""
    checks = []
    zero_rows = [r["ticker"] for r in records if r.get("rows_new", 0) == 0]
    checks.append(("every ticker has rows",
                   not zero_rows, f"zero-row tickers: {zero_rows or 'none'}"))
    thin = [f"{r['ticker']}({r.get('rows_new', 0)})" for r in records
            if r.get("rows_new", 0) < MIN_ROWS_PER_TICKER]
    checks.append((f"every ticker has >= {MIN_ROWS_PER_TICKER} fixed rows",
                   not thin, f"thin tickers: {thin or 'none'}"))
    n = len(all_new_rows)
    for field, limit in MAX_MISSING.items():
        miss = (sum(1 for r in all_new_rows if r.get(field) is None) / n
                if n else 1.0)
        checks.append((f"{field} missing <= {limit:.0%} "
                       f"(fixed, {n} rows)",
                       miss <= limit, f"actual {miss:.1%}"))
    # Assets: thresholded on fiscal years 2010+ only. The overall
    # assets rate is reported in main() but not thresholded, because
    # the pre-2010 gap is comparative income years with no balance
    # sheet in those early 10-Ks, not a defect in recent data.
    recent = [r for r in all_new_rows
              if r.get("fy") is not None and r["fy"] >= 2010]
    miss_a = (sum(1 for r in recent if r.get("assets") is None) / len(recent)
              if recent else 1.0)
    checks.append((f"assets missing <= {MAX_MISSING_ASSETS_2010_PLUS:.0%} "
                   f"for fy>=2010 (fixed, {len(recent)} rows)",
                   miss_a <= MAX_MISSING_ASSETS_2010_PLUS,
                   f"actual {miss_a:.1%}"))
    drops = sum(r.get("drops_new_revenue_unexplained", 0) for r in records)
    checks.append(("unexplained suspect revenue drops == 0 (fixed)",
                   drops == 0, f"actual {drops}"))
    neg = sum(r.get("lag_negative", 0) for r in records)
    checks.append(("no negative filing lags",
                   neg == 0, f"actual {neg}"))
    miss_filed = sum(r.get("filed_missing", 0) for r in records)
    checks.append(("no rows with missing filed date",
                   miss_filed == 0, f"actual {miss_filed}"))
    return checks


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--out", default=str(HERE),
                    help="directory to write coverage.csv into")
    args = ap.parse_args()
    outdir = Path(args.out)
    outdir.mkdir(parents=True, exist_ok=True)

    tickers = load_universe()
    print(f"Auditing {len(tickers)} tickers (v1 + v2 universes)...")
    records, all_new_rows = [], []
    for ticker in sorted(tickers):
        rec = audit_ticker(ticker)
        records.append(rec)
        # Re-extract for the pooled row list (audit_ticker already
        # did the work, but keep this function side-effect free).
        blob, _ = load_blob(ticker)
        if blob:
            all_new_rows.extend(extract_new_for(ticker, blob))
        status = (f"rows {rec.get('rows_old')}->{rec.get('rows_new')} "
                  if "rows_old" in rec else rec.get("error", "?"))
        print(f"  {ticker:<6} {status}")

    # coverage.csv
    fields = ["ticker", "entity", "cik", "blob_kb", "blob_source",
              "rows_old", "rows_new", "fy_range_new"] + \
             [f"miss_old_{f}" for f in FIELDS] + \
             [f"miss_new_{f}" for f in FIELDS] + \
             ["miss_new_assets_2010plus",
              "drops_old_revenue", "drops_new_revenue",
              "drops_new_revenue_detail",
              "drops_new_revenue_unexplained",
              "revenue_conflicts", "revenue_conflicts_detail",
              "drops_old_net_income",
              "drops_new_net_income", "drops_new_net_income_detail",
              "n_revenue_tags", "revenue_tags", "lag_median_days",
              "lag_max_days", "lag_negative", "filed_missing",
              "liab_identity_agree", "liab_identity_disagree",
              "shares_sources", "liab_sources", "revenue_sources",
              "error"]
    csv_path = outdir / "coverage.csv"
    with open(csv_path, "w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=fields, extrasaction="ignore")
        w.writeheader()
        for rec in records:
            w.writerow({k: rec.get(k, "") for k in fields})
    print(f"\nwrote {csv_path}")

    # Overall before/after, computed from exact counts (the per-row
    # missing rates in coverage.csv are rounded for display, so they
    # are not used here).
    def _exact_missing(rows_list, field):
        return sum(1 for r in rows_list if r.get(field) is None)
    old_rows_all, new_rows_all = [], []
    for ticker in sorted(tickers):
        blob, _ = load_blob(ticker)
        if blob:
            old_rows_all.extend(extract_old(blob))
            new_rows_all.extend(extract_new_for(ticker, blob))
    n_old = len(old_rows_all)
    n_new = len(new_rows_all)
    print(f"\nTotal rows: old {n_old}, fixed {n_new}")
    for f in FIELDS:
        old_m = _exact_missing(old_rows_all, f)
        new_m = _exact_missing(new_rows_all, f)
        print(f"  {f:<12} missing old {old_m}/{n_old} "
              f"({old_m / n_old:.1%} if n_old else 0)  "
              f"fixed {new_m}/{n_new} ({new_m / n_new:.1%})")
    recent_new = [r for r in new_rows_all
                  if r.get("fy") is not None and r["fy"] >= 2010]
    miss_a = _exact_missing(recent_new, "assets")
    print(f"  assets (fy>=2010 only) missing fixed {miss_a}/{len(recent_new)} "
          f"({miss_a / len(recent_new):.1%})")
    print(f"  revenue conflicts (two tags disagreeing >5%): "
          f"{sum(r.get('revenue_conflicts', 0) for r in records)}")
    print(f"  suspect revenue drops: old "
          f"{sum(r.get('drops_old_revenue', 0) for r in records)}, "
          f"fixed {sum(r.get('drops_new_revenue', 0) for r in records)}, "
          f"of which unexplained "
          f"{sum(r.get('drops_new_revenue_unexplained', 0) for r in records)}")
    print(f"  suspect net-income drops: old "
          f"{sum(r.get('drops_old_net_income', 0) for r in records)}, "
          f"fixed {sum(r.get('drops_new_net_income', 0) for r in records)}")

    print("\nThresholds:")
    checks = check_thresholds(records, all_new_rows)
    ok = True
    for name, passed, detail in checks:
        print(f"  {'PASS' if passed else 'FAIL'}  {name}  ({detail})")
        ok = ok and passed
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
