"""Momentum-leader swing strategy: the only source of new trades in the Action Plan.

Pure functions (no downloads, no files). The same code produces today's signals, the
trade log outcomes and the backtest, so what the backtest measures is exactly what the
report tells you to do.

The strategy, and why
---------------------
1. Market switch (SPY and QQQ). Most breakouts fail when the index is below its 200-day
   average, so the switch decides how many positions are allowed: ON 4, CAUTION 2, OFF 0.
2. Leaders only. Point-in-time relative strength (weighted 3/6/9/12-month return, ranked
   across your universe each day) in the top 20%, price within 15% of the 52-week high
   (George & Hwang 2004: nearness to the 52-week high predicts returns), and a clean
   uptrend (close > 50-day > 200-day, 200-day rising).
3. Two entries, nothing else:
   - Breakout: a tight base (<= 12% deep over 15 sessions) just under a pivot near the
     high. Buy-stop-limit above the pivot, valid one week. Stop under the last 7 lows,
     risk between max(3%, 1 ATR) and 8%.
   - Pullback (daily check, off the weekend plan by default): RSI(2) < 10 in a strong
     uptrend (Connors). Buy-limit at the signal close for the next session only; exit at
     the next open after a close above the 5-day average, or after 7 sessions; a wide
     2.5-ATR disaster stop.
4. Breakout exits let winners run: sell 1/3 at +2R and move the stop to entry; then each
   weekend raise the stop to 1% under the 20-day EMA. No fixed upper target. A trade
   still below +1R after 15 sessions is closed (time exit).
"""
from __future__ import annotations

import math

import numpy as np
import pandas as pd

CFG = {
    # universe filters (Dec 15 review): $ volume is the liquidity test that matters; a
    # share-count minimum only removes high-priced stocks (a $400 stock trading 1M shares
    # is $400M a day), so it is off (set min_avg_vol to 2_000_000 to restore it)
    "min_avg_vol": 0,            # 50-day average volume, shares (0 = off)
    "min_dollar_vol": 50e6,      # 50-day average daily $ volume
    "min_mcap": 1e9,             # live only (no free market-cap history for the backtest)
    "growth_min": 0.25,          # CANSLIM growth: sales growth, latest quarter YoY and TTM
    "mom_range_min": 0.70,       # close in the top 30% of its 52-week range
    # swing candidates = leaders in leading groups (trend template + RS + group + range)
    "cand_rs_min": 70.0,
    "cand_group_min": 50.0,      # stock's industry (or sector) in the stronger half of groups
    "mom_top": 25,
    # market switch
    "switch_caps": {"ON": 4, "CAUTION": 2, "OFF": 0},
    # leader screen
    "min_price": 10.0,
    "rs_min": 80.0,              # RS percentile within the universe, 0-100
    "max_from_high": 15.0,       # % below the 52-week high
    "sma200_rising_lb": 20,      # 200-day SMA higher than 20 sessions ago
    # breakout setup
    "base_len": 15,
    "base_max_depth": 12.0,      # % from pivot to base low
    "pivot_near_high": 8.0,      # pivot within 8% of the 52-week high
    "close_below_pivot": 5.0,    # close within 5% under the pivot (not yet extended)
    "stop_lookback": 7,
    "stop_max_pct": 8.0,
    "stop_min_pct": 3.0,
    "stop_min_atr": 1.0,
    "order_sessions": 5,
    "stop_limit_pct": 1.5,
    # breakout exits
    "partial_r": 2.0,
    "partial_frac": 1 / 3,
    "trail_ema_buffer": 1.0,     # % below the 20-day EMA
    "time_stop": 15,
    "time_stop_min_r": 1.0,
    # pullback setup and exits
    "pb_rs_min": 70.0,
    "pb_rsi_max": 10.0,
    "pb_stop_atr": 2.5,
    "pb_stop_max_pct": 10.0,
    "pb_max_hold": 7,
    # pullback to the 50 / 100-day average in a quality uptrend (weekend orders, same exits as breakouts)
    "mp_rs_min": 60.0,           # upper 40% of relative strength: strong, not necessarily a top leader
    "mp_mas": (50, 100, 200),    # averages that count as the buy zone (deepest touched one is used)
    "mp_touch_tol": 1.0,         # "touched" = a low within 1% of the average ...
    "mp_lookback": 5,            # ... in the last 5 sessions
    "mp_min_depth": 5.0,         # a real pullback: >= 5% from the 20-day high to the 10-day low
    "mp_max_gap": 5.0,           # story check: no gap-down > 5% in the last 20 sessions
    "mp_confirm": True,          # buy only after a close back above the average and above the prior high
    "mp_stop_atr_nc": 1.5,       # unconfirmed (limit-at-the-average) variant: stop 1.5 ATR under
    "mp_watch_above": 4.0,       # watch list: within 4% above the average, not confirmed yet
    # costs: slippage + fees per side, % of price
    "cost_pct": 0.10,
}

RS_WEIGHTS = ((63, 0.4), (126, 0.2), (189, 0.2), (252, 0.2))


# ---------------------------------------------------------------- indicators

def rsi(close: pd.Series, n: int) -> pd.Series:
    """Wilder's RSI."""
    d = close.diff()
    up = d.clip(lower=0).ewm(alpha=1 / n, adjust=False).mean()
    dn = (-d.clip(upper=0)).ewm(alpha=1 / n, adjust=False).mean()
    rs = up / dn.replace(0, np.nan)
    out = 100 - 100 / (1 + rs)
    return out.where(dn > 0, 100.0)


def atr(df: pd.DataFrame, n: int = 14) -> pd.Series:
    pc = df["Close"].shift(1)
    tr = pd.concat([df["High"] - df["Low"], (df["High"] - pc).abs(), (df["Low"] - pc).abs()], axis=1).max(axis=1)
    return tr.ewm(alpha=1 / n, adjust=False).mean()


def features(df: pd.DataFrame, cfg: dict = CFG) -> pd.DataFrame:
    """Per-bar indicators. Every column at row i uses bars <= i only (no look-ahead),
    so features(df[:k]).iloc[-1] equals features(df).iloc[k-1]."""
    c, h, l = df["Close"], df["High"], df["Low"]
    f = pd.DataFrame(index=df.index)
    f["open"], f["high"], f["low"], f["close"] = df["Open"], h, l, c
    f["sma5"] = c.rolling(5).mean()
    f["sma50"] = c.rolling(50).mean()
    f["sma200"] = c.rolling(200).mean()
    f["sma200_prev"] = f["sma200"].shift(cfg["sma200_rising_lb"])
    f["ema20"] = c.ewm(span=20, adjust=False).mean()
    f["atr"] = atr(df, 14)
    f["rsi2"] = rsi(c, 2)
    f["hi252"] = h.rolling(252, min_periods=200).max()
    n = cfg["base_len"]
    f["pivot"] = h.rolling(n).max()
    f["base_low"] = l.rolling(n).min()
    f["stop_low"] = l.rolling(cfg["stop_lookback"]).min()
    mom = 0.0
    for lb, w in RS_WEIGHTS:
        mom = mom + w * (c / c.shift(lb) - 1)
    f["mom"] = mom
    f["ret_12_1"] = c.shift(21) / c.shift(252) - 1
    f["vol63"] = c.pct_change().rolling(63).std() * math.sqrt(252)
    f["sma100"] = c.rolling(100).mean()
    f["sma150"] = c.rolling(150).mean()
    v = df["Volume"] if "Volume" in df else pd.Series(np.nan, index=df.index)
    f["avg_vol50"] = v.rolling(50).mean()
    f["dvol50"] = (c * v).rolling(50).mean()
    f["low252"] = l.rolling(252, min_periods=200).min()
    f["range_pos"] = (c - f["low252"]) / (f["hi252"] - f["low252"])
    # Minervini's trend template: close > 50 > 150 > 200, 200 rising, >= 30% above the
    # 52-week low, within 25% of the 52-week high
    f["trend_template"] = ((c > f["sma50"]) & (f["sma50"] > f["sma150"]) & (f["sma150"] > f["sma200"])
                           & (f["sma200"] > f["sma200_prev"]) & (c >= 1.30 * f["low252"]) & (c >= 0.75 * f["hi252"]))
    lb = cfg["mp_lookback"]
    f["touch50"] = (l / f["sma50"]).rolling(lb).min()
    f["touch100"] = (l / f["sma100"]).rolling(lb).min()
    f["touch200"] = (l / f["sma200"]).rolling(lb).min()
    f["hi20"] = h.rolling(20).max()
    f["low10"] = l.rolling(10).min()
    f["low5"] = l.rolling(5).min()
    f["prev_high"] = h.shift(1)
    f["gap20"] = (df["Open"] / c.shift(1) - 1).rolling(20).min()
    return f


def rs_percentiles(feats: dict[str, pd.DataFrame]) -> pd.DataFrame:
    """dates x tickers RS percentile (0-100) of the weighted momentum, ranked across the
    universe on each date using only that date's values."""
    mom = pd.DataFrame({t: f["mom"] for t, f in feats.items()})
    return mom.rank(axis=1, pct=True) * 100


# ---------------------------------------------------------------- market switch

def market_switch(spy: pd.DataFrame, qqq: pd.DataFrame | None, i: int | None = None) -> dict:
    """ON: SPY and QQQ above their 200-day, SPY above its 50-day and the 50 above the 200.
    OFF: SPY below its 200-day. Otherwise CAUTION. i = bar index (default: last)."""
    def lv(df):
        c = df["Close"]
        s50, s200 = c.rolling(50).mean(), c.rolling(200).mean()
        k = len(c) - 1 if i is None else i
        return float(c.iloc[k]), float(s50.iloc[k]), float(s200.iloc[k])
    sc, s50, s200 = lv(spy)
    checks = {"SPY above 200-day": sc > s200, "SPY above 50-day": sc > s50, "SPY 50-day above 200-day": s50 > s200}
    if qqq is not None and len(qqq) >= 200:
        qc, q50, q200 = lv(qqq)
        checks["QQQ above 200-day"] = qc > q200
        q = {"close": round(qc, 2), "sma50": round(q50, 2), "sma200": round(q200, 2)}
    else:
        q = None
    if any(v != v for v in (sc, s50, s200)):
        state = "CAUTION"
    elif not checks["SPY above 200-day"]:
        state = "OFF"
    elif all(checks.values()):
        state = "ON"
    else:
        state = "CAUTION"
    return {"state": state, "cap": CFG["switch_caps"][state], "checks": checks,
            "spy": {"close": round(sc, 2), "sma50": round(s50, 2), "sma200": round(s200, 2)}, "qqq": q}


def switch_series(spy: pd.DataFrame, qqq: pd.DataFrame | None) -> pd.Series:
    """Market-switch state for every SPY bar (vectorised version of market_switch)."""
    c = spy["Close"]
    s50, s200 = c.rolling(50).mean(), c.rolling(200).mean()
    above200, above50, gc = c > s200, c > s50, s50 > s200
    ok = above200 & above50 & gc
    if qqq is not None:
        qc = qqq["Close"].reindex(c.index).ffill()
        ok = ok & (qc > qc.rolling(200).mean())
    st = pd.Series("CAUTION", index=c.index)
    st[ok] = "ON"
    st[~above200] = "OFF"
    st[s200.isna()] = "CAUTION"
    return st


# ---------------------------------------------------------------- setups

def is_leader(row: pd.Series, rs_pct: float, cfg: dict = CFG) -> bool:
    try:
        return bool(row["close"] >= cfg["min_price"] and rs_pct >= cfg["rs_min"]
                    and row["close"] > row["sma50"] > row["sma200"] and row["sma200"] > row["sma200_prev"]
                    and row["close"] >= row["hi252"] * (1 - cfg["max_from_high"] / 100))
    except (TypeError, KeyError):
        return False


def breakout_setup(row: pd.Series, rs_pct: float, cfg: dict = CFG) -> dict | None:
    """Tight base right under a pivot near the 52-week high, in a leader. Returns the
    order (buy-stop-limit) or None."""
    if not is_leader(row, rs_pct, cfg):
        return None
    pivot, base_low, close, a = row["pivot"], row["base_low"], row["close"], row["atr"]
    if any(x != x for x in (pivot, base_low, a)) or pivot <= 0:
        return None
    depth = (pivot - base_low) / pivot * 100
    if depth > cfg["base_max_depth"]:
        return None
    if pivot < row["hi252"] * (1 - cfg["pivot_near_high"] / 100):
        return None
    if close < pivot * (1 - cfg["close_below_pivot"] / 100):
        return None
    entry = math.ceil(pivot * 1.001 * 100) / 100
    stop = max(row["stop_low"] * 0.995, entry * (1 - cfg["stop_max_pct"] / 100))
    stop = min(stop, entry - cfg["stop_min_atr"] * a, entry * (1 - cfg["stop_min_pct"] / 100))
    risk_pct = (entry - stop) / entry * 100
    if stop <= 0 or risk_pct > cfg["stop_max_pct"] + 1e-9:
        return None                       # one ATR is more than 8%: too volatile for this plan
    return {"entry_type": "buy_stop", "entry": round(entry, 2), "limit": round(entry * (1 + cfg["stop_limit_pct"] / 100), 2),
            "stop": round(stop, 2), "tp1": round(entry + cfg["partial_r"] * (entry - stop), 2), "tp2": None,
            "risk_pct": round(risk_pct, 2), "expiry_sessions": cfg["order_sessions"],
            "base_depth": round(depth, 1), "pivot": round(float(pivot), 2),
            "from_pivot_pct": round((pivot / close - 1) * 100, 1)}


def pullback_setup(row: pd.Series, rs_pct: float, cfg: dict = CFG) -> dict | None:
    """RSI(2) < 10 in a strong uptrend. Buy-limit at the close for the next session only."""
    try:
        ok = (row["close"] >= cfg["min_price"] and rs_pct >= cfg["pb_rs_min"]
              and row["close"] > row["sma200"] and row["sma50"] > row["sma200"] and row["rsi2"] < cfg["pb_rsi_max"])
    except (TypeError, KeyError):
        return None
    if not ok:
        return None
    entry, a = float(row["close"]), float(row["atr"])
    stop = max(entry - cfg["pb_stop_atr"] * a, entry * (1 - cfg["pb_stop_max_pct"] / 100))
    return {"entry_type": "buy_limit", "entry": round(entry, 2), "limit": None, "stop": round(stop, 2),
            "tp1": None, "tp2": None, "risk_pct": round((entry - stop) / entry * 100, 2), "expiry_sessions": 1,
            "rsi2": round(float(row["rsi2"]), 1), "sma5": round(float(row["sma5"]), 2)}


def liquidity_ok(row: pd.Series, cfg: dict = CFG) -> bool:
    """Price >= $10, 50-day average volume >= 2M shares and >= $100M a day."""
    try:
        return bool(row["close"] >= cfg["min_price"] and row["avg_vol50"] >= cfg["min_avg_vol"]
                    and row["dvol50"] >= cfg["min_dollar_vol"])
    except (TypeError, KeyError):
        return False


def candidate_checks(row: pd.Series, rs_pct: float, group_pct: float | None, cfg: dict = CFG) -> dict:
    """Each swing-candidate rule with pass / fail, so the page can say why a stock is out."""
    gp = group_pct if group_pct is not None and group_pct == group_pct else None
    return {
        "liquid": liquidity_ok(row, cfg),
        "trend template": bool(row.get("trend_template", False)),
        f"RS >= {cfg['cand_rs_min']:.0f}": rs_pct >= cfg["cand_rs_min"],
        "top 30% of 52w range": bool(row["range_pos"] >= cfg["mom_range_min"]) if row["range_pos"] == row["range_pos"] else False,
        "group in stronger half": True if gp is None else gp >= cfg["cand_group_min"],
    }


def candidate_ok(row: pd.Series, rs_pct: float, group_pct: float | None, cfg: dict = CFG) -> bool:
    return all(candidate_checks(row, rs_pct, group_pct, cfg).values())


def growth_points(g: dict | None, cfg: dict = CFG) -> tuple[float | None, list[str]]:
    """0-100 growth score from fundamentals (live only): sales growth this quarter (40),
    TTM / fiscal year (30), accelerating vs the previous quarter (15), EPS growth this
    quarter >= 25% (15). None when nothing is known."""
    if not g or all(g.get(k) is None for k in ("rev_q", "rev_ttm", "eps_q")):
        return None, []
    m, why = 0.0, []
    lim = cfg["growth_min"]
    if g.get("rev_q") is not None and g["rev_q"] >= lim:
        m += 40; why.append("C: sales +{:.0f}% this quarter".format(g["rev_q"] * 100))
    if g.get("rev_ttm") is not None and g["rev_ttm"] >= lim:
        m += 30; why.append("A: sales +{:.0f}% {}".format(g["rev_ttm"] * 100, g.get("rev_basis") or "TTM"))
    if g.get("rev_q") is not None and g.get("rev_q_prev") is not None and g["rev_q"] > g["rev_q_prev"]:
        m += 15; why.append("sales growth accelerating")
    if g.get("eps_q") is not None and g["eps_q"] >= lim:
        m += 15; why.append("EPS +{:.0f}% this quarter".format(g["eps_q"] * 100))
    return m, why


def swing_score(rec: dict, growth: float | None) -> float:
    """0-100: relative strength 35, group strength 20, growth 20 (neutral 50 if unknown),
    closeness to the 52-week high 15, tightness of the last 15 sessions 10."""
    gp = rec.get("group_pct")
    near = max(0.0, 1 - (rec.get("from_high_pct") or 25) / 25) * 100
    tight = max(0.0, min(1.0, 1 - (rec.get("depth15") or 20) / 20)) * 100
    return round(0.35 * rec["rs_pct"] + 0.20 * (50 if gp is None else gp) + 0.20 * (50 if growth is None else growth)
                 + 0.15 * near + 0.10 * tight, 1)


def momentum_ok(row: pd.Series, cfg: dict = CFG) -> bool:
    """Momentum section filter: liquid, above the 50-day, top 30% of the 52-week range."""
    try:
        return bool(liquidity_ok(row, cfg) and row["close"] > row["sma50"] and row["range_pos"] >= cfg["mom_range_min"])
    except (TypeError, KeyError):
        return False


def _mp_trend(row: pd.Series, rs_pct: float, cfg: dict) -> bool:
    try:
        return bool(row["close"] >= cfg["min_price"] and rs_pct >= cfg["mp_rs_min"]
                    and row["sma200"] > row["sma200_prev"] and row["sma50"] > row["sma200"] and row["close"] > row["sma200"])
    except (TypeError, KeyError):
        return False


def _mp_story(row: pd.Series, cfg: dict) -> tuple[bool, float]:
    """Price part of the story check (backtestable): pullback deep enough, no big gap-down."""
    depth = (row["hi20"] - row["low10"]) / row["hi20"] * 100
    return bool(depth >= cfg["mp_min_depth"] and row["gap20"] >= -cfg["mp_max_gap"] / 100), depth


def ma_pullback_setup(row: pd.Series, rs_pct: float, cfg: dict = CFG) -> dict | None:
    """Pullback to the 50 or 100-day average in an uptrend.
    Confirmed (default): the stock touched the average in the last 5 sessions, then closed
    back above it and above the previous day's high. Order: buy-stop above that day's high,
    valid 5 sessions; stop under the 5-day low (3%-8%, >= 1 ATR). Same exits as breakouts.
    Unconfirmed variant (mp_confirm False, for the backtest comparison): buy-limit at the
    average while the stock is approaching it, stop 1.5 ATR under."""
    if not _mp_trend(row, rs_pct, cfg):
        return None
    need = ("sma100", "touch50", "touch100", "hi20", "low10", "low5", "prev_high", "gap20", "atr")
    if any(row[k] != row[k] for k in need):
        return None
    ok, depth = _mp_story(row, cfg)
    if not ok:
        return None
    tol = 1 + cfg["mp_touch_tol"] / 100
    close, a = float(row["close"]), float(row["atr"])
    use100 = 100 in cfg["mp_mas"] and row["sma100"] > row["sma200"]
    use200 = 200 in cfg["mp_mas"] and row["touch200"] == row["touch200"]
    if cfg["mp_confirm"]:
        if use200 and row["touch200"] <= tol:
            n, ma = 200, row["sma200"]
        elif use100 and row["touch100"] <= tol:
            n, ma = 100, row["sma100"]
        elif 50 in cfg["mp_mas"] and row["touch50"] <= tol:
            n, ma = 50, row["sma50"]
        else:
            return None
        if not (close > ma and close > row["prev_high"]):
            return None
        entry = math.ceil(row["high"] * 1.001 * 100) / 100
        stop = max(row["low5"] * 0.995, entry * (1 - cfg["stop_max_pct"] / 100))
        et, limit = "buy_stop", round(entry * (1 + cfg["stop_limit_pct"] / 100), 2)
    else:
        if 50 in cfg["mp_mas"] and close > row["sma50"]:
            n, ma = 50, row["sma50"]
        elif use100 and close > row["sma100"]:
            n, ma = 100, row["sma100"]
        elif 200 in cfg["mp_mas"] and close > row["sma200"]:
            n, ma = 200, row["sma200"]
        else:
            return None
        if close > ma * (1 + cfg["mp_watch_above"] / 100):
            return None
        entry = round(min(ma * tol, close), 2)
        stop = entry - cfg["mp_stop_atr_nc"] * a
        stop = max(stop, entry * (1 - cfg["stop_max_pct"] / 100))
        et, limit = "buy_limit", None
    stop = min(stop, entry - cfg["stop_min_atr"] * a, entry * (1 - cfg["stop_min_pct"] / 100))
    risk_pct = (entry - stop) / entry * 100
    if stop <= 0 or risk_pct > cfg["stop_max_pct"] + 1e-9:
        return None
    return {"entry_type": et, "entry": round(entry, 2), "limit": limit, "stop": round(stop, 2),
            "tp1": round(entry + cfg["partial_r"] * (entry - stop), 2), "tp2": None, "risk_pct": round(risk_pct, 2),
            "expiry_sessions": cfg["order_sessions"], "ma": n, "ma_level": round(float(ma), 2), "depth": round(depth, 1),
            "gap20": round(float(row["gap20"]) * 100, 1), "above_ma_pct": round((close / ma - 1) * 100, 1)}


def ma_watch(row: pd.Series, rs_pct: float, cfg: dict = CFG) -> dict | None:
    """Approaching the zone: uptrend, story OK, pulled back, within 4% above the 50-day
    (or the 100-day if it already lost the 50). Not an order: set an alert at the average."""
    if not _mp_trend(row, rs_pct, cfg) or any(row[k] != row[k] for k in ("sma100", "hi20", "low10", "gap20")):
        return None
    ok, depth = _mp_story(row, cfg)
    if not ok:
        return None
    close = float(row["close"])
    if close > row["sma50"]:
        n, ma = 50, row["sma50"]
    elif 100 in cfg["mp_mas"] and row["sma100"] > row["sma200"] and close > row["sma100"]:
        n, ma = 100, row["sma100"]
    elif 200 in cfg["mp_mas"] and close > row["sma200"]:
        n, ma = 200, row["sma200"]
    else:
        return None
    above = (close / ma - 1) * 100
    if above > cfg["mp_watch_above"]:
        return None
    return {"ma": n, "ma_level": round(float(ma), 2), "above_ma_pct": round(above, 1), "depth": round(depth, 1)}


# ---------------------------------------------------------------- trade simulation

def _week_end(idx: pd.DatetimeIndex, i: int) -> bool:
    """True if bar i is the last session of its week (in the data)."""
    if i + 1 >= len(idx):
        return True
    return idx[i + 1].isocalendar()[1] != idx[i].isocalendar()[1] or (idx[i + 1] - idx[i]).days > 3


class Bars:
    """numpy view of a features() frame, built once per ticker so that thousands of
    simulated trades (backtest, random baseline) do not re-convert the frame."""
    __slots__ = ("open", "high", "low", "close", "ema20", "sma5", "index", "week_end", "n")

    def __init__(self, f: pd.DataFrame):
        for k in ("open", "high", "low", "close", "ema20", "sma5"):
            setattr(self, k, f[k].to_numpy(dtype=float))
        self.index = f.index
        self.n = len(f)
        iso = f.index.isocalendar()
        wk = (iso["year"].to_numpy() * 100 + iso["week"].to_numpy())
        we = np.ones(self.n, dtype=bool)
        if self.n > 1:
            gap = (f.index[1:] - f.index[:-1]).days > 3
            we[:-1] = (wk[1:] != wk[:-1]) | np.asarray(gap)
        self.week_end = we


def simulate(f, sig_i: int, plan: dict, kind: str, cfg: dict = CFG) -> dict:
    """Replay one trade bar by bar from the signal bar sig_i (the order is placed after
    that close). kind: 'breakout' (also used by the random baseline with entry_type
    'next_open') or 'pullback'. Conservative on ambiguous bars: a stop and a target in
    the same bar count as the stop.

    Returns status (Pending / Expired / Open / Partial / Stopped / Breakeven / Trail exit /
    Time exit / Exit), fill and exit bars and prices, and R after costs."""
    b = f if isinstance(f, Bars) else Bars(f)
    o, h, l, c, ema20, sma5, n = b.open, b.high, b.low, b.close, b.ema20, b.sma5, b.n
    week_end = b.week_end
    et = plan["entry_type"]
    entry, limit, stop0 = plan["entry"], plan.get("limit"), plan["stop"]
    out = {"status": "Pending", "fill_i": None, "exit_i": None, "fill_px": None, "exit_px": None, "r": None,
           "partial": False, "held": 0}

    # ---- entry
    fill_i = fill_px = None
    window = range(sig_i + 1, min(n, sig_i + 1 + plan.get("expiry_sessions", cfg["order_sessions"])))
    if et == "next_open":
        if sig_i + 1 < n:
            fill_i, fill_px = sig_i + 1, o[sig_i + 1]
    elif et == "buy_limit":
        for i in window:
            if l[i] <= entry:
                fill_i, fill_px = i, min(o[i], entry)
                break
    else:                                   # buy-stop(-limit)
        triggered = False
        for i in window:
            if not triggered and h[i] >= entry:
                triggered = True
                px = max(o[i], entry)
                if limit is None or px <= limit:
                    fill_i, fill_px = i, px
                    break
                if l[i] <= limit:           # gapped above the limit, came back to it
                    fill_i, fill_px = i, limit
                    break
                continue
            if triggered and l[i] <= limit:  # resting limit after the trigger
                fill_i, fill_px = i, min(o[i], limit)
                break
    if fill_i is None:
        sessions = 1 if et == "next_open" else plan.get("expiry_sessions", cfg["order_sessions"])
        out["status"] = "Expired" if sig_i + sessions <= n - 1 else "Pending"
        return out

    # breakout: the stop is a fixed price; pullback / baseline: same distance under the fill
    if kind == "pullback" or et == "next_open":
        stop0 = fill_px - (plan["entry"] - plan["stop"])
    risk = fill_px - stop0 if fill_px > stop0 else None
    if not risk or risk <= 0:
        return {**out, "status": "Expired"}
    stop = stop0
    out["stop0"], out["risk"] = float(stop0), float(risk)
    target = fill_px + cfg["partial_r"] * risk
    frac = cfg["partial_frac"]
    partial_px = None
    exit_i = exit_px = None
    status = "Open"
    pending_exit = None                      # decided at a close, executed next open

    i = fill_i
    while i < n:
        if pending_exit and i > fill_i:
            exit_i, exit_px, status = i, o[i], pending_exit
            break
        lo, hi, op = l[i], h[i], o[i]
        if i == fill_i:
            if lo <= stop:                   # conservative: assume the low came after the fill
                exit_i, exit_px, status = i, min(stop, fill_px), "Stopped"
                break
        else:
            if op <= stop:
                exit_i, exit_px = i, op
                status = "Stopped" if partial_px is None else ("Breakeven" if stop <= fill_px + 1e-9 else "Trail exit")
                break
            if lo <= stop:
                exit_i, exit_px = i, stop
                status = "Stopped" if partial_px is None else ("Breakeven" if stop <= fill_px + 1e-9 else "Trail exit")
                break
        held = i - fill_i
        if kind == "pullback":
            if c[i] > sma5[i]:
                pending_exit = "Exit"
            elif held + 1 >= cfg["pb_max_hold"]:
                pending_exit = "Time exit"
        else:
            if partial_px is None and hi >= target:
                partial_px = max(op, target) if i > fill_i else target
                stop = max(stop, fill_px)
                status = "Partial"
            if week_end[i]:                  # the weekend review
                if partial_px is not None:
                    stop = max(stop, ema20[i] * (1 - cfg["trail_ema_buffer"] / 100))
                elif held >= cfg["time_stop"] and c[i] < fill_px + cfg["time_stop_min_r"] * risk:
                    pending_exit = "Time exit"
        i += 1

    if exit_i is None:                       # still open: mark at the last close
        px_now = c[n - 1]
        out.update(status=status, fill_i=fill_i, fill_px=float(fill_px),
                   exit_i=None, exit_px=None, partial=partial_px is not None, held=n - 1 - fill_i,
                   stop_now=float(stop), mark_px=float(px_now))
        out["r_open"] = float(_r(fill_px, risk, partial_px, frac, px_now, cfg))
        return out
    r = _r(fill_px, risk, partial_px, frac, exit_px, cfg)
    out.update(status=status, fill_i=fill_i, fill_px=float(fill_px), exit_i=exit_i, exit_px=float(exit_px),
               partial=partial_px is not None, held=exit_i - fill_i, r=float(r), stop_now=float(stop))
    if partial_px is not None:
        out["partial_px"] = float(partial_px)
    return out


def _r(fill, risk, partial_px, frac, exit_px, cfg) -> float:
    """R multiple after costs (cost_pct per side on each share traded)."""
    cost = cfg["cost_pct"] / 100
    if partial_px is None:
        pnl = exit_px - fill - cost * (fill + exit_px)
    else:
        pnl = (frac * (partial_px - fill) + (1 - frac) * (exit_px - fill)
               - cost * (fill + frac * partial_px + (1 - frac) * exit_px))
    return pnl / risk


# ---------------------------------------------------------------- live scan

def scan_today(feats: dict[str, pd.DataFrame], rs: pd.DataFrame, gp: pd.DataFrame | None = None,
               cfg: dict = CFG) -> dict:
    """Last bar of each frame. 'universe' = one record per liquid ticker with its
    candidate checks; 'breakouts' = tight-base breakout orders in swing candidates only."""
    out = {"universe": [], "candidates": [], "breakouts": [], "illiquid": 0}
    last_rs = rs.ffill().iloc[-1] if len(rs) else pd.Series(dtype=float)
    last_gp = gp.ffill().iloc[-1] if gp is not None and len(gp) else pd.Series(dtype=float)
    for t, f in feats.items():
        if len(f) < 210:
            continue
        row = f.iloc[-1]
        p = float(last_rs.get(t, np.nan))
        if p != p:
            continue
        if not liquidity_ok(row, cfg):
            out["illiquid"] += 1
            continue
        g = last_gp.get(t, np.nan)
        g = None if g != g else float(g)
        c = f["close"]
        ret = lambda n: round(float(c.iloc[-1] / c.iloc[-1 - n] - 1) * 100, 1) if len(c) > n else None
        checks = candidate_checks(row, p, g, cfg)
        rec = {"ticker": t, "rs_pct": round(p, 1), "close": round(float(row["close"]), 2),
               "from_high_pct": round((1 - row["close"] / row["hi252"]) * 100, 1) if row["hi252"] == row["hi252"] else None,
               "mom_1m": ret(21), "mom_3m": ret(63), "mom_6m": ret(126), "mom_12m": ret(252),
               "range_pos": round(float(row["range_pos"]) * 100, 0) if row["range_pos"] == row["range_pos"] else None,
               "avg_vol_m": round(float(row["avg_vol50"]) / 1e6, 1), "dvol_m": round(float(row["dvol50"]) / 1e6, 0),
               "above50_pct": round((row["close"] / row["sma50"] - 1) * 100, 1),
               "sma50": round(float(row["sma50"]), 2), "sma200": round(float(row["sma200"]), 2),
               "depth15": round(float((row["pivot"] - row["base_low"]) / row["pivot"] * 100), 1) if row["pivot"] == row["pivot"] else None,
               "trend_template": bool(row["trend_template"]), "group_pct": None if g is None else round(g, 0),
               "checks": checks, "candidate": all(checks.values())}
        if rec["candidate"]:
            b = breakout_setup(row, p, cfg)
            if b:
                rec["breakout"] = b
                out["breakouts"].append({**rec, "plan": b, "score": round(p, 1)})
            out["candidates"].append(rec)
        out["universe"].append(rec)
    for k in ("universe", "candidates", "breakouts"):
        out[k].sort(key=lambda r: -r["rs_pct"])
    return out
