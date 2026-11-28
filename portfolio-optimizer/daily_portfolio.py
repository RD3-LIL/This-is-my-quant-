#!/usr/bin/env python3
"""
daily_portfolio.py - the target portfolio for TODAY.

This is the trading-floor output: run it in the morning, read the
one-page summary at the top (2 minutes), trade the target weights
if you agree with them, and check the guards before you do.

What it does, in plain English:
1. Scores the 32-stock universe with Ron's five-factor Evaluator,
   using only information public as of the last price date in the
   cache (SEC EDGAR filings + prices, same point-in-time rules as
   Factor Backtester v1). Picks the top 20 by Model Score.
2. Sizes them with the robust mean-variance method from the PhD
   upgrade: Ledoit-Wolf covariance, expected returns shrunk 50%
   toward their mean (MV-LW-mushrink). Why this one? Out of
   sample it had the best Calmar ratio (0.94) and the best Sortino
   (1.16) of any mean-variance variant, and CAGR 12.9% vs 11.5%
   for SPY. Its weakness is turnover (138.6% a year), which is
   printed, not hidden. Risk parity (Sharpe 1.11, turnover 100.6%)
   and Black-Litterman (Sharpe 1.01) are shown as alternates, so
   you can see what a different sizing would do with the SAME
   stocks.
3. Applies the risk overlay: volatility targeting to 15% a year
   (hold cash if forecast vol is higher, never lever above 100%)
   and the drawdown brake (halve exposure if the backtested
   robust-MV portfolio is more than 15% below its peak).
4. Enforces the hard limits below, and FLAGS any violation
   instead of silently fixing it. A limit breach is printed as
   a violation, and the turnover limit is enforced by scaling
   the trade down to the limit (the scaled trade is what is
   printed as the target).

HARD LIMITS (change these and you are running a different book):
  MAX_NAME       10%  - no single stock over 10% of the portfolio
  MAX_SECTOR     30%  - no sector over 30%
  MAX_TURNOVER   30%  - no rebalance may turn over more than 30%
                          of the portfolio vs the previous target
  MAX_LEVERAGE   1.0x - long only, no leverage, exposure <= 100%
  TARGET_VOL     15%  - annual volatility target
  DD_TRIGGER    -15%  - drawdown brake: halve exposure below this

Usage:
    pip install -r requirements.txt
    python3 daily_portfolio.py              # target for the last price date
    python3 daily_portfolio.py --asof 2026-10-31   # target as of a past date
    python3 daily_portfolio.py --notional 100000   # trade sizes on $100k
    python3 daily_portfolio.py --no-vol-target     # raw weights, no overlay

Outputs (in results/):
    daily_target.json - the full target state (weights, scores,
                        exposures, guards, previous target). This
                        file is how tomorrow's run knows what
                        "turnover vs yesterday" means. Do not delete
                        it between runs, or turnover is measured
                        vs equal weight instead and labelled as such.
    daily_target.csv  - one row per holding: ticker, weight, Model
                        Score, sector, price, trade vs previous
                        target in dollars on the notional given.

Honest limits of this script (read before trading anything):
  * It rebalances on monthly factor scores, not intraday data.
    There is NO latency edge here and no claim of one.
  * It does not beat Citadel, and nothing here claims it does.
    Citadel trades microseconds, thousands of names, and data
    you cannot buy for free. This is a monthly, 20-name, free-
    data research portfolio. Its OOS edge, if any, is the factor
    signal (EQ beat SPY by 7.2%/yr OOS, p=0.006 on the bootstrap),
    NOT the optimiser: no sizing method beat equal weight on
    Sharpe significantly (all p > 0.25).
  * Survivorship bias (today's 32 large caps), no RED-flag veto,
    10 bps costs only, no slippage or market impact, cash earns 0%.
  * This is a research target, not a buy or sell call, and not
    investment advice.
"""

import argparse
import json
import math
import sys
from datetime import date
from pathlib import Path

import numpy as np
import pandas as pd

FB = Path(__file__).parent.parent / "factor-backtester"
sys.path.insert(0, str(FB))
sys.path.insert(0, str(Path(__file__).parent))
from backtest import score_all  # noqa: E402
from data import fetch_companyfacts, fetch_prices, yfinance_fundamentals_fallback  # noqa: E402
from factors import extract_annual_facts  # noqa: E402
from optimize import DD_RELEASE, DD_TRIGGER, SECTORS, forecast_vol  # noqa: E402
from phd import all_covs, black_litterman_mu, mv_weights, risk_parity_weights  # noqa: E402

HERE = Path(__file__).parent
RESULTS = HERE / "results"
RESULTS.mkdir(exist_ok=True)
STATE_FILE = RESULTS / "daily_target.json"
HISTORY_FILE = RESULTS / "phd_robust_monthly.csv"  # backtested robust-MV equity

TOP_N = 20
TARGET_VOL = 0.15
LOOKBACK_DAYS = 252
MAX_NAME = 0.10
MAX_SECTOR = 0.30
MAX_TURNOVER = 0.30
MAX_LEVERAGE = 1.0
BENCHMARK = "SPY"
NOTIONAL_DEFAULT = 1_000_000


def load_universe():
    return [l.strip().upper() for l in (FB / "universe.txt").read_text()
            .splitlines() if l.strip() and not l.strip().startswith("#")]


def cap_weights(w, cap):
    """Clip weights at cap and redistribute the excess over the
    uncapped names only, iterating until nothing breaches the cap.
    Plain clip-then-renormalise would push capped names back over
    the cap, which is exactly the silent violation this file exists
    to prevent."""
    w = np.array(w, dtype=float)
    w = np.clip(w, 0, None)
    w = w / w.sum()
    for _ in range(100):
        over = w > cap + 1e-12
        if not over.any():
            break
        excess = float((w[over] - cap).sum())
        w[over] = cap
        free = ~over
        if free.sum() == 0 or w[free].sum() <= 0:
            break
        w[free] = w[free] + excess * (w[free] / w[free].sum())
    return w / w.sum()


def check_limits(weights, tickers, turnover, exposure, label="TARGET"):
    """Check every hard limit. Returns a list of violation strings.
    A limit is either met or it is a VIOLATION, printed as such.
    Nothing here silently clips a weight and moves on."""
    violations = []
    if max(weights) > MAX_NAME + 1e-9:
        violations.append(
            f"{label}: VIOLATION single-name {tickers[int(np.argmax(weights))]} "
            f"at {max(weights):.1%}, limit {MAX_NAME:.0%}")
    sector_w = {}
    for t, w in zip(tickers, weights):
        sector_w[SECTORS.get(t, "Other")] = sector_w.get(SECTORS.get(t, "Other"), 0) + w
    for s, w in sector_w.items():
        if w > MAX_SECTOR + 1e-9:
            violations.append(f"{label}: VIOLATION sector {s} at {w:.1%}, "
                              f"limit {MAX_SECTOR:.0%}")
    if abs(sum(weights) - 1.0) > 1e-6:
        violations.append(f"{label}: VIOLATION weights sum to {sum(weights):.4f}, not 1.0")
    if exposure > MAX_LEVERAGE + 1e-9:
        violations.append(f"{label}: VIOLATION leverage/exposure {exposure:.2f}x, "
                          f"limit {MAX_LEVERAGE:.1f}x")
    if turnover > MAX_TURNOVER + 1e-9:
        violations.append(f"{label}: VIOLATION turnover {turnover:.1%} vs previous "
                          f"target, limit {MAX_TURNOVER:.0%} - trade scaled to limit")
    return violations, sector_w


def enforce_turnover_limit(new_weights, prev_weights, tickers):
    """If the trade vs the previous target exceeds MAX_TURNOVER,
    scale the whole trade down so turnover equals the limit.
    Returns (adjusted weights, turnover before, turnover after, hit?)."""
    prev = np.array([prev_weights.get(t, 0.0) for t in tickers])
    new = np.array(new_weights, dtype=float)
    turnover_before = float(np.abs(new - prev).sum() / 2)
    if turnover_before <= MAX_TURNOVER:
        return new, turnover_before, turnover_before, False
    scale = MAX_TURNOVER / turnover_before
    adj = prev + scale * (new - prev)
    # Do NOT renormalise to sum 1 here: the sum IS the exposure
    # (cash weight = 1 - sum). Renormalising would silently erase
    # the cash held by the vol target.
    turnover_after = float(np.abs(adj - prev).sum() / 2)
    return adj, turnover_before, turnover_after, True


def build_target(args):
    tickers = load_universe()
    prices = fetch_prices(tickers, "2016-01-01", date.today().isoformat())
    last_price_date = prices.index.max()
    asof = pd.Timestamp(args.asof) if args.asof else last_price_date

    fundamentals = {}
    for t in tickers:
        facts = fetch_companyfacts(t)
        rows = extract_annual_facts(facts) if facts else []
        if len(rows) < 2:
            fb = yfinance_fundamentals_fallback(t)
            if len(fb) > len(rows):
                rows = fb
        fundamentals[t] = sorted(rows, key=lambda r: r["fy"])

    scored = score_all(prices, fundamentals, asof, tickers)
    ranked = sorted(scored.items(),
                    key=lambda kv: (-kv[1]["score"], -kv[1]["v"], kv[0]))
    top = [t for t, _ in ranked[:args.top_n]]
    scores = {t: scored[t]["score"] for t in top}
    factors = {t: scored[t] for t in top}

    daily = prices[top].dropna()
    daily = daily[daily.index <= asof].tail(LOOKBACK_DAYS)
    rets_daily = daily.pct_change().dropna()
    covs, lw_delta = all_covs(rets_daily.values)
    cov, cov_ann = covs["lw"], covs["lw"] * 252
    vols = np.sqrt(np.diag(cov)) * math.sqrt(252)

    # --- Primary: robust MV (Ledoit-Wolf, mu shrunk 50%). ---
    s = np.array([scores[t] for t in top], dtype=float)
    mu_raw = s / 100.0 * 0.20
    mu_shrunk = 0.5 * mu_raw + 0.5 * mu_raw.mean()
    w_primary, mv_ok = mv_weights(scores, cov, top, mu=mu_shrunk)
    # --- Alternates, same stocks, for comparison. ---
    w_eq = np.full(len(top), 1.0 / len(top))
    w_rp, rp_ok = risk_parity_weights(cov, top)
    # RP backtest used a 15% cap; the daily hard limit is 10%. Clip
    # then renormalise would push capped names back OVER 10%, so
    # cap iteratively (water-filling): clip, redistribute the excess
    # over the uncapped names only, repeat until nothing breaches.
    w_rp = cap_weights(w_rp, MAX_NAME)
    mu_bl, pi, q_view, _, _ = black_litterman_mu(scores, cov_ann, top,
                                                 np.array([1.0 / len(top)] * len(top)))
    # NOTE: BL here uses equal market weights as the equilibrium prior
    # (market caps need shares; the full BL in phd.py uses real caps).
    # It is shown as an alternate only, and labelled as such below.
    w_bl, bl_ok = mv_weights(scores, cov, top, mu=mu_bl)

    # --- Risk overlay on the primary: vol target + drawdown brake. ---
    fvol = forecast_vol(w_primary, cov)
    exposure = 1.0
    dd_brake = False
    dd_now = None
    if args.vol_target:
        exposure = min(1.0, TARGET_VOL / fvol) if fvol > 0 else 1.0
        if HISTORY_FILE.exists():
            hist = pd.read_csv(HISTORY_FILE, index_col=0)
            col = "MV-LW-mushrink"
            eq_curve = (1 + hist[col]).cumprod()
            dd_now = float(eq_curve.iloc[-1] / eq_curve.cummax().iloc[-1] - 1)
            if dd_now < DD_TRIGGER:
                exposure *= 0.5
                dd_brake = True
    # Expected return proxy and beta for the primary portfolio.
    exp_ret = float(mu_shrunk @ w_primary)
    # Beta: align portfolio and SPY daily returns on the SAME dates.
    spy_daily = prices[BENCHMARK].dropna()
    spy_daily = spy_daily[spy_daily.index <= asof].tail(LOOKBACK_DAYS).pct_change()
    port_daily = pd.Series(rets_daily.values @ w_primary, index=rets_daily.index)
    aligned = pd.DataFrame({"p": port_daily, "s": spy_daily}).dropna()
    if len(aligned) > 20:
        # np.cov uses ddof=1; np.var defaults to ddof=0, which would
        # inflate beta by n/(n-1). Use ddof=1 on both sides.
        beta = float(np.cov(aligned["s"], aligned["p"])[0, 1] / np.var(aligned["s"], ddof=1))
        port_rets = aligned["p"].values
    else:
        beta, port_rets = float("nan"), port_daily.values
    var95_1d = float(np.quantile(port_rets, 0.05))
    worst = port_rets[port_rets <= var95_1d]
    cvar95_1d = float(worst.mean()) if len(worst) else var95_1d

    # --- Previous target, for turnover. ---
    prev_weights, prev_date, prev_source = {}, None, "equal weight (no prior target file)"
    if STATE_FILE.exists():
        try:
            prev_state = json.loads(STATE_FILE.read_text())
            prev_weights = prev_state.get("weights", {})
            prev_date = prev_state.get("asof")
            prev_source = f"previous target ({prev_date})"
        except Exception:
            pass
    if not prev_weights:
        prev_weights = {t: 1.0 / len(top) for t in top}

    # Turnover limit is enforced on the EXPOSURE-ADJUSTED trade.
    w_adj, turn_before, turn_after, turn_hit = enforce_turnover_limit(
        w_primary * exposure, prev_weights, top)
    exposure_adj = float(w_adj.sum())  # <= 1 by construction
    violations, sector_w = check_limits(
        w_adj / exposure_adj if exposure_adj > 0 else w_adj, top,
        turn_after, exposure_adj)
    if turn_hit:
        violations.append(
            f"TARGET: turnover limit hit ({turn_before:.1%} wanted, "
            f"scaled to {turn_after:.1%}) - trades below are the SCALED trade")
    if not mv_ok:
        violations.append("TARGET: MV optimiser failed, fell back to inverse-vol")
    if not rp_ok:
        violations.append("ALTERNATE RP: optimiser failed, fell back to inverse-vol")
    if not bl_ok:
        violations.append("ALTERNATE BL: optimiser failed, fell back to inverse-vol")

    # Factor exposures of the primary portfolio (weighted averages).
    fac_exp = {}
    for k in ["q", "g", "v", "m", "r", "score"]:
        fac_exp[k] = round(float(sum(w_adj[j] * factors[t][k]
                                     for j, t in enumerate(top)) / exposure_adj), 2) \
            if exposure_adj > 0 else None

    target = {
        "asof": asof.strftime("%Y-%m-%d"),
        "last_price_date": last_price_date.strftime("%Y-%m-%d"),
        "method_primary": "MV-LW-mushrink (Ledoit-Wolf cov, mu shrunk 50% to mean, vol-targeted)",
        "holdings": top,
        "weights": {t: round(float(w_adj[j]), 4) for j, t in enumerate(top)},
        "scores": scores,
        "exposure": round(exposure_adj, 3),
        "cash_weight": round(1 - exposure_adj, 3),
        "forecast_vol_ann": round(fvol, 4),
        "expected_return_proxy_ann": round(exp_ret, 4),
        "beta_to_spy_252d": round(beta, 2) if beta == beta else None,
        "var95_1day": round(var95_1d, 4),
        "cvar95_1day": round(cvar95_1d, 4),
        "sector_weights": {k: round(float(v), 4) for k, v in sector_w.items()},
        "factor_exposures_weighted": fac_exp,
        "turnover_vs_previous": round(turn_after, 4),
        "turnover_wanted_before_limit": round(turn_before, 4),
        "turnover_limit_hit": turn_hit,
        "turnover_baseline": prev_source,
        "drawdown_brake_on": dd_brake,
        "backtested_drawdown_now": round(dd_now, 4) if dd_now is not None else None,
        "ledoit_wolf_delta": round(float(lw_delta), 3),
        "violations": violations,
        "alternates": {
            "EQ": {t: round(float(w_eq[j]), 4) for j, t in enumerate(top)},
            "RP_10pct_cap": {t: round(float(w_rp[j]), 4) for j, t in enumerate(top)},
            "BL_equal_prior": {t: round(float(w_bl[j]), 4) for j, t in enumerate(top)},
        },
        "notes": [
            "BL alternate uses equal market weights as its equilibrium prior; "
            "the full BL in phd.py uses real market caps. Alternate only.",
            "RP alternate is capped at 10% for the daily hard limit; the "
            "backtested RP-VT used a 15% cap (Sharpe 1.11 OOS).",
            "Turnover is vs " + prev_source + ".",
        ],
    }
    return target, top, w_adj, exposure_adj, prices, asof


def print_one_pager(target, top, w_adj, exposure_adj, prices, asof, notional):
    """The 2-minute read. One page, then the detail tables follow."""
    w = target["weights"]
    top3 = sorted(top, key=lambda t: -w[t])[:3]
    print("\n" + "=" * 68)
    print(f"ONE-PAGE SUMMARY  |  Target portfolio as of {target['asof']}  "
          f"(prices through {target['last_price_date']})")
    print("=" * 68)
    print(f"Method: {target['method_primary']}")
    print(f"Holdings: {len(top)} stocks. Exposure: {exposure_adj:.0%} "
          f"invested, {target['cash_weight']:.0%} cash (vol target 15%).")
    print(f"Forecast vol: {target['forecast_vol_ann']:.1%} a year. "
          f"Beta to SPY: {target['beta_to_spy_252d']}. "
          f"Expected return (score proxy): {target['expected_return_proxy_ann']:.1%} a year.")
    print(f"1-day VaR 95%: {target['var95_1day']:.2%}  |  1-day CVaR 95%: "
          f"{target['cvar95_1day']:.2%}  (on ${notional:,.0f}, that is "
          f"${target['var95_1day'] * notional * exposure_adj:,.0f} / "
          f"${target['cvar95_1day'] * notional * exposure_adj:,.0f})")
    print(f"Top 3: {', '.join(f'{t} {w[t]:.1%}' for t in top3)} "
          f"(top 3 = {sum(w[t] for t in top3):.1%} of the book).")
    print(f"Sectors: {', '.join(f'{k} {v:.0%}' for k, v in sorted(target['sector_weights'].items(), key=lambda kv: -kv[1]))}.")
    print(f"Turnover vs {target['turnover_baseline']}: {target['turnover_vs_previous']:.1%} "
          f"(wanted {target['turnover_wanted_before_limit']:.1%}).")
    print(f"Drawdown brake: {'ON - exposure halved' if target['drawdown_brake_on'] else 'off'}"
          + (f" (backtested robust-MV drawdown now {target['backtested_drawdown_now']:.1%})"
             if target['backtested_drawdown_now'] is not None else " (no history file)"))
    if target["violations"]:
        print("LIMITS: *** VIOLATIONS ***")
        for v in target["violations"]:
            print(f"  ! {v}")
    else:
        print("LIMITS: all hard limits met. No violations.")
    print("=" * 68)


def main(args):
    target, top, w_adj, exposure_adj, prices, asof = build_target(args)
    print_one_pager(target, top, w_adj, exposure_adj, prices, asof, args.notional)

    # --- Detail: holdings table. ---
    prev_weights = {}
    if STATE_FILE.exists():
        try:
            prev_weights = json.loads(STATE_FILE.read_text()).get("weights", {})
        except Exception:
            prev_weights = {}
    print("\nHOLDINGS (target weights, trade vs previous target, "
          f"on ${args.notional:,.0f} notional):")
    print(f"{'Ticker':<7} {'Weight':>7} {'Score':>6} {'Sector':<11} "
          f"{'Price':>9} {'Trade $':>12} {'Action':>6}")
    rows = []
    for j, t in enumerate(top):
        w = float(w_adj[j])
        prev = prev_weights.get(t, 0.0)
        trade = (w - prev) * args.notional
        action = "BUY" if trade > 100 else ("SELL" if trade < -100 else "HOLD")
        price = float(prices[t].asof(asof)) if t in prices else float("nan")
        print(f"{t:<7} {w:>6.1%} {target['scores'][t]:>6} "
              f"{SECTORS.get(t, 'Other'):<11} {price:>9.2f} {trade:>12,.0f} {action:>6}")
        rows.append({"ticker": t, "weight": round(w, 4),
                     "model_score": target['scores'][t],
                     "sector": SECTORS.get(t, "Other"),
                     "price": round(price, 2),
                     "prev_weight": round(float(prev), 4),
                     "trade_usd_on_notional": round(float(trade), 2),
                     "action": action})
    pd.DataFrame(rows).to_csv(RESULTS / "daily_target.csv", index=False)

    print("\nALTERNATES (same stocks, different sizing):")
    for name, alt in target["alternates"].items():
        top_alt = sorted(top, key=lambda t: -alt[t])[:3]
        print(f"  {name:<16} top 3: "
              + ", ".join(f"{t} {alt[t]:.1%}" for t in top_alt))
    print("\nFACTOR EXPOSURES (weight-averaged, 1-5 scale except score 0-100):")
    print("  " + ", ".join(f"{k}={v}" for k, v in
                           target["factor_exposures_weighted"].items()))
    print("\nWrote: results/daily_target.json, results/daily_target.csv")
    print("Next: python3 risk_dashboard.py  (risk table + stress tests)")
    # Save state AFTER printing, so this run becomes tomorrow's "previous".
    STATE_FILE.write_text(json.dumps(target, indent=2))
    return target


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--asof", default=None)
    ap.add_argument("--top-n", type=int, default=TOP_N)
    ap.add_argument("--notional", type=float, default=NOTIONAL_DEFAULT)
    ap.add_argument("--no-vol-target", dest="vol_target", action="store_false",
                    help="Raw weights, no vol-target / drawdown overlay")
    ap.set_defaults(vol_target=True)
    main(ap.parse_args())
