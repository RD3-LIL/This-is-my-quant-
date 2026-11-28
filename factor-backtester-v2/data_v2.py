"""
data.py - fetching, all free, all cached.

Prices: yfinance, one batch download for the whole universe.
Fundamentals: SEC EDGAR Company Facts (data.sec.gov), the same
source the Equity Checker uses. EDGAR is the reason this backtest
can reach back before 2022: yfinance only keeps about 5 years of
annual statements, EDGAR keeps everything back to ~2009.

Both fetchers cache to data/cache/, so a re-run is fast and does
not hammer the free services. Delete data/cache/ to force a refetch.

SEC fair-access rules: at most 10 requests/second, and a User-Agent
that says who you are. We sleep 0.15s between EDGAR calls.
"""

import gzip
import json
import time
import urllib.request
from pathlib import Path

import pandas as pd

HERE = Path(__file__).parent
CACHE = HERE / "data" / "cache"
CACHE.mkdir(parents=True, exist_ok=True)

# SEC requires a User-Agent that names the project and a contact
# email, and it 403s generic agents like "Mozilla/5.0". example.com
# is a placeholder: on your own machine, put your real email here.
HEADERS = {"User-Agent": "QuantLab research@example.com"}
SEC_SLEEP = 0.15  # seconds between EDGAR requests


def _get_json(url):
    """GET a URL and parse JSON, handling gzip like SEC sends."""
    req = urllib.request.Request(url, headers=HEADERS)
    with urllib.request.urlopen(req, timeout=60) as r:
        raw = r.read()
        if r.headers.get("Content-Encoding") == "gzip":
            raw = gzip.decompress(raw)
        return json.loads(raw)


def ticker_to_cik(fresh=False):
    """Map ticker -> CIK number, from SEC's own ticker list.
    Cached as JSON so we only download the 10,000-row list once."""
    path = CACHE / "company_tickers.json"
    if path.exists() and not fresh:
        return json.loads(path.read_text())
    data = _get_json("https://www.sec.gov/files/company_tickers.json")
    mapping = {v["ticker"]: str(v["cik_str"]).zfill(10)
               for v in data.values()}
    path.write_text(json.dumps(mapping))
    return mapping


def fetch_companyfacts(ticker, fresh=False):
    """One ticker's full EDGAR Company Facts blob, or None on failure.
    Cached per ticker: data/cache/edgar_<TICKER>.json"""
    path = CACHE / f"edgar_{ticker}.json"
    if path.exists() and not fresh:
        try:
            return json.loads(path.read_text())
        except Exception:
            pass  # Corrupt cache: refetch below.
    try:
        cik = ticker_to_cik(fresh=fresh).get(ticker)
        if not cik:
            print(f"  {ticker}: no CIK found at SEC, skipping EDGAR")
            return None
        time.sleep(SEC_SLEEP)
        facts = _get_json(
            f"https://data.sec.gov/api/xbrl/companyfacts/CIK{cik}.json")
        path.write_text(json.dumps(facts))
        return facts
    except Exception as e:  # noqa: BLE001 - network code, report and move on
        print(f"  {ticker}: EDGAR fetch failed ({e}), skipping")
        return None


def fetch_prices(tickers, start, end, fresh=False):
    """Monthly-ised daily adjusted closes for tickers + SPY benchmark.
    Returns a DataFrame, dates as index, tickers as columns.
    Cached as data/cache/prices.csv. yfinance adjusted close already
    includes dividends, so returns are total returns.
    """
    path = CACHE / "prices.csv"
    if path.exists() and not fresh:
        try:
            df = pd.read_csv(path, index_col=0, parse_dates=True)
            if set(tickers).issubset(df.columns):
                return df
        except Exception:
            pass
    import yfinance as yf  # Imported here so --help works without it.
    all_tickers = sorted(set(tickers) | {"SPY"})
    print(f"Downloading prices for {len(all_tickers)} tickers "
          f"({start} to {end}) via yfinance ...")
    raw = yf.download(all_tickers, start=start, end=end,
                      auto_adjust=True, progress=False)
    # yfinance returns a MultiIndex (Price, Ticker) when >1 ticker.
    if isinstance(raw.columns, pd.MultiIndex):
        close = raw["Close"]
    else:
        close = raw[["Close"]].rename(columns={"Close": all_tickers[0]})
    close = close.dropna(how="all").sort_index()
    close.to_csv(path)
    return close


def yfinance_fundamentals_fallback(ticker):
    """Last-resort fundamentals from yfinance (about 5 years only).
    Used only when EDGAR has nothing for a ticker. Filed date is
    approximated as fiscal year-end + 120 days, which is roughly
    when a 10-K lands. Returns annual rows in the same shape as
    factors.extract_annual_facts, or [].
    """
    try:
        import yfinance as yf
        t = yf.Ticker(ticker)
        fin, bs, cf = t.financials, t.balance_sheet, t.cashflow
        if fin is None or fin.empty:
            return []
    except Exception:  # noqa: BLE001 - best effort only
        return []

    def row_for(col, frame, labels):
        # Statements can cover different fiscal years, so a date
        # present in one table may be missing from another.
        if frame is None or col not in frame.columns:
            return None
        for label in labels:
            if label in frame.index:
                v = frame.at[label, col]
                return None if pd.isna(v) else float(v)
        return None

    rows = []
    for col in fin.columns:
        end = pd.Timestamp(col)
        rows.append({
            "fy": end.year,
            "end": end.strftime("%Y-%m-%d"),
            "filed": (end + pd.Timedelta(days=120)).strftime("%Y-%m-%d"),
            "revenue": row_for(col, fin, ["Total Revenue"]),
            "net_income": row_for(col, fin,
                                  ["Net Income", "Net Income Common Stockholders"]),
            "assets": row_for(col, bs, ["Total Assets"]),
            "liabilities": row_for(col, bs, ["Total Liabilities Net Minority Interest"]),
            "ebit": row_for(col, fin, ["EBIT"]),
            "ocf": row_for(col, cf, ["Operating Cash Flow"]),
            "shares": None,
        })
    rows = [r for r in rows
            if r["revenue"] is not None or r["net_income"] is not None]
    return sorted(rows, key=lambda r: r["fy"])
