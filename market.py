"""Daily market score (0-100), bullish to bearish, with a position scaling factor.

Pure functions. Every component is computed for every past day from data available on
that day, so the backtest can test whether the score actually helps.

Components (weights are fixed in advance, not fitted):
  Trend 30        SPY / QQQ / IWM against their 50 and 200-day averages, SPY 50 vs 200
  Breadth 35      % of your stocks above their 50 and 200-day, net new 52-week highs,
                  advance/decline line vs its 20-day average, % passing the trend template
  Stress 20       VIX level and trend, distribution days on SPY (O'Neil: down >= 0.2% on
                  higher volume, last 25 sessions)
  Risk appetite 15  discretionary vs staples (XLY/XLP), high yield vs treasuries (HYG/IEF),
                  small caps vs large (IWM/SPY), each against its own trend
A missing input (e.g. VIX not downloaded) drops out and the rest is rescaled.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

LEVELS = [  # (min score, label, scaling factor)
    (75, "BULLISH", 1.00),
    (60, "CONSTRUCTIVE", 0.75),
    (45, "NEUTRAL", 0.50),
    (30, "CAUTIOUS", 0.25),
    (0, "BEARISH", 0.00),
]
MAX_SWING_POSITIONS = 4


def level(score: float) -> tuple[str, float]:
    for lo, name, f in LEVELS:
        if score >= lo:
            return name, f
    return "BEARISH", 0.0


def positions_for(score: float, max_pos: int = MAX_SWING_POSITIONS) -> int:
    return int(round(max_pos * level(score)[1]))


def _close(df: pd.DataFrame | None, idx: pd.DatetimeIndex) -> pd.Series | None:
    if df is None or len(df) < 60:
        return None
    return df["Close"].reindex(idx).ffill()


def breadth_series(feats: dict[str, pd.DataFrame], idx: pd.DatetimeIndex) -> pd.DataFrame:
    """Daily breadth of your universe (point-in-time)."""
    c = pd.DataFrame({t: f["close"] for t, f in feats.items()}).reindex(idx)
    s50 = pd.DataFrame({t: f["sma50"] for t, f in feats.items()}).reindex(idx)
    s200 = pd.DataFrame({t: f["sma200"] for t, f in feats.items()}).reindex(idx)
    hi = pd.DataFrame({t: f["hi252"] for t, f in feats.items()}).reindex(idx)
    lo = pd.DataFrame({t: f["low252"] for t, f in feats.items()}).reindex(idx)
    tt = pd.DataFrame({t: f["trend_template"] for t, f in feats.items() if "trend_template" in f}).reindex(idx)
    high = pd.DataFrame({t: f["high"] for t, f in feats.items()}).reindex(idx)
    low = pd.DataFrame({t: f["low"] for t, f in feats.items()}).reindex(idx)
    valid = c.notna() & s200.notna()
    n = valid.sum(axis=1).replace(0, np.nan)
    chg = c.diff()
    out = pd.DataFrame(index=idx)
    out["n"] = n
    out["pct_above50"] = ((c > s50) & valid).sum(axis=1) / n * 100
    out["pct_above200"] = ((c > s200) & valid).sum(axis=1) / n * 100
    out["new_highs"] = ((high >= hi) & valid).sum(axis=1)
    out["new_lows"] = ((low <= lo) & valid).sum(axis=1)
    out["net_highs_pct"] = (out["new_highs"] - out["new_lows"]) / n * 100
    out["adv"] = ((chg > 0) & valid).sum(axis=1)
    out["dec"] = ((chg < 0) & valid).sum(axis=1)
    out["ad_line"] = (out["adv"] - out["dec"]).cumsum()
    out["pct_trend_template"] = ((tt == True) & valid).sum(axis=1) / n * 100 if not tt.empty else np.nan  # noqa: E712
    return out


def distribution_days(spy: pd.DataFrame, window: int = 25) -> pd.Series:
    c, v = spy["Close"], spy["Volume"] if "Volume" in spy else None
    if v is None:
        return pd.Series(np.nan, index=spy.index)
    dd = (c.pct_change() <= -0.002) & (v > v.shift(1))
    return dd.rolling(window).sum()


def score_series(spy: pd.DataFrame, qqq: pd.DataFrame | None, iwm: pd.DataFrame | None,
                 vix: pd.DataFrame | None, ratios: dict[str, pd.DataFrame | None],
                 breadth: pd.DataFrame) -> pd.DataFrame:
    """One row per SPY session: component points, total score 0-100, label, factor."""
    idx = spy.index
    pts, maxp = {}, {}

    def add(name, series, mx):
        pts[name] = series.clip(0, mx)
        maxp[name] = (series.notna()).astype(float) * mx

    # ---- trend (30)
    for sym, df, w50, w200 in (("SPY", spy, 5, 8), ("QQQ", qqq, 3, 4), ("IWM", iwm, 2, 3)):
        c = _close(df, idx)
        if c is None:
            continue
        m50, m200 = c.rolling(50).mean(), c.rolling(200).mean()
        add(f"{sym} > 50-day", ((c > m50).astype(float) * w50).where(m50.notna()), w50)
        add(f"{sym} > 200-day", ((c > m200).astype(float) * w200).where(m200.notna()), w200)
    c = spy["Close"]
    m50, m200 = c.rolling(50).mean(), c.rolling(200).mean()
    add("SPY 50-day > 200-day", ((m50 > m200).astype(float) * 5).where(m200.notna()), 5)

    # ---- breadth (35)
    b = breadth.reindex(idx)
    add("% stocks > 50-day", b["pct_above50"] / 100 * 10, 10)
    add("% stocks > 200-day", b["pct_above200"] / 100 * 10, 10)
    add("Net new highs", ((b["net_highs_pct"] + 5) / 10 * 8), 8)
    ad = b["ad_line"]
    add("A/D line rising", ((ad > ad.rolling(20).mean()).astype(float) * 4).where(ad.rolling(20).mean().notna()), 4)
    if b["pct_trend_template"].notna().any():
        add("% in trend template", b["pct_trend_template"] / 40 * 3, 3)

    # ---- stress (20)
    vc = _close(vix, idx)
    if vc is not None:
        lvl = pd.Series(np.select([vc < 15, vc < 20, vc < 25, vc < 30], [8, 6, 4, 2], 0), index=idx).where(vc.notna())
        add("VIX level", lvl, 8)
        vm = vc.rolling(50).mean()
        add("VIX below its 50-day", ((vc < vm).astype(float) * 4).where(vm.notna()), 4)
    dd = distribution_days(spy).reindex(idx)
    add("Distribution days", pd.Series(np.select([dd <= 3, dd <= 4, dd <= 5, dd <= 6], [8, 6, 4, 2], 0), index=idx).where(dd.notna()), 8)

    # ---- risk appetite (15)
    for name, (a, bb) in (("Discretionary vs staples", ("XLY", "XLP")), ("High yield vs treasuries", ("HYG", "IEF")),
                          ("Small caps vs large", ("IWM", "SPY"))):
        ca = _close(ratios.get(a) if a != "SPY" else spy, idx)
        cb = _close(ratios.get(bb) if bb != "SPY" else spy, idx)
        if ca is None or cb is None:
            continue
        r = ca / cb
        rm = r.rolling(50).mean()
        add(name, ((r > rm).astype(float) * 5).where(rm.notna()), 5)

    P = pd.DataFrame(pts)
    M = pd.DataFrame(maxp)
    total_max = M.sum(axis=1).replace(0, np.nan)
    score = (P.sum(axis=1) / total_max * 100).where(total_max >= 50)
    out = pd.concat([P, score.rename("score")], axis=1)
    out["label"] = out["score"].map(lambda s: level(s)[0] if s == s else "n/a")
    out["factor"] = out["score"].map(lambda s: level(s)[1] if s == s else 0.0)
    out.attrs["max_points"] = {k: float(M[k].max()) for k in M}
    return out


GROUPS = {
    "Trend": ["SPY > 50-day", "SPY > 200-day", "QQQ > 50-day", "QQQ > 200-day", "IWM > 50-day", "IWM > 200-day",
              "SPY 50-day > 200-day"],
    "Breadth": ["% stocks > 50-day", "% stocks > 200-day", "Net new highs", "A/D line rising", "% in trend template"],
    "Stress": ["VIX level", "VIX below its 50-day", "Distribution days"],
    "Risk appetite": ["Discretionary vs staples", "High yield vs treasuries", "Small caps vs large"],
}


def today_view(scores: pd.DataFrame, breadth: pd.DataFrame, extra: dict | None = None) -> dict:
    """Everything the page shows for the latest session."""
    s = scores.dropna(subset=["score"])
    if s.empty:
        return {"score": None}
    last = s.iloc[-1]
    mx = scores.attrs.get("max_points", {})
    comps = {}
    for g, names in GROUPS.items():
        have = [n for n in names if n in s.columns and last[n] == last[n]]
        comps[g] = {"points": round(float(sum(last[n] for n in have)), 1),
                    "max": round(float(sum(mx.get(n, 0) for n in have)), 1),
                    "items": [{"name": n, "points": round(float(last[n]), 1), "max": mx.get(n)} for n in have]}
    hist = s["score"].iloc[-60:]
    b = breadth.reindex(s.index).iloc[-1]
    ago = lambda k: round(float(s["score"].iloc[-1 - k]), 1) if len(s) > k else None
    return {"score": round(float(last["score"]), 1), "label": last["label"], "factor": float(last["factor"]),
            "positions": positions_for(float(last["score"])), "date": s.index[-1].strftime("%Y-%m-%d"),
            "components": comps, "history": [[d.strftime("%Y-%m-%d"), round(float(v), 1)] for d, v in hist.items()],
            "week_ago": ago(5), "month_ago": ago(21),
            "breadth": {k: (None if b[k] != b[k] else round(float(b[k]), 1)) for k in
                        ("pct_above50", "pct_above200", "new_highs", "new_lows", "adv", "dec", "pct_trend_template", "n")},
            **(extra or {})}
