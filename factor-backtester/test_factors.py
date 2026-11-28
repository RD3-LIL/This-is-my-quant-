"""Unit tests for the pure scoring functions in factors.py.

Run: python3 test_factors.py
No network, no files, just numbers in, scores out.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from factors import (  # noqa: E402
    clamp, composite_score, extract_annual_facts, quintile_score,
    score_leverage, score_moat, score_quality, score_revenue_growth,
)


def check(name, got, want):
    assert got == want, f"{name}: got {got}, want {want}"
    print(f"  ok {name} = {got}")


# Quality: great cash conversion + high ROA is a 5.
check("quality great", score_quality(120, 100, 800), 5)
# Losing money is a 1, whatever else.
check("quality loss", score_quality(10, -5, 800), 1)
# No data at all is neutral, never invented.
check("quality no data", score_quality(None, None, None), 3)

# Growth: 3-year CAGR above 20% is a 5, shrinking is a 1.
check("growth fast", score_revenue_growth([100, 120, 145, 175]), 5)
check("growth shrinking", score_revenue_growth([100, 95, 90, 85]), 1)
check("growth one year", score_revenue_growth([100]), 3)

# Moat: fat margin + high ROA is a 5, always losing is a 1.
check("moat wide", score_moat([30, 32], [100, 100], [200, 200]), 5)
check("moat losses", score_moat([-5, -2], [100, 100], [200, 200]), 1)

# Leverage: low debt is safe (5), very high debt is risky (1).
check("leverage low", score_leverage(30, 100, 10), 5)
check("leverage high", score_leverage(95, 100, 10), 1)
check("leverage cash burn", score_leverage(30, 100, -5), 2)

# Quintile ranking: top fifth scores 5, bottom fifth scores 1.
check("quintile top", quintile_score(99, [10, 20, 30, 40, 99]), 5)
check("quintile bottom", quintile_score(5, [10, 20, 30, 40, 99]), 1)
check("quintile no data", quintile_score(None, [10, 20]), 3)

# Composite: the locked formula, Valuation double-weighted.
# Q5 G3 V5 M5 R3 -> (5+3+10+5+3)/6/5*100 = 87 (the AAPL example in MODEL_V1).
check("composite AAPL example", composite_score(5, 3, 5, 5, 3), 87)
check("composite clamp", clamp(9), 5)

# EDGAR extraction: 10-K only, latest filing wins per fiscal year,
# tag fallbacks work (old "Revenues" tag for 2018, new tag after).
blob = {"facts": {"us-gaap": {
    "Revenues": {"units": {"USD": [
        {"fy": 2018, "form": "10-K", "filed": "2018-11-05",
         "end": "2018-09-29", "val": 100},
        {"fy": 2018, "form": "10-Q", "filed": "2018-07-01",
         "end": "2018-06-30", "val": 999},
    ]}},
    "NetIncomeLoss": {"units": {"USD": [
        {"fy": 2018, "form": "10-K", "filed": "2018-11-05",
         "end": "2018-09-29", "val": 20},
        {"fy": 2019, "form": "10-K", "filed": "2019-11-01",
         "end": "2019-09-28", "val": 25},
    ]}},
}}}
rows = extract_annual_facts(blob)
assert len(rows) == 2, rows
assert rows[0]["revenue"] == 100, rows  # 10-K, not the 10-Q's 999
assert rows[0]["net_income"] == 20 and rows[1]["net_income"] == 25
print("  ok edgar extraction: 10-K only, per-year, fallback tags")

print("All factor tests passed.")
