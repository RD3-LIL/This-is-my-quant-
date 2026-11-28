"""
factors_fixed.py - corrected EDGAR Company Facts extraction.

This is a drop-in replacement for the extraction half of
``factor-backtester/factors.py`` (and the identical copy in
``factor-backtester-v2/factors_v2.py``). The scoring functions
(score_quality, score_revenue_growth, score_moat, score_leverage,
composite_score, quintile_score) are NOT changed here: they were
correct, they were just being fed wrong numbers. Import the scorers
from factors.py and the extraction from here.

What was wrong with the old extractor (proven by the audit in
audit_edgar.py, all numbers from the cached EDGAR blobs):

1. It keyed every value by EDGAR's ``fy`` field. ``fy`` is the fiscal
   year of the *filing*, not of the value. A 10-K filed in FY2010
   contains comparative columns for 2008, 2009 and 2010, plus
   quarterly breakdowns, all tagged fy=2010, fp=FY. Keying by ``fy``
   and keeping the latest-filed entry therefore picked an arbitrary
   row out of ~11 candidates per year, often a *quarterly* value:
   Mastercard FY2010 revenue came out as $1.44B (Q4) instead of
   $5.54B (full year), Accenture FY2010 as $5.83B instead of $23.1B.
   Across the 32-ticker v1 universe the old extractor produced 15
   revenue drops of more than 50% year-on-year that are pure
   contamination. The fix: key by period-end date (``end``) and keep
   only annual rows, identified by their duration: a flow value
   (revenue, income, cash flow) is annual when (end - start) is
   300-400 days (365, or 370 for a 53-week year); quarterly rows
   are ~90 days and are dropped. Stock values (assets, liabilities,
   shares) have no ``start`` and are point-in-time, so no duration
   filter applies to them.

2. It picked the latest-filed entry across *all* fallback tags.
   When a filer switches tags (Mastercard: "Revenues" to 2014,
   "SalesRevenueNet" 2015-2017, contract-revenue tag from 2018),
   mixing tags by filed date can take a value from the wrong tag
   for that year. And latest-filed across years is wrong for
   point-in-time use in the first place: later 10-Ks restate
   prior years down after divestitures (Devon: 2016 Revenues
   $12.2B as filed in 2017, $6.75B as restated in 2019; DaVita:
   2015 $13.78B as filed in 2016, $9.98B as restated in 2018;
   P&G: 2012 SalesRevenueNet $83.68B as filed in 2012, $82.01B
   as filed in 2014). The fix: per end-date, the EARLIEST-filed
   annual row wins (the as-reported value the market could have
   known); ties in the same filing are broken by a per-ticker
   calibration against yfinance Total Revenue (see
   calibrate_revenue_tags.py and revenue_tag_map.json), then by
   tag priority.

3. The SEC ticker file maps XOM to the wrong company. SEC's own
   company_tickers.json has exactly one XOM entry and it is CIK
   2115436, "ExxonMobil Holdings Corp", a subsidiary whose EDGAR
   blob is 127 KB and yields zero usable annual rows. The real
   Exxon Mobil Corporation is CIK 34088 and does not appear in
   that file under any ticker. The fix: TICKER_CIK_OVERRIDES below
   (XOM -> 0000034088), verified by entityName "Exxon Mobil
   Corporation" and a 3.1 MB blob with full financials. The audit
   also checks every other ticker's blob actually yields rows, so
   a second bad mapping cannot hide: BAC's blob is labelled
   "BofA Finance LLC" (the latest filer's name) yet CIK 70858 is
   correct and its revenue checks out, so the audit flags on data,
   not on the name string.

4. Liabilities were missing for 155 of 505 v1 rows (31%). Nine
   tickers (AMZN, WMT, ORCL, AMD, ABBV, LLY, MRK, KO, ACN) have
   no "Liabilities" tag at all: they report LiabilitiesCurrent
   (+ LiabilitiesNoncurrent). The old code fell back to a neutral
   Risk score of 3 for all of them, every year. The fix, in
   priority order: "Liabilities" tag; LiabilitiesCurrent +
   LiabilitiesNoncurrent at the same end date; Assets minus
   total StockholdersEquity at the same end date (the accounting
   identity). Total equity means
   StockholdersEquityIncludingPortionAttributableToNoncontrolling-
   Interest when present: the identity is Assets = Liabilities +
   total equity, and parent-only equity overstates liabilities
   by the noncontrolling-interest amount (DaVita disagrees by
   up to 9% on parent-only equity and agrees to 0.0% on total
   equity; the audit caught this in review). The source is
   recorded per row in ``liabilities_source``. Where both the
   tag and the identity exist the audit checks they agree
   within 1%.

5. Shares outstanding were missing for 64 of 505 v1 rows (13%):
   META 14/14, ACN 17/17, V 17/18, MA 16/17. The dei cover-page
   tag EntityCommonStockSharesOutstanding is a point-in-time
   series (one value per filing, 10-K or 10-Q, keyed by filed
   date), not an annual FY series, so filtering it to form 10-K
   and keying by ``fy`` recovered almost nothing. META has no dei
   shares tag at all (multiple share classes). The fix: shares
   for a fiscal year are the latest dei cover-page value filed on
   or before that year's 10-K filing date; failing that, the
   weighted-average basic shares for that fiscal year
   (us-gaap WeightedAverageNumberOfSharesOutstandingBasic, the
   same number EPS is computed from); failing that, the us-gaap
   CommonStockSharesOutstanding annual value. The source is
   recorded per row in ``shares_source``. Weighted-average shares
   are an approximation for market cap, and are labelled as such.

6. Filing-date lag was already enforced by backtest.py
   (``filed <= asof``), but rows with a missing ``filed`` date
   were silently usable in some paths and the lag was never
   measured. The fix: every row carries ``filed`` and
   ``lag_days`` (filed minus end); rows with no ``filed`` are
   flagged ``filed_missing=True`` and must be excluded from
   point-in-time use (see rows_asof). The audit reports the lag
   distribution and fails on negative lags.

What this does NOT fix (still open, see README.md):
- Survivorship bias. Dead companies are still absent from the
  universe; free data does not supply them. This module makes the
  numbers for the *living* companies correct, it does not resurrect
  the dead ones.
- Banks' operating cash flow is noisy and largely meaningless as
  a quality signal (JPM/BAC OCF swings tens of billions year to
  year). That is a scoring problem, not an extraction problem.
- The RED-flag veto from MODEL_V1 is still not rebuilt.

Usage in backtest.py (three lines):
    from factors_fixed import extract_annual_facts_fixed as extract_annual_facts
    from factors_fixed import ticker_to_cik_fixed  # apply in data.py
    # and use rows_asof(rows, asof) instead of the inline filed filter.
"""

from datetime import date

# ---------------------------------------------------------------------------
# CIK overrides: tickers SEC's company_tickers.json maps to the wrong
# entity. Verified against entityName + blob contents, see module doc.
# ---------------------------------------------------------------------------
TICKER_CIK_OVERRIDES = {
    # SEC file: XOM -> 2115436 "ExxonMobil Holdings Corp" (127 KB blob,
    # zero usable rows). Real company: CIK 34088, "Exxon Mobil Corp".
    "XOM": "0000034088",
}


def ticker_to_cik_fixed(mapping):
    """Apply TICKER_CIK_OVERRIDES to a ticker->CIK mapping.

    Returns (fixed_mapping, overridden_tickers). The input mapping is
    not mutated. ``mapping`` is the dict data.py builds from SEC's
    company_tickers.json.
    """
    fixed = dict(mapping)
    overridden = []
    for ticker, cik in TICKER_CIK_OVERRIDES.items():
        if fixed.get(ticker) != cik:
            fixed[ticker] = cik
            overridden.append(ticker)
    return fixed, overridden


# ---------------------------------------------------------------------------
# Tag lists. Order is priority within one field: the first tag that has
# an annual row for a given end date supplies that date's value.
# ---------------------------------------------------------------------------
FIELD_TAGS = {
    # Order is the DEFAULT priority (used only to break ties when
    # two tags report the same end date in the same filing). The
    # primary selector is earliest filed date (see _pick_annual):
    # the original 10-K's values are what the market could have
    # known, later filings' values for the same year are
    # restatements. HealthCareOrganizationRevenue is last on
    # purpose: it is a total only for healthcare filers that report
    # no standard revenue tag in early years (DaVita pre-2016).
    "revenue": ["RevenueFromContractWithCustomerExcludingAssessedTax",
                "RevenueFromContractWithCustomerIncludingAssessedTax",
                "Revenues", "SalesRevenueNet", "SalesRevenueGoodsNet",
                "SalesRevenueServicesNet",
                "HealthCareOrganizationRevenue"],
    "net_income": ["NetIncomeLoss", "ProfitLoss",
                   "NetIncomeLossAvailableToCommonStockholdersBasic"],
    "assets": ["Assets"],
    "liabilities": ["Liabilities"],
    "liabilities_current": ["LiabilitiesCurrent"],
    "liabilities_noncurrent": ["LiabilitiesNoncurrent"],
    "equity": ["StockholdersEquity"],
    # Identity for the liabilities fallback (see _liabilities_by_end):
    # Assets = Liabilities + StockholdersEquityIncludingPortion...
    # (total equity INCLUDING noncontrolling interests). Using the
    # parent-only StockholdersEquity overstates liabilities by the
    # NCI amount: DaVita, Nucor and Exxon disagree with the
    # Liabilities tag by up to 9% on parent-only equity and agree
    # to 0.0% on total equity, so the identity must prefer the
    # including-NCI tag.
    "equity_incl_nci": ["StockholdersEquityIncludingPortionAttributableToNoncontrollingInterest"],
    # Mezzanine equity: noncontrolling interests subject to put
    # provisions are presented between liabilities and equity.
    # The tag name changed over time: "TemporaryEquityCarrying-
    # Amount" in older filings (DaVita $0.38B in 2010),
    # "RedeemableNoncontrollingInterestEquityCarryingAmount" in
    # recent ones (DaVita $1.70B in 2024). The full identity is
    # Assets = Liabilities + TemporaryEquity + total equity, so
    # the liabilities fallback must subtract it too when present.
    "temp_equity": ["TemporaryEquityCarryingAmount",
                    "RedeemableNoncontrollingInterestEquityCarryingAmount"],
    "ebit": ["OperatingIncomeLoss"],
    # OCF: "NetCashProvidedByOperatingActivities" (no "UsedIn") is the
    # tag many filers actually use; the old list did not include it.
    "ocf": ["NetCashProvidedByUsedInOperatingActivitiesContinuingOperations",
            "NetCashProvidedByUsedInOperatingActivities",
            "NetCashProvidedByOperatingActivities"],
    "shares": ["CommonStockSharesOutstanding"],
    "shares_wavg": ["WeightedAverageNumberOfSharesOutstandingBasic"],
    # Bank total revenue is not a single tag: it is net interest
    # income plus noninterest income (see _bank_revenue_by_end).
    "net_interest_income": ["InterestRevenueExpenseNet"],
    "gross_interest_income": ["InterestAndDividendIncomeOperating"],
    "interest_expense": ["InterestExpense"],
    "noninterest_income": ["NoninterestIncome"],
}
SHARES_DEI_TAGS = ["EntityCommonStockSharesOutstanding"]

# Annual flow values span a full fiscal year: 365 days, or up to 370
# for a 53-week year. Quarterly values span ~90 days. Anything
# outside 300-400 days is not an annual flow value.
ANNUAL_MIN_DAYS = 300
ANNUAL_MAX_DAYS = 400


def _parse_date(s):
    try:
        return date.fromisoformat(s) if s else None
    except ValueError:
        return None


def _duration_days(entry):
    """Days covered by a flow entry, or None for point-in-time rows."""
    start = _parse_date(entry.get("start"))
    end = _parse_date(entry.get("end"))
    if start is None or end is None:
        return None
    return (end - start).days


def _pick_annual(facts, tag_list, unit, namespace="us-gaap", flow=True,
                 tiebreak=None):
    """Annual 10-K entries for a field, as {end_date: (entry, tag)}.

    Rules, in order:
    - form must be 10-K and fp must be FY (fiscal-year period).
    - flow items (revenue, income, cash flow) must span 300-400
      days, so quarterly values in the same 10-K are dropped.
    - stock items (assets, liabilities, shares) have no duration.
    - EARLIEST filed wins for an end date. The original 10-K's
      values are what the market could have known on the filing
      date; later 10-Ks' values for the same year are restatements
      (divestitures, reclassifications), and using them at earlier
      rebalance dates would be lookahead. The old code did the
      opposite (latest filed wins) and also keyed by ``fy``.
    - ties (two tags reporting the same end date in the same
      filing) are broken by ``tiebreak``, an optional
      {end_date: preferred_tag} map from calibrate_revenue_tags.py
      (learned from yfinance Total Revenue), then by tag priority.
    """
    ns = facts.get("facts", {}).get(namespace, {})
    tiebreak = tiebreak or {}
    best = {}  # end -> (filed, tiebreak_rank, tag_priority, entry, tag)
    for prio, tag in enumerate(tag_list):
        fact = ns.get(tag)
        if not fact:
            continue
        for u, rows in fact.get("units", {}).items():
            if u != unit:
                continue
            for e in rows:
                if e.get("form") != "10-K" or e.get("fp") != "FY":
                    continue
                if e.get("val") is None:
                    continue
                end = e.get("end")
                if not end:
                    continue
                if flow:
                    dur = _duration_days(e)
                    if dur is None or not (ANNUAL_MIN_DAYS <= dur <= ANNUAL_MAX_DAYS):
                        continue
                filed = e.get("filed", "")
                rank = 0 if tiebreak.get(end) == tag else 1
                cand = (filed, rank, prio, e, tag)
                cur = best.get(end)
                if cur is None or cand[:3] < cur[:3]:
                    best[end] = cand
    return {end: (entry, tag) for end, (_, _, _, entry, tag) in best.items()}


def _all_annual_candidates(facts, tag_list, unit, namespace="us-gaap",
                           flow=True):
    """All annual candidates per end date, for conflict detection.

    Returns {end: [(filed, tag, value), ...]} sorted by filed date.
    Used by the audit to find end dates where two tags disagree.
    """
    ns = facts.get("facts", {}).get(namespace, {})
    out = {}
    for tag in tag_list:
        fact = ns.get(tag)
        if not fact:
            continue
        for u, rows in fact.get("units", {}).items():
            if u != unit:
                continue
            for e in rows:
                if e.get("form") != "10-K" or e.get("fp") != "FY":
                    continue
                if e.get("val") is None:
                    continue
                end = e.get("end")
                if not end:
                    continue
                if flow:
                    dur = _duration_days(e)
                    if dur is None or not (ANNUAL_MIN_DAYS <= dur <= ANNUAL_MAX_DAYS):
                        continue
                out.setdefault(end, []).append(
                    (e.get("filed", ""), tag, e["val"]))
    for end in out:
        out[end].sort()
    return out


def _pick_revenue(facts, tiebreak=None, tag_rank=None):
    """Annual revenue per end date, as {end_date: (entry, tag)}.

    Same annual-row rules as _pick_annual, but the per-end choice
    is sequential, because the right tag is sticky per filer and
    the tag that carries total revenue can switch over time:

    1. Earliest filed wins across filings (as-reported values,
       no restatement lookahead).
    2. Same-filing ties (two tags reporting the same end date in
       the same 10-K, differing by >5%) are broken, in order, by:
       a. the calibrated per-year winner (yfinance Total Revenue,
          ``tiebreak`` from calibrate_revenue_tags.py), where one
          exists for that year;
       b. tag continuity: the tag that supplied the previous
          year's revenue, if it has a candidate this year
          (filers keep using the same tag year to year; a
          same-filing conflict is usually a subtotal tag, e.g.
          a bank's contract fee-income tag, sitting next to the
          total tag);
       c. the per-ticker tag ranking (``tag_rank``, calibration
          match counts), then the global priority list.
    Returns entries as minimal {"val", "filed", "end"} dicts, the
    same shape extract_annual_facts_fixed expects from _pick_annual.
    """
    tiebreak = tiebreak or {}
    tag_rank = tag_rank or {}
    cands = _all_annual_candidates(facts, FIELD_TAGS["revenue"], "USD", flow=True)
    out = {}
    prev_tag = None
    for end in sorted(cands):
        rows = cands[end]
        earliest = min(f for f, _, _ in rows)
        by_tag = {}
        for f, tag, val in rows:
            if f == earliest:
                by_tag.setdefault(tag, val)
        if len(by_tag) == 1:
            tag = next(iter(by_tag))
        elif tiebreak.get(end) in by_tag:
            tag = tiebreak[end]
        elif prev_tag in by_tag:
            tag = prev_tag
        else:
            tag = min(by_tag, key=lambda t: (
                tag_rank.get(t, 999), FIELD_TAGS["revenue"].index(t)))
        out[end] = ({"val": by_tag[tag], "filed": earliest, "end": end}, tag)
        prev_tag = tag
    return out


# Revenue tags used ONLY to fill years no standard tag covers.
# They are never allowed to compete with a standard tag: a utility
# total (AES ElectricUtilityRevenue, PPL
# RegulatedAndUnregulatedOperatingRevenue) is a real total for
# those filers' early years, but the same tag name can be a segment
# subtotal elsewhere, so it is gap-only. AES 2008 is ~4% below the
# known total ($15.36B vs $16.07B); documented in README.md.
GAP_REVENUE_TAGS = ["ElectricUtilityRevenue",
                    "RegulatedAndUnregulatedOperatingRevenue"]


def _bank_revenue_by_end(facts):
    """Total revenue for banks, computed, as {end: (value, source)}.

    Banks report no single total-revenue tag. Total revenue is net
    interest income plus noninterest income. Two ways to get net
    interest income, tried in order: the "InterestRevenueExpenseNet"
    tag (recent years), else gross interest income minus interest
    expense (older years). Both were verified against yfinance
    Total Revenue for Regions Financial (2021-2025 agree to <1%).
    Returns {} for non-banks (tags absent).
    """
    nii = _pick_annual(facts, FIELD_TAGS["net_interest_income"], "USD", flow=True)
    gross = _pick_annual(facts, FIELD_TAGS["gross_interest_income"], "USD", flow=True)
    expense = _pick_annual(facts, FIELD_TAGS["interest_expense"], "USD", flow=True)
    nonint = _pick_annual(facts, FIELD_TAGS["noninterest_income"], "USD", flow=True)
    out = {}
    for end in sorted(set(nii) | set(gross) | set(nonint)):
        if end in nii and end in nonint:
            out[end] = (nii[end][0]["val"] + nonint[end][0]["val"],
                        "bank-net-interest+noninterest")
        elif end in gross and end in expense and end in nonint:
            out[end] = (gross[end][0]["val"] - expense[end][0]["val"]
                        + nonint[end][0]["val"],
                        "bank-gross-interest-expense+noninterest")
    return out


def _earliest_of(a, b):
    """Merge two {end: (entry, tag)} picks by earliest filed date.

    Used to choose between the parent-only and the NCI-inclusive
    equity tags for one end date: both lines coexist in a normal
    filing (prefer the inclusive one on a tie), but a restated
    value that only exists in a later filing must not beat the
    original filing's value. Keurig Dr Pepper 2017: parent equity
    $2.45B filed 2018, NCI-inclusive $7.40B filed 2021 (post-merger
    restatement); earliest wins, the identity then agrees exactly.
    """
    out = {}
    for end in set(a) | set(b):
        ca, cb = a.get(end), b.get(end)
        if ca and cb:
            out[end] = cb if cb[0].get("filed", "") <= ca[0].get("filed", "") else ca
        else:
            out[end] = ca or cb
    return out


def _identity_liabilities(facts):
    """Liabilities from the accounting identity only, no tag.

    Assets minus total equity minus temporary (mezzanine) equity,
    per end date. This is the third tier of _liabilities_by_end
    and the thing the audit validates against the "Liabilities"
    tag where both exist. Returns {end: (value, source)}.
    """
    assets = _pick_annual(facts, FIELD_TAGS["assets"], "USD", flow=False)
    equity = _pick_annual(facts, FIELD_TAGS["equity"], "USD", flow=False)
    equity_nci = _pick_annual(facts, FIELD_TAGS["equity_incl_nci"], "USD", flow=False)
    temp_equity = _pick_annual(facts, FIELD_TAGS["temp_equity"], "USD", flow=False)
    equity_best = _earliest_of(equity, equity_nci)
    out = {}
    for end in sorted(set(assets) & set(equity_best)):
        entry, tag = equity_best[end]
        value = assets[end][0]["val"] - entry["val"]
        parts = ["Assets-SE+NCI" if tag == FIELD_TAGS["equity_incl_nci"][0]
                 else "Assets-SE"]
        if end in temp_equity:
            value -= temp_equity[end][0]["val"]
            parts.append("TempEq")
        out[end] = (value, "-".join(parts))
    return out


def _liabilities_by_end(facts):
    """Total liabilities per end date, with source recorded.

    Priority: "Liabilities" tag; LiabilitiesCurrent +
    LiabilitiesNoncurrent at the same end date; Assets minus
    total equity at the same end date (accounting identity, see
    _identity_liabilities). Returns {end: (value, source)}.
    """
    direct = _pick_annual(facts, FIELD_TAGS["liabilities"], "USD", flow=False)
    cur = _pick_annual(facts, FIELD_TAGS["liabilities_current"], "USD", flow=False)
    noncur = _pick_annual(facts, FIELD_TAGS["liabilities_noncurrent"], "USD", flow=False)
    identity = _identity_liabilities(facts)
    out = {}
    ends = set(direct) | set(cur) | set(identity)
    for end in sorted(ends):
        if end in direct:
            out[end] = (direct[end][0]["val"], "Liabilities")
        elif end in cur and end in noncur:
            out[end] = (cur[end][0]["val"] + noncur[end][0]["val"],
                        "Current+Noncurrent")
        elif end in identity:
            out[end] = identity[end]
        # Otherwise: no usable total. Leave it missing and say so in
        # the audit, rather than using current-only (which understates
        # liabilities by the whole long-term book).
    return out


def _shares_cover_series(facts):
    """dei cover-page shares outstanding, as [(filed, value)] sorted
    by filed date. Cover values are point-in-time (one per filing,
    10-K or 10-Q), so they are keyed by filed date, not by fy.
    """
    ns = facts.get("facts", {}).get("dei", {})
    series = []
    for tag in SHARES_DEI_TAGS:
        fact = ns.get(tag)
        if not fact:
            continue
        for u, rows in fact.get("units", {}).items():
            if u != "shares":
                continue
            for e in rows:
                if e.get("val") is None or not e.get("filed"):
                    continue
                series.append((e["filed"], e["val"]))
    # Latest value wins on duplicate filed dates.
    by_filed = {}
    for filed, val in series:
        by_filed[filed] = val
    return sorted(by_filed.items())


def extract_annual_facts_fixed(facts, revenue_tiebreak=None,
                               revenue_tag_rank=None):
    """Turn one EDGAR companyfacts blob into annual rows, oldest first.

    Each row: fy (year of the period-end date, NOT EDGAR's ``fy``
    field), end, filed, lag_days, the raw dollar figures, and a
    ``*_source`` note for liabilities and shares. A row is kept if
    it has at least revenue or net income. Rows with no ``filed``
    date are kept but flagged filed_missing=True: they cannot be
    used point-in-time (see rows_asof).

    ``revenue_tiebreak`` and ``revenue_tag_rank`` come from
    revenue_tag_map.json (calibrate_revenue_tags.py, learned from
    yfinance Total Revenue). They only break same-filing ties;
    earliest filed still wins across filings. Either may be None,
    in which case tag continuity, then the global priority list,
    decides ties.

    Returns [] if the blob has nothing usable.
    """
    if not facts:
        return []
    cols = {}
    for field in ("net_income", "ebit", "ocf"):
        cols[field] = _pick_annual(facts, FIELD_TAGS[field], "USD", flow=True)
    # Assets are a point-in-time stock value (no start/end duration),
    # so they must NOT go through the annual-duration filter: with
    # flow=True every assets row was dropped (100% missing in the
    # first audit run). Same for shares below.
    cols["assets"] = _pick_annual(facts, FIELD_TAGS["assets"], "USD", flow=False)
    cols["revenue"] = _pick_revenue(facts, revenue_tiebreak, revenue_tag_rank)
    cols["shares_usgaap"] = _pick_annual(facts, FIELD_TAGS["shares"],
                                         "shares", flow=False)
    cols["shares_wavg"] = _pick_annual(facts, FIELD_TAGS["shares_wavg"],
                                       "shares", flow=True)
    liabilities = _liabilities_by_end(facts)
    bank_revenue = _bank_revenue_by_end(facts)
    gap_revenue = _pick_annual(facts, GAP_REVENUE_TAGS, "USD", flow=True)
    cover = _shares_cover_series(facts)
    # Revenue conflicts: end dates where two tags give annual values
    # differing by more than 5%. Recorded on the row so the audit
    # can count them; the chosen value follows the picker rules.
    rev_candidates = _all_annual_candidates(facts, FIELD_TAGS["revenue"],
                                            "USD", flow=True)
    conflicts = {}
    for end, cands in rev_candidates.items():
        vals = {}
        for _filed, tag, val in cands:
            vals.setdefault(tag, val)
        vs = list(vals.values())
        if len(vs) >= 2 and max(vs) > 0 and (max(vs) - min(vs)) / max(vs) > 0.05:
            conflicts[end] = ";".join(
                f"{tag}={val / 1e9:.2f}B" for tag, val in sorted(vals.items()))

    ends = set()
    for col in cols.values():
        ends |= set(col)
    ends |= set(liabilities) | set(bank_revenue)
    rows = []
    for end in sorted(ends):
        end_d = _parse_date(end)
        fy = end_d.year if end_d else None
        row = {"fy": fy, "end": end}
        # Filed date: prefer the revenue entry's, else net income,
        # else any field's entry for this end date (they share a
        # 10-K, so they normally agree exactly).
        filed = None
        filed_source = None
        for field in ("revenue", "net_income", "assets", "ebit", "ocf"):
            entry = cols[field].get(end)
            if entry and entry[0].get("filed"):
                filed, filed_source = entry[0]["filed"], field
                break
        if filed is None:
            for field, col in cols.items():
                entry = col.get(end)
                if entry and entry[0].get("filed"):
                    filed, filed_source = entry[0]["filed"], field
                    break
        row["filed"] = filed
        row["filed_source"] = filed_source
        row["filed_missing"] = filed is None
        filed_d = _parse_date(filed)
        row["lag_days"] = ((filed_d - end_d).days
                           if filed_d and end_d else None)
        for field in ("revenue", "net_income", "assets", "ebit", "ocf"):
            entry = cols[field].get(end)
            row[field] = entry[0]["val"] if entry else None
        # Revenue: bank-computed fallback where no standard tag
        # supplied the year (Regions Financial and other banks
        # report no single total-revenue tag), and gap-only utility
        # tags (AES, PPL early years) where nothing else exists.
        row["revenue_source"] = (cols["revenue"][end][1]
                                 if end in cols["revenue"] else None)
        if row["revenue"] is None and end in bank_revenue:
            row["revenue"], row["revenue_source"] = bank_revenue[end]
        if row["revenue"] is None and end in gap_revenue:
            row["revenue"] = gap_revenue[end][0]["val"]
            row["revenue_source"] = gap_revenue[end][1] + " (gap-only)"
        # Bank override: a standard tag value that disagrees with
        # the computed bank total by more than 20% is a subtotal
        # tag (Regions: the contract fee-income tag, ~$0.1B in
        # 2016, vs the computed $5.65B total). Trust the computed
        # total and record the override in revenue_conflict.
        if row["revenue"] is not None and end in bank_revenue:
            computed, _src = bank_revenue[end]
            if computed > 0 and abs(row["revenue"] - computed) / computed > 0.20:
                row["revenue_conflict"] = (
                    f"bank-override: {row['revenue_source']}="
                    f"{row['revenue'] / 1e9:.2f}B vs computed="
                    f"{computed / 1e9:.2f}B")
                row["revenue"], row["revenue_source"] = bank_revenue[end]
        if row["revenue"] is None:
            row["revenue_source"] = "missing"
        if end in conflicts:
            row["revenue_conflict"] = (
                (row.get("revenue_conflict") + "; " if row.get("revenue_conflict") else "")
                + conflicts[end])
        # Liabilities, with source.
        if end in liabilities:
            row["liabilities"], row["liabilities_source"] = liabilities[end]
        else:
            row["liabilities"], row["liabilities_source"] = None, "missing"
        # Shares: latest dei cover value filed on or before this
        # row's filing date; else weighted-average basic shares for
        # this end date; else the us-gaap annual shares value.
        shares, shares_source = None, "missing"
        if filed:
            prior = [v for f, v in cover if f <= filed]
            if prior:
                shares, shares_source = prior[-1], "dei-cover"
        if shares is None and end in cols["shares_wavg"]:
            shares = cols["shares_wavg"][end][0]["val"]
            shares_source = "weighted-avg-basic"
        if shares is None and end in cols["shares_usgaap"]:
            shares = cols["shares_usgaap"][end][0]["val"]
            shares_source = "us-gaap"
        row["shares"] = shares
        row["shares_source"] = shares_source
        if row.get("revenue") is None and row.get("net_income") is None:
            continue
        rows.append(row)
    return rows


def rows_asof(rows, asof):
    """Rows usable at a rebalance date: filed on or before ``asof``.

    ``asof`` is a "YYYY-MM-DD" string or a date. Rows with no filed
    date are excluded: without a filing date you cannot prove the
    numbers were public yet, so they must not be used.
    """
    asof_s = asof.strftime("%Y-%m-%d") if hasattr(asof, "strftime") else str(asof)
    return [r for r in rows
            if r.get("filed") and r["filed"] <= asof_s]
