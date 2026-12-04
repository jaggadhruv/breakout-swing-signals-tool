"""Independent self-check of every signal before it is published.

Each scan, every planned signal is re-tested here with SEPARATE, deliberately plain
implementations (explicit loops, no shared helpers from patterns.py), on the same
Yahoo bars. If the two implementations disagree, or a plan breaks a basic trading
rule, the signal is removed from the report and listed in Diagnostics with the
reason. Two independent calculations agreeing is the quality bar; a signal that only
one of them sees is not published.

Checks
  every signal     plan exists; 0 < stop < entry < TP1 < TP2; stop distance within the
                   section's cap; latest close still above the stop
  EMA crosses      (20/50, 20/200 golden cross, 50/200, Recovery 20/200) the fast EMA was
                   at/below the slow EMA on the bar before the cross date, has been above
                   on every bar since, and the below-phase before it was long and deep
                   enough to be a genuine cross from below (not a whipsaw)
  Supertrend       long today, flipped on the stated date, after a real short phase
  MTF RSI          daily RSI(14) crossed above 50 within the stated window
"""
from __future__ import annotations

import math

import numpy as np
import pandas as pd


# ---------------------------------------------------------------- plain indicators
def ema_loop(close: np.ndarray, n: int) -> np.ndarray:
    """Pine ta.ema: seeded with the first value, alpha = 2 / (n + 1)."""
    out = np.empty(len(close))
    alpha = 2.0 / (n + 1)
    out[0] = close[0]
    for i in range(1, len(close)):
        out[i] = alpha * close[i] + (1 - alpha) * out[i - 1]
    return out


def rma_loop(x: np.ndarray, n: int) -> np.ndarray:
    """Pine ta.rma: SMA seed over the first n values, then Wilder smoothing."""
    out = np.full(len(x), np.nan)
    if len(x) < n:
        return out
    out[n - 1] = float(np.mean(x[:n]))
    for i in range(n, len(x)):
        out[i] = (out[i - 1] * (n - 1) + x[i]) / n
    return out


def rsi_loop(close: np.ndarray, n: int = 14) -> np.ndarray:
    d = np.diff(close, prepend=close[0])
    d[0] = 0.0
    up, dn = rma_loop(np.maximum(d, 0), n), rma_loop(np.maximum(-d, 0), n)
    with np.errstate(divide="ignore", invalid="ignore"):
        rs = up / dn
        out = 100 - 100 / (1 + rs)
    out[(dn == 0) & ~np.isnan(up)] = 100.0
    return out


def supertrend_loop(h: np.ndarray, l: np.ndarray, c: np.ndarray, period: int, mult: float) -> np.ndarray:
    """Pine ta.supertrend direction, returned as +1 long / -1 short."""
    tr = np.empty(len(c))
    tr[0] = h[0] - l[0]
    for i in range(1, len(c)):
        tr[i] = max(h[i] - l[i], abs(h[i] - c[i - 1]), abs(l[i] - c[i - 1]))
    atr = rma_loop(tr, period)
    direction = np.full(len(c), -1)
    up_band, dn_band = np.full(len(c), np.nan), np.full(len(c), np.nan)
    for i in range(len(c)):
        if math.isnan(atr[i]):
            continue
        mid = (h[i] + l[i]) / 2
        lo, hi = mid - mult * atr[i], mid + mult * atr[i]
        if i > 0 and not math.isnan(dn_band[i - 1]):
            lo = lo if (lo > dn_band[i - 1] or c[i - 1] < dn_band[i - 1]) else dn_band[i - 1]
            hi = hi if (hi < up_band[i - 1] or c[i - 1] > up_band[i - 1]) else up_band[i - 1]
        dn_band[i], up_band[i] = lo, hi
        if i == 0 or math.isnan(dn_band[i - 1]):
            direction[i] = -1
        elif direction[i - 1] == -1:              # Pine compares with THIS bar's carried band
            direction[i] = 1 if c[i] > up_band[i] else -1
        else:
            direction[i] = -1 if c[i] < dn_band[i] else 1
    return direction


# ---------------------------------------------------------------- individual checks
def _pos(prices: pd.DataFrame, date_str: str) -> int | None:
    days = [d.strftime("%Y-%m-%d") for d in prices.index]
    return days.index(date_str) if date_str in days else None


def check_cross(prices: pd.DataFrame, fast: int, slow: int, cross_date: str,
                min_below: int, min_depth: float) -> str | None:
    """None if the cross is genuine, else a short reason."""
    i = _pos(prices, cross_date)
    if i is None or i < 1:
        return "cross date not in price history"
    c = prices["Close"].to_numpy(dtype=float)
    f, s = ema_loop(c, fast), ema_loop(c, slow)
    if not (f[i - 1] <= s[i - 1] and f[i] > s[i]):
        return f"no {fast}/{slow} EMA cross from below on {cross_date}"
    if not np.all(f[i:] > s[i:]):
        return f"{fast} EMA fell back under the {slow} EMA after the cross"
    below, depth, j = 0, 0.0, i - 1
    while j >= 0 and f[j] <= s[j]:
        below += 1
        depth = max(depth, (1 - f[j] / s[j]) * 100)
        j -= 1
    if below < min_below or depth < min_depth:
        return (f"whipsaw: {fast} EMA was only {below} session(s) / {depth:.2f}% under the {slow} EMA "
                f"before {cross_date} (needs ≥ {min_below} / ≥ {min_depth}%)")
    return None


def check_supertrend(prices: pd.DataFrame, flip_date: str, period: int, mult: float, min_prior: int) -> str | None:
    d = supertrend_loop(prices["High"].to_numpy(float), prices["Low"].to_numpy(float),
                        prices["Close"].to_numpy(float), period, mult)
    if d[-1] != 1:
        return "Supertrend is not long today"
    k = len(d) - 1
    while k > 0 and d[k - 1] == 1:
        k -= 1
    actual = prices.index[k].strftime("%Y-%m-%d")
    if actual != flip_date:
        return f"Supertrend flip is {actual}, not {flip_date}"
    prior, j = 0, k - 1
    while j >= 0 and d[j] == -1:
        prior += 1
        j -= 1
    if prior < min_prior:
        return f"whipsaw flip: short phase before it lasted {prior} bar(s)"
    return None


def check_rsi_cross(prices: pd.DataFrame, level: float, lookback: int) -> str | None:
    r = rsi_loop(prices["Close"].to_numpy(float), 14)
    if not r[-1] >= level:
        return f"daily RSI {r[-1]:.1f} is below {level:g}"
    for k in range(lookback):
        i = len(r) - 1 - k
        if r[i] >= level and r[i - 1] < level:
            return None
    return f"no daily RSI cross above {level:g} in the last {lookback} sessions"


def check_plan(plan: dict | None, close: float, cap_pct: float) -> str | None:
    if not plan:
        return "no valid trade plan (stop not below entry)"
    e, st, t1, t2 = plan["entry"], plan["stop"], plan["tp1"], plan["tp2"]
    if not (0 < st < e < t1 < t2):
        return "levels out of order (need stop < entry < TP1 < TP2)"
    if plan["risk_pct"] > cap_pct:
        return f"stop too wide: {plan['risk_pct']:.1f}% below entry (cap {cap_pct:g}%)"
    if close <= st:
        return "price is already at or below the stop"
    return None


def _near(x: float, y: float, tol_pct: float = 0.6) -> bool:
    return abs(x / y - 1) * 100 <= tol_pct


def check_double_bottom(prices: pd.DataFrame, r: dict) -> str | None:
    """Re-read the W on the stated dates: two lows, the neckline between them, lows intact."""
    i1, i2 = _pos(prices, r["low1_date"]), _pos(prices, r["low2_date"])
    if i1 is None or i2 is None or not i1 < i2:
        return "double-bottom dates not in price history"
    lo = prices["Low"].to_numpy(float)
    hi = prices["High"].to_numpy(float)
    c = prices["Close"].to_numpy(float)
    if not (_near(lo[i1], r["low1"]) and _near(lo[i2], r["low2"])):
        return "stated lows do not match the bars on those dates"
    if abs(lo[i2] / lo[i1] - 1) * 100 > 3.0:
        return "the two lows are more than 3% apart"
    neck = max(hi[k] for k in range(i1, i2 + 1))
    if not _near(neck, r["neckline"]):
        return "neckline is not the highest high between the two lows"
    floor = min(lo[i1], lo[i2])
    for k in range(i2 + 1, len(c)):
        if c[k] < floor * 0.97:
            return "a close broke below the double-bottom lows"
    if r["stage"] == "Confirmed" and not c[-1] > neck:
        return "marked Confirmed but the close is not above the neckline"
    return None


def check_consolidation(prices: pd.DataFrame, r: dict) -> str | None:
    i0 = _pos(prices, r["base_start"])
    if i0 is None:
        return "base start not in price history"
    hi = prices["High"].to_numpy(float)[i0:]
    lo = prices["Low"].to_numpy(float)[i0:]
    top, floor, close = max(hi), min(lo), float(prices["Close"].iloc[-1])
    if (top / floor - 1) * 100 > 12.0:
        return f"base range is {(top / floor - 1) * 100:.1f}%, wider than 12%"
    if not (floor <= close <= floor + 0.40 * (top - floor)):
        return "price is not in the lower 40% of the base (not at support)"
    return None


def check_vcp(prices: pd.DataFrame, r: dict) -> str | None:
    ip, il = _pos(prices, r["pivot_date"]), _pos(prices, r["last_low_date"])
    if ip is None or il is None or not ip < il:
        return "VCP pivot / last-low dates not in price history"
    hi = prices["High"].to_numpy(float)
    lo = prices["Low"].to_numpy(float)
    close = float(prices["Close"].iloc[-1])
    if not (_near(hi[ip], r["pivot"]) and _near(lo[il], r["last_low"])):
        return "stated pivot / last low do not match the bars"
    if max(hi[ip:]) > r["pivot"] * 1.006 and close > r["pivot"]:
        return "price has already broken out above the pivot (no longer forming)"
    if close < r["last_low"]:
        return "price is below the last contraction low"
    depths = r["contractions"]
    if len(depths) < 2 or any(b > a for a, b in zip(depths, depths[1:])):
        return "contractions are not getting smaller"
    return None


# ---------------------------------------------------------------- driver
def verify_signal(strategy: str, r: dict, prices: pd.DataFrame, cfg: dict) -> str | None:
    """Run every check that applies to this signal. None = passed, else the first failure."""
    cap = cfg["risk_cap_pos"] if strategy in cfg["positional_types"] else cfg["risk_cap"]
    why = check_plan(r.get("plan"), float(prices["Close"].iloc[-1]), cap)
    if why:
        return why
    rules = cfg["cross_rules"]
    if strategy == "ema2050":
        return check_cross(prices, 20, 50, r["cross_date"], *rules["ema2050"])
    if strategy == "golden_cross":
        return check_cross(prices, 20, 200, r["cross_date"], *rules["golden_cross"])
    if strategy == "golden_cross_50" and r.get("cross_date"):
        return check_cross(prices, 50, 200, r["cross_date"], *rules["golden_cross_50"])
    if strategy == "recovery" and r.get("recovery_cross_date"):
        return check_cross(prices, 20, 200, r["recovery_cross_date"], *rules["recovery"])
    if strategy == "supertrend" and r.get("flip_date"):
        return check_supertrend(prices, r["flip_date"], cfg["st_period"], cfg["st_mult"], cfg["st_min_prior"])
    if strategy == "base_support":
        return check_double_bottom(prices, r) if r.get("pattern") == "Double bottom" else check_consolidation(prices, r)
    if strategy == "vcp":
        return check_vcp(prices, r)
    if strategy == "mtf_rsi":
        return check_rsi_cross(prices, cfg["mtf_level"], cfg["mtf_lookback"])
    return None
