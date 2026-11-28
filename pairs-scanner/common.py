"""
Shared settings for the Pairs Trading Scanner.

Plain English: a "pair" is two stocks that usually move together
(Coke and Pepsi, Visa and Mastercard). If one gets expensive relative
to the other, a pairs trader bets they will come back together.
This file just holds the list of stocks to check and the dates.
"""

# Universe: 36 large, liquid US stocks, 6 per sector.
# We only test pairs INSIDE the same sector. Coke vs Pepsi makes
# sense. Coke vs Nvidia does not, and testing everything against
# everything mostly finds accidents.
UNIVERSE = {
    "Tech": ["AAPL", "MSFT", "NVDA", "GOOGL", "META", "AMZN"],
    "Finance": ["JPM", "BAC", "GS", "MS", "V", "MA"],
    "Energy": ["XOM", "CVX", "COP", "SLB", "EOG", "PSX"],
    "Consumer": ["KO", "PEP", "WMT", "TGT", "HD", "LOW"],
    "Healthcare": ["JNJ", "UNH", "PFE", "MRK", "ABBV", "LLY"],
    "Industrials": ["CAT", "HON", "UPS", "GE", "BA", "DE"],
}

# Dates. In-sample = where we FIND the pairs.
# Out-of-sample = where we TEST them, on data the finder never saw.
START = "2023-01-01"
SPLIT = "2025-01-01"   # in-sample: 2023-2024, out-of-sample: 2025 onward
END = "2026-11-27"

# Trading rules (used by backtest_pairs.py, explained there too).
ENTRY_Z = 2.0    # enter when the spread is 2 std devs from its mean
EXIT_Z = 0.0     # exit when it comes back to its mean
STOP_Z = 4.0     # give up if it runs to 4 std devs (the pair may be broken)
MAX_HOLD_DAYS = 60
COST_PER_ROUND_TRIP = 0.0010  # 10 bps per pair trade, both legs, both ways
