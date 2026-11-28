#!/usr/bin/env python3
"""bias_audit.py - quantify survivorship bias in the Quant Lab factor backtests.

What it does, in order:
1. Counts S&P 500 removals Apr 2017-Oct 2026 from delisted.csv
   (transcribed from Wikipedia, Historical components of the S&P 500,
   page crawled 2026-11-23), by year, by reason, by sector.
2. Re-reads results/price_probe.csv (yfinance availability test, run
   2026-11-28) and summarises it by group.
3. Tests whether the project's own EDGAR path can even resolve dead
   tickers: checks each delisted ticker against SEC's current
   company_tickers.json (cached in factor-backtester-v2).
4. Runs a REAL demoted-names return test with free prices: an
   equal-weight buy-and-hold basket of the 11 demoted-but-still-trading
   names yfinance actually returns, plus GAP (Gap renamed GPS->GAP
   Aug 2024), from 2017-04-30 to 2026-10-31, vs an equal-weight basket
   of the 72 survivor names in the v2 universe (from the cached
   v2 prices.csv) and vs SPY. Also each demoted name's 12-month
   return after its removal date, vs SPY over the same 12 months.
5. Builds a clearly-labelled arithmetic UPPER BOUND on how much
   survivorship bias could flatter the factor excess return, using
   the xfinlink removed-leg finding (still-trading demoted names,
   n=20, 12m excess mean -18.01%, median -28.45%) and S&P 500
   turnover (159 of 501 names in the Jan 2016 roster gone by 2024).
   This is a bound, not a corrected backtest: a full re-run with
   dead names included is impossible with free data, because
   yfinance returns no prices for acquired/failed names (see
   price_probe.csv). Nothing here invents a price.

Run with the pairs-scanner venv python (has yfinance):
    ~/workspace/quant-lab/pairs-scanner/.venv/bin/python bias_audit.py

Outputs: results/bias_summary.json, results/demoted_prices.csv,
results/demoted_returns.csv, and prints a summary to stdout.
"""
import csv
import json
from collections import Counter
from pathlib import Path

import pandas as pd

HERE = Path(__file__).parent
RESULTS = HERE / "results"
CACHE = HERE / "cache"
RESULTS.mkdir(exist_ok=True)
CACHE.mkdir(exist_ok=True)

V2 = Path(__file__).parent.parent / "factor-backtester-v2"
V2_PRICES = V2 / "data" / "cache" / "prices.csv"
V2_TICKERS = V2 / "data" / "cache" / "company_tickers.json"

START = "2017-04-30"
END = "2026-10-31"


def load_delisted():
    with open(HERE / "delisted.csv", newline="") as f:
        return list(csv.DictReader(f))


def count_delisted(rows):
    true = [r for r in rows if r["is_true_exit"] == "yes"]
    return {
        "n_rows_total": len(rows),
        "n_true_exits": len(true),
        "n_corporate_action_only": len(rows) - len(true),
        "by_year": dict(sorted(Counter(r["removal_date"][:4] for r in rows).items())),
        "by_year_true_exits": dict(sorted(Counter(r["removal_date"][:4] for r in true).items())),
        "by_reason": dict(Counter(r["reason_category"] for r in rows)),
        "by_reason_true_exits": dict(Counter(r["reason_category"] for r in true)),
        "true_exit_shares": {
            k: round(v / len(true), 4)
            for k, v in Counter(r["reason_category"] for r in true).items()
        },
        "by_sector_true_exits": dict(Counter(r["sector"] for r in true)),
    }


def summarise_probe():
    path = RESULTS / "price_probe.csv"
    if not path.exists():
        return {"note": "price_probe.csv not found; run price_probe.py first"}
    with open(path, newline="") as f:
        rows = list(csv.DictReader(f))
    out = {}
    for group in sorted({r["group"] for r in rows}):
        g = [r for r in rows if r["group"] == group]
        out[group] = {
            "n": len(g),
            "ok": sum(1 for r in g if r["status"] == "ok"),
            "empty": sum(1 for r in g if r["status"] == "empty"),
            "error": sum(1 for r in g if r["status"] == "error"),
            "ok_tickers": [r["ticker"] for r in g if r["status"] == "ok"],
            "empty_tickers": [r["ticker"] for r in g if r["status"] == "empty"],
        }
    return out


def edgar_lookup(rows):
    """Can the project's EDGAR path resolve each delisted ticker?

    The project resolves ticker -> CIK from SEC's company_tickers.json,
    which lists CURRENT tickers. A dead ticker that is no longer in
    that list cannot be fetched by fetch_companyfacts at all, even
    though the CIK's filings still exist on SEC.
    """
    if not V2_TICKERS.exists():
        return {"note": "company_tickers.json not found in v2 cache"}
    mapping = json.loads(V2_TICKERS.read_text())
    present = [r["ticker"] for r in rows if r["ticker"] in mapping]
    absent = [r["ticker"] for r in rows if r["ticker"] not in mapping]
    return {
        "n_tickers_in_sec_current_list": len(present),
        "n_tickers_not_in_sec_current_list": len(absent),
        "share_not_resolvable": round(len(absent) / len(rows), 4) if rows else None,
        "still_listed_examples": present[:10],
        "not_listed_examples": absent[:20],
        "note": "SEC company_tickers.json is a CURRENT ticker list. "
                "A ticker absent from it cannot be resolved to a CIK by "
                "the project's ticker_to_cik(), so fetch_companyfacts() "
                "returns None for it even though its filings exist.",
    }


def demoted_return_test(rows):
    """Real prices, real returns, for demoted names yfinance returns.

    Basket: the 11 demoted names with price_status ok, plus GAP
    (Gap renamed GPS->GAP Aug 2024; GPS itself returns nothing).
    Buy-and-hold equal weight from 2017-04-30 to 2026-10-31.
    Comparison: equal-weight buy-and-hold of the 72 v2 survivor
    names (cached v2 prices.csv) and SPY, same window.
    Also per-name 12-month return before and after its removal
    date vs SPY.
    """
    import yfinance as yf

    demoted = [r for r in rows
               if r["reason_category"] == "demoted"
               and r["price_status"] == "ok"]
    tickers = sorted({r["ticker"] for r in demoted})
    # Gap trades as GAP now; GPS returns nothing in yfinance.
    if "GPS" in {r["ticker"] for r in rows if r["reason_category"] == "demoted"}:
        tickers.append("GAP")
    tickers = sorted(set(tickers))
    print(f"Downloading prices for {len(tickers)} demoted names ...")
    raw = yf.download(tickers, start="2016-01-01", end="2026-11-30",
                      auto_adjust=True, progress=False)
    if isinstance(raw.columns, pd.MultiIndex):
        px = raw["Close"]
    else:
        px = raw[["Close"]].rename(columns={"Close": tickers[0]})
    px = px.dropna(how="all").sort_index()
    px.to_csv(CACHE / "demoted_prices.csv")

    # SPY + survivor universe from the cached v2 prices file.
    v2px = pd.read_csv(V2_PRICES, index_col=0, parse_dates=True)
    spy = v2px["SPY"]
    survivor_tickers = [c for c in v2px.columns if c != "SPY"]

    def month_end(s):
        return s.resample("ME").last()

    def total_return(monthly_prices, start=START, end=END):
        m = month_end(monthly_prices)
        m = m[(m.index >= start) & (m.index <= end)]
        if len(m) < 2 or m.iloc[0] == 0 or pd.isna(m.iloc[0]):
            return None
        return float(m.iloc[-1] / m.iloc[0] - 1)

    def basket_return(price_df, tickers_in, start=START, end=END):
        cols = [t for t in tickers_in if t in price_df.columns]
        if not cols:
            return None, 0
        m = month_end(price_df[cols])
        m = m[(m.index >= start) & (m.index <= end)]
        # Equal-weight buy-and-hold: normalise each name to 1 at start.
        norm = m / m.iloc[0]
        basket = norm.mean(axis=1)
        return float(basket.iloc[-1] - 1), len(cols)

    dem_ret, dem_n = basket_return(px, tickers)
    surv_ret, surv_n = basket_return(v2px, survivor_tickers)
    spy_ret = total_return(spy)

    # Per-name 12 months before and after removal.
    per_name = []
    removal = {r["ticker"]: r["removal_date"] for r in rows}
    for t in tickers:
        actual = "GPS" if t == "GAP" else t
        rem_date = removal.get(actual)
        if t not in px.columns or not rem_date:
            continue
        m = month_end(px[t])
        m_spy = month_end(spy)
        # First month-end on/after removal.
        start_idx = m.index[m.index >= rem_date]
        if len(start_idx) == 0:
            continue
        s0 = start_idx[0]
        pos = m.index.get_loc(s0)
        entry = {"ticker": actual, "removal_date": rem_date}
        # 12 months BEFORE removal: the decline that got the name
        # kicked out. This is the window a survivorship-free backtest
        # would actually have held.
        if pos - 12 >= 0:
            r12b = float(m.iloc[pos] / m.iloc[pos - 12] - 1)
            s0_spy = m_spy.index[m_spy.index >= rem_date]
            p0 = m_spy.index.get_loc(s0_spy[0])
            spy12b = float(m_spy.iloc[p0] / m_spy.iloc[p0 - 12] - 1)
            entry["return_12m_before_removal"] = round(r12b, 4)
            entry["spy_12m_before_removal"] = round(spy12b, 4)
            entry["excess_12m_before"] = round(r12b - spy12b, 4)
        # 12 months AFTER removal: mostly a rebound story in this
        # small sample (five of the twelve were removed in 2020 at
        # the COVID trough). Reported for completeness, not used in
        # the bound.
        if pos + 12 < len(m):
            r12 = float(m.iloc[pos + 12] / m.iloc[pos] - 1)
            s0_spy = m_spy.index[m_spy.index >= rem_date]
            p0 = m_spy.index.get_loc(s0_spy[0])
            spy12 = float(m_spy.iloc[p0 + 12] / m_spy.iloc[p0] - 1)
            entry["return_12m_after_removal"] = round(r12, 4)
            entry["spy_12m_same_window"] = round(spy12, 4)
            entry["excess_12m"] = round(r12 - spy12, 4)
        per_name.append(entry)
    per_name = sorted(per_name, key=lambda d: d["removal_date"])
    with open(RESULTS / "demoted_returns.csv", "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=["ticker", "removal_date",
                                          "return_12m_before_removal",
                                          "spy_12m_before_removal",
                                          "excess_12m_before",
                                          "return_12m_after_removal",
                                          "spy_12m_same_window", "excess_12m"])
        w.writeheader()
        w.writerows(per_name)
    excesses = [d["excess_12m"] for d in per_name if "excess_12m" in d]
    excesses_before = [d["excess_12m_before"] for d in per_name
                       if "excess_12m_before" in d]
    return {
        "tickers_used": tickers,
        "n_demoted_with_prices": dem_n,
        "n_survivor_names_with_prices": surv_n,
        "window": f"{START} to {END}",
        "demoted_basket_total_return": round(dem_ret, 4) if dem_ret is not None else None,
        "survivor_72_basket_total_return": round(surv_ret, 4) if surv_ret is not None else None,
        "spy_total_return": round(spy_ret, 4) if spy_ret is not None else None,
        "demoted_minus_spy": round(dem_ret - spy_ret, 4)
        if dem_ret is not None and spy_ret is not None else None,
        "demoted_minus_survivor_basket": round(dem_ret - surv_ret, 4)
        if dem_ret is not None and surv_ret is not None else None,
        "per_name_12m_before_and_after_removal": per_name,
        "mean_excess_12m_before_removal": round(sum(excesses_before) / len(excesses_before), 4)
        if excesses_before else None,
        "median_excess_12m_before_removal": round(
            sorted(excesses_before)[len(excesses_before) // 2], 4)
        if excesses_before else None,
        "n_12m_before_windows": len(excesses_before),
        "mean_excess_12m_after_removal": round(sum(excesses) / len(excesses), 4)
        if excesses else None,
        "median_excess_12m_after_removal": round(
            sorted(excesses)[len(excesses) // 2], 4) if excesses else None,
        "n_12m_windows": len(excesses),
        "method": "Equal-weight buy-and-hold, month-end prices, "
                  "adjusted closes (total return). Demoted basket is "
                  "the 11 demoted names yfinance returns plus GAP "
                  "(Gap renamed GPS to GAP Aug 2024), 12 tickers. "
                  "Survivor basket is the 72 v2 names from cached prices.",
    }


def bias_bound(counts, demoted_test):
    """Arithmetic upper bound, fully labelled, not a re-run.

    Inputs (all sourced, see README):
    - delisted.csv: 180 true exits Apr 2017-Oct 2026 = 18.9 per year
      across the ~500-name index. A 72-name universe would see
      72/500 * 18.9 = 2.7 exits per year.
    - Removed-leg 12m excess, still-trading demoted subset (n=20):
      mean -18.01%, median -28.45% (xfinlink).
    - Demoted+failed share of true exits in delisted.csv.
    - Factor pick rate: top 20 of 72 = 27.8%.
    - v2 sector-neutral excess CAGR: 4.67%/yr (summary_v2.json).

    Logic (steady-state flow, not a stock): each year about 2.7
    names exit a 72-name universe. The demoted+failed share of
    those is the drag (acquired names exit at a premium, so
    excluding them flatters the backtest less, and can even hurt
    it). If the factor picks dying names at the average pick rate,
    the expected number of demoted/failed names in the top 20
    during their exit year is exits_per_year * dem_failed_share
    * pick_rate. Each is held at 5% weight and loses `excess`
    vs SPY over that year, so the annual drag is that count * 5%
    * |excess|. Names often decline for more than one year before
    removal, so we vary years-held 1/2/3, and vary the excess
    (-10% / -18% / -28%) and the pick rate (random vs 2x random,
    in case the factor systematically picks deteriorating names).
    """
    exits_per_year = counts["n_true_exits"] / 9.5
    n_universe = 72
    exits_per_year_in_universe = exits_per_year * n_universe / 500
    dem_failed_share = (counts["by_reason_true_exits"].get("demoted", 0)
                        + counts["by_reason_true_exits"].get("failed", 0)) \
        / counts["n_true_exits"]
    acquired_share = counts["by_reason_true_exits"].get("acquired", 0) \
        / counts["n_true_exits"]
    scenarios = []
    for excess in [-0.10, -0.1801, -0.2845]:
        for years_held in [1, 2, 3]:
            for pick_mult in [1.0, 2.0]:
                names_in_top20 = (exits_per_year_in_universe
                                  * dem_failed_share * (20 / 72)
                                  * pick_mult * years_held)
                annual_drag = names_in_top20 * 0.05 * abs(excess)
                scenarios.append({
                    "removed_leg_12m_excess": excess,
                    "years_held_before_exit": years_held,
                    "pick_rate_multiplier": pick_mult,
                    "expected_demoted_failed_names_in_top20": round(names_in_top20, 2),
                    "implied_annual_excess_drag_pp": round(annual_drag * 100, 2),
                })
    central = [s for s in scenarios
               if s["removed_leg_12m_excess"] == -0.1801
               and s["years_held_before_exit"] == 1
               and s["pick_rate_multiplier"] == 1.0][0]
    # Direct bound, using OUR OWN measured pre-removal excess
    # (mean -57.0%, median -53.1%, n=12, all 12 negative) instead of
    # the borrowed xfinlink post-removal figure. This is the number
    # that matches the mechanism: the backtest would have held these
    # names while they fell, in the year before removal. Only the
    # single exit year is used here, because the -57% is measured
    # over that year; extending the same rate to 2-3 years would
    # overstate earlier years, when the decline was slower.
    dt = demoted_test or {}
    direct = []
    for excess in [dt.get("mean_excess_12m_before_removal"),
                   dt.get("median_excess_12m_before_removal")]:
        if excess is None:
            continue
        for pick_mult in [1.0, 2.0]:
            names_in_top20 = (exits_per_year_in_universe
                              * dem_failed_share * (20 / 72) * pick_mult)
            direct.append({
                "removed_leg_12m_excess_before_removal": excess,
                "pick_rate_multiplier": pick_mult,
                "expected_demoted_failed_names_in_top20": round(names_in_top20, 2),
                "implied_annual_excess_drag_pp": round(names_in_top20 * 0.05 * abs(excess) * 100, 2),
            })
    return {
        "inputs": {
            "true_exits_in_delisted_csv": counts["n_true_exits"],
            "exits_per_year_full_index": round(exits_per_year, 2),
            "exits_per_year_in_72_name_universe": round(exits_per_year_in_universe, 2),
            "removed_leg_12m_excess_mean": -0.1801,
            "removed_leg_12m_excess_median": -0.2845,
            "removed_leg_n": 20,
            "demoted_plus_failed_share_of_true_exits": round(dem_failed_share, 4),
            "acquired_share_of_true_exits": round(acquired_share, 4),
            "universe_size": n_universe,
            "factor_pick_rate_top20_of_72": round(20 / 72, 4),
            "v2_sector_neutral_excess_cagr_pct_per_year": 4.67,
        },
        "scenarios": scenarios,
        "direct_bound_measured_pre_removal": direct,
        "central_case": central,
        "reading": "Conservative bound (borrowed xfinlink post-removal "
                   "figure, -18%): central case about "
                   f"{central['implied_annual_excess_drag_pp']} "
                   "percentage points per year of excess-return "
                   "overstatement, plausible band about 0.4 to 1.3. "
                   "Direct bound (our own measured pre-removal excess, "
                   "-57% mean, -53% median, n=12, all negative): about "
                   "1.3 points per year at a random pick rate, 2.6 at "
                   "twice the random rate. Against a reported excess "
                   "of 4.67 points per year, the conservative bound "
                   "leaves roughly 3.4 to 4.3 points per year and the "
                   "direct bound leaves roughly 2.1 to 3.4. Conclusion: "
                   "survivorship bias is real and material, on the "
                   "order of a quarter to a half of the reported "
                   "excess, but even the direct bound does not explain "
                   "away the factor's excess return. This is a bound, "
                   "not a correction: it assumes the factor picks dying "
                   "names at random, and it ignores the offsetting "
                   "effect that excluding acquired names (41% of exits) "
                   "removes takeover premiums from the backtest.",
    }


def main():
    rows = load_delisted()
    counts = count_delisted(rows)
    probe = summarise_probe()
    edgar = edgar_lookup(rows)
    print("=== 1. S&P 500 removals, Apr 2017-Oct 2026 (from delisted.csv) ===")
    print(json.dumps(counts, indent=2))
    print("\n=== 2. yfinance availability (price_probe.csv) ===")
    print(json.dumps(probe, indent=2))
    print("\n=== 3. EDGAR ticker resolution ===")
    print(json.dumps(edgar, indent=2))
    print("\n=== 4. Demoted-names return test (real prices) ===")
    demoted = demoted_return_test(rows)
    print(json.dumps(demoted, indent=2))
    print("\n=== 5. Bias bound (arithmetic, labelled) ===")
    bound = bias_bound(counts, demoted)
    print(json.dumps(bound, indent=2))
    summary = {"counts": counts, "price_probe_summary": probe,
               "edgar_lookup": edgar, "demoted_return_test": demoted,
               "bias_bound": bound,
               "sources": {
                   "delisted_list": "Wikipedia, Historical components of the S&P 500, page crawled 2026-11-23",
                   "turnover_and_removed_leg": "xfinlink, S&P 500 Deletions: What Happens to Removed Stocks?, 2026-08-06 (96 one-for-one swaps 2015-2024, 92 usable, 20 clean still-trading pairs)",
                   "prices": "yfinance, run 2026-11-28 (price_probe.py); SPY and survivor basket from factor-backtester-v2/data/cache/prices.csv",
               }}
    (RESULTS / "bias_summary.json").write_text(json.dumps(summary, indent=2))
    print("\nWrote results/bias_summary.json")


if __name__ == "__main__":
    main()
