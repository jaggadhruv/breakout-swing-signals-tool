"""
patterns.py

Breakout pattern detection and technical indicators for daily_scan.py.

All functions take a pandas DataFrame with columns:
  Open, High, Low, Close, Volume  (index = DatetimeIndex, ascending)

Detection functions return a dict with:
  triggered: bool
  ... pattern-specific details (breakout_price, level, etc.)

Locked v1 patterns:
  - N-week high (N in {20, 55, 252})
  - Horizontal resistance break (tested cluster of swing highs)
  - Volatility contraction breakout (ATR compression then range expansion)

All patterns require volume >= 1.5x 20-day average on breakout day.
"""

from __future__ import annotations

import numpy as np
import pandas as pd


VOLUME_MULTIPLE_THRESHOLD = 1.5


# ============================================================================
# Technical indicators
# ============================================================================

def sma(series: pd.Series, period: int) -> pd.Series:
    return series.rolling(window=period, min_periods=period).mean()


def atr(prices: pd.DataFrame, period: int = 14) -> pd.Series:
    """Average True Range (Wilder-smoothed)."""
    high = prices["High"]
    low = prices["Low"]
    prev_close = prices["Close"].shift(1)
    tr = pd.concat(
        [
            high - low,
            (high - prev_close).abs(),
            (low - prev_close).abs(),
        ],
        axis=1,
    ).max(axis=1)
    return tr.ewm(alpha=1 / period, adjust=False, min_periods=period).mean()


def volume_multiple(prices: pd.DataFrame, lookback: int = 20) -> float | None:
    """Today's volume as a multiple of prior N-day average (excludes today)."""
    if len(prices) < lookback + 1:
        return None
    avg = prices["Volume"].iloc[-(lookback + 1):-1].mean()
    if avg <= 0:
        return None
    return float(prices["Volume"].iloc[-1] / avg)


def swing_low(prices: pd.DataFrame, lookback: int = 20) -> float | None:
    """Lowest low in the last N sessions (inclusive of today)."""
    if len(prices) < lookback:
        return None
    return float(prices["Low"].iloc[-lookback:].min())


def is_sma_rising(sma_series: pd.Series, lookback: int = 10) -> bool:
    """SMA now > SMA `lookback` sessions ago."""
    if len(sma_series.dropna()) < lookback + 1:
        return False
    return bool(sma_series.iloc[-1] > sma_series.iloc[-(lookback + 1)])


def high_52w_proximity(prices: pd.DataFrame) -> float | None:
    """Current close as a fraction of 52-week (252-session) high. 1.0 = at high."""
    if len(prices) < 20:
        return None
    lookback = min(252, len(prices))
    high_52w = float(prices["High"].iloc[-lookback:].max())
    if high_52w <= 0:
        return None
    return float(prices["Close"].iloc[-1] / high_52w)


def relative_strength_pct(stock: pd.DataFrame, index: pd.DataFrame, weeks: int) -> float | None:
    """Stock return minus index return over N weeks (5 trading days per week)."""
    sessions = weeks * 5
    if len(stock) < sessions + 1 or len(index) < sessions + 1:
        return None
    stock_ret = float(stock["Close"].iloc[-1] / stock["Close"].iloc[-(sessions + 1)] - 1)
    index_ret = float(index["Close"].iloc[-1] / index["Close"].iloc[-(sessions + 1)] - 1)
    return round((stock_ret - index_ret) * 100, 2)


def worst_recent_gap_down_pct(prices: pd.DataFrame, lookback: int = 20) -> float:
    """Worst overnight gap-down (as negative %) in the last N sessions.
    Returns 0.0 if none found. Gap = today's open vs prior close.
    """
    if len(prices) < lookback + 1:
        return 0.0
    recent = prices.iloc[-(lookback + 1):]
    prev_close = recent["Close"].shift(1)
    gap_pct = (recent["Open"] / prev_close - 1) * 100
    worst = float(gap_pct.min())
    return worst if worst < 0 else 0.0


# ============================================================================
# Momentum confluence indicators (RSI, ADX, Weekly MACD, 52W range position)
# ============================================================================

def rsi(close: pd.Series, period: int = 14) -> pd.Series:
    """Classic Wilder RSI."""
    delta = close.diff()
    gains = delta.where(delta > 0, 0.0)
    losses = -delta.where(delta < 0, 0.0)
    avg_gain = gains.ewm(alpha=1 / period, adjust=False, min_periods=period).mean()
    avg_loss = losses.ewm(alpha=1 / period, adjust=False, min_periods=period).mean()
    rs = avg_gain / avg_loss.replace(0, np.nan)
    return 100 - (100 / (1 + rs))


def adx(prices: pd.DataFrame, period: int = 14) -> pd.Series:
    """Average Directional Index (Wilder). Measures trend strength regardless
    of direction. ADX ≥ 20 = trending; < 20 = choppy / ranging."""
    high = prices["High"]
    low = prices["Low"]
    close = prices["Close"]
    prev_close = close.shift(1)

    tr = pd.concat([
        high - low,
        (high - prev_close).abs(),
        (low - prev_close).abs(),
    ], axis=1).max(axis=1)

    up_move = high.diff()
    down_move = -low.diff()
    plus_dm = pd.Series(
        np.where((up_move > down_move) & (up_move > 0), up_move, 0.0),
        index=high.index,
    )
    minus_dm = pd.Series(
        np.where((down_move > up_move) & (down_move > 0), down_move, 0.0),
        index=high.index,
    )

    atr_series = tr.ewm(alpha=1 / period, adjust=False, min_periods=period).mean()
    atr_safe = atr_series.replace(0, np.nan)
    plus_di = 100 * plus_dm.ewm(alpha=1 / period, adjust=False, min_periods=period).mean() / atr_safe
    minus_di = 100 * minus_dm.ewm(alpha=1 / period, adjust=False, min_periods=period).mean() / atr_safe

    denom = (plus_di + minus_di).replace(0, np.nan)
    dx = 100 * (plus_di - minus_di).abs() / denom
    return dx.ewm(alpha=1 / period, adjust=False, min_periods=period).mean()


def weekly_macd_histogram_positive(close: pd.Series) -> bool:
    """True if the latest weekly MACD(12,26,9) histogram is positive.
    Weekly MACD lagging-but-reliable confirmation of medium-term trend."""
    if len(close) < 150:  # need enough daily bars for 30+ weekly bars
        return False
    weekly = close.resample("W").last().dropna()
    if len(weekly) < 30:
        return False
    ema12 = weekly.ewm(span=12, adjust=False).mean()
    ema26 = weekly.ewm(span=26, adjust=False).mean()
    macd = ema12 - ema26
    signal = macd.ewm(span=9, adjust=False).mean()
    histogram = macd - signal
    last = histogram.iloc[-1]
    return bool(pd.notna(last) and float(last) > 0)


def range_52w_position(prices: pd.DataFrame) -> float | None:
    """Where current close sits in the 52-week range. 0 = at low, 1 = at high.
    Returns None if insufficient data."""
    if len(prices) < 252:
        return None
    window = prices.iloc[-252:]
    hi = float(window["High"].max())
    lo = float(window["Low"].min())
    cur = float(prices["Close"].iloc[-1])
    if hi <= lo:
        return None
    return (cur - lo) / (hi - lo)


def supertrend_state(
    prices: pd.DataFrame, atr_period: int = 10, multiplier: float = 2.5
) -> dict | None:
    """Compute Supertrend state matching TradingView free tier (ATR 10, mult 2.5).

    Returns {
      direction: +1 (long) or -1 (short)
      level: current trailing stop value (= Supertrend line)
      days_since_flip: bars since last direction change (0 = flipped today)
      stop_distance_pct: how far current close sits above the stop, as %
    }
    Or None if insufficient data.
    """
    if len(prices) < atr_period + 20:
        return None

    high = prices["High"]
    low = prices["Low"]
    close = prices["Close"]
    prev_close = close.shift(1)

    tr = pd.concat([
        high - low,
        (high - prev_close).abs(),
        (low - prev_close).abs(),
    ], axis=1).max(axis=1)
    atr_series = tr.ewm(alpha=1 / atr_period, adjust=False, min_periods=atr_period).mean()

    hl2 = (high + low) / 2
    basic_upper = hl2 + multiplier * atr_series
    basic_lower = hl2 - multiplier * atr_series

    n = len(prices)
    final_upper = basic_upper.to_numpy().copy()
    final_lower = basic_lower.to_numpy().copy()
    supertrend = np.empty(n)
    direction = np.empty(n, dtype=int)

    # Iteratively compute final bands and direction state
    for i in range(n):
        if i == 0 or np.isnan(final_upper[i]) or np.isnan(final_lower[i]):
            supertrend[i] = final_upper[i] if not np.isnan(final_upper[i]) else np.nan
            direction[i] = -1
            continue

        # Carry final upper band forward unless invalidated
        if basic_upper.iloc[i] >= final_upper[i - 1] and close.iloc[i - 1] <= final_upper[i - 1]:
            final_upper[i] = final_upper[i - 1]
        # (otherwise use basic_upper as-is, already assigned)

        # Carry final lower band forward unless invalidated
        if basic_lower.iloc[i] <= final_lower[i - 1] and close.iloc[i - 1] >= final_lower[i - 1]:
            final_lower[i] = final_lower[i - 1]

        prev_st = supertrend[i - 1]
        prev_dir = direction[i - 1]

        # State transition (TradingView-standard)
        if prev_dir == -1:
            # Previously short — flip to long if close breaks above upper
            if close.iloc[i] > final_upper[i]:
                supertrend[i] = final_lower[i]
                direction[i] = 1
            else:
                supertrend[i] = final_upper[i]
                direction[i] = -1
        else:
            # Previously long — flip to short if close breaks below lower
            if close.iloc[i] < final_lower[i]:
                supertrend[i] = final_upper[i]
                direction[i] = -1
            else:
                supertrend[i] = final_lower[i]
                direction[i] = 1

    # Count bars since last direction change
    current_dir = int(direction[-1])
    days_since_flip = 0
    for i in range(n - 2, -1, -1):
        if direction[i] != current_dir:
            break
        days_since_flip += 1

    current_close = float(close.iloc[-1])
    current_level = float(supertrend[-1])
    if np.isnan(current_level):
        return None

    # Distance from stop as positive % when long, negative when short
    if current_dir == 1:
        stop_distance_pct = (current_close - current_level) / current_level * 100
    else:
        stop_distance_pct = (current_close - current_level) / current_level * 100  # will be negative

    # Date of the flip bar, and how long the opposite phase before it lasted. A very
    # short prior phase (1-2 bars) is a whipsaw: the trend never really changed.
    flip_idx = n - 1 - days_since_flip
    prior_run = 0
    for i in range(flip_idx - 1, -1, -1):
        if direction[i] == current_dir:
            break
        prior_run += 1

    return {
        "direction": current_dir,
        "level": round(current_level, 2),
        "days_since_flip": int(days_since_flip),
        "flip_date": prices.index[flip_idx].strftime("%Y-%m-%d"),
        "prior_run_bars": int(prior_run),
        "stop_distance_pct": round(float(stop_distance_pct), 2),
        "close": round(current_close, 2),
    }


def golden_cross_recovery(
    prices: pd.DataFrame,
    short_period: int = 20,
    long_period: int = 200,
    max_distance_pct: float = 10.0,
    crossover_lookback_days: int = 15,
    rising_lookback_days: int = 5,
    min_below_bars: int = 15,
    min_depth_pct: float = 1.0,
    stats: dict | None = None,
) -> dict | None:
    """Stocks coming out of a correction: the 20 EMA made a GENUINE cross above the
    200 EMA from below within the last `crossover_lookback_days` sessions (after at
    least `min_below_bars` sessions below it, at least `min_depth_pct` % under it),
    is still above it, within `max_distance_pct` of it, and rising.

    Earlier versions only asked whether the 20 EMA had been at or below the 200 EMA on
    any bar of the window, so a single touch by an EMA that had been above for months
    counted as a "crossover". That is fixed here."""
    x = ema_cross_up(prices, short_period, long_period, crossover_lookback_days,
                     min_below_bars, min_depth_pct, stats)
    if x is None:
        return None
    if x["gap_pct"] > max_distance_pct:
        return None  # too extended: no longer "coming out of correction"
    short_ema = prices["Close"].ewm(span=short_period, adjust=False).mean()
    if len(short_ema) < rising_lookback_days + 1 or short_ema.iloc[-1] <= short_ema.iloc[-(rising_lookback_days + 1)]:
        return None  # 20 EMA must be rising
    return {
        "short_ema": x["fast_ema"],
        "long_ema": x["slow_ema"],
        "distance_pct": x["gap_pct"],
        "days_since_cross": x["cross_age"],
        "cross_date": x["cross_date"],
        "below_bars": x["below_bars"],
        "below_depth_pct": x["below_depth_pct"],
        "close": x["close"],
    }


# ============================================================================
# Support / resistance, break-and-retest, reversal swings
# ============================================================================

def _pivot_points(prices: pd.DataFrame, lookback: int, wing: int) -> list[tuple[float, str]]:
    """Confirmed swing highs/lows in the last `lookback` bars. A pivot needs
    `wing` bars on each side, so the newest `wing` bars can never be pivots."""
    window = prices.iloc[-lookback:]
    highs = window["High"].to_numpy()
    lows = window["Low"].to_numpy()
    pivots: list[tuple[float, str]] = []
    for i in range(wing, len(window) - wing):
        if highs[i] == highs[i - wing:i + wing + 1].max():
            pivots.append((float(highs[i]), "high"))
        if lows[i] == lows[i - wing:i + wing + 1].min():
            pivots.append((float(lows[i]), "low"))
    return pivots


def sr_levels(
    prices: pd.DataFrame, lookback: int = 120, wing: int = 5, cluster_pct: float = 1.5
) -> list[dict]:
    """Cluster pivot highs AND lows into horizontal levels (role reversal: an old
    resistance can act as support). Returns [{level, touches}] sorted by level."""
    if len(prices) < lookback:
        return []
    pivots = sorted(p for p, _ in _pivot_points(prices, lookback, wing))
    clusters: list[list[float]] = []
    for p in pivots:
        if clusters and p <= np.mean(clusters[-1]) * (1 + cluster_pct / 100):
            clusters[-1].append(p)
        else:
            clusters.append([p])
    return [{"level": float(np.mean(c)), "touches": len(c)} for c in clusters]


def nearest_support_resistance(
    prices: pd.DataFrame,
    lookback: int = 120,
    wing: int = 5,
    cluster_pct: float = 1.5,
    min_touches: int = 2,
) -> dict:
    """Nearest multi-touch level below and above today's close."""
    close = float(prices["Close"].iloc[-1])
    levels = [lv for lv in sr_levels(prices, lookback, wing, cluster_pct) if lv["touches"] >= min_touches]
    below = [lv for lv in levels if lv["level"] < close]
    above = [lv for lv in levels if lv["level"] > close]
    out: dict = {"close": round(close, 2), "support": None, "resistance": None}
    if below:
        s = max(below, key=lambda lv: lv["level"])
        out["support"] = {"level": round(s["level"], 2), "touches": s["touches"],
                          "distance_pct": round((close - s["level"]) / close * 100, 2)}
    if above:
        r = min(above, key=lambda lv: lv["level"])
        out["resistance"] = {"level": round(r["level"], 2), "touches": r["touches"],
                             "distance_pct": round((r["level"] - close) / close * 100, 2)}
    return out


def _resistance_touches_before(prices: pd.DataFrame, bo_idx: int, level: float,
                               lookback: int = 120, wing: int = 5, tol_pct: float = 1.5) -> int:
    """How many confirmed swing highs sat within tol_pct of `level` in the
    `lookback` bars before the breakout. ≥ 2 = a genuine, tested resistance."""
    pre = prices.iloc[max(0, bo_idx - lookback):bo_idx]
    if len(pre) < 2 * wing + 1:
        return 0
    return sum(1 for p, kind in _pivot_points(pre, len(pre), wing)
               if kind == "high" and abs(p - level) / level * 100 <= tol_pct)


def recent_breakout_status(
    prices: pd.DataFrame,
    max_age: int = 20,
    level_window: int = 55,
    vol_mult_min: float = 1.5,
    retest_band_pct: float = 2.0,
    fail_pct: float = 3.0,
    min_pullback_pct: float = 3.0,
) -> dict | None:
    """Find the most recent N-session-high breakout (on volume) 1..max_age bars
    ago, classify what price has done since, and list fake-breakout warnings.

    Status:
      "retest"  — pulled back ≥ min_pullback_pct from the post-breakout high, a
                  low in the last 3 bars came within retest_band_pct of the
                  level, and today's close is at/above the level (within 1%).
      "holding" — still above the level, no retest yet.
      "failing" — closed back below the level, but by less than fail_pct.
      "failed"  — closed more than fail_pct below the level (fake breakout).

    Fake-breakout flags (any status):
      weak_close      breakout-day close in the bottom half of its range
      marginal_volume breakout volume < 2× the 20-session average
      no_follow       post-breakout high never reached level + 3%
      heavy_selling   a down day since the breakout out-traded the breakout day
      back_below      today's close is below the breakout level
    """
    n = len(prices)
    if n < level_window + max_age + 21:
        return None
    o = prices["Open"].to_numpy()
    high = prices["High"].to_numpy()
    low = prices["Low"].to_numpy()
    close = prices["Close"].to_numpy()
    vol = prices["Volume"].to_numpy()

    bo_idx = None
    level = None
    for i in range(n - 2, n - 2 - max_age, -1):  # yesterday back to max_age bars ago
        prior_high = high[i - level_window:i].max()
        avg_vol = vol[i - 20:i].mean()
        if close[i] > prior_high and avg_vol > 0 and vol[i] / avg_vol >= vol_mult_min:
            bo_idx, level = i, float(prior_high)
            break
    if bo_idx is None:
        return None

    today_close = float(close[-1])
    post_high = float(high[bo_idx:].max())
    pullback_pct = (post_high - today_close) / post_high * 100
    recent_low = float(low[-3:].min())
    extension_pct = (today_close - level) / level * 100
    age = n - 1 - bo_idx
    bo_vol_mult = float(vol[bo_idx] / vol[bo_idx - 20:bo_idx].mean())
    bo_range = high[bo_idx] - low[bo_idx]
    bo_close_pos = (close[bo_idx] - low[bo_idx]) / bo_range if bo_range > 0 else 1.0

    heavy_selling = any(
        close[j] < close[j - 1] and vol[j] > vol[bo_idx] for j in range(bo_idx + 1, n)
    )
    flags = []
    if bo_close_pos < 0.5:
        flags.append("Weak breakout close")
    if bo_vol_mult < 2.0:
        flags.append("Marginal volume")
    if post_high < level * 1.03:
        flags.append("No follow-through")
    if heavy_selling:
        flags.append("Heavy selling since")
    if today_close < level:
        flags.append("Back below level")

    retested = (
        pullback_pct >= min_pullback_pct
        and recent_low <= level * (1 + retest_band_pct / 100)
        and today_close >= level * 0.99
    )
    if today_close < level * (1 - fail_pct / 100):
        status = "failed"
    elif retested:
        status = "retest"
    elif today_close > level:
        status = "holding"
    else:
        status = "failing"

    return {
        "status": status,
        "breakout_level": round(level, 2),
        "breakout_age": int(age),
        "breakout_vol_mult": round(bo_vol_mult, 2),
        "post_high": round(post_high, 2),
        "pullback_pct": round(pullback_pct, 2),
        "extension_pct": round(extension_pct, 2),
        "recent_low": round(recent_low, 2),
        "bounce_today": bool(today_close > float(close[-2])),
        "close": round(today_close, 2),
        "resistance_touches": _resistance_touches_before(prices, bo_idx, level),
        "fake_flags": flags,
    }


def todays_breakout_risk(prices: pd.DataFrame, level: float | None) -> list[str]:
    """Fake-breakout warnings for a breakout firing TODAY."""
    if level is None or len(prices) < 21:
        return []
    o, h, l, c = (float(prices[k].iloc[-1]) for k in ("Open", "High", "Low", "Close"))
    rng = h - l
    flags = []
    if rng > 0 and (c - l) / rng < 0.5:
        flags.append("Weak close (upper wick)")
    vm = volume_multiple(prices)
    if vm is not None and vm < 2.0:
        flags.append("Marginal volume")
    if c > level * 1.05:
        flags.append("Extended > 5% above level")
    if o > level and c < o:
        flags.append("Gap-and-fade")
    return flags


def mtf_rsi_bounce(
    prices: pd.DataFrame,
    monthly_min: float = 60.0,
    weekly_min: float = 60.0,
    daily_level: float = 50.0,
    cross_lookback: int = 3,
) -> dict | None:
    """Multi-timeframe RSI(14): monthly and weekly RSI both above their minimum
    (higher-timeframe momentum intact) and daily RSI crossed back above
    `daily_level` from below within the last `cross_lookback` sessions
    (short-term dip ending). Needs ~2+ years of daily data for monthly RSI."""
    c = prices["Close"]
    if len(c) < 300:
        return None
    try:
        monthly_close = c.resample("ME").last().dropna()
    except ValueError:  # pandas < 2.2
        monthly_close = c.resample("M").last().dropna()
    weekly_close = c.resample("W-FRI").last().dropna()
    if len(monthly_close) < 16 or len(weekly_close) < 30:
        return None
    m_rsi = float(rsi(monthly_close, 14).iloc[-1])
    w_rsi = float(rsi(weekly_close, 14).iloc[-1])
    if not (m_rsi >= monthly_min and w_rsi >= weekly_min):
        return None

    d = rsi(c, 14)
    d_now = float(d.iloc[-1])
    if d_now < daily_level:
        return None
    cross_age = None
    for k in range(0, cross_lookback):
        i = len(d) - 1 - k
        if d.iloc[i] >= daily_level and d.iloc[i - 1] < daily_level:
            cross_age = k
            break
    if cross_age is None:
        return None

    vol = prices["Volume"]
    cross_i = len(d) - 1 - cross_age
    avg20 = float(vol.iloc[cross_i - 20:cross_i].mean())
    cross_vol_mult = float(vol.iloc[cross_i] / avg20) if avg20 > 0 else 0.0
    dip_min = float(d.iloc[-15:].min())
    stop = float(prices["Low"].iloc[-10:].min()) * 0.99
    entry = float(c.iloc[-1])
    risk = entry - stop
    if risk <= 0:
        return None
    return {
        "monthly_rsi": round(m_rsi, 1),
        "weekly_rsi": round(w_rsi, 1),
        "daily_rsi": round(d_now, 1),
        "daily_rsi_dip": round(dip_min, 1),
        "cross_age": int(cross_age),
        "cross_vol_mult": round(cross_vol_mult, 2),
        "close": round(entry, 2),
        "entry": round(entry, 2),
        "stop": round(stop, 2),
        "tp1": round(entry + 2 * risk, 2),
        "tp2": round(entry + 3 * risk, 2),
    }


def reversal_swing_setup(
    prices: pd.DataFrame,
    min_pullback_pct: float = 5.0,
    max_pullback_pct: float = 25.0,
    rsi_oversold: float = 40.0,
) -> dict | None:
    """Pullback-in-uptrend reversal.

    Requires: close > 200 SMA (long-term uptrend intact), drawdown from the
    20-day high between min and max pullback %, RSI(14) touched ≤ rsi_oversold
    within the last 5 bars, and a bullish reversal candle TODAY:
      - bullish engulfing (prior red, today green, body engulfs prior body)
      - outside reversal (low below prior low, close above prior high)
      - hammer (lower wick ≥ 2× body, close in upper third of range)
    Returns trigger details plus entry / stop / targets, or None.
    """
    if len(prices) < 210:
        return None
    o, h, l, c = (prices[k] for k in ("Open", "High", "Low", "Close"))
    sma200 = float(c.rolling(200).mean().iloc[-1])
    today_c = float(c.iloc[-1])
    if today_c <= sma200:
        return None

    high20 = float(h.iloc[-20:].max())
    pullback = (high20 - float(l.iloc[-5:].min())) / high20 * 100
    if not (min_pullback_pct <= pullback <= max_pullback_pct):
        return None

    rsi_series = rsi(c, 14)
    rsi_min5 = float(rsi_series.iloc[-5:].min())
    rsi_now = float(rsi_series.iloc[-1])
    if rsi_min5 > rsi_oversold:
        return None

    to, th, tl = float(o.iloc[-1]), float(h.iloc[-1]), float(l.iloc[-1])
    po, ph, pl, pc = float(o.iloc[-2]), float(h.iloc[-2]), float(l.iloc[-2]), float(c.iloc[-2])
    rng = th - tl
    body = abs(today_c - to)
    lower_wick = min(today_c, to) - tl

    trigger = None
    if pc < po and today_c > to and today_c >= po and to <= pc:
        trigger = "Bullish engulfing"
    elif tl < pl and today_c > ph:
        trigger = "Outside reversal"
    elif rng > 0 and body > 0 and lower_wick >= 2 * body and (today_c - tl) / rng >= 0.67:
        trigger = "Hammer"
    if trigger is None:
        return None

    stop = float(l.iloc[-5:].min()) * 0.99
    entry = today_c
    risk = entry - stop
    if risk <= 0:
        return None
    sma50 = float(c.rolling(50).mean().iloc[-1])
    near_sma50 = abs(float(l.iloc[-5:].min()) - sma50) / sma50 * 100 <= 2.0

    return {
        "trigger": trigger,
        "pullback_pct": round(pullback, 2),
        "rsi_min5": round(rsi_min5, 1),
        "rsi_now": round(rsi_now, 1),
        "near_sma50": bool(near_sma50),
        "close": round(entry, 2),
        "entry": round(entry, 2),
        "stop": round(stop, 2),
        "tp1": round(entry + 2 * risk, 2),
        "tp2": round(entry + 3 * risk, 2),
        "high20": round(high20, 2),
    }


def ema_cross_up(prices: pd.DataFrame, fast: int, slow: int, max_age: int,
                 min_below_bars: int = 1, min_depth_pct: float = 0.0, stats: dict | None = None) -> dict | None:
    """Most recent bullish EMA cross within the last `max_age` sessions (0 = today),
    still in force today, that is a GENUINE cross from below:

      - before the cross bar the fast EMA sat at/below the slow EMA for at least
        `min_below_bars` consecutive sessions, and
      - during that below-phase it was at least `min_depth_pct` % under the slow EMA.

    A fast EMA that rode above the slow one, touched it for a day or two and lifted
    again is NOT a cross from below: on a chart it never left the slow line. Those
    whipsaws return None (counted in `stats["whipsaw"]` when a dict is passed).
    EMAs are the standard recursive EMA seeded with the first close (= Pine ta.ema)."""
    if len(prices) < slow + max_age + 5:
        return None
    c = prices["Close"]
    f_ema = c.ewm(span=fast, adjust=False).mean().to_numpy()
    s_ema = c.ewm(span=slow, adjust=False).mean().to_numpy()
    n = len(c)
    if f_ema[-1] <= s_ema[-1]:
        return None
    for i in range(n - 1, n - 2 - max_age, -1):
        if f_ema[i] > s_ema[i] and f_ema[i - 1] <= s_ema[i - 1]:
            below, depth, j = 0, 0.0, i - 1
            while j >= 0 and f_ema[j] <= s_ema[j]:
                below += 1
                depth = max(depth, (1 - f_ema[j] / s_ema[j]) * 100)
                j -= 1
            if below < min_below_bars or depth < min_depth_pct:
                if stats is not None:
                    stats["whipsaw"] = stats.get("whipsaw", 0) + 1
                return None
            return {
                "cross_idx": i,
                "cross_age": n - 1 - i,
                "cross_date": prices.index[i].strftime("%Y-%m-%d"),
                "below_bars": int(below),
                "below_depth_pct": round(float(depth), 2),
                "fast_ema": round(float(f_ema[-1]), 2),
                "slow_ema": round(float(s_ema[-1]), 2),
                "gap_pct": float(round((f_ema[-1] / s_ema[-1] - 1) * 100, 2)),
                "fast_rising": bool(f_ema[-1] > f_ema[-6]),
                "slow_at_cross": float(s_ema[i]),
                "close": round(float(c.iloc[-1]), 2),
            }
    return None


def plan_ema2050_trade(prices: pd.DataFrame, cross_idx: int) -> dict:
    """Entry / stop / targets for a 20/50 EMA cross, using only data up to the cross bar.
      Entry : close of the cross day (the signal price)
      Stop  : 10-session swing low − 1%, but never more than 2.5 × ATR(14) below entry
      TP1/2 : 2R / 3R.  Exit rule: daily close back below the 50 EMA."""
    upto = prices.iloc[:cross_idx + 1]
    entry = float(upto["Close"].iloc[-1])
    a = float(atr(upto, 14).iloc[-1])
    stop = max(float(upto["Low"].iloc[-10:].min()) * 0.99, entry - 2.5 * a)
    if stop >= entry:
        stop = entry - 1.5 * a
    r = entry - stop
    return {"entry": round(entry, 2), "stop": round(stop, 2), "tp1": round(entry + 2 * r, 2),
            "tp2": round(entry + 3 * r, 2), "risk_pct": round(r / entry * 100, 2)}


def plan_golden_cross_trade(prices: pd.DataFrame, cross_idx: int, slow_at_cross: float) -> dict:
    """Entry / stop / targets for a 20/200 EMA golden cross (positional).
      Entry : close of the cross day; add on pullbacks to the 20 EMA
      Stop  : the tighter (higher) of 200 EMA − 3% and the 20-session low − 1%
      TP1   : 2R.  TP2: the larger of 3R and the prior 52-week high.
      Exit rule: weekly close back below the 200 EMA."""
    upto = prices.iloc[:cross_idx + 1]
    entry = float(upto["Close"].iloc[-1])
    stop = max(slow_at_cross * 0.97, float(upto["Low"].iloc[-20:].min()) * 0.99)
    if stop >= entry:
        stop = entry - 2.0 * float(atr(upto, 14).iloc[-1])
    r = entry - stop
    high52 = float(upto["High"].iloc[-252:].max())
    return {"entry": round(entry, 2), "stop": round(stop, 2), "tp1": round(entry + 2 * r, 2),
            "tp2": round(max(entry + 3 * r, high52), 2), "risk_pct": round(r / entry * 100, 2)}


def evaluate_trade_outcome(prices: pd.DataFrame, signal_date: str, entry: float, stop: float,
                           tp1: float, tp2: float, entry_type: str = "market",
                           expiry_sessions: int = 10, limit: float | None = None,
                           time_stop: int | None = None) -> dict:
    """Replay daily bars AFTER the signal day, exactly as the orders would have worked.

    entry_type:
      "market"    filled at `entry` on the signal day (the signal close)
      "buy_stop"  pending until a bar's high reaches `entry` (breakout trigger). With
                  `limit` it is a buy-stop-LIMIT: a bar that OPENS above `limit` (a gap
                  past the trigger) does not fill, so you never buy far above plan.
      "buy_limit" pending until a bar's low reaches `entry` (pullback / retest)
    Unfilled pending orders expire after `expiry_sessions` sessions.

    Management after the fill (stop checked before targets on the same bar, conservative):
      - TP1 hit: half is sold, the stop on the other half moves to the entry (breakeven);
      - TP2 hit: the rest is sold;
      - time stop: if TP1 has not been reached `time_stop` sessions after the fill, the
        trade is closed at that session's close (frees the slot for a better idea).
    Status: Pending, Expired, Open, TP1 hit, TP2 hit, Stopped, Time exit. `closed` is True
    once nothing is left open.

    result_pct (vs entry):
      Stopped -> stop; TP2 hit -> half TP1 + half TP2; TP1 hit + breakeven exit -> half TP1;
      TP1 hit still open -> half TP1 + half latest close; Time exit -> exit close;
      Open -> latest close (unrealised); Pending/Expired -> None.
    """
    cutoff = pd.Timestamp(signal_date)
    if prices.index.tz is not None:
        cutoff = cutoff.tz_localize(prices.index.tz)
    after = prices[prices.index > cutoff]
    last = float(prices["Close"].iloc[-1])
    base = {"days": int(len(after)), "current": round(last, 2), "fill_date": None, "exit_date": None}

    # 1) Fill
    if entry_type == "market":
        live = after
        base["fill_date"] = signal_date
    else:
        fill_pos = None
        for k, (dt, row) in enumerate(after.iterrows()):
            if k >= expiry_sessions:
                break
            if entry_type == "buy_stop":
                hit = row["High"] >= entry and (limit is None or row["Open"] <= limit)
            else:
                hit = row["Low"] <= entry
            if hit:
                fill_pos = k
                base["fill_date"] = dt.strftime("%Y-%m-%d")
                break
        if fill_pos is None:
            status = "Expired" if len(after) >= expiry_sessions else "Pending"
            return {**base, "status": status, "result_pct": None, "return_pct": None, "max_gain_pct": None,
                    "closed": status == "Expired"}
        live = after.iloc[fill_pos:]   # the fill bar itself can also hit the stop/targets

    # 2) Manage the open trade
    status, tp1_hit, stop_now, closed, exit_px = "Open", False, stop, False, None
    for k, (dt, row) in enumerate(live.iterrows()):
        if row["Low"] <= stop_now:
            closed, base["exit_date"] = True, dt.strftime("%Y-%m-%d")
            status = "TP1 hit" if tp1_hit else "Stopped"     # after TP1 this is the breakeven exit
            break
        if row["High"] >= tp2:
            closed, base["exit_date"], status = True, dt.strftime("%Y-%m-%d"), "TP2 hit"
            break
        if row["High"] >= tp1 and not tp1_hit:
            tp1_hit, status, stop_now = True, "TP1 hit", max(stop_now, entry)
            continue
        if time_stop and not tp1_hit and k + 1 >= time_stop:
            closed, base["exit_date"], status, exit_px = True, dt.strftime("%Y-%m-%d"), "Time exit", float(row["Close"])
            break

    pct = lambda x: round((x / entry - 1) * 100, 2)
    if status == "Stopped":
        result = pct(stop)
    elif status == "TP2 hit":
        result = round((pct(tp1) + pct(tp2)) / 2, 2) if tp1_hit else pct(tp2)
    elif status == "TP1 hit":
        result = round((pct(tp1) + (0.0 if closed else pct(last))) / 2, 2)
    elif status == "Time exit":
        result = pct(exit_px)
    else:
        result = pct(last)
    max_high = float(live["High"].max()) if len(live) else entry
    return {**base, "status": status, "result_pct": result, "return_pct": pct(last),
            "max_gain_pct": round((max_high / entry - 1) * 100, 2), "closed": closed}


# ============================================================================
# Early reversal (ported from the "Reversal Wave Toolkit" Pine script, long side)
# ============================================================================

def _rma(x: np.ndarray, n: int) -> np.ndarray:
    """Pine's ta.rma / ta.atr smoothing: SMA seed of the first n values, then Wilder."""
    out = np.full(len(x), np.nan)
    vals = np.asarray(x, float)
    start = None
    for i in range(len(vals)):
        if start is None:
            window = vals[max(0, i - n + 1):i + 1]
            if i >= n - 1 and not np.isnan(window).any():
                out[i] = window.mean(); start = i
        else:
            out[i] = (out[i - 1] * (n - 1) + vals[i]) / n
    return out


def _atr_pine(h: np.ndarray, l: np.ndarray, c: np.ndarray, n: int) -> np.ndarray:
    pc = np.concatenate([[np.nan], c[:-1]])
    tr = np.where(np.isnan(pc), h - l, np.maximum.reduce([h - l, np.abs(h - pc), np.abs(l - pc)]))
    return _rma(tr, n)


def _rsi_pine(c: np.ndarray, n: int) -> np.ndarray:
    d = np.diff(c, prepend=np.nan)
    up, dn = np.where(d > 0, d, 0.0), np.where(d < 0, -d, 0.0)
    up[0] = dn[0] = np.nan
    au, ad = _rma(up, n), _rma(dn, n)
    with np.errstate(divide="ignore", invalid="ignore"):
        r = 100 - 100 / (1 + au / ad)
    return np.where(ad == 0, 100.0, r)


def alma(x: np.ndarray, length: int, offset: float = 0.85, sigma: float = 6.0) -> np.ndarray:
    """Pine ta.alma: Gaussian-weighted moving average, weights peaked near the newest bar."""
    m = offset * (length - 1)
    sd = length / sigma
    w = np.exp(-((np.arange(length) - m) ** 2) / (2 * sd * sd))
    w /= w.sum()
    out = np.full(len(x), np.nan)
    for i in range(length - 1, len(x)):
        out[i] = np.dot(w, x[i - length + 1:i + 1])
    return out


def wave_trend_direction(ohlc: pd.DataFrame, length: int = 21, mult: float = 1.8, atr_len: int = 14) -> np.ndarray:
    """The script's f_trend: ALMA trend line with an ATR trailing stop. +1 up, -1 down."""
    h, l, c = (ohlc[k].to_numpy(float) for k in ("High", "Low", "Close"))
    w, a = alma(c, length), _atr_pine(h, l, c, atr_len)
    up, dn = w - a * mult, w + a * mult
    d = np.ones(len(c), dtype=int)
    trail = np.nan
    for i in range(len(c)):
        cur = 1 if i == 0 else d[i - 1]
        if np.isnan(trail):
            trail = up[i]
        elif cur == 1:
            trail = max(trail, up[i])
            if c[i] < trail:
                cur, trail = -1, dn[i]
        else:
            trail = min(trail, dn[i])
            if c[i] > trail:
                cur, trail = 1, up[i]
        d[i] = cur
    return d


def higher_tf_trend(prices: pd.DataFrame, length: int = 21, mult: float = 1.8, atr_len: int = 14) -> dict:
    """Weekly and monthly wave-trend direction on the last COMPLETED bar of each
    (the script reads the higher timeframe with [1], so no look-ahead)."""
    out = {}
    agg = {"Open": "first", "High": "max", "Low": "min", "Close": "last"}
    for name, rule in (("weekly", "W-FRI"), ("monthly", "ME")):
        try:
            bars = prices[["Open", "High", "Low", "Close"]].resample(rule).agg(agg).dropna()
        except ValueError:                       # pandas < 2.2
            bars = prices[["Open", "High", "Low", "Close"]].resample("M" if rule == "ME" else rule).agg(agg).dropna()
        if len(bars) < length + 3:          # ALMA needs `length` bars; 3y of data = 36 monthly bars
            out[name] = None
            continue
        out[name] = int(wave_trend_direction(bars, length, mult, atr_len)[-2])
    return out


def early_reversal_scan(
    prices: pd.DataFrame,
    min_clues: int = 3, confirm_bars: int = 5, rr: float = 2.0, max_risk_atr: float = 3.0,
    swing_len: int = 10, band_len: int = 20, band_mult: float = 2.0, atr_len: int = 14,
    rsi_len: int = 14, rsi_os: float = 30.0, wick_ratio: float = 0.4, vol_mult: float = 1.5,
    lookback: int = 40,
) -> dict | None:
    """Replay the script's bullish warning -> confirm / fail / expire logic over the last
    `lookback` closed daily bars. Returns the latest confirmed BUY (with its plan), the
    currently pending warning (if any), and event counts. None if data is too short."""
    n = len(prices)
    if n < max(band_len, swing_len, rsi_len, atr_len) + lookback + 25:
        return None
    o, h, l, c = (prices[k].to_numpy(float) for k in ("Open", "High", "Low", "Close"))
    v = prices["Volume"].to_numpy(float)
    atr_v = _atr_pine(h, l, c, atr_len)
    basis = pd.Series(c).ewm(span=band_len, adjust=False).mean().to_numpy()
    lower = basis - atr_v * band_mult
    lo_n = pd.Series(l).rolling(swing_len).min().to_numpy()
    lo_prev = np.concatenate([[np.nan], lo_n[:-1]])
    rsi = _rsi_pine(c, rsi_len)
    rsi_lo_prev = np.concatenate([[np.nan], pd.Series(rsi).rolling(swing_len).min().to_numpy()[:-1]])
    rsi_min3 = pd.Series(rsi).rolling(3).min().to_numpy()
    vol_avg = pd.Series(v).rolling(20).mean().to_numpy()
    rng = h - l
    dn_wick = np.minimum(o, c) - l

    def clues(i):
        return {
            "rsi_oversold": bool(rsi_min3[i] <= rsi_os),
            "rejection_wick": bool(rng[i] > 0 and dn_wick[i] >= wick_ratio * rng[i]),
            "back_inside_band": bool(c[i] > lower[i]),
            "rsi_divergence": bool(l[i] < lo_prev[i] and rsi[i] > rsi_lo_prev[i]),
            "volume_spike": bool(vol_avg[i] > 0 and v[i] > vol_avg[i] * vol_mult),
        }

    pend = None
    last_buy = None
    counts = {"warnings": 0, "confirmed": 0, "failed": 0, "expired": 0, "skipped_wide_stop": 0}
    dates = prices.index
    for i in range(n - lookback, n):
        # 1) pending warning: confirm / fail / expire (checked before new warnings, as in the script)
        if pend is not None and i > pend["bar"]:
            pend["stop_low"] = min(pend["stop_low"], l[i])
            if c[i] < pend["fail"]:
                counts["failed"] += 1; pend = None
            elif c[i] > pend["trigger"]:
                sl = pend["stop_low"] - 0.1 * atr_v[i]
                risk = c[i] - sl
                if risk < 0.5 * atr_v[i]:
                    sl, risk = c[i] - 0.5 * atr_v[i], 0.5 * atr_v[i]
                if risk > max_risk_atr * atr_v[i]:
                    counts["skipped_wide_stop"] += 1
                else:
                    counts["confirmed"] += 1
                    last_buy = {
                        "bar": i, "confirm_date": dates[i].strftime("%Y-%m-%d"),
                        "warning_date": dates[pend["bar"]].strftime("%Y-%m-%d"),
                        "clues": pend["clues"], "clue_count": pend["score"],
                        "entry": round(c[i], 2), "stop": round(sl, 2),
                        "tp1": round(c[i] + rr * risk, 2), "tp2": round(c[i] + 1.5 * rr * risk, 2),
                        "risk_atr": round(risk / atr_v[i], 2), "risk_pct": round(risk / c[i] * 100, 2),
                        "warning_low": round(pend["fail"], 2), "warning_high": round(pend["trigger"], 2),
                    }
                pend = None
            elif i - pend["bar"] >= confirm_bars:
                counts["expired"] += 1; pend = None
        # 2) new bullish warning: new 10-bar low that pierces the lower band, with enough clues
        if not np.isnan(lower[i]) and l[i] <= lo_n[i] and l[i] < lower[i]:
            cl = clues(i)
            if sum(cl.values()) >= min_clues:
                counts["warnings"] += 1
                pend = {"bar": i, "fail": l[i], "stop_low": l[i], "trigger": h[i],
                        "clues": cl, "score": sum(cl.values())}

    out = {"counts": counts, "buy": None, "warning": None, "close": round(c[-1], 2),
           "atr": round(atr_v[-1], 4), "date": dates[-1].strftime("%Y-%m-%d")}
    if last_buy is not None:
        age = n - 1 - last_buy["bar"]
        stopped = bool((l[last_buy["bar"] + 1:] <= last_buy["stop"]).any())
        out["buy"] = {**last_buy, "age": int(age), "stopped": stopped}
    if pend is not None:
        bars_since = n - 1 - pend["bar"]
        sl = pend["stop_low"] - 0.1 * atr_v[-1]
        entry = pend["trigger"]
        risk = entry - sl
        if risk < 0.5 * atr_v[-1]:
            sl, risk = entry - 0.5 * atr_v[-1], 0.5 * atr_v[-1]
        out["warning"] = {
            "warning_date": dates[pend["bar"]].strftime("%Y-%m-%d"), "bars_since": int(bars_since),
            "bars_left": int(confirm_bars - bars_since), "clues": pend["clues"], "clue_count": pend["score"],
            "trigger": round(entry, 2), "fail": round(pend["fail"], 2), "stop": round(sl, 2),
            "tp1": round(entry + rr * risk, 2), "tp2": round(entry + 1.5 * rr * risk, 2),
            "risk_atr": round(risk / atr_v[-1], 2), "risk_pct": round(risk / entry * 100, 2),
            "too_wide": bool(risk > max_risk_atr * atr_v[-1]),
        }
    return out


# ============================================================================
# Base patterns: swing points, double bottom, consolidation at support, VCP
# ============================================================================

def zigzag(prices: pd.DataFrame, start: int, threshold_pct: float) -> list[dict]:
    """Swing highs/lows from bar `start` to today. A swing point is confirmed once price
    reverses by >= threshold_pct from it; the LAST point is provisional (the running
    extreme since the last confirmed swing). Points alternate high/low.
    Each point: {"idx", "price", "kind": "high"|"low", "provisional"}."""
    hi = prices["High"].to_numpy(float)
    lo = prices["Low"].to_numpy(float)
    n, t = len(hi), threshold_pct / 100.0
    if start < 0 or start >= n - 1:
        return []
    pts: list[dict] = []
    direction, c_hi, c_lo, cand = 0, start, start, start
    for i in range(start, n):
        if direction == 0:
            if hi[i] > hi[c_hi]:
                c_hi = i
            if lo[i] < lo[c_lo]:
                c_lo = i
            up = hi[i] >= lo[c_lo] * (1 + t)
            down = lo[i] <= hi[c_hi] * (1 - t)
            if up and (not down or c_lo < c_hi):
                pts.append({"idx": c_lo, "price": float(lo[c_lo]), "kind": "low"})
                direction, cand = 1, c_hi if c_hi > c_lo else i
            elif down:
                pts.append({"idx": c_hi, "price": float(hi[c_hi]), "kind": "high"})
                direction, cand = -1, c_lo if c_lo > c_hi else i
        elif direction == 1:                      # rising: tracking a candidate high
            if hi[i] >= hi[cand]:
                cand = i
            elif lo[i] <= hi[cand] * (1 - t):
                pts.append({"idx": cand, "price": float(hi[cand]), "kind": "high"})
                direction, cand = -1, i
        else:                                     # falling: tracking a candidate low
            if lo[i] <= lo[cand]:
                cand = i
            elif hi[i] >= lo[cand] * (1 + t):
                pts.append({"idx": cand, "price": float(lo[cand]), "kind": "low"})
                direction, cand = 1, i
    for q in pts:
        q["provisional"] = False
    if direction == 1:
        pts.append({"idx": cand, "price": float(hi[cand]), "kind": "high", "provisional": True})
    elif direction == -1:
        pts.append({"idx": cand, "price": float(lo[cand]), "kind": "low", "provisional": True})
    return pts


def _swing_threshold(prices: pd.DataFrame, floor_pct: float, atr_mult: float) -> float:
    a = atr(prices, 14).iloc[-1]
    c = float(prices["Close"].iloc[-1])
    return max(floor_pct, atr_mult * float(a) / c * 100) if a == a and c > 0 else floor_pct


def _d(prices: pd.DataFrame, i: int) -> str:
    return prices.index[i].strftime("%Y-%m-%d")


def double_bottom(prices: pd.DataFrame, lookback: int = 90, min_gap: int = 15, max_gap: int = 50,
                  max_diff_pct: float = 3.0, min_peak_pct: float = 8.0) -> dict | None:
    """Daily double bottom (a "W"): two consecutive swing lows 15-50 sessions apart
    (3-10 weeks), within 3% of each other, separated by a rally of >= 8% (the middle
    peak = the neckline), after a decline of >= 10% into the first low. Neither low may
    have been broken by a close more than 3% below it since.

    Stage (only these three are returned):
      "At 2nd low"        second low within the last 12 sessions, close within 6% of it
      "Neckline buy-stop" close within 4% below the neckline
      "Confirmed"         first close above the neckline was <= 5 sessions ago, and
                          price is no more than 5% above the neckline (not chased)"""
    n = len(prices)
    if n < lookback + 45:
        return None
    hi = prices["High"].to_numpy(float)
    c = prices["Close"].to_numpy(float)
    v = prices["Volume"].to_numpy(float)
    zz = zigzag(prices, n - lookback, _swing_threshold(prices, 4.0, 2.0))
    lows = [q for q in zz if q["kind"] == "low"]
    if len(lows) < 2:
        return None
    l1, l2 = lows[-2], lows[-1]
    gap = l2["idx"] - l1["idx"]
    diff = (l2["price"] / l1["price"] - 1) * 100
    if not (min_gap <= gap <= max_gap) or abs(diff) > max_diff_pct:
        return None
    seg = hi[l1["idx"]:l2["idx"] + 1]
    neck_i = l1["idx"] + int(np.argmax(seg))
    neck = float(hi[neck_i])
    floor = min(l1["price"], l2["price"])
    peak_pct = (neck / max(l1["price"], l2["price"]) - 1) * 100
    if peak_pct < min_peak_pct:
        return None
    pre = hi[max(0, l1["idx"] - 40):l1["idx"]]
    if pre.size == 0 or pre.max() < l1["price"] * 1.10:
        return None                                   # no decline into the first low: not a bottom
    if (c[l2["idx"] + 1:] < floor * 0.97).any():
        return None                                   # the lows have given way
    close = float(c[-1])
    age2 = n - 1 - l2["idx"]
    above = np.where(c[l2["idx"]:] > neck)[0]
    break_date = None
    if close > neck:
        first = l2["idx"] + int(above[0])
        if n - 1 - first > 5 or close > neck * 1.05:
            return None
        stage, break_date = "Confirmed", _d(prices, first)
    elif close >= neck * 0.96:
        stage = "Neckline buy-stop"
    elif close <= l2["price"] * 1.06 and age2 <= 12:
        stage = "At 2nd low"
    else:
        return None
    vol_at = lambda i: float(v[max(0, i - 2):i + 3].mean())
    return {
        "pattern": "Double bottom", "stage": stage,
        "low1": round(l1["price"], 2), "low1_date": _d(prices, l1["idx"]),
        "low2": round(l2["price"], 2), "low2_date": _d(prices, l2["idx"]),
        "neckline": round(neck, 2), "neckline_date": _d(prices, neck_i), "break_date": break_date,
        "lows_diff_pct": round(diff, 2), "peak_pct": round(peak_pct, 1), "gap_sessions": int(gap),
        "undercut": bool(-max_diff_pct <= diff < 0),
        "vol_ratio_lows": round(vol_at(l2["idx"]) / vol_at(l1["idx"]), 2) if vol_at(l1["idx"]) > 0 else None,
        "support": round(floor, 2), "target": round(neck + (neck - floor), 2),
        "close": round(close, 2), "second_low_provisional": bool(l2["provisional"]),
    }


def consolidation_at_support(prices: pd.DataFrame, min_len: int = 15, max_len: int = 40,
                             max_range_pct: float = 12.0, touch_band_pct: float = 1.5) -> dict | None:
    """Tight sideways base whose floor has been tested at least twice, with price now in
    the lower 40% of the range (i.e. back at support).

    Base = the longest window ending today (15-40 sessions) whose high-to-low range is
    <= 12%. Floor touches = separate visits (>= 4 sessions apart) to within 1.5% of the
    base low. Volume dry-up = last 10 sessions vs the 50 sessions before the base."""
    n = len(prices)
    if n < max_len + 60:
        return None
    hi = prices["High"].to_numpy(float)
    lo = prices["Low"].to_numpy(float)
    c = prices["Close"].to_numpy(float)
    v = prices["Volume"].to_numpy(float)
    best = None
    for L in range(min_len, max_len + 1):
        if (hi[-L:].max() / lo[-L:].min() - 1) * 100 <= max_range_pct:
            best = L
        else:
            break
    if best is None:
        return None
    L = best
    top, floor = float(hi[-L:].max()), float(lo[-L:].min())
    rng = (top / floor - 1) * 100
    touch_idx = np.where(lo[-L:] <= floor * (1 + touch_band_pct / 100))[0]
    touches, last = 0, -99
    for k in touch_idx:
        if k - last >= 4:
            touches += 1
        last = k
    close = float(c[-1])
    pos = (close - floor) / (top - floor) if top > floor else 0.5
    if touches < 2 or pos > 0.40 or close < floor:
        return None
    before = v[-L - 50:-L]
    dry = float(v[-10:].mean() / before.mean()) if before.size and before.mean() > 0 else None
    if dry is None or dry > 0.90:
        return None                    # a real base is quiet: volume must have dried up
    return {
        "pattern": "Consolidation", "stage": "At support",
        "base_start": _d(prices, n - L), "base_len": int(L), "range_pct": round(rng, 1),
        "base_high": round(top, 2), "support": round(floor, 2), "floor_touches": int(touches),
        "last_touch_date": _d(prices, n - L + int(touch_idx[-1])), "range_position": round(pos, 2),
        "dry_up_ratio": round(dry, 2) if dry else None,
        "target": round(top + (top - floor), 2), "close": round(close, 2),
    }


def vcp_forming(prices: pd.DataFrame, max_base: int = 65, min_base: int = 20,
                max_first_pct: float = 35.0, max_last_pct: float = 10.0, shrink: float = 0.85) -> dict | None:
    """Volatility contraction pattern still FORMING (not yet broken out).

    Base = from the highest high of the last 65 sessions (at least 20 sessions ago) to
    today. Contractions = each swing high -> next swing low decline (zigzag, threshold
    max(3%, 1.5 ATR)). Requires: >= 2 contractions, each <= 85% of the one before, the
    first <= 35%, the last <= 10%; each swing low higher than the one before; the
    pivot (high of the last contraction) within 8% of the base high; close within 6%
    below the pivot and not below the last low; volume in the last 10 sessions below
    the prior 50-session average."""
    n = len(prices)
    if n < max_base + 60:
        return None
    hi = prices["High"].to_numpy(float)
    c = prices["Close"].to_numpy(float)
    v = prices["Volume"].to_numpy(float)
    start = n - max_base
    b0 = start + int(np.argmax(hi[start:]))
    if n - 1 - b0 < min_base:
        return None
    base_high = float(hi[b0])
    zz = zigzag(prices, b0, _swing_threshold(prices, 3.0, 1.5))
    legs = []
    for a_, b_ in zip(zz, zz[1:]):
        if a_["kind"] == "high" and b_["kind"] == "low":
            legs.append((a_, b_, (a_["price"] - b_["price"]) / a_["price"] * 100))
    if len(legs) < 2 or legs[0][0]["idx"] != b0:
        return None
    depths = [d for _, _, d in legs]
    if depths[0] > max_first_pct or depths[-1] > max_last_pct:
        return None
    if any(d2 > d1 * shrink for d1, d2 in zip(depths, depths[1:])):
        return None
    lows = [lw["price"] for _, lw, _ in legs]
    if any(l2 < l1 * 0.99 for l1, l2 in zip(lows, lows[1:])):
        return None
    piv_pt, last_low_pt = legs[-1][0], legs[-1][1]
    pivot, last_low = piv_pt["price"], last_low_pt["price"]
    close = float(c[-1])
    if pivot < base_high * 0.92 or not (pivot * 0.94 <= close <= pivot) or close < last_low:
        return None
    prior = v[-60:-10]
    dry = float(v[-10:].mean() / prior.mean()) if prior.mean() > 0 else None
    if dry is None or dry >= 1.0:
        return None
    return {
        "pattern": "VCP", "base_start": _d(prices, b0), "base_len": int(n - 1 - b0), "base_high": round(base_high, 2),
        "contractions": [round(d, 1) for d in depths], "n_contractions": len(depths),
        "pivot": round(pivot, 2), "pivot_date": _d(prices, piv_pt["idx"]),
        "last_low": round(last_low, 2), "last_low_date": _d(prices, last_low_pt["idx"]),
        "dist_to_pivot_pct": round((pivot / close - 1) * 100, 2), "dry_up_ratio": round(dry, 2), "close": round(close, 2),
    }


def accumulation_day_count(prices: pd.DataFrame, lookback: int = 25, vol_avg_window: int = 20) -> int:
    """Count accumulation days in the last `lookback` sessions.

    An accumulation day = close in upper 25% of day's range AND volume
    above the trailing average. This is the standard IBD definition and
    identifies institutional buying footprints. 5+ in 25 sessions is a
    meaningful accumulation signal.
    """
    if len(prices) < lookback + vol_avg_window:
        return 0
    recent = prices.iloc[-lookback:]
    avg_vol = float(prices["Volume"].iloc[-(lookback + vol_avg_window):-lookback].mean())
    if avg_vol <= 0:
        return 0
    count = 0
    for _, row in recent.iterrows():
        rng = row["High"] - row["Low"]
        if rng <= 0:
            continue
        close_pos = (row["Close"] - row["Low"]) / rng
        if close_pos >= 0.75 and row["Volume"] > avg_vol:
            count += 1
    return int(count)


def check_momentum_confluence(prices: pd.DataFrame) -> dict:
    """Four momentum/trend-quality checks. Returns per-check results plus total
    passed count. Caller decides minimum threshold (e.g., 3 of 4 required).

    Checks:
      - RSI(14) in 50-70 range (uptrending without being extended)
      - ADX(14) >= 20 (actually trending, not chopping)
      - Weekly MACD histogram positive (medium-term trend confirmed)
      - Price position in 52W range >= 60% (stock is in strength)
    """
    close = prices["Close"]
    rsi_val = float(rsi(close, 14).iloc[-1]) if len(close) >= 15 else None
    adx_val = float(adx(prices, 14).iloc[-1]) if len(prices) >= 28 else None
    weekly_macd_ok = weekly_macd_histogram_positive(close)
    range_pos = range_52w_position(prices)

    checks = {
        "rsi_50_70": rsi_val is not None and 50 <= rsi_val <= 70,
        "adx_20_plus": adx_val is not None and adx_val >= 20,
        "weekly_macd_positive": weekly_macd_ok,
        "range_pos_60_plus": range_pos is not None and range_pos >= 0.60,
    }
    passed = sum(checks.values())
    return {
        "checks": checks,
        "passed": passed,
        "total": 4,
        "rsi": round(rsi_val, 1) if rsi_val is not None and not pd.isna(rsi_val) else None,
        "adx": round(adx_val, 1) if adx_val is not None and not pd.isna(adx_val) else None,
        "range_pos_pct": round(range_pos * 100, 1) if range_pos is not None else None,
    }


# ============================================================================
# Momentum indicators (for the confluence filter)
# ============================================================================

def rsi(series: pd.Series, period: int = 14) -> pd.Series:
    """Wilder-smoothed Relative Strength Index."""
    delta = series.diff()
    gain = delta.clip(lower=0)
    loss = -delta.clip(upper=0)
    avg_gain = gain.ewm(alpha=1 / period, adjust=False, min_periods=period).mean()
    avg_loss = loss.ewm(alpha=1 / period, adjust=False, min_periods=period).mean()
    rs_val = avg_gain / avg_loss.replace(0, np.nan)
    return 100 - (100 / (1 + rs_val))


def adx(prices: pd.DataFrame, period: int = 14) -> pd.Series:
    """Average Directional Index (Wilder). High ADX = strong trend; low = chop."""
    high = prices["High"]
    low = prices["Low"]
    close = prices["Close"]

    tr = pd.concat([
        high - low,
        (high - close.shift(1)).abs(),
        (low - close.shift(1)).abs(),
    ], axis=1).max(axis=1)
    atr_val = tr.ewm(alpha=1 / period, adjust=False, min_periods=period).mean()

    up_move = high.diff()
    down_move = -low.diff()
    plus_dm = ((up_move > down_move) & (up_move > 0)).astype(float) * up_move.clip(lower=0)
    minus_dm = ((down_move > up_move) & (down_move > 0)).astype(float) * down_move.clip(lower=0)

    plus_di = 100 * plus_dm.ewm(alpha=1 / period, adjust=False, min_periods=period).mean() / atr_val
    minus_di = 100 * minus_dm.ewm(alpha=1 / period, adjust=False, min_periods=period).mean() / atr_val

    di_sum = (plus_di + minus_di).replace(0, np.nan)
    dx = 100 * (plus_di - minus_di).abs() / di_sum
    return dx.ewm(alpha=1 / period, adjust=False, min_periods=period).mean()


def macd(series: pd.Series, fast: int = 12, slow: int = 26, signal: int = 9):
    """MACD line, signal line, histogram. Returns tuple of three Series."""
    ema_fast = series.ewm(span=fast, adjust=False).mean()
    ema_slow = series.ewm(span=slow, adjust=False).mean()
    macd_line = ema_fast - ema_slow
    signal_line = macd_line.ewm(span=signal, adjust=False).mean()
    hist = macd_line - signal_line
    return macd_line, signal_line, hist


def range_position_52w(prices: pd.DataFrame) -> float | None:
    """Current close as fraction of 52-week range (0 = at low, 1 = at high)."""
    if len(prices) < 60:
        return None
    lookback = min(252, len(prices))
    hi = float(prices["High"].iloc[-lookback:].max())
    lo = float(prices["Low"].iloc[-lookback:].min())
    if hi <= lo:
        return None
    close_now = float(prices["Close"].iloc[-1])
    return (close_now - lo) / (hi - lo)


# ============================================================================
# Days-in-consolidation heuristic
# ============================================================================

def days_since_prior_high(prices: pd.DataFrame, lookback: int = 200) -> int:
    """Number of sessions since the last time price closed at a fresh 60-day high.

    Longer values mean a longer consolidation/base preceded today's move.
    Capped at `lookback`.
    """
    if len(prices) < 60:
        return 0
    window = prices.iloc[-lookback:] if len(prices) > lookback else prices
    closes = window["Close"].values
    days_since = 0
    for i in range(len(closes) - 2, -1, -1):
        window_start = max(0, i - 60)
        prior_high = closes[window_start:i].max() if i > window_start else 0
        if closes[i] > prior_high:
            break
        days_since += 1
    return days_since


# ============================================================================
# Breakout patterns
# ============================================================================

def detect_n_week_high(prices: pd.DataFrame, n_sessions: int) -> dict:
    """Today's close > max(High) over prior N sessions (exclusive of today)."""
    result = {"triggered": False, "n_sessions": n_sessions}
    if len(prices) < n_sessions + 1:
        return result
    prior_high = float(prices["High"].iloc[-(n_sessions + 1):-1].max())
    today_close = float(prices["Close"].iloc[-1])
    if today_close > prior_high:
        vol_mult = volume_multiple(prices)
        if vol_mult is not None and vol_mult >= VOLUME_MULTIPLE_THRESHOLD:
            result.update({
                "triggered": True,
                "breakout_level": round(prior_high, 2),
                "close": round(today_close, 2),
                "volume_multiple": round(vol_mult, 2),
            })
    return result


def detect_horizontal_resistance_break(prices: pd.DataFrame, lookback: int = 60) -> dict:
    """Break above a tested horizontal resistance cluster.

    Logic:
      1. Take highs over the last `lookback` sessions (excluding last 5, to
         avoid the current momentum leg biasing the resistance level).
      2. Take the 95th-percentile high as the resistance level.
      3. Count "touches": sessions with high within 1.5% of that level.
      4. Trigger if today's close > level AND touches >= 2 AND vol >= 1.5x avg.
    """
    result = {"triggered": False}
    if len(prices) < lookback + 5:
        return result

    window = prices["High"].iloc[-(lookback + 5):-5]
    if window.empty:
        return result

    resistance = float(np.percentile(window, 95))
    touches = int((window >= resistance * 0.985).sum())
    today_close = float(prices["Close"].iloc[-1])

    if today_close > resistance and touches >= 2:
        vol_mult = volume_multiple(prices)
        if vol_mult is not None and vol_mult >= VOLUME_MULTIPLE_THRESHOLD:
            result.update({
                "triggered": True,
                "resistance_level": round(resistance, 2),
                "touches": touches,
                "close": round(today_close, 2),
                "volume_multiple": round(vol_mult, 2),
            })
    return result


def detect_volatility_contraction_break(prices: pd.DataFrame) -> dict:
    """Break above recent range after ATR compression.

    Logic:
      1. ATR(14) has contracted: ATR_now < 0.8 * ATR_20-ago.
      2. Today's close > max close of prior 20 sessions.
      3. Volume confirmed.
    """
    result = {"triggered": False}
    if len(prices) < 35:
        return result

    atr_series = atr(prices, 14)
    if atr_series.isna().iloc[-1] or atr_series.isna().iloc[-21]:
        return result

    atr_now = float(atr_series.iloc[-1])
    atr_20_ago = float(atr_series.iloc[-21])
    if atr_20_ago <= 0:
        return result
    contraction_ratio = atr_now / atr_20_ago

    range_high = float(prices["Close"].iloc[-21:-1].max())
    today_close = float(prices["Close"].iloc[-1])

    if contraction_ratio < 0.8 and today_close > range_high:
        vol_mult = volume_multiple(prices)
        if vol_mult is not None and vol_mult >= VOLUME_MULTIPLE_THRESHOLD:
            result.update({
                "triggered": True,
                "range_high": round(range_high, 2),
                "contraction_ratio": round(contraction_ratio, 3),
                "close": round(today_close, 2),
                "volume_multiple": round(vol_mult, 2),
            })
    return result


# ============================================================================
# Aggregated pattern scan for one stock
# ============================================================================

def scan_all_patterns(prices: pd.DataFrame) -> dict:
    """Run all v1 patterns. Returns dict keyed by pattern name.

    Always returns the four pattern results; each has a 'triggered' bool.
    """
    return {
        "n_week_20": detect_n_week_high(prices, 20),
        "n_week_55": detect_n_week_high(prices, 55),
        "n_week_252": detect_n_week_high(prices, 252),
        "horizontal_resistance": detect_horizontal_resistance_break(prices),
        "volatility_contraction": detect_volatility_contraction_break(prices),
    }


def any_triggered(patterns: dict) -> bool:
    return any(p.get("triggered") for p in patterns.values())


def pattern_labels(patterns: dict) -> list[str]:
    """Compact human-readable labels for triggered patterns."""
    labels = []
    if patterns["n_week_252"]["triggered"]: labels.append("52W High")
    elif patterns["n_week_55"]["triggered"]: labels.append("55D High")
    elif patterns["n_week_20"]["triggered"]: labels.append("20D High")
    if patterns["horizontal_resistance"]["triggered"]: labels.append("Resistance Break")
    if patterns["volatility_contraction"]["triggered"]: labels.append("VCP Break")
    return labels
