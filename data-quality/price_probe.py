#!/usr/bin/env python3
"""price_probe.py - test free price availability for delisted tickers.

Run with the pairs-scanner venv python (has yfinance 1.8.0):
    ~/workspace/quant-lab/pairs-scanner/.venv/bin/python price_probe.py

For each ticker, try yf.Ticker(t).history(period="max") and record
rows, first date, last date, and any error. No prices are invented:
an empty history is recorded as empty, not filled in.
Results go to results/price_probe.csv and results/price_probe.json.
"""
import csv
import json
from pathlib import Path

import yfinance as yf

HERE = Path(__file__).parent
RESULTS = HERE / "results"
RESULTS.mkdir(exist_ok=True)

# (ticker, group, note) - groups: dead_acquired, failed, demoted_trading, control
TICKERS = [
    # v2 attempted, reported as no history in the v2 build
    ("ATVI", "dead_acquired", "Acquired by Microsoft, Oct 2023"),
    ("TWTR", "dead_acquired", "Taken private by Musk, Nov 2022"),
    ("JNPR", "dead_acquired", "Acquired by HPE, Jul 2025"),
    ("ANSS", "dead_acquired", "Acquired by Synopsys, Jul 2025"),
    # Acquired large caps, 2017-2024
    ("MON", "dead_acquired", "Bayer acquired Monsanto, Jun 2018"),
    ("TWX", "dead_acquired", "AT&T acquired Time Warner, Jun 2018"),
    ("CELG", "dead_acquired", "BMS acquired Celgene, Nov 2019"),
    ("AGN", "dead_acquired", "AbbVie acquired Allergan, May 2020"),
    ("ABMD", "dead_acquired", "J&J acquired Abiomed, Dec 2022"),
    ("XLNX", "dead_acquired", "AMD acquired Xilinx, Feb 2022"),
    ("CERN", "dead_acquired", "Oracle acquired Cerner, Jun 2022"),
    ("INFO", "dead_acquired", "S&P Global acquired IHS Markit, Mar 2022"),
    ("AET", "dead_acquired", "CVS acquired Aetna, Dec 2018"),
    ("ESRX", "dead_acquired", "Cigna acquired Express Scripts, Dec 2018"),
    ("RHT", "dead_acquired", "IBM acquired Red Hat, Jul 2019"),
    ("CA", "dead_acquired", "Broadcom acquired CA Technologies, Nov 2018"),
    ("ANDV", "dead_acquired", "Marathon acquired Andeavor, Oct 2018"),
    ("DPS", "dead_acquired", "Keurig acquired Dr Pepper Snapple, Jul 2018"),
    ("WFM", "dead_acquired", "Amazon acquired Whole Foods, Aug 2017"),
    ("LVLT", "dead_acquired", "CenturyLink acquired Level 3, Oct 2017"),
    ("SPLS", "dead_acquired", "Sycamore acquired Staples, Sep 2017"),
    ("HOLX", "dead_acquired", "Blackstone/TPG acquired Hologic, Apr 2026"),
    # Failed / receivership
    ("SIVB", "failed", "SVB Financial, FDIC receivership Mar 2023"),
    ("SBNY", "failed", "Signature Bank, FDIC receivership Mar 2023"),
    ("FRC", "failed", "First Republic, FDIC receivership May 2023"),
    # Demoted but still trading (market-cap removals)
    ("M", "demoted_trading", "Macy's, removed Apr 2020, still trading"),
    ("KSS", "demoted_trading", "Kohl's, removed Sep 2020, still trading"),
    ("LUMN", "demoted_trading", "Lumen, removed Mar 2023, still trading"),
    ("GPS", "demoted_trading", "Gap, removed Feb 2022, still trading"),
    ("PVH", "demoted_trading", "PVH, removed Sep 2022, still trading"),
    ("PENN", "demoted_trading", "Penn, removed Sep 2022, still trading"),
    ("HOG", "demoted_trading", "Harley-Davidson, removed Jun 2020, still trading"),
    ("JWN", "demoted_trading", "Nordstrom, removed Jun 2020, still trading"),
    ("COTY", "demoted_trading", "Coty, removed Sep 2020, still trading"),
    ("HRB", "demoted_trading", "H&R Block, removed Sep 2020, still trading"),
    ("VFC", "demoted_trading", "VF Corp, removed Apr 2024, still trading"),
    ("WHR", "demoted_trading", "Whirlpool, removed Mar 2024, still trading"),
    ("CHK", "demoted_trading", "Chesapeake, removed Mar 2018, bankrupt 2020, relisted"),
    ("SWN", "demoted_trading", "Southwestern, removed Apr 2017, acquired 2024"),
    ("XEC", "demoted_trading", "Cimarex, removed Mar 2020, acquired 2023"),
    ("PCG", "demoted_trading", "PG&E, removed Jan 2019, bankruptcy, still trading"),
    ("EMN", "demoted_trading", "Eastman, removed Nov 2025, still trading"),
    # Controls: live names, should always have data
    ("AAPL", "control", "Live large cap"),
    ("MSFT", "control", "Live large cap"),
    ("SPY", "control", "Benchmark ETF"),
    ("DVA", "control", "Live, replaced HOLX in v2 universe"),
]


def probe(ticker):
    try:
        hist = yf.Ticker(ticker).history(period="max", auto_adjust=False)
        if hist is None or hist.empty:
            return {"ticker": ticker, "rows": 0, "first": "", "last": "",
                    "status": "empty", "error": ""}
        return {"ticker": ticker, "rows": int(len(hist)),
                "first": str(hist.index[0].date()),
                "last": str(hist.index[-1].date()),
                "status": "ok", "error": ""}
    except Exception as e:  # noqa: BLE001 - record the failure, do not crash
        return {"ticker": ticker, "rows": 0, "first": "", "last": "",
                "status": "error", "error": str(e)[:200]}


def main():
    rows = []
    for ticker, group, note in TICKERS:
        r = probe(ticker)
        r["group"] = group
        r["note"] = note
        rows.append(r)
        print(f"{ticker:<6} {group:<16} {r['status']:<6} rows={r['rows']:>5} "
              f"{r['first']} to {r['last']} {r['error']}")
    with open(RESULTS / "price_probe.csv", "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=["ticker", "group", "note", "status",
                                          "rows", "first", "last", "error"])
        w.writeheader()
        w.writerows(rows)
    (RESULTS / "price_probe.json").write_text(json.dumps(rows, indent=2))
    print(f"\nWrote {len(rows)} rows to results/price_probe.csv")


if __name__ == "__main__":
    main()
