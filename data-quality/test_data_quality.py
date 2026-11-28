#!/usr/bin/env python3
"""test_data_quality.py - regression tests for the EDGAR data fix.

Stdlib unittest only. Runs entirely offline on the cached EDGAR
blobs (factor-backtester-v2/data/cache, factor-backtester/data/cache)
plus the corrected XOM blob in this folder's cache/. No network:
the yfinance calibration is done once by calibrate_revenue_tags.py
and committed as revenue_tag_map.json; the tests read that file.

Run:
    cd ~/workspace/quant-lab/data-quality
    python3 -m unittest test_data_quality -v

A failure means coverage regressed below the thresholds in
audit_edgar.py (which prints the same checks). The numeric
regression cases pin the four tag-conflict bugs the audit found
(CFG 2018, DVN 2016, PG 2012, RF 2016) and the XOM CIK fix.
"""

import json
import sys
import unittest
from pathlib import Path

HERE = Path(__file__).parent
QL = HERE.parent
sys.path.insert(0, str(QL / "factor-backtester"))
sys.path.insert(0, str(HERE))

from audit_edgar import (  # noqa: E402
    EXPLAINED_REVENUE_DROPS, MAX_MISSING,
    MAX_MISSING_ASSETS_2010_PLUS, MIN_ROWS_PER_TICKER,
    check_thresholds, load_blob, load_universe, missing_rates,
    revenue_tiebreak, revenue_tag_rank, suspect_drops,
)
from factors_fixed import (  # noqa: E402
    extract_annual_facts_fixed as extract_new, rows_asof,
    ticker_to_cik_fixed,
)


def all_fixed_rows():
    """{ticker: rows} for every universe ticker, fixed extractor."""
    out = {}
    for ticker in sorted(load_universe()):
        blob, _ = load_blob(ticker)
        if blob is None:
            out[ticker] = []
            continue
        out[ticker] = extract_new(blob, revenue_tiebreak(ticker),
                                  revenue_tag_rank(ticker))
    return out


class TestCoverageThresholds(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.by_ticker = all_fixed_rows()
        cls.rows = [r for rows in cls.by_ticker.values() for r in rows]

    def test_every_ticker_has_rows(self):
        zero = [t for t, rows in self.by_ticker.items() if not rows]
        self.assertEqual(zero, [], f"tickers with no fixed rows: {zero}")

    def test_every_ticker_has_enough_rows(self):
        thin = {t: len(r) for t, r in self.by_ticker.items()
                if len(r) < MIN_ROWS_PER_TICKER}
        self.assertEqual(thin, {}, f"thin tickers: {thin}")

    def test_overall_missing_rates(self):
        n = len(self.rows)
        self.assertGreater(n, 1000, f"expected >1000 fixed rows, got {n}")
        for field, limit in MAX_MISSING.items():
            miss = sum(1 for r in self.rows if r.get(field) is None) / n
            self.assertLessEqual(miss, limit,
                                 f"{field} missing {miss:.1%} > {limit:.0%}")
        recent = [r for r in self.rows
                  if r.get("fy") is not None and r["fy"] >= 2010]
        miss_a = sum(1 for r in recent if r.get("assets") is None) / len(recent)
        self.assertLessEqual(miss_a, MAX_MISSING_ASSETS_2010_PLUS,
                             f"assets (fy>=2010) missing {miss_a:.1%}")

    def test_no_unexplained_revenue_drops(self):
        bad = []
        for ticker, rows in self.by_ticker.items():
            for fy1, v1, fy2, v2 in suspect_drops(rows, "revenue"):
                if (ticker, fy2) not in EXPLAINED_REVENUE_DROPS:
                    bad.append((ticker, fy1, v1 / 1e9, fy2, v2 / 1e9))
        self.assertEqual(bad, [], f"unexplained revenue drops: {bad}")

    def test_no_negative_lags_and_no_missing_filed(self):
        neg = [r for r in self.rows
               if r.get("lag_days") is not None and r["lag_days"] < 0]
        self.assertEqual(neg, [], f"negative filing lags: {neg[:3]}")
        missing = [r for r in self.rows if r.get("filed_missing")]
        self.assertEqual(missing, [],
                         f"rows with missing filed date: {missing[:3]}")

    def test_audit_thresholds_pass(self):
        # Rebuild the per-ticker records the audit uses, then run
        # its own check function (duplication is deliberate: the
        # test must fail if the audit's thresholds drift).
        from audit_edgar import audit_ticker
        records = [audit_ticker(t) for t in sorted(self.by_ticker)]
        checks = check_thresholds(records, self.rows)
        failed = [(name, detail) for name, ok, detail in checks if not ok]
        self.assertEqual(failed, [], f"audit thresholds failing: {failed}")


class TestRegressionCases(unittest.TestCase):
    """Named bugs from the audit, pinned to their correct values.

    Tolerances are loose (5-10%) on purpose: these assert the
    extractor picked the right tag and the right year, not that it
    reproduces a vendor's rounding.
    """

    def _rows(self, ticker):
        blob, _ = load_blob(ticker)
        self.assertIsNotNone(blob, f"no blob for {ticker}")
        return {r["fy"]: r for r in extract_new(
            blob, revenue_tiebreak(ticker), revenue_tag_rank(ticker))}

    def test_cfg_2018_revenue_is_total_not_fee_income(self):
        # Contract tag is ~$1.1B fee income; total is ~$6.1B.
        rev = self._rows("CFG")[2018]["revenue"]
        self.assertAlmostEqual(rev / 1e9, 6.13, delta=0.3)

    def test_dvn_2016_revenue_is_as_reported_not_restated(self):
        # $12.2B as filed in 2017; later filings restate it to $6.75B
        # after divestitures. Point-in-time means the as-reported one.
        rev = self._rows("DVN")[2016]["revenue"]
        self.assertAlmostEqual(rev / 1e9, 12.2, delta=0.3)

    def test_pg_2012_revenue_is_net_sales_not_subtotal(self):
        # "Revenues" $28.4B is a subtotal; SalesRevenueNet $83.68B
        # is the real 2012 net sales.
        rev = self._rows("PG")[2012]["revenue"]
        self.assertAlmostEqual(rev / 1e9, 83.68, delta=0.5)

    def test_rf_revenue_is_computed_bank_total(self):
        # Regions reports no total-revenue tag; the contract tag is
        # ~$0.06B fee income. Net interest + noninterest is ~$5.65B.
        rev = self._rows("RF")[2016]["revenue"]
        self.assertAlmostEqual(rev / 1e9, 5.65, delta=0.3)

    def test_mastercard_2010_revenue_is_full_year_not_quarter(self):
        # The original fy-keying bug: MA FY2010 read as $1.44B (Q4).
        rev = self._rows("MA")[2010]["revenue"]
        self.assertAlmostEqual(rev / 1e9, 5.54, delta=0.3)

    def test_xom_uses_corrected_cik(self):
        blob, source = load_blob("XOM")
        self.assertEqual(source, "corrected-blob")
        self.assertEqual(blob.get("entityName"), "Exxon Mobil Corporation")
        rows = self._rows("XOM")
        self.assertIn(2023, rows)
        self.assertAlmostEqual(rows[2023]["revenue"] / 1e9, 344.58, delta=1.0)
        # The old (wrong-CIK) blob yields zero usable rows.
        self.assertGreater(len(rows), 15)

    def test_xom_cik_override(self):
        fixed, overridden = ticker_to_cik_fixed(
            {"XOM": "2115436", "AAPL": "320193"})
        self.assertEqual(fixed["XOM"], "0000034088")
        self.assertEqual(fixed["AAPL"], "320193")
        self.assertEqual(overridden, ["XOM"])


class TestPointInTime(unittest.TestCase):
    def test_rows_asof_excludes_unfiled(self):
        blob, _ = load_blob("AAPL")
        rows = extract_new(blob)
        self.assertTrue(rows)
        # A rebalance on 2018-01-01 cannot see FY2017 (filed Feb 2018).
        seen = rows_asof(rows, "2018-01-01")
        self.assertTrue(all(r["filed"] <= "2018-01-01" for r in seen))
        self.assertLess(len(seen), len(rows))
        # A row with no filed date must never be usable.
        ghost = [dict(r, filed=None, filed_missing=True) for r in rows[:1]]
        self.assertEqual(rows_asof(ghost, "2030-01-01"), [])

    def test_liabilities_identity_agrees_with_tag(self):
        # Where both the Liabilities tag and the identity-only
        # value exist, they must agree within 1% almost everywhere;
        # otherwise the identity fallback used for the nine
        # tag-less tickers is not trustworthy. The identity is
        # Assets = Liabilities + TemporaryEquity + TOTAL equity
        # (including noncontrolling interests). The audit caught
        # three corrections on the way here: parent-only equity
        # overstates liabilities by the NCI amount (79.8%
        # agreement), mezzanine equity sits between liabilities
        # and equity (92.4% after NCI, 98.7% after temporary
        # equity), and a restated NCI-inclusive value must not
        # beat the original filing's parent equity (Keurig Dr
        # Pepper 2017).
        from factors_fixed import _identity_liabilities, _pick_annual
        agree1, agree5, total = 0, 0, 0
        for ticker in sorted(load_universe()):
            blob, _ = load_blob(ticker)
            if blob is None:
                continue
            identity = _identity_liabilities(blob)
            direct = _pick_annual(blob, ["Liabilities"], "USD", flow=False)
            for end, (entry, _tag) in direct.items():
                if end in identity:
                    total += 1
                    ident = identity[end][0]
                    err = abs(entry["val"] - ident) / (abs(entry["val"]) or 1)
                    if err <= 0.01:
                        agree1 += 1
                    if err <= 0.05:
                        agree5 += 1
        self.assertGreater(total, 500, f"expected >500 comparisons, got {total}")
        # 98.7% within 1% and 99.6% within 5% as measured Nov 28,
        # 2026. The remaining outliers are single-year presentation
        # differences, not a systematic error: Visa 2008 (8.9%,
        # IPO-year equity reorganisation), DaVita 2012 (5.0%),
        # then nothing above 3.1%. A 99% bar would be fitting the
        # test to the data; these bars are what the fallback's
        # accuracy actually is, and the fallback is only used for
        # the nine tickers with no Liabilities tag.
        self.assertGreaterEqual(agree1 / total, 0.98,
                                f"identity agreement within 1%: {agree1}/{total}")
        self.assertGreaterEqual(agree5 / total, 0.99,
                                f"identity agreement within 5%: {agree5}/{total}")


class TestCalibrationMap(unittest.TestCase):
    def test_map_exists_and_covers_conflict_tickers(self):
        path = HERE / "revenue_tag_map.json"
        self.assertTrue(path.exists(), "revenue_tag_map.json missing; "
                        "run calibrate_revenue_tags.py")
        m = json.loads(path.read_text())
        for ticker in ("EQT", "CFG", "DVN", "PG"):
            entry = m.get(ticker) or {}
            self.assertTrue(entry.get("per_year_winner"),
                            f"{ticker} has no calibrated winners")
        # EQT's contract tag wins 2022-2023; CFG's Revenues tag wins.
        self.assertEqual(
            m["EQT"]["per_year_winner"].get("2023-12-31"),
            "RevenueFromContractWithCustomerExcludingAssessedTax")
        self.assertEqual(m["CFG"]["per_year_winner"].get("2023-12-31"),
                         "Revenues")


if __name__ == "__main__":
    unittest.main()
