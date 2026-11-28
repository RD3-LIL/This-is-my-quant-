"""
scan.py -- Find pairs of stocks that move together.

What it does, in plain English:
  1. Downloads daily prices for 36 large US stocks (free, from Yahoo Finance).
  2. For every pair inside the same sector, it asks: "Do these two
     stocks stay in a stable relationship over time?"
  3. That question is called a cointegration test (Engle-Granger).
     - It fits a line: stock A price = hedge_ratio * stock B price.
     - The leftover wobble around that line is called the "spread".
     - If the spread keeps coming back to its average instead of
       wandering off forever, the pair is cointegrated. A low
       p-value (under 0.05) means that is unlikely to be luck.
  4. It also computes the spread's half-life: how many days it
     typically takes for a stretched spread to shrink halfway back.
     Short half-life (say under 30 days) is good for trading.
     A half-life of 200 days means you would wait forever.

How to run it:
    python scan.py
    python scan.py --top 10        # show the top 10 pairs instead of 5

Output:
    results/scan_results.csv      # every pair tested, ranked
    (plus a table printed on screen)

Honest warning, up front: a low p-value in-sample does NOT mean the
pair will work next year. Companies change, sectors rotate, and
some pairs only looked stable by chance. That is why
backtest_pairs.py re-tests the winners on fresh data they never saw.
"""

import argparse
import itertools
import os

import numpy as np
import pandas as pd
import yfinance as yf
from statsmodels.tsa.stattools import coint

from common import END, SPLIT, START, UNIVERSE

HERE = os.path.dirname(os.path.abspath(__file__))


def download_prices():
    """Download adjusted daily closes for every ticker in the universe."""
    tickers = sorted({t for names in UNIVERSE.values() for t in names})
    print(f"Downloading {len(tickers)} tickers, {START} to {END} ...")
    data = yf.download(
        tickers, start=START, end=END, auto_adjust=True, progress=False
    )
    # yfinance returns a MultiIndex column frame when given many tickers.
    if isinstance(data.columns, pd.MultiIndex):
        prices = data["Close"]
    else:
        prices = data[["Close"]] if "Close" in data else data
    prices = prices.dropna(axis=1, how="all").dropna()
    print(f"Got {len(prices)} trading days, {len(prices.columns)} tickers.")
    return prices


def half_life(spread):
    """Days for a stretched spread to shrink halfway back to its mean.

    Fit: change in spread today = a * spread yesterday.
    If a is negative and small, the spread mean-reverts slowly.
    half-life = -ln(2) / a. Returns inf if it does not mean-revert.
    """
    spread = np.asarray(spread, dtype=float)
    lag = spread[:-1]
    change = np.diff(spread)
    # Simple least squares with no intercept (spread is already demeaned).
    denom = float(np.dot(lag, lag))
    if denom == 0:
        return float("inf")
    a = float(np.dot(lag, change) / denom)
    if a >= 0:
        return float("inf")
    return -np.log(2) / a


def test_pair(prices, a, b):
    """Run the Engle-Granger cointegration test on one pair.

    Returns a dict, or None if there is not enough clean data.
    """
    x = prices[b].values  # the stock we regress against
    y = prices[a].values
    if len(x) < 200:
        return None
    # Quick screen: if the two stocks barely correlate, skip the
    # expensive test. Correlation is NOT cointegration, it is just
    # a cheap filter so we do not waste time on hopeless pairs.
    corr = float(np.corrcoef(np.log(x), np.log(y))[0, 1])
    if corr < 0.5:
        return None
    try:
        _, pvalue, _ = coint(y, x)
    except Exception:
        return None
    # Hedge ratio: how many shares of B offset one share of A.
    # (Ordinary least squares, with an intercept.)
    X = np.column_stack([np.ones_like(x), x])
    coef, *_ = np.linalg.lstsq(X, y, rcond=None)
    hedge = float(coef[1])
    spread = y - hedge * x
    spread = spread - spread.mean()  # centre it, so its mean is 0
    return {
        "stock_a": a,
        "stock_b": b,
        "corr_log_price": round(corr, 3),
        "p_value": float(pvalue),
        "hedge_ratio": round(hedge, 3),
        "half_life_days": round(half_life(spread), 1)
        if np.isfinite(half_life(spread))
        else None,
        "spread_std": round(float(np.std(spread)), 3),
    }


def main():
    parser = argparse.ArgumentParser(description="Scan for cointegrated pairs.")
    parser.add_argument("--top", type=int, default=10,
                        help="How many top pairs to print (default 10).")
    args = parser.parse_args()

    prices = download_prices()
    # Split: find pairs on 2023-2024 only, so the out-of-sample test
    # in backtest_pairs.py is genuinely fresh data.
    train = prices.loc[prices.index < SPLIT]
    print(f"In-sample window: {train.index[0].date()} to "
          f"{train.index[-1].date()} ({len(train)} days)")

    rows = []
    for sector, names in UNIVERSE.items():
        for a, b in itertools.combinations(sorted(names), 2):
            result = test_pair(train, a, b)
            if result is None:
                continue
            result["sector"] = sector
            rows.append(result)

    results = pd.DataFrame(rows)
    if results.empty:
        print("No pairs passed the correlation screen. Check the download.")
        return
    results = results.sort_values("p_value")
    results["significant"] = results["p_value"] < 0.05

    os.makedirs(os.path.join(HERE, "results"), exist_ok=True)
    out = os.path.join(HERE, "results", "scan_results.csv")
    results.to_csv(out, index=False)
    print(f"\nTested {len(results)} pairs. "
          f"{int(results['significant'].sum())} significant at p < 0.05.")
    print(f"Saved full table to {out}\n")
    cols = ["sector", "stock_a", "stock_b", "p_value",
            "hedge_ratio", "half_life_days", "corr_log_price"]
    print(results.head(args.top)[cols].to_string(index=False))
    print("\nRead the p-value like this: under 0.05 is interesting, "
          "under 0.01 is strong, but neither is a promise. "
          "Run backtest_pairs.py next to see if the winners survived "
          "on data they never saw.")


if __name__ == "__main__":
    main()
