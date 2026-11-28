"""
factors.py - the five-factor scoring, matching Ron's Stock Evaluator.

The Evaluator (see ~/workspace/equity-checker/MODEL_V1.md and
auto_score.py) scores every stock 1-5 on five factors:

    Quality (Q), Growth (G), Valuation (V), Moat (M), Risk (R)

and combines them into one Model Score, with Valuation double-weighted
because the job is "cheap AND good", not just good:

    Model Score = round(((Q + G + 2*V + M + R) / 6 / 5) * 100)

This file implements those same five factors, adapted for a backtest:

* The original auto_score.py scores one fiscal year at a time, today.
  Here we score at a past rebalance date, using only the fiscal years
  whose 10-K was already filed by that date. That is the whole
  point-in-time rule: no future financials, ever.
* Two price factors are folded in where they naturally belong, because
  a backtest that ignores price momentum and volatility is missing
  half of what quant firms actually trade on:
    - Growth (G) = average of revenue-growth score and 12-1 price
      momentum score (the market's vote on growth).
    - Risk (R) = average of leverage score and low-volatility score
      (safer = less debt AND calmer price moves).
* Valuation (V) uses Earnings Yield = Net Income / Market Cap,
  ranked by percentile across the universe that month. The original
  uses EBIT / Enterprise Value; E/P is the same idea with fewer
  moving parts (no debt / cash / share-count plumbing), and it is
  labelled as a simplification in the README.
* The bullshit-checker RED-flag veto from MODEL_V1 is NOT in this
  backtester: rebuilding the checks table historically was out of
  scope. That is a real gap, listed in the README. A stock with
  cooked books can score well here and would have been vetoed there.

Everything in this file is pure functions: give them numbers, get
scores back. No network, no files, so they are easy to test
(see test_factors.py).
"""

# ---------------------------------------------------------------------------
# Scoring helpers. Each factor returns 1-5, higher is better.
# Risk is scored so higher means SAFER, same as the Evaluator.
# ---------------------------------------------------------------------------

def clamp(x, lo=1, hi=5):
    """Force a score into the 1-5 range."""
    return max(lo, min(hi, int(round(x))))


def quintile_score(value, all_values):
    """Rank `value` against `all_values` by quintile. Top 20% -> 5.

    Used for Valuation (earnings yield), momentum and low-vol, where
    there is no natural absolute threshold, only "cheap vs the rest
    of the market this month". Returns 3 (neutral) if there is
    nothing to compare against.
    """
    vals = sorted(v for v in all_values if v is not None)
    if not vals or value is None:
        return 3
    rank = sum(1 for v in vals if v <= value) / len(vals)
    if rank >= 0.8:
        return 5
    if rank >= 0.6:
        return 4
    if rank >= 0.4:
        return 3
    if rank >= 0.2:
        return 2
    return 1


def score_quality(ocf, net_income, assets):
    """Quality: does the profit turn into cash, and is it a good
    return on assets? Same points system as auto_score.py.

    Cash conversion (OCF / Net Income) >= 1.0 earns 2 points,
    >= 0.8 earns 1. ROA (Net Income / Assets) >= 10% earns 2,
    >= 5% earns 1. One bonus point if both are at least decent.
    """
    if net_income is None or assets is None or not assets:
        return 3  # No data: neutral, never invent a score.
    if net_income <= 0:
        return 1
    roa = net_income / assets
    pts = 0
    if ocf is not None and ocf > 0:
        conv = ocf / net_income
        pts += 2 if conv >= 1.0 else (1 if conv >= 0.8 else 0)
        pts += 1 if conv >= 0.8 and roa >= 0.02 else 0
    else:
        # No cash-flow statement available: judge on ROA alone.
        pts += 2 if roa >= 0.10 else (1 if roa >= 0.05 else 0)
    pts += 2 if roa >= 0.10 else (1 if roa >= 0.05 else 0)
    return clamp(pts)


def score_revenue_growth(revenues):
    """Growth from the top line: 3-year revenue CAGR if 4 annual
    figures are available, otherwise last year-on-year change.
    Same thresholds as auto_score.py v2.
    `revenues` is a list of annual revenues, oldest first.
    """
    revs = [r for r in revenues if r]
    if len(revs) < 2:
        return 3
    if len(revs) >= 4 and revs[0] > 0 and revs[-1] > 0:
        g = (revs[-1] / revs[0]) ** (1 / (len(revs) - 1)) - 1
    else:
        g = (revs[-1] - revs[-2]) / abs(revs[-2])
    if g > 0.20:
        return 5
    if g > 0.12:
        return 4
    if g > 0.06:
        return 3
    if g > 0:
        return 2
    return 1


def score_moat(net_incomes, revenues, assets_list):
    """Moat: durable profitability. Average net margin and average
    ROA across the years we have, same thresholds as auto_score.py v2.
    A steady compounder with a modest margin should not score 2 just
    because last year was soft.
    """
    pairs = [(ni, rev, a) for ni, rev, a in
             zip(net_incomes, revenues, assets_list)
             if ni is not None and rev and a]
    if not pairs:
        return 3
    if all(ni <= 0 for ni, _, _ in pairs):
        return 1
    margin = sum(ni / rev for ni, rev, _ in pairs) / len(pairs)
    roa = sum(ni / a for ni, _, a in pairs) / len(pairs)
    if all(ni > 0 for ni, _, _ in pairs):
        roa += 0.01  # small bonus for never losing money
    if margin >= 0.25 and roa >= 0.10:
        return 5
    if margin >= 0.15 and roa >= 0.07:
        return 4
    if margin >= 0.08 and roa >= 0.04:
        return 3
    if margin >= 0.03:
        return 3
    return 2


def score_leverage(liabilities, assets, ocf):
    """Risk from the balance sheet: less debt is safer.
    Same thresholds as auto_score.py, minus the RED-flag part
    (see the module docstring: no historical checks table here).
    """
    if liabilities is None or assets is None or not assets:
        return 3
    if ocf is not None and ocf < 0:
        return 2  # Burning cash caps safety at 2.
    lev = liabilities / assets
    if lev <= 0.40:
        return 5
    if lev <= 0.60:
        return 4
    if lev <= 0.75:
        return 3
    if lev <= 0.85:
        return 2
    return 1


def composite_score(q, g, v, m, r):
    """The locked Model Score formula from MODEL_V1.md.

    Valuation is double-weighted: cheap and good beats just good.
    """
    return round(((q + g + 2 * v + m + r) / 6 / 5) * 100)


# ---------------------------------------------------------------------------
# EDGAR Company Facts -> clean annual rows
# ---------------------------------------------------------------------------
# SEC EDGAR tags change names over the years (Apple reported "Revenues"
# until 2018, then switched to the longer contract-revenue tag), so each
# field has a fallback list, tried in order. All values are 10-K only,
# one row per fiscal year, keeping the latest filing for that year.

FIELD_TAGS = {
    "revenue": ["RevenueFromContractWithCustomerExcludingAssessedTax",
                "Revenues", "SalesRevenueNet", "SalesRevenueGoodsNet"],
    "net_income": ["NetIncomeLoss", "ProfitLoss",
                   "NetIncomeLossAvailableToCommonStockholdersBasic"],
    "assets": ["Assets"],
    "liabilities": ["Liabilities"],
    "ebit": ["OperatingIncomeLoss"],
    # Cash-flow tags say "ProvidedByUsedIn", not "ProvidedBy".
    "ocf": ["NetCashProvidedByUsedInOperatingActivitiesContinuingOperations",
            "NetCashProvidedByUsedInOperatingActivities"],
    "shares": ["CommonStockSharesOutstanding"],
}
# Shares outstanding live in the dei namespace for many filers.
SHARES_DEI_TAGS = ["EntityCommonStockSharesOutstanding"]


def _pick_entries(facts, tag_list, unit, namespace="us-gaap"):
    """All 10-K entries for a field, as {fiscal_year: entry}.

    Entries are MERGED across every tag in the fallback list, keeping
    the latest-filed entry per year. That matters because filers
    switch tags over time: Mastercard reported revenue as "Revenues"
    to 2014, "SalesRevenueNet" in 2015-2017, then the long
    contract-revenue tag from 2018. Taking only the first tag that
    exists would silently drop the other years.
    """
    ns = facts.get("facts", {}).get(namespace, {})
    by_fy = {}
    for tag in tag_list:
        fact = ns.get(tag)
        if not fact:
            continue
        for u, rows in fact.get("units", {}).items():
            if u != unit:
                continue
            for e in rows:
                if e.get("form") != "10-K":
                    continue
                fy = e.get("fy")
                if fy is None or e.get("val") is None:
                    continue
                prev = by_fy.get(fy)
                if prev is None or e.get("filed", "") >= prev.get("filed", ""):
                    by_fy[fy] = e
    return by_fy


def extract_annual_facts(facts):
    """Turn one EDGAR companyfacts JSON blob into a list of annual
    rows, oldest first. Each row: fiscal year, period end, filing
    date, and the raw dollar figures. A row is kept if it has at
    least revenue or net income; scoring handles the rest.

    Returns [] if the blob has nothing usable.
    """
    cols = {}
    for field, tags in FIELD_TAGS.items():
        unit = "shares" if field == "shares" else "USD"
        cols[field] = _pick_entries(facts, tags, unit)
    # Shares: many filers only report them in the dei namespace.
    dei_shares = _pick_entries(facts, SHARES_DEI_TAGS, "shares",
                               namespace="dei")
    for fy, e in dei_shares.items():
        cols["shares"].setdefault(fy, e)
    years = sorted(set().union(*[set(c) for c in cols.values()]))
    rows = []
    for fy in years:
        row = {"fy": int(fy)}
        for field, col in cols.items():
            e = col.get(fy)
            row[field] = e["val"] if e else None
            if field == "revenue" and e:
                row["end"] = e.get("end")
                row["filed"] = e.get("filed")
        # Fall back to any field's dates if revenue is missing.
        if "filed" not in row:
            for field, col in cols.items():
                e = col.get(fy)
                if e:
                    row["end"] = e.get("end")
                    row["filed"] = e.get("filed")
                    break
        if row.get("revenue") is None and row.get("net_income") is None:
            continue
        rows.append(row)
    return rows


# ---------------------------------------------------------------------------
# v2 additions: continuous raw metrics + sector-neutral scoring.
# v1 scored each factor 1-5 with absolute thresholds (Quality, Moat,
# leverage) or cross-market quintiles (Valuation, momentum, low-vol).
# That loads up on whichever sector looks best that month (usually
# tech). v2 keeps the v1 composite intact for comparison, and adds a
# second composite where every factor is ranked WITHIN its sector.
# ---------------------------------------------------------------------------

def raw_metrics(latest, hist, mom, vol, ep):
    """Continuous inputs behind the 1-5 scores, for sector ranking.

    Returns a dict of raw numbers (or None where missing). These are
    the same quantities the v1 scorers use, just un-binned, so a
    within-sector quintile can separate two stocks that both score
    a 4 on the absolute scale.
    """
    ni = latest.get("net_income")
    assets = latest.get("assets")
    ocf = latest.get("ocf")
    revs = [r.get("revenue") for r in hist if r.get("revenue")]
    nis = [r.get("net_income") for r in hist if r.get("net_income") is not None]
    ass = [r.get("assets") for r in hist if r.get("assets")]
    out = {
        "roa": (ni / assets) if ni is not None and assets else None,
        "cash_conv": (ocf / ni) if ocf is not None and ni else None,
        "rev_growth": None,
        "margin": None,
        "leverage": None,
        "mom": mom,
        "vol": vol,
        "ep": ep,
    }
    if len(revs) >= 2 and revs[0] and revs[-1]:
        if len(revs) >= 4 and revs[0] > 0 and revs[-1] > 0:
            out["rev_growth"] = (revs[-1] / revs[0]) ** (1 / (len(revs) - 1)) - 1
        else:
            out["rev_growth"] = (revs[-1] - revs[-2]) / abs(revs[-2])
    pairs = [(n, r, a) for n, r, a in zip(nis, revs, ass)
             if n is not None and r and a]
    if pairs:
        out["margin"] = sum(n / r for n, r, _ in pairs) / len(pairs)
    liab = latest.get("liabilities")
    if liab is not None and assets:
        out["leverage"] = liab / assets
    return out


def _sector_quintile(value, sector_values, all_values):
    """Quintile of `value` within its sector peers.

    Falls back to the cross-market quintile when fewer than 5 sector
    peers have that metric, so a thin sector does not produce noise
    from ranking 2 stocks against each other.
    """
    vals = [v for v in sector_values if v is not None]
    if len(vals) >= 5:
        return quintile_score(value, vals)
    return quintile_score(value, all_values)


def sector_neutral_scores(raw, sector_raws, all_raws):
    """1-5 factor scores ranked within the stock's sector.

    `raw` is this stock's raw_metrics dict, `sector_raws` is the list
    of raw dicts for its sector peers this month, `all_raws` is the
    list for the whole universe (fallback). Same composite formula
    as v1, Valuation double-weighted, so the two composites are
    directly comparable.
    """
    def col(key):
        return [r.get(key) for r in sector_raws]

    def allcol(key):
        return [r.get(key) for r in all_raws]

    q = clamp((_sector_quintile(raw.get("cash_conv"), col("cash_conv"),
                                allcol("cash_conv"))
               + _sector_quintile(raw.get("roa"), col("roa"),
                                  allcol("roa"))) / 2)
    g = clamp((_sector_quintile(raw.get("rev_growth"), col("rev_growth"),
                                allcol("rev_growth"))
               + _sector_quintile(raw.get("mom"), col("mom"),
                                  allcol("mom"))) / 2)
    v = _sector_quintile(raw.get("ep"), col("ep"), allcol("ep"))
    m = clamp((_sector_quintile(raw.get("margin"), col("margin"),
                                allcol("margin"))
               + _sector_quintile(raw.get("roa"), col("roa"),
                                  allcol("roa"))) / 2)
    # Risk: lower leverage and lower vol are safer, so rank the
    # negatives (same trick v1 uses for low-vol).
    lev_neg = -raw["leverage"] if raw.get("leverage") is not None else None
    vol_neg = -raw["vol"] if raw.get("vol") is not None else None
    r = clamp((_sector_quintile(lev_neg, [-x for x in col("leverage")
                                          if x is not None],
                                [-x for x in allcol("leverage")
                                 if x is not None])
               + _sector_quintile(vol_neg, [-x for x in col("vol")
                                            if x is not None],
                                  [-x for x in allcol("vol")
                                   if x is not None])) / 2)
    return {"q": q, "g": g, "v": v, "m": m, "r": r,
            "score": composite_score(q, g, v, m, r)}


def composite_score_6f(q, g, v, m, r, mom6):
    """Six-factor composite: v1's five factors plus standalone
    momentum (12-1) as its own 1-5 score, Valuation still
    double-weighted. Denominator 7 (Q+G+2V+M+R+Mom).
    """
    return round(((q + g + 2 * v + m + r + mom6) / 7 / 5) * 100)

