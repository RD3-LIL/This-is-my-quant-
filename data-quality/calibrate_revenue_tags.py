"""
calibrate_revenue_tags.py - learn each filer's total-revenue tag.

Problem: two XBRL tags can both report an "annual revenue" value for
the same fiscal year in the same 10-K, and they disagree by more than
5% (EQT 2023: contract tag $5.04B vs "Revenues" $6.91B; CFG 2022:
contract tag $1.30B vs "Revenues" $8.02B). The right tag is filer
specific and can change over time (EQT: contract tag 2018-2023,
"Revenues" 2024-2025), so no global priority list can be right for
everyone.

This script calibrates against an independent vendor parse: yfinance
Total Revenue (which itself parses the same 10-Ks, but with its own
tag choices). For each ticker and each revenue tag, it compares the
tag's annual values against yfinance Total Revenue for overlapping
years and records, per year, which tag was closest (within 3%).
The result is revenue_tag_map.json, committed next to this script:
factors_fixed.extract_annual_facts_fixed takes its per-year winners
as ``revenue_tiebreak`` and uses them only to break same-filing
ties; earliest filed still wins across filings.

Requirements: yfinance (present in quant-lab/pairs-scanner/.venv)
and network access. Run once, or when the universe changes:

    ~/workspace/quant-lab/pairs-scanner/.venv/bin/python calibrate_revenue_tags.py

The audit (audit_edgar.py) and the test (test_data_quality.py)
run offline from the committed revenue_tag_map.json; they never
call yfinance. If the map is missing, the extractor falls back to
tag priority order and the audit reports the unresolved conflicts.
"""

import json
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).parent))

from factors_fixed import FIELD_TAGS, _pick_annual  # noqa: E402

ROOT = pathlib.Path(__file__).parent
V2_CACHE = ROOT.parent / "factor-backtester-v2" / "data" / "cache"
V1_CACHE = ROOT.parent / "factor-backtester" / "data" / "cache"
LOCAL_CACHE = ROOT / "cache"
MAP_PATH = ROOT / "revenue_tag_map.json"

# A tag counts as matching yfinance Total Revenue for a year when it
# is within this fraction of the yfinance value.
MATCH_TOL = 0.03


def load_blob(ticker):
    # Corrected local blob wins (XOM: the v2/v1 caches hold the wrong
    # subsidiary blob, CIK 2115436). Same order as audit_edgar.py.
    for cache in (LOCAL_CACHE, V2_CACHE, V1_CACHE):
        p = cache / f"edgar_{ticker}.json"
        if p.exists():
            try:
                return json.loads(p.read_text())
            except Exception:
                continue
    return None


def _nearest_end(yf_end, edgar_ends):
    """EDGAR end date within 10 days of the yfinance end date.

    yfinance normalises fiscal year ends to month end (Home Depot's
    FY2022 ends 2023-01-29 in EDGAR, 2023-01-31 in yfinance), so
    exact string matching misses those tickers entirely.
    """
    from datetime import date as _date
    try:
        y = _date.fromisoformat(yf_end)
    except ValueError:
        return None
    best, best_gap = None, None
    for end in edgar_ends:
        try:
            e = _date.fromisoformat(end)
        except ValueError:
            continue
        gap = abs((e - y).days)
        if gap <= 10 and (best_gap is None or gap < best_gap):
            best, best_gap = end, gap
    return best


def load_universe():
    """All tickers in v1 + v2 (same parsing as audit_edgar.py).

    v1 is one ticker per line; v2 is TICKER,SECTOR CSV with '#'
    comment lines. A naive split() on the v2 file turns "EQT,Energy"
    into a ticker and the comment words into tickers, so parse
    line by line.
    """
    tickers = []
    seen = set()

    def add(t):
        t = t.strip().upper()
        if t and t not in seen:
            seen.add(t)
            tickers.append(t)

    v1 = (ROOT.parent / "factor-backtester" / "universe.txt").read_text().splitlines()
    for line in v1:
        line = line.strip()
        if line and not line.startswith("#"):
            add(line)
    v2 = (ROOT.parent / "factor-backtester-v2" / "universe_v2.txt").read_text().splitlines()
    for line in v2:
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        add(line.split(",")[0])
    return tickers


def yfinance_total_revenue(ticker):
    """{end_date: total revenue $} from yfinance annual financials."""
    import yfinance as yf
    fin = yf.Ticker(ticker).financials
    if fin is None or fin.empty or "Total Revenue" not in fin.index:
        return {}
    row = fin.loc["Total Revenue"]
    out = {}
    for col, val in row.items():
        try:
            v = float(val)
        except (TypeError, ValueError):
            continue
        if v != v:  # NaN
            continue
        end = col.strftime("%Y-%m-%d") if hasattr(col, "strftime") else str(col)[:10]
        out[end] = v
    return out


def main():
    tickers = load_universe()
    result = {}
    for ticker in tickers:
        blob = load_blob(ticker)
        if not blob:
            result[ticker] = {"error": "no cached EDGAR blob"}
            print(f"{ticker}: no blob, skipped")
            continue
        try:
            yf_rev = yfinance_total_revenue(ticker)
        except Exception as exc:  # network or yfinance failure
            result[ticker] = {"error": f"yfinance failed: {exc}"}
            print(f"{ticker}: yfinance failed: {exc}")
            continue
        if not yf_rev:
            result[ticker] = {"error": "no yfinance Total Revenue"}
            print(f"{ticker}: no yfinance Total Revenue")
            continue
        # Annual value per tag per end date (earliest filed per tag).
        per_tag = {}
        for tag in FIELD_TAGS["revenue"]:
            picked = _pick_annual(blob, [tag], "USD", flow=True)
            per_tag[tag] = {end: entry[0]["val"] for end, entry in picked.items()}
        per_year_winner = {}
        tag_matches = {tag: 0 for tag in FIELD_TAGS["revenue"]}
        latest_match = {}
        compared = 0
        all_ends = set()
        for vals in per_tag.values():
            all_ends |= set(vals)
        for yf_end, yf_val in sorted(yf_rev.items()):
            end = _nearest_end(yf_end, all_ends)
            if end is None:
                continue
            cands = {}
            for tag, vals in per_tag.items():
                if end in vals and yf_val > 0:
                    cands[tag] = vals[end]
            if not cands:
                continue
            compared += 1
            best_tag, best_err = None, None
            for tag, val in cands.items():
                err = abs(val - yf_val) / yf_val
                if err <= MATCH_TOL:
                    tag_matches[tag] += 1
                    latest_match[tag] = end
                if best_err is None or err < best_err:
                    best_tag, best_err = tag, err
            if best_err is not None and best_err <= MATCH_TOL:
                per_year_winner[end] = best_tag
        # Per-ticker tag ranking: most yfinance matches first, then
        # most recent match, then global priority order. Used as
        # the third tie-break level for pre-yfinance years.
        tag_rank = {tag: rank for rank, tag in enumerate(sorted(
            FIELD_TAGS["revenue"],
            key=lambda t: (-tag_matches.get(t, 0),
                           latest_match.get(t, ""),
                           FIELD_TAGS["revenue"].index(t))))}
        result[ticker] = {
            "yfinance": {end: yf_rev[end] for end in sorted(yf_rev)},
            "per_year_winner": per_year_winner,
            "tag_matches": {t: c for t, c in tag_matches.items() if c},
            "tag_rank": tag_rank,
            "compared_years": compared,
        }
        print(f"{ticker}: compared {compared} yrs, winners "
              f"{per_year_winner}, matches {result[ticker]['tag_matches']}")
    MAP_PATH.write_text(json.dumps(result, indent=1, sort_keys=True))
    print(f"\nwrote {MAP_PATH} ({len(result)} tickers)")


if __name__ == "__main__":
    main()
