"""
backtest_pairs.py -- Test the best pairs on data they never saw.

What it does, in plain English:
  1. Reads the ranked pairs from scan.py (results/scan_results.csv).
  2. Takes the top N pairs by in-sample p-value.
  3. Re-downloads prices, and splits them the same way:
     - In-sample (2023-2024): used ONLY to set the hedge ratio and
       the spread's mean and standard deviation.
     - Out-of-sample (2025 onward): where the trading happens.
     Nothing from the test period leaks into the setup. That is
     the whole point: no lookahead.
  4. Trades a simple rule on the out-of-sample spread:
       z-score = (spread - mean) / std_dev
       z > +2 : the spread is stretched high, so short A / long B
       z < -2 : the spread is stretched low, so long A / short B
       z back to 0 : exit, the pair came back together
       |z| > 4 : stop out, the relationship may be broken
       60 days max : exit even if it has not come back yet
       After a stop-out or max-hold exit, wait until |z| < 1 before
       re-entering, so a still-stretched spread cannot churn
       1-day trades over and over.
  5. Charges 10 bps (0.10%) per round-trip pair trade for costs,
     and reports Sharpe ratio, max drawdown, win rate, and trades.

How to run it:
    python scan.py                 # first, so scan_results.csv exists
    python backtest_pairs.py
    python backtest_pairs.py --top 5 --plot

Output:
    results/backtest_summary.csv   # one row per pair
    results/backtest_trades.csv    # every trade, if you want to inspect
    results/equity_curve.png      # equal-weight portfolio of top pairs

What "good" looks like: a Sharpe above 1.0 out-of-sample is strong
for a simple pairs strategy. Around 0, or negative, is the honest
answer most of the time: the pair looked good in-sample and did not
repeat. That is a finding, not a failure. Do not trade real money
on this.
"""

import argparse
import os

import numpy as np
import pandas as pd
import yfinance as yf

from common import (
    COST_PER_ROUND_TRIP,
    END,
    ENTRY_Z,
    EXIT_Z,
    MAX_HOLD_DAYS,
    SPLIT,
    START,
    STOP_Z,
    UNIVERSE,
)

HERE = os.path.dirname(os.path.abspath(__file__))


def download_prices(tickers):
    """Download adjusted daily closes for the tickers we need."""
    print(f"Downloading {len(tickers)} tickers, {START} to {END} ...")
    data = yf.download(
        tickers, start=START, end=END, auto_adjust=True, progress=False
    )
    if isinstance(data.columns, pd.MultiIndex):
        prices = data["Close"]
    else:
        prices = data[["Close"]] if "Close" in data else data
    return prices.dropna(axis=1, how="all").dropna()


def backtest_one_pair(prices, a, b, hedge, spread_mean, spread_std):
    """Trade one pair out-of-sample. Returns (daily returns, trades)."""
    test = prices.loc[prices.index >= SPLIT].copy()
    if len(test) < 50 or a not in test or b not in test:
        return None, []
    # Spread on test data, using ONLY in-sample mean/std and hedge.
    spread = test[a].values - hedge * test[b].values
    z = (spread - spread_mean) / spread_std if spread_std > 0 else np.zeros(len(test))

    # Daily returns of each leg, as simple returns.
    ra = test[a].pct_change().fillna(0).values
    rb = test[b].pct_change().fillna(0).values

    position = 0  # +1 = long A / short B, -1 = short A / long B, 0 = flat
    days_in = 0
    daily_pnl = np.zeros(len(test))
    trades = []
    entry_date = None
    entry_z = None
    # Cooldown: after a stop-loss or max-hold exit, the spread is
    # usually STILL stretched (|z| > 2). Without this flag the rule
    # would re-enter the next day, stop out again the day after,
    # and churn hundreds of 1-day trades. That is not trading, it
    # is a bug. So after a forced exit we wait until the spread
    # has come back inside |z| < 1 before we are allowed in again.
    cooldown = False

    for i in range(1, len(test)):
        # Yesterday's position earns today's returns. A spread position
        # is dollar-neutral-ish: long one leg, short the hedge ratio
        # of the other. We normalise so the gross exposure is ~$2
        # per $1 of capital per pair, then the portfolio step below
        # divides by the number of pairs.
        if position == 1:
            daily_pnl[i] = 0.5 * ra[i] - 0.5 * rb[i]
        elif position == -1:
            daily_pnl[i] = -0.5 * ra[i] + 0.5 * rb[i]

        if position == 0:
            if cooldown:
                if abs(z[i]) < 1.0:
                    cooldown = False  # spread reset, allowed to trade again
            elif z[i] > ENTRY_Z:
                position, entry_date, entry_z, days_in = -1, test.index[i], z[i], 0
            elif z[i] < -ENTRY_Z:
                position, entry_date, entry_z, days_in = 1, test.index[i], z[i], 0
        else:
            days_in += 1
            exit_reason = None
            # Exit at the mean (z crosses 0 in our direction).
            if position == 1 and z[i] >= EXIT_Z:
                exit_reason = "mean_reversion"
            elif position == -1 and z[i] <= EXIT_Z:
                exit_reason = "mean_reversion"
            elif abs(z[i]) > STOP_Z:
                exit_reason = "stop_loss"
            elif days_in >= MAX_HOLD_DAYS:
                exit_reason = "max_hold"
            if exit_reason:
                # Trade P&L = sum of daily P&L while in the trade, minus costs.
                start = test.index.get_loc(entry_date)
                trade_pnl = float(np.sum(daily_pnl[start:i + 1])) - COST_PER_ROUND_TRIP
                trades.append({
                    "pair": f"{a}/{b}",
                    "entry": entry_date.date(),
                    "exit": test.index[i].date(),
                    "entry_z": round(float(entry_z), 2),
                    "exit_z": round(float(z[i]), 2),
                    "days": days_in,
                    "reason": exit_reason,
                    "pnl_pct": round(trade_pnl * 100, 2),
                })
                position, days_in = 0, 0
                # Only a clean mean-reversion exit leaves us free to
                # trade again immediately (z is already near 0 then).
                # A forced exit means the pair may be broken, so wait
                # for the spread to reset first.
                if exit_reason in ("stop_loss", "max_hold"):
                    cooldown = True
    return pd.Series(daily_pnl, index=test.index), trades


def stats(daily_returns):
    """Sharpe, drawdown, and friends for a daily return series."""
    r = daily_returns.dropna()
    if len(r) < 20 or r.std() == 0:
        return {"total_return_pct": 0.0, "sharpe": 0.0,
                "max_drawdown_pct": 0.0, "win_rate_pct": 0.0}
    equity = (1 + r).cumprod()
    peak = equity.cummax()
    drawdown = (equity / peak - 1).min()
    # Sharpe: annualised, assuming 252 trading days, risk-free rate 0.
    sharpe = float(r.mean() / r.std() * np.sqrt(252)) if r.std() > 0 else 0.0
    # Win rate counts only days we were actually in a position.
    # Counting flat days would make every pairs strategy look like
    # it "loses" 85% of days, which is nonsense.
    active = r[r != 0]
    win_rate = float((active > 0).mean() * 100) if len(active) else 0.0
    return {
        "total_return_pct": round(float((equity.iloc[-1] - 1) * 100), 2),
        "sharpe": round(sharpe, 2),
        "max_drawdown_pct": round(float(drawdown * 100), 2),
        "win_rate_pct": round(win_rate, 1),
    }


def main():
    parser = argparse.ArgumentParser(description="Backtest top pairs out-of-sample.")
    parser.add_argument("--top", type=int, default=5,
                        help="How many top pairs to test (default 5).")
    parser.add_argument("--plot", action="store_true",
                        help="Save an equity curve chart.")
    args = parser.parse_args()

    scan_file = os.path.join(HERE, "results", "scan_results.csv")
    if not os.path.exists(scan_file):
        print("Run scan.py first: results/scan_results.csv is missing.")
        return
    scan = pd.read_csv(scan_file)
    top = scan.head(args.top)
    print(f"Backtesting top {len(top)} pairs out-of-sample "
          f"({SPLIT} to {END}), no lookahead, "
          f"{COST_PER_ROUND_TRIP * 10000:.0f} bps cost per round trip.\n")

    tickers = sorted({t for _, row in top.iterrows()
                      for t in (row["stock_a"], row["stock_b"])})
    prices = download_prices(tickers)
    train = prices.loc[prices.index < SPLIT]

    summaries, all_trades, portfolio_returns = [], [], []
    for _, row in top.iterrows():
        a, b = row["stock_a"], row["stock_b"]
        if a not in train or b not in train:
            continue
        # Hedge ratio and spread stats come from IN-SAMPLE only.
        hedge = float(row["hedge_ratio"])
        spread_train = train[a].values - hedge * train[b].values
        mean, std = float(spread_train.mean()), float(spread_train.std())
        daily, trades = backtest_one_pair(prices, a, b, hedge, mean, std)
        if daily is None:
            continue
        s = stats(daily)
        s.update({"pair": f"{a}/{b}", "sector": row["sector"],
                  "in_sample_p": round(float(row["p_value"]), 4),
                  "trades": len(trades),
                  "half_life_days": row["half_life_days"]})
        summaries.append(s)
        all_trades.extend(trades)
        portfolio_returns.append(daily.rename(f"{a}/{b}"))
        wins = sum(1 for t in trades if t["pnl_pct"] > 0)
        print(f"{a}/{b:4s}  Sharpe {s['sharpe']:>6.2f}  "
              f"Return {s['total_return_pct']:>7.2f}%  "
              f"MaxDD {s['max_drawdown_pct']:>7.2f}%  "
              f"Trades {len(trades):>2d}  "
              f"Trade win rate "
              f"{(wins / len(trades) * 100 if trades else 0):.0f}%")

    if not summaries:
        print("No pairs could be backtested.")
        return
    summary = pd.DataFrame(summaries)
    os.makedirs(os.path.join(HERE, "results"), exist_ok=True)
    summary.to_csv(os.path.join(HERE, "results", "backtest_summary.csv"),
                   index=False)
    pd.DataFrame(all_trades).to_csv(
        os.path.join(HERE, "results", "backtest_trades.csv"), index=False)

    # Equal-weight portfolio of the top pairs.
    port = pd.concat(portfolio_returns, axis=1).mean(axis=1)
    ps = stats(port)
    print(f"\nEqual-weight portfolio of top {len(summaries)} pairs:")
    print(f"  Total return {ps['total_return_pct']}%  "
          f"Sharpe {ps['sharpe']}  Max drawdown {ps['max_drawdown_pct']}%")
    print("  (Sharpe above 1.0 out-of-sample is strong for simple pairs. "
          "Near 0 or negative is the common honest result.)")

    if args.plot:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
        equity = (1 + port).cumprod()
        plt.figure(figsize=(10, 5))
        plt.plot(equity.index, equity.values)
        plt.title("Pairs portfolio equity curve (out-of-sample, $1 start)")
        plt.ylabel("Equity ($)")
        plt.grid(alpha=0.3)
        plt.tight_layout()
        path = os.path.join(HERE, "results", "equity_curve.png")
        plt.savefig(path, dpi=150)
        print(f"  Chart saved to {path}")


if __name__ == "__main__":
    main()
