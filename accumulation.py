"""Accumulation zones: stocks reclaiming a RISING 200-day SMA or 50-day EMA from below.

Pure functions (no downloads). Used by daily_scan.py for accumulation.html and by the
weekly backtest.

The setup ("correct below, then start to rise back above a rising average")
--------------------------------------------------------------------------
Trend still up     200-day: the 200-day SMA itself rising over 20 sessions.
                   50-day EMA: close above a rising 200-day, 50-EMA above the 200-day,
                   the 50-EMA not falling more than 1% in 20 sessions.
Corrected below    at least 2 closes below the average in the last 15 sessions, after a
                   pullback of >= 8% from the 6-month high.
Not broken         the low under the average is no deeper than 12% (200-day) / 8% (50-EMA),
                   and (200-day) no more than 30 of the last 40 closes below it.
Reclaimed          closed back above the average within the last 1-5 sessions (one week,
                   so a weekend review sees every reclaim of the week), and not
                   more than 6% / 5% above it (not chasing).
Started to rise    close above the 10-day EMA and the 10-day EMA turning up.
Liquid             price >= $10 and >= $50M traded a day.

Order: buy-stop just above the latest high (valid 5 sessions). Stop under the low of the
dip (max 15% for the 200-day, 10% for the 50-EMA). First target: the 6-month high the
stock corrected from. Size so the stop costs <= $50.

Score 0-100 (ranking only): MA rising (20), shakeout quality: brief and shallow (15),
reclaim power: volume and close in the day's range (15), accumulation: up-day vs
down-day volume (15), relative strength vs SPY over 3 months (15), room to the prior high
in R (10), not extended (10).
"""
from __future__ import annotations

import math

import numpy as np
import pandas as pd

SETUPS = {
    # key: (average, label, max undercut %, max % above, risk cap %)
    "sma200": {"label": "200-day SMA", "undercut": 12.0, "above": 6.0, "risk_cap": 15.0,
               "prior_window": 120, "prior_above": 0.75, "peak_window": 90, "prior_max_dist": 10.0, "max_crosses": 3},
    "ema50": {"label": "50-day EMA", "undercut": 8.0, "above": 5.0, "risk_cap": 10.0,
              "prior_window": 60, "prior_above": 0.55, "peak_window": 60, "prior_max_dist": 4.0, "max_crosses": 10},
}
CFG = {"min_slope60": 2.0,     # the 200-day must have risen >= 2% over 60 sessions (not just 'not falling')
       "lookback": 15, "min_closes_below": 2, "min_correction": 8.0, "max_run_above": 5, "min_price": 10.0,
       "min_dollar_vol": 50e6, "watch_below": 4.0, "order_sessions": 5, "horizon": 63, "cost_pct": 0.10,
       "position_usd": 500.0, "risk_usd": 50.0}


def _atr(df: pd.DataFrame, n: int = 14) -> pd.Series:
    pc = df["Close"].shift(1)
    tr = pd.concat([df["High"] - df["Low"], (df["High"] - pc).abs(), (df["Low"] - pc).abs()], axis=1).max(axis=1)
    return tr.rolling(n).mean()


def _run_above(above: pd.Series) -> pd.Series:
    """Consecutive closes above the average, ending at each bar (0 if below)."""
    grp = (~above).cumsum()
    return above.groupby(grp).cumsum().astype(int)


def features(df: pd.DataFrame, spy_close: pd.Series | None = None, cfg: dict = CFG) -> pd.DataFrame:
    """Per-bar columns for both averages. Every value at row i uses bars <= i only."""
    c, h, l = df["Close"], df["High"], df["Low"]
    v = df["Volume"] if "Volume" in df else pd.Series(np.nan, index=df.index)
    f = pd.DataFrame(index=df.index)
    f["open"], f["high"], f["low"], f["close"] = df["Open"], h, l, c
    f["sma200"] = c.rolling(200).mean()
    f["ema50"] = c.ewm(span=50, adjust=False).mean()
    f["ema10"] = c.ewm(span=10, adjust=False).mean()
    f["sma200_slope"] = (f["sma200"] / f["sma200"].shift(20) - 1) * 100
    f["ema50_slope"] = (f["ema50"] / f["ema50"].shift(20) - 1) * 100
    f["atr"] = _atr(df)
    f["vol50"] = v.rolling(50).mean()
    f["dvol50"] = (c * v).rolling(50).mean()
    f["volume"] = v
    f["hi126"] = h.rolling(90).max()          # the recent high the stock corrected from (~4.5 months); also the target
    # where that high was: the "before the dip" checks are measured up to this point, so a slow 4-6 week
    # correction does not count against the uptrend that came before it
    hv = h.to_numpy(float)
    peak_pos = np.full(len(hv), -1)
    if len(hv) >= 90:
        win = np.lib.stride_tricks.sliding_window_view(np.nan_to_num(hv, nan=-np.inf), 90)
        peak_pos[89:] = np.arange(len(win)) + win.argmax(axis=1)
    f["peak_age"] = np.where(peak_pos >= 0, np.arange(len(hv)) - peak_pos, np.nan)
    lb = cfg["lookback"]
    f["dip_low"] = l.rolling(lb).min()
    f["correction"] = (1 - f["dip_low"] / f["hi126"]) * 100
    f["rising"] = (c > f["ema10"]) & (f["ema10"] > f["ema10"].shift(3))
    up = c.diff() > 0
    upv, dnv = v.where(up, 0).rolling(20).sum(), v.where(~up, 0).rolling(20).sum()
    f["updown_vol"] = upv / dnv.replace(0, np.nan)
    rng = (h - l).replace(0, np.nan)
    f["close_loc"] = (c - l) / rng
    if spy_close is not None:
        sp = spy_close.reindex(df.index).ffill()
        f["rel63"] = ((c / c.shift(63)) / (sp / sp.shift(63)) - 1) * 100
    else:
        f["rel63"] = np.nan
    # trend quality (how long and how cleanly the stock has been in an uptrend)
    f["sma50"] = c.rolling(50).mean()
    f["sma50_slope"] = (f["sma50"] / f["sma50"].shift(20) - 1) * 100
    f["sma200_slope60"] = (f["sma200"] / f["sma200"].shift(60) - 1) * 100
    f["frac_200_rising"] = (f["sma200"] > f["sma200"].shift(1)).astype(float).where(f["sma200"].shift(1).notna()).rolling(120).mean()
    f["frac_above200"] = (c > f["sma200"]).astype(float).where(f["sma200"].notna()).rolling(250, min_periods=120).mean()
    f["below200_60"] = (c < f["sma200"]).astype(float).where(f["sma200"].notna()).rolling(60).mean()
    # consolidation (a tight base, not wild swings)
    f["range10"] = (h.rolling(10).max() / l.rolling(10).min() - 1) * 100
    f["contraction"] = _atr(df, 10) / _atr(df, 50)
    # structure: higher lows vs lower highs
    f["low5"] = l.rolling(5).min()
    f["prior_low"] = l.shift(60).rolling(60).min()            # the low of sessions 61-120 ago (the previous correction)
    hi63 = h.rolling(63).max()
    hi_prev63 = h.shift(63).rolling(63).max()
    hi21 = h.rolling(21).max()
    f["lower_highs"] = (hi63 < hi_prev63 * 0.97) & (hi21 < hi63 * 0.99)
    for k in SETUPS:
        m = f[k]
        below = c < m
        f[f"{k}_below15"] = below.astype(float).shift(1).rolling(lb).sum()     # closes below, before today
        f[f"{k}_below40"] = below.astype(float).rolling(40).sum()
        f[f"{k}_undercut"] = ((l / m).rolling(lb).min() - 1) * 100
        f[f"{k}_run"] = _run_above(~below)
        f[f"{k}_dist"] = (c / m - 1) * 100
        first = (~below) & below.shift(1, fill_value=False)
        rv = (v / f["vol50"]).where(first)
        f[f"{k}_reclaim_vol"] = rv.ffill().where(f[f"{k}_run"] > 0)
        f[f"{k}_near10"] = ((c / m - 1).abs() <= 0.03).astype(float).rolling(10).sum()
        # established uptrend BEFORE the dip (window ending 15 sessions ago): mostly above the average and
        # clearly extended above it at some point (it ran up, then came back), and not chopping around it
        pw = SETUPS[k]["prior_window"]
        dist = (c / m - 1) * 100
        pa_roll = (~below).astype(float).where(m.notna()).rolling(pw).mean().to_numpy()
        pm_roll = dist.rolling(SETUPS[k]["peak_window"]).max().to_numpy()
        ok = peak_pos >= 0
        f[f"{k}_prior_above"] = np.where(ok, pa_roll[np.clip(peak_pos, 0, None)], np.nan)      # up to the recent high
        f[f"{k}_prior_max_dist"] = np.where(ok, pm_roll[np.clip(peak_pos, 0, None)], np.nan)   # run-up into that high
        cross = (below != below.shift(1)).astype(float).where(m.notna() & m.shift(1).notna())
        f[f"{k}_crosses"] = cross.rolling(120, min_periods=60).sum()
    return f


def _trend_ok(r: pd.Series, k: str) -> bool:
    if k == "sma200":
        return bool(r["sma200_slope"] > 0)
    return bool(r["sma200_slope"] > 0 and r["close"] > r["sma200"] and r["ema50"] > r["sma200"] and r["ema50_slope"] > -1.0)


def _prior_ok(r: pd.Series, k: str, cfg: dict, extra_cross: int = 0) -> bool:
    """A pullback in an ESTABLISHED uptrend, not a stock hovering around the line for months:
    before the dip it closed above the average most of the time, it had run clearly above it,
    it has not crossed the average back and forth, and the 200-day is rising meaningfully."""
    s = SETUPS[k]
    pa, pm, cr, s60 = r.get(f"{k}_prior_above"), r.get(f"{k}_prior_max_dist"), r.get(f"{k}_crosses"), r.get("sma200_slope60")
    if any(x is None or x != x for x in (pa, pm, cr, s60)):
        return False
    return bool(pa >= s["prior_above"] and pm >= s["prior_max_dist"] and cr + extra_cross <= s["max_crosses"] and s60 >= cfg["min_slope60"])


def _common_ok(r: pd.Series, k: str, cfg: dict) -> bool:
    s = SETUPS[k]
    try:
        if not (r["close"] >= cfg["min_price"] and r["dvol50"] >= cfg["min_dollar_vol"]):
            return False
        if not _trend_ok(r, k):
            return False
        if r[f"{k}_below15"] < cfg["min_closes_below"] or r["correction"] < cfg["min_correction"]:
            return False
        if r[f"{k}_undercut"] < -s["undercut"]:
            return False
        if k == "sma200" and r["sma200_below40"] > 30:
            return False
        if not _prior_ok(r, k, cfg):
            return False
        return True
    except (KeyError, TypeError):
        return False


def signal(r: pd.Series, k: str, cfg: dict = CFG) -> bool:
    """Reclaimed from below within the last 1-5 sessions and starting to rise."""
    s = SETUPS[k]
    if any(r[c] != r[c] for c in (k, "sma200_slope", "dip_low", "hi126", "atr", f"{k}_undercut")):
        return False
    return bool(_common_ok(r, k, cfg) and 1 <= r[f"{k}_run"] <= cfg["max_run_above"]
                and r[f"{k}_dist"] <= s["above"] and r["rising"])


def signal_mask(f: pd.DataFrame, k: str, cfg: dict = CFG, falling200: bool = False) -> pd.Series:
    """Vectorised pre-filter with the same rules as signal() (the backtest re-checks each
    hit with signal() so live and backtest logic cannot drift apart)."""
    s = SETUPS[k]
    slope_ok = (f["sma200_slope"] <= 0) if falling200 else (f["sma200_slope"] > 0)
    slope60 = f["sma200_slope60"] if not falling200 else f["sma200_slope60"].clip(lower=cfg["min_slope60"])
    trend = slope_ok if k == "sma200" else (slope_ok & (f["close"] > f["sma200"]) & (f["ema50"] > f["sma200"])
                                            & (f["ema50_slope"] > -1.0))
    m = ((f["close"] >= cfg["min_price"]) & (f["dvol50"] >= cfg["min_dollar_vol"]) & trend
         & (f[f"{k}_below15"] >= cfg["min_closes_below"]) & (f["correction"] >= cfg["min_correction"])
         & (f[f"{k}_undercut"] >= -s["undercut"]) & (f[f"{k}_run"] >= 1) & (f[f"{k}_run"] <= cfg["max_run_above"])
         & (f[f"{k}_dist"] <= s["above"]) & f["rising"])
    if k == "sma200":
        m &= f["sma200_below40"] <= 30
    m &= ((f[f"{k}_prior_above"] >= s["prior_above"]) & (f[f"{k}_prior_max_dist"] >= s["prior_max_dist"])
          & (f[f"{k}_crosses"] <= s["max_crosses"]) & (slope60 >= cfg["min_slope60"]))
    return m.fillna(False)


def approaching(r: pd.Series, k: str, cfg: dict = CFG) -> bool:
    """Still under the average (within 4%), turning up: the reclaim may come next."""
    if any(r[c] != r[c] for c in (k, "sma200_slope", "dip_low", "hi126", "atr", f"{k}_undercut")):
        return False
    if k == "ema50":  # under the 50-EMA but the long-term trend intact
        base_ok = (r["close"] >= cfg["min_price"] and r["dvol50"] >= cfg["min_dollar_vol"] and r["sma200_slope"] > 0
                   and r["close"] > r["sma200"] and r["ema50"] > r["sma200"])
    else:
        base_ok = r["close"] >= cfg["min_price"] and r["dvol50"] >= cfg["min_dollar_vol"] and r["sma200_slope"] > 0
    return bool(base_ok and r[f"{k}_run"] == 0 and -cfg["watch_below"] <= r[f"{k}_dist"] < 0 and r["rising"]
                and r[f"{k}_undercut"] >= -SETUPS[k]["undercut"] and r["correction"] >= cfg["min_correction"]
                and _prior_ok(r, k, cfg, extra_cross=1))   # the reclaim itself would add a crossing


def plan(r: pd.Series, k: str, cfg: dict = CFG) -> dict:
    s = SETUPS[k]
    entry = math.ceil(float(r["high"]) * 1.001 * 100) / 100
    stop = float(r["dip_low"]) * 0.99
    capped = False
    if (entry - stop) / entry * 100 > s["risk_cap"]:
        stop, capped = entry * (1 - s["risk_cap"] / 100), True
    stop = min(stop, entry - float(r["atr"]))
    risk = entry - stop
    target, basis = float(r["hi126"]), "prior high"
    if risk > 0 and target <= entry + risk:          # prior high under 1R away: same 2R rule as the backtest
        target, basis = entry + 2 * risk, "2R (prior high too close)"
    r_to_target = (target - entry) / risk if risk > 0 else None
    risk_pct = risk / entry * 100
    size = min(cfg["position_usd"], cfg["risk_usd"] / (risk_pct / 100)) if risk_pct > 0 else 0
    return {"entry": round(entry, 2), "stop": round(stop, 2), "risk_pct": round(risk_pct, 1), "stop_capped": capped,
            "target": round(target, 2), "target_basis": basis, "prior_high": round(float(r["hi126"]), 2),
            "r_to_target": None if r_to_target is None else round(r_to_target, 1),
            "size_usd": round(size), "shares": int(size // entry) if entry > 0 else 0, "expiry_sessions": cfg["order_sessions"]}


TREND_LABELS = ((0, "UPTREND PULLBACK"), (1, "WEAKENING"), (15, "DOWNTREND BOUNCE"))


def _v(x, default=np.nan):
    try:
        return default if x is None or x != x else float(x)
    except (TypeError, ValueError):
        return default


def score(r: pd.Series, k: str, pl: dict | None = None) -> tuple[float, dict]:
    """0-100 quality score of the setup and its parts (before the downtrend penalty).
      Long-term uptrend 20   200-day rising for most of the last 6 months, 60-session slope,
                             most of the past year spent above the 200-day
      Consolidation 15       tight 10-day range, daily range contracting, time spent within
                             3% of the average (a base, not wild swings)
      Higher lows 10         lifting off the dip low; this correction low above the previous one
      Shakeout 10            brief and shallow time under the average
      Reclaim power 10       volume on the reclaim day and a close near the day's high
      Accumulation 10        up-day volume vs down-day volume (20 sessions)
      Stronger than SPY 10   3-month performance vs SPY
      Room to target 10      R to the prior high
      Not extended 5         close to the average, not chasing"""
    p = {}
    fr, fa, s60 = _v(r.get("frac_200_rising"), 0), _v(r.get("frac_above200"), 0), _v(r.get("sma200_slope60"), 0)
    p["Long-term uptrend"] = round(8 * min(1, max(0, (fr - 0.5) / 0.4)) + 6 * min(1, max(0, s60 / 6))
                                   + 6 * min(1, max(0, (fa - 0.5) / 0.4)), 1)
    rg, cx, near = _v(r.get("range10"), 99), _v(r.get("contraction"), 9), _v(r.get(f"{k}_near10"), 0)
    p["Consolidation"] = ((6 if rg <= 6 else 4 if rg <= 9 else 2 if rg <= 12 else 0)
                          + (5 if cx <= 0.8 else 3 if cx <= 1.0 else 1 if cx <= 1.2 else 0)
                          + (4 if near >= 6 else 2 if near >= 3 else 0))
    lift = _v(r.get("low5")) > _v(r.get("dip_low")) * 1.01
    hl = _v(r.get("dip_low")) > _v(r.get("prior_low"), np.inf) * 1.0
    p["Higher lows"] = (5 if lift else 0) + (5 if hl else 0)
    uc, nb = r[f"{k}_undercut"], r[f"{k}_below15"]
    p["Shakeout"] = 10.0 if (uc >= -3 and nb <= 5) else 7.0 if (uc >= -6 and nb <= 10) else 3.0
    rv = _v(r.get(f"{k}_reclaim_vol"))
    cl = _v(r.get("close_loc"))
    p["Reclaim power"] = (0 if rv != rv else 5 if rv >= 1.5 else 3 if rv >= 1.0 else 1) + \
                         (0 if cl != cl else 5 if cl >= 0.7 else 3 if cl >= 0.5 else 1)
    ud = _v(r.get("updown_vol"))
    p["Accumulation"] = 0.0 if ud != ud else (10.0 if ud >= 1.3 else 7.0 if ud >= 1.0 else 3.0 if ud >= 0.8 else 0.0)
    rel = _v(r.get("rel63"))
    p["Stronger than SPY"] = 5.0 if rel != rel else (10.0 if rel >= 5 else 7.0 if rel >= 0 else 3.0 if rel >= -5 else 0.0)
    rt = (pl or {}).get("r_to_target")
    p["Room to target"] = 0.0 if rt is None else (10.0 if rt >= 3 else 7.0 if rt >= 2 else 4.0 if rt >= 1 else 0.0)
    d = abs(r[f"{k}_dist"])
    p["Not extended"] = 5.0 if d <= 2 else 3.0 if d <= 4 else 1.0
    p = {key: float(v) for key, v in p.items()}
    return round(sum(p.values()), 1), p


def downtrend_penalty(r: pd.Series, k: str = "ema50") -> tuple[float, list[str], str]:
    """Signs that the 'reclaim' is a bounce inside a downtrend, not a pullback in an uptrend.
    Up to -30 points: 50-day below the 200-day (-10), a lower-highs pattern over 6 months
    (-10), most of the last 60 sessions under the 200-day (-5), and for the 50-EMA setup a
    falling 50-day SMA (-5). (A falling 50-day is normal when a stock corrects down to its
    200-day, so it is not held against the 200-day setup.)"""
    pen, why = 0.0, []
    s50, s200 = _v(r.get("sma50")), _v(r.get("sma200"))
    if s50 == s50 and s200 == s200 and s50 < s200:
        pen += 10; why.append("50-day below the 200-day (death cross)")
    if k == "ema50" and _v(r.get("sma50_slope"), 0) < -1.0:
        pen += 5; why.append(f"50-day falling ({_v(r.get('sma50_slope')):+.1f}% in 20 sessions)")
    if bool(r.get("lower_highs", False)):
        pen += 10; why.append("lower highs: the last 3 months peaked under the 3 months before")
    if _v(r.get("below200_60"), 0) > 0.5:
        pen += 5; why.append(f"{_v(r.get('below200_60')) * 100:.0f}% of the last 60 closes under the 200-day")
    label = next(name for lo, name in reversed(TREND_LABELS) if pen >= lo)
    return pen, why, label


def reasons(r: pd.Series, k: str) -> list[str]:
    lab = SETUPS[k]["label"]
    slope = r["sma200_slope"] if k == "sma200" else r["ema50_slope"]
    out = [f"{lab} {'rising' if slope > 0.3 else 'flat' if slope > -0.3 else 'falling'} ({slope:+.1f}% in 20 sessions)",
           f"pulled back {r['correction']:.0f}% from its recent high; {int(r[f'{k}_below15'])} closes below the {lab} "
           f"(deepest {r[f'{k}_undercut']:.1f}%)"]
    if r[f"{k}_run"] > 0:
        rv = r.get(f"{k}_reclaim_vol")
        out.append(f"back above for {int(r[f'{k}_run'])} session(s)"
                   + (f", reclaim day volume {rv:.1f}× average" if rv == rv and rv is not None else ""))
    else:
        out.append(f"{abs(r[f'{k}_dist']):.1f}% below it, turning up (close above a rising 10-day EMA)")
    pa, pm, cr = _v(r.get(f"{k}_prior_above")), _v(r.get(f"{k}_prior_max_dist")), _v(r.get(f"{k}_crosses"))
    if pa == pa and pm == pm:
        out.append(f"before the dip: {pa * 100:.0f}% of closes above the {lab}, ran up to +{pm:.0f}% above it; "
                   f"{int(cr) if cr == cr else '?'} crossings of it in 6 months")
    fr, fa = _v(r.get("frac_200_rising")), _v(r.get("frac_above200"))
    if fr == fr and fa == fa:
        out.append(f"uptrend: 200-day rising {fr * 100:.0f}% of the last 6 months; {fa * 100:.0f}% of the past year above it")
    rg, cx = _v(r.get("range10")), _v(r.get("contraction"))
    if rg == rg and cx == cx:
        out.append(f"{'tight base' if rg <= 6 and cx <= 1.0 else 'consolidating' if rg <= 9 else 'wide swings'}: 10-day range {rg:.1f}%, "
                   f"daily range {'contracting' if cx <= 0.9 else 'normal' if cx <= 1.1 else 'expanding'} ({cx:.2f})")
    lift = _v(r.get("low5")) > _v(r.get("dip_low")) * 1.01
    hl = _v(r.get("dip_low")) > _v(r.get("prior_low"), np.inf)
    out.append(("higher low made" if lift else "no higher low yet") + "; "
               + ("this correction low is above the previous one" if hl else "this correction undercut the previous low"))
    ud = r["updown_vol"]
    if ud == ud:
        out.append(f"{'accumulation' if ud >= 1.1 else 'balanced' if ud >= 0.9 else 'distribution'} (up/down volume {ud:.2f})")
    if r["rel63"] == r["rel63"]:
        out.append(f"{'stronger' if r['rel63'] >= 0 else 'weaker'} than SPY over 3 months ({r['rel63']:+.1f}%)")
    return out


def scan(price_cache: dict, spy: pd.DataFrame, tickers: list[str], cfg: dict = CFG) -> dict:
    """Today's reclaims and near-reclaims for both averages, ranked by score."""
    out = {k: {"reclaim": [], "approaching": []} for k in SETUPS}
    sp = spy["Close"]
    for t in tickers:
        df = price_cache.get(t)
        if df is None or len(df) < 260:
            continue
        f = features(df.iloc[-480:], sp, cfg)   # 200-day + 120-session prior window + ~90 sessions since the high
        r = f.iloc[-1]
        for k in SETUPS:
            kind = "reclaim" if signal(r, k, cfg) else "approaching" if approaching(r, k, cfg) else None
            if not kind:
                continue
            pl = plan(r, k, cfg) if kind == "reclaim" else None
            sc, parts = score(r, k, pl)
            pen, pen_why, label = downtrend_penalty(r, k)
            out[k][kind].append({"ticker": t, "close": round(float(r["close"]), 2), "ma": round(float(r[k]), 2),
                                 "dist_pct": round(float(r[f"{k}_dist"]), 1), "correction": round(float(r["correction"]), 1),
                                 "quality": sc, "penalty": pen, "penalty_why": pen_why, "trend_label": label,
                                 "score": round(max(0.0, sc - pen), 1), "parts": parts, "reasons": reasons(r, k), "plan": pl,
                                 "prior_high": round(float(r["hi126"]), 2),
                                 "chart": {"close": [round(float(x), 2) for x in f["close"].iloc[-126:]],
                                           "sma200": [None if x != x else round(float(x), 2) for x in f["sma200"].iloc[-126:]],
                                           "ema50": [None if x != x else round(float(x), 2) for x in f["ema50"].iloc[-126:]]}})
    for k in out:
        for kind in out[k]:
            out[k][kind].sort(key=lambda x: -x["score"])
    return out


# ------------------------------------------------------------------ backtest

def _simulate(f: pd.DataFrame, i: int, pl: dict, horizon: int, cost: float, entry_type: str = "stop") -> dict | None:
    """Buy-stop above the signal high (5 sessions) or next open; exit at the stop, the
    prior-high target or after `horizon` sessions. A stop and target on the same bar
    count as the stop."""
    o, h, l, c = (f[x].to_numpy() for x in ("open", "high", "low", "close"))
    n = len(f)
    entry, stop, target = pl["entry"], pl["stop"], pl["target"]
    fill_i = fill = None
    if entry_type == "open":
        if i + 1 < n:
            fill_i, fill = i + 1, o[i + 1]
    else:
        for j in range(i + 1, min(n, i + 1 + pl["expiry_sessions"])):
            if h[j] >= entry:
                fill_i, fill = j, max(o[j], entry)
                break
    if fill_i is None:
        return None
    risk = fill - stop
    if risk <= 0:
        return None
    if target <= fill + risk:              # prior high too close: use 2R as the target
        target = fill + 2 * risk
    for j in range(fill_i, min(n, fill_i + horizon)):
        if o[j] <= stop and j > fill_i:
            px, how = o[j], "stop"
            break
        if l[j] <= stop:
            px, how = stop, "stop"
            break
        if h[j] >= target:
            px, how = (max(o[j], target) if j > fill_i else target), "target"
            break
    else:
        j = min(n - 1, fill_i + horizon - 1)
        if fill_i + horizon - 1 > n - 1:
            return {"open": True}
        px, how = c[j], "time"
    r = (px - fill - cost * (fill + px)) / risk
    return {"r": r, "how": how, "held": j - fill_i, "ret_pct": (px / fill - 1) * 100, "fill_i": fill_i, "exit_i": j}


def _stats(rs: list[float], extra: list[dict] | None = None) -> dict:
    if not rs:
        return {"trades": 0}
    a = np.array(rs)
    sd = a.std(ddof=1) if len(a) > 1 else 0.0
    wins, losses = a[a > 0], a[a <= 0]
    out = {"trades": int(len(a)), "win_rate": round(float((a > 0).mean() * 100), 1), "avg_r": round(float(a.mean()), 3),
           "pf": round(float(wins.sum() / -losses.sum()), 2) if losses.sum() < 0 else None,
           "t_stat": round(float(a.mean() / (sd / math.sqrt(len(a)))), 2) if sd > 0 else None}
    if extra:
        out["hit_target"] = round(100 * sum(1 for e in extra if e["how"] == "target") / len(extra), 1)
        out["avg_hold"] = round(float(np.mean([e["held"] for e in extra])), 1)
        out["avg_ret"] = round(float(np.mean([e["ret_pct"] for e in extra])), 2)
        out["avg_vs_spy"] = round(float(np.mean([e["vs_spy"] for e in extra if e.get("vs_spy") is not None])), 2) \
            if any(e.get("vs_spy") is not None for e in extra) else None
    return out


def backtest(price_cache: dict, spy: pd.DataFrame, tickers: list[str], cfg: dict = CFG, seeds: int = 10) -> dict:
    """Every reclaim since history allows, per average, plus variants that answer 'which
    average works better' and 'does the rising rule matter', against random entries."""
    import random
    def naive(df):
        if df is None or df.index.tz is None:
            return df
        d = df.copy()
        d.index = d.index.tz_localize(None).normalize()
        return d
    spy = naive(spy)
    sp = spy["Close"]
    cost = cfg["cost_pct"] / 100
    H = cfg["horizon"]
    feats = {}
    for t in tickers:
        df = naive(price_cache.get(t))
        if df is not None and len(df) >= 320:
            f = features(df, sp, cfg)
            f["ema50_sma"] = df["Close"].rolling(50).mean()
            feats[t] = f
    if len(feats) < 20:
        return {"error": f"not enough history ({len(feats)} tickers)"}
    spy_fwd = (sp.shift(-H) / sp - 1) * 100

    def run(k: str, mode: str = "main") -> tuple[list, list]:
        rs, ex = [], []
        for t, f in feats.items():
            g = f
            if mode == "sma50":           # same rules on the 50-day SMA instead of the EMA
                g = f.copy()
                g["ema50"] = f["ema50_sma"]
                g["ema50_slope"] = (g["ema50"] / g["ema50"].shift(20) - 1) * 100
                below = g["close"] < g["ema50"]
                g["ema50_below15"] = below.astype(float).shift(1).rolling(cfg["lookback"]).sum()
                g["ema50_undercut"] = ((g["low"] / g["ema50"]).rolling(cfg["lookback"]).min() - 1) * 100
                g["ema50_run"] = _run_above(~below)
                g["ema50_dist"] = (g["close"] / g["ema50"] - 1) * 100
            last = -999
            hits = np.flatnonzero(signal_mask(g, k, cfg, falling200=(mode == "falling200")).to_numpy())
            for i in hits:
                if i < 260 or i >= len(g) - 1:
                    continue
                r = g.iloc[i]
                if mode == "falling200":
                    if not (r["sma200_slope"] <= 0 and r["sma200"] == r["sma200"]):
                        continue
                    r2 = r.copy()
                    r2["sma200_slope"] = 1.0         # bypass the rising rules only
                    r2["sma200_slope60"] = max(float(r2["sma200_slope60"]), cfg["min_slope60"])
                    ok = signal(r2, k, cfg)
                else:
                    ok = signal(r, k, cfg)
                if not ok or i - last < 20:
                    continue
                last = i
                pl = plan(r, k, cfg)
                res = _simulate(g, i, pl, H, cost)
                if not res or res.get("open"):
                    continue
                sc, _ = score(r, k, pl)
                pen, _, lab = downtrend_penalty(r, k)
                sc = max(0.0, sc - pen)
                res["label"] = lab
                d = g.index[res["fill_i"]]
                res["vs_spy"] = res["ret_pct"] - float(spy_fwd.asof(d)) if spy_fwd.asof(d) == spy_fwd.asof(d) else None
                res["score"] = sc
                res["risk_pct"] = pl["risk_pct"]
                res["r_target"] = (pl["target"] - pl["entry"]) / (pl["entry"] - pl["stop"])
                rs.append(res["r"])
                ex.append(res)
        return rs, ex

    out = {"horizon": H, "tickers": len(feats), "setups": {}}
    pool = [(t, i) for t, f in feats.items() for i in range(260, len(f) - H - 6, 5)
            if f["sma200_slope"].iat[i] > 0 and f["close"].iat[i] > f["sma200"].iat[i]
            and f["dvol50"].iat[i] >= cfg["min_dollar_vol"] and f["close"].iat[i] >= cfg["min_price"]]
    for k, mode, name in (("sma200", "main", "Reclaim of a rising 200-day SMA"),
                          ("ema50", "main", "Reclaim of a 50-day EMA (rising 200-day)"),
                          ("ema50", "sma50", "Same rules on the 50-day SMA"),
                          ("sma200", "falling200", "Reclaim of a FALLING 200-day SMA")):
        rs, ex = run(k, mode)
        st = _stats(rs, ex)
        block = {"name": name, "average": k, "mode": mode, **st}
        if mode == "main" and ex:
            med = float(np.median([e["score"] for e in ex]))
            hi = [e["r"] for e in ex if e["score"] >= med]
            lo = [e["r"] for e in ex if e["score"] < med]
            block["score_split"] = {"top_half": _stats(hi), "bottom_half": _stats(lo), "median_score": round(med, 1)}
            block["by_label"] = [{"label": name, **_stats([e["r"] for e in ex if e.get("label") == name],
                                                          [e for e in ex if e.get("label") == name])} for _, name in TREND_LABELS]
            # random entries with the same risk and target multiple, in stocks above a rising 200-day
            base = []
            for s in range(seeds):
                rnd = random.Random(s)
                br = []
                for e in ex:
                    if not pool:
                        break
                    t, i = rnd.choice(pool)
                    f = feats[t]
                    px = f["close"].iat[i]
                    risk = px * e["risk_pct"] / 100
                    pl = {"entry": px, "stop": px - risk, "target": px + max(e["r_target"], 1.0) * risk,
                          "expiry_sessions": 1}
                    res = _simulate(f, i, pl, H, cost, entry_type="open")
                    if res and not res.get("open"):
                        br.append(res["r"])
                if br:
                    base.append(float(np.mean(br)))
            block["random"] = {"avg_r": round(float(np.mean(base)), 3) if base else None,
                               "p90": round(float(np.percentile(base, 90)), 3) if base else None, "runs": len(base)}
            n, a, t_, pf = st.get("trades", 0), st.get("avg_r"), st.get("t_stat"), st.get("pf")
            rb, p90 = block["random"]["avg_r"], block["random"]["p90"]
            checks = [
                {"ok": n >= 30, "text": f"{n} trades (need >= 30)"},
                {"ok": a is not None and a >= 0.15, "text": f"average {a if a is not None else 'n/a'}R after costs (need >= +0.15R)"},
                {"ok": t_ is not None and t_ >= 2.0, "text": f"not luck: {t_ if t_ is not None else 'n/a'} standard errors above zero (need >= 2)"},
                {"ok": a is not None and rb is not None and p90 is not None and a - rb >= 0.10 and a > p90,
                 "text": f"beats random entries ({rb}R on average, {p90}R for the luckiest 10%)"},
            ]
            block["verdict"] = {"pass": all(c["ok"] for c in checks), "checks": checks}
        out["setups"][f"{k}:{mode}"] = block
    m2, m5 = out["setups"].get("sma200:main", {}), out["setups"].get("ema50:main", {})
    if m2.get("trades") and m5.get("trades"):
        better = "sma200" if (m2.get("avg_r") or -9) > (m5.get("avg_r") or -9) else "ema50"
        out["better"] = {"average": better, "label": SETUPS[better]["label"]}
    return out
