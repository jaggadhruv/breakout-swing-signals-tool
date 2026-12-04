"""Monthly leaders: the strongest stocks in the universe for swing trading this month.

Pure functions (no I/O). daily_scan.py owns persistence, scheduling and wiring.

WHAT MAKES A LEADER (all gates must pass)
  1. Liquid (the tool's global filter).
  2. Stage-2 uptrend ("trend template"): close > 50 SMA > 150 SMA > 200 SMA, the
     200 SMA rising over the last month, price >= 30% above its 52-week low and
     within 25% of its 52-week high.
  3. Beats the market: 3-month AND 6-month return above SPY's.
  4. Relative-strength rating >= 70 (top 30% of the liquid universe on weighted
     3/6/9/12-month momentum, the IBD-style rating).
  5. No broken base: drawdown from the 3-month high <= 25%.
  6. Not fundamentally deteriorating (when fundamentals are cached): profit margin
     > 0 and revenue not shrinking more than 5%.

HOW THEY ARE RANKED (score 0-100)
  RS rating (percentile)                         30
  Risk-adjusted momentum (6-month return / vol)  20   percentile within the pool
  Trend smoothness (R² of 6-month log-price fit) 15   smooth trends beat jumpy ones
  Accumulation (50-day up/down volume ratio)     10   institutions buying
  Fundamental growth & quality                   15   revenue/earnings growth, ROE, margin
  Near highs (distance from 52-week high)        10
  Penalties: > 25% above the 50 SMA (−6), > 30% in the last month (−6) — parabolic
  moves mean-revert and make bad swing entries.

WHEN THE LIST CHANGES (see daily_scan.run_monthly_leaders)
  Rebuilt once a month, on the first completed session of the month, never earlier
  (and never less than 10 sessions after the previous selection). Members still
  ranked inside the top LEADERS_HOLD_RANK keep their place (hysteresis), so the list
  only turns over when leadership has really changed. Mid-month a member can only be
  REMOVED (trend break), never replaced.
"""
from __future__ import annotations

import numpy as np
import pandas as pd


def _ret(c: pd.Series, n: int) -> float | None:
    if len(c) <= n:
        return None
    return float(c.iloc[-1] / c.iloc[-1 - n] - 1)


def leader_metrics(prices: pd.DataFrame) -> dict | None:
    """Raw leadership measurements for one ticker (no ranking). None if < 1 year of data."""
    c, v = prices["Close"], prices["Volume"]
    if len(c) < 260:
        return None
    sma50, sma150, sma200 = (float(c.rolling(n).mean().iloc[-1]) for n in (50, 150, 200))
    sma200_prev = float(c.rolling(200).mean().iloc[-22])
    last = float(c.iloc[-1])
    hi52, lo52 = float(prices["High"].iloc[-252:].max()), float(prices["Low"].iloc[-252:].min())
    r1, r3, r6, r9, r12 = (_ret(c, n) for n in (21, 63, 126, 189, 252))
    rets = np.log(c.iloc[-127:]).diff().dropna()
    vol = float(rets.std() * np.sqrt(252)) if len(rets) > 20 else None
    y = np.log(c.iloc[-126:].to_numpy(float))
    x = np.arange(len(y))
    slope, icpt = np.polyfit(x, y, 1)
    resid = y - (slope * x + icpt)
    r2 = 1 - resid.var() / y.var() if y.var() > 0 else 0.0
    d = c.diff().iloc[-50:]
    up_v, dn_v = float(v.iloc[-50:][d > 0].sum()), float(v.iloc[-50:][d < 0].sum())
    hi63 = float(c.iloc[-63:].max())
    ema20 = float(c.ewm(span=20, adjust=False).mean().iloc[-1])
    return {
        "close": round(last, 2), "sma50": round(sma50, 2), "sma150": round(sma150, 2), "sma200": round(sma200, 2),
        "ema20": round(ema20, 2),
        "template": bool(last > sma50 > sma150 > sma200 and sma200 > sma200_prev
                         and last >= 1.30 * lo52 and last >= 0.75 * hi52),
        "r1m": r1, "r3m": r3, "r6m": r6, "r12m": r12,
        "weighted_mom": 0.4 * r3 + 0.2 * r6 + 0.2 * r9 + 0.2 * r12,
        "vol": vol, "risk_adj": (r6 / vol) if vol else None,
        "smoothness": float(r2) if slope > 0 else 0.0,
        "ud_vol": (up_v / dn_v) if dn_v > 0 else 3.0,
        "pct_from_high": round((last / hi52 - 1) * 100, 1),
        "pct_above_50": round((last / sma50 - 1) * 100, 1),
        "drawdown_3m": round((1 - last / hi63) * 100, 1),
    }


def _pctile(values: dict[str, float]) -> dict[str, float]:
    """0-100 percentile rank of each value within the dict."""
    items = sorted((v, k) for k, v in values.items() if v is not None)
    n = len(items)
    return {k: (100.0 * i / (n - 1) if n > 1 else 100.0) for i, (v, k) in enumerate(items)}


def fundamental_points(f: dict | None) -> tuple[float, str | None]:
    """0-15 growth & quality points, and an exclusion reason if the business is deteriorating."""
    if not f or f.get("error"):
        return 7.0, None                       # unknown: neutral, not excluded
    margin, growth = f.get("profit_margin"), f.get("revenue_growth")
    if margin is not None and margin <= 0:
        return 0.0, "unprofitable"
    if growth is not None and growth < -0.05:
        return 0.0, "revenue shrinking"
    pts = 0.0
    if growth is not None:
        pts += 5 if growth >= 0.15 else 3 if growth >= 0.05 else 1 if growth >= 0 else 0
    eg = f.get("earnings_growth")
    if eg is not None:
        pts += 5 if eg >= 0.20 else 3 if eg >= 0.05 else 0
    roe = f.get("roe")
    if roe is not None:
        pts += 3 if roe >= 0.15 else 1 if roe >= 0.08 else 0
    pts += 2 if (margin or 0) >= 0.10 else 1 if (margin or 0) > 0 else 0
    return pts, None


def rank_leaders(metrics: dict[str, dict], spy: pd.DataFrame, fundamentals: dict,
                 min_rs: float = 70.0, max_drawdown: float = 25.0) -> tuple[list[dict], dict]:
    """Apply the gates and score every ticker. Returns (ranked passing rows, gate counts)."""
    sc = spy["Close"]
    spy3, spy6 = _ret(sc, 63), _ret(sc, 126)
    rs = _pctile({t: m["weighted_mom"] for t, m in metrics.items()})
    stats = {"measured": len(metrics), "template": 0, "beats_spy": 0, "rs": 0, "base_ok": 0, "fund_ok": 0}
    pool = {}
    for t, m in metrics.items():
        if not m["template"]:
            continue
        stats["template"] += 1
        if spy3 is not None and not (m["r3m"] > spy3 and m["r6m"] > spy6):
            continue
        stats["beats_spy"] += 1
        if rs[t] < min_rs:
            continue
        stats["rs"] += 1
        if m["drawdown_3m"] > max_drawdown:
            continue
        stats["base_ok"] += 1
        fpts, bad = fundamental_points(fundamentals.get(t))
        if bad:
            continue
        stats["fund_ok"] += 1
        pool[t] = {**m, "rs_rating": round(rs[t], 1), "fund_pts": fpts,
                   "fund_known": bool(fundamentals.get(t) and not fundamentals[t].get("error"))}
    ra = _pctile({t: p["risk_adj"] for t, p in pool.items()})
    ud = _pctile({t: p["ud_vol"] for t, p in pool.items()})
    rows = []
    for t, p in pool.items():
        near_high = max(0.0, 10 + p["pct_from_high"] * 0.4)          # 0% from high -> 10, -25% -> 0
        score = (0.30 * p["rs_rating"] + 0.20 * ra.get(t, 50) + 15 * p["smoothness"]
                 + 0.10 * ud.get(t, 50) + p["fund_pts"] + near_high)
        flags = []
        if p["pct_above_50"] > 25:
            score -= 6
            flags.append("extended > 25% above 50 SMA")
        if (p["r1m"] or 0) > 0.30:
            score -= 6
            flags.append("parabolic: +30% in a month")
        rows.append({"ticker": t, **p, "score": round(score, 1), "flags": flags,
                     "vs_spy_3m": round((p["r3m"] - (spy3 or 0)) * 100, 1),
                     "vs_spy_6m": round((p["r6m"] - (spy6 or 0)) * 100, 1)})
    rows.sort(key=lambda r: r["score"], reverse=True)
    for i, r in enumerate(rows, 1):
        r["rank"] = i
    return rows, stats


def select_members(ranked: list[dict], previous: list[str], n: int, hold_rank: int,
                   sector_of, max_per_sector: int) -> list[dict]:
    """Hysteresis selection: previous members ranked <= hold_rank stay; the free slots go to
    the best-ranked new names. Max `max_per_sector` per known sector ('Unknown' is not capped)."""
    by_t = {r["ticker"]: r for r in ranked}
    keep = [by_t[t] for t in previous if t in by_t and by_t[t]["rank"] <= hold_rank]
    keep = sorted(keep, key=lambda r: r["rank"])[:n]
    chosen, per_sector = [], {}

    def room(r):
        s = sector_of(r["ticker"])
        return s in (None, "", "Unknown") or per_sector.get(s, 0) < max_per_sector

    def add(r, kept):
        s = sector_of(r["ticker"])
        per_sector[s] = per_sector.get(s, 0) + 1
        chosen.append({**r, "kept": kept})

    for r in keep:
        if room(r):
            add(r, True)
    for r in ranked:
        if len(chosen) >= n:
            break
        if r["ticker"] in {c["ticker"] for c in chosen} or not room(r):
            continue
        add(r, False)
    return sorted(chosen, key=lambda r: r["rank"])


def exit_reason(prices: pd.DataFrame, selected_on: str, entry_close: float,
                max_drop_pct: float, gap_down_pct: float) -> str | None:
    """Mid-month removal rules, evaluated only on bars AFTER the selection date:
      - two consecutive closes below the 50 SMA (the uptrend has broken),
      - close more than `max_drop_pct` below the highest close since selection,
      - a single-day gap down of `gap_down_pct` or more (news / earnings shock)."""
    c = prices["Close"]
    days = prices.index.strftime("%Y-%m-%d")
    after = days > selected_on
    if not after.any():
        return None
    gaps = (prices["Open"] / c.shift(1) - 1) * 100
    g = gaps[after]
    if len(g) and float(g.min()) <= -gap_down_pct:          # most specific cause first
        return f"gapped down {abs(float(g.min())):.0f}% on {days[after][int(np.argmin(g.to_numpy()))]}"
    peak = max(float(c[after].max()), entry_close)
    if float(c.iloc[-1]) < peak * (1 - max_drop_pct / 100):
        return f"more than {max_drop_pct:g}% below its high since selection"
    sma50 = c.rolling(50).mean()
    below = (c < sma50) & after
    if len(c) >= 2 and below.iloc[-1] and below.iloc[-2]:
        return "two closes below the 50 SMA"
    return None


def _rsi(c: pd.Series, n: int = 14) -> pd.Series:
    """Wilder RSI (same as TradingView's ta.rsi)."""
    d = c.diff()
    up = d.clip(lower=0).ewm(alpha=1 / n, adjust=False, min_periods=n).mean()
    dn = (-d.clip(upper=0)).ewm(alpha=1 / n, adjust=False, min_periods=n).mean()
    return 100 - 100 / (1 + up / dn)


def rsi_reset(prices: pd.DataFrame, lookback: int = 3) -> bool:
    """Dip in a strong trend: weekly AND monthly RSI(14) above 60, and the daily RSI(14)
    crossed back above 50 within the last `lookback` sessions."""
    c = prices["Close"]
    try:
        wk = _rsi(c.resample("W-FRI").last().dropna())
        try:
            mo = _rsi(c.resample("ME").last().dropna())      # pandas >= 2.2
        except ValueError:
            mo = _rsi(c.resample("M").last().dropna())       # older pandas
    except (ValueError, TypeError):
        return False
    if len(mo.dropna()) < 2 or not (wk.iloc[-1] > 60 and mo.iloc[-1] > 60):
        return False
    d = _rsi(c)
    return bool(d.iloc[-1] > 50 and any(d.iloc[-1 - k] > 50 >= d.iloc[-2 - k] for k in range(lookback)))


def entry_state(prices: pd.DataFrame) -> dict:
    """Today's swing-entry situation for an active member."""
    c, v = prices["Close"], prices["Volume"]
    last = float(c.iloc[-1])
    ema20 = c.ewm(span=20, adjust=False).mean()
    e20, e20_prev = float(ema20.iloc[-1]), float(ema20.iloc[-6])
    sma50 = float(c.rolling(50).mean().iloc[-1])
    hi20 = float(prices["High"].iloc[-21:-1].max())
    vol_ratio = float(v.iloc[-1] / v.iloc[-21:-1].mean()) if v.iloc[-21:-1].mean() > 0 else 0
    above20 = (last / e20 - 1) * 100
    touched = float(prices["Low"].iloc[-3:].min()) <= e20 * 1.01         # pulled back to the 20 EMA in the last 3 bars
    bounced = last > float(c.iloc[-2]) and last > e20                     # ...and closed up, above it, today
    if last > hi20 and vol_ratio >= 1.3:
        state, mode = "Breaking out", "market"
    elif touched and bounced and e20 > e20_prev and last > sma50 and above20 <= 4:
        state, mode = "Buy zone: bounce off 20 EMA", "market"
    elif last > sma50 and above20 <= 6 and rsi_reset(prices):
        state, mode = "RSI reset: daily back above 50", "market"
    elif 0 <= above20 <= 3:
        state, mode = "Near 20 EMA: wait for bounce", "limit_20ema"
    elif above20 > 8:
        state, mode = "Extended: wait for pullback", "limit_20ema"
    elif above20 < 0 and last > sma50:
        state, mode = "Below 20 EMA: wait to reclaim", "stop_above_high"
    elif last <= sma50:
        state, mode = "At 50 SMA: watch only", None
    else:
        state, mode = "Holding trend", "limit_20ema"
    return {"state": state, "entry_mode": mode, "ema20": round(e20, 2), "sma50": round(sma50, 2),
            "pct_above_20ema": round(above20, 1), "vol_ratio": round(vol_ratio, 2),
            "high_today": round(float(prices["High"].iloc[-1]), 2), "close": round(last, 2)}
