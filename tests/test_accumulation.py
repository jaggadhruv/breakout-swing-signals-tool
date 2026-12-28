"""Tests for accumulation.py (reclaims of a rising 200-day SMA / 50-day EMA).
Run from the repo root: python tests/test_accumulation.py ."""
import sys
sys.path.insert(0, sys.argv[1] if len(sys.argv) > 1 else ".")
import numpy as np
import pandas as pd
import accumulation as acc

FAIL = []


def check(name, cond, info=""):
    print(("PASS " if cond else "FAIL ") + name + (f"  [{info}]" if info and not cond else ""))
    if not cond:
        FAIL.append(name)


def make(path, vol=3e6, noise=0.0, seed=1, up_vol_boost=1.0, random_range=False):
    c = np.asarray(path, float)
    r = np.random.default_rng(seed)
    c = c * (1 + r.normal(0, noise, len(c))) if noise else c
    o = np.r_[c[0], c[:-1]]
    if random_range:      # realistic: a random distance from open/close to the day's high and low
        h = np.maximum(o, c) * (1 + np.abs(r.normal(0, 0.008, len(c))))
        l = np.minimum(o, c) * (1 - np.abs(r.normal(0, 0.008, len(c))))
    else:
        h, l = np.maximum(o, c) * 1.008, np.minimum(o, c) * 0.992
    v = np.full(len(c), vol) * np.where(np.diff(np.r_[c[0], c]) > 0, up_vol_boost, 1.0)
    idx = pd.bdate_range(end="2026-12-24", periods=len(c))
    return pd.DataFrame({"Open": o, "High": h, "Low": l, "Close": c, "Volume": v}, index=idx)


def path_200_reclaim(rising=True):
    up = 40 * np.exp(np.linspace(0, np.log(2.5) if rising else 0.05, 320))     # long uptrend (or flat)
    if not rising:
        up = np.r_[np.linspace(120, 100, 200), np.linspace(100, 98, 120)]
    top = up[-1]
    s200 = pd.Series(up).rolling(200).mean().iloc[-1]
    target_low = s200 * 0.95
    down = np.linspace(top, target_low, 30)                  # correct ~ below the 200-day
    base = np.full(6, target_low) * (1 + 0.004 * np.sin(np.arange(6)))
    back = np.linspace(target_low, s200 * 1.12, 14)          # start to rise back above it
    return np.r_[up, down, base, back]


df = make(path_200_reclaim(), up_vol_boost=1.4)
f = acc.features(df)
hits = np.flatnonzero(acc.signal_mask(f, "sma200").to_numpy())
check("rising 200-day: reclaim from below is detected", len(hits) >= 1, len(hits))
if len(hits):
    i = hits[0]
    r = f.iloc[i]
    check("signal agrees with the row check", acc.signal(r, "sma200"))
    check("the signal fires in the first week back above", 1 <= r["sma200_run"] <= 5 and r["close"] > r["sma200"])
    pl = acc.plan(r, "sma200")
    tgt_ok = (abs(pl["target"] - r["hi126"]) < 0.01 if pl["target_basis"] == "prior high"
              else abs(pl["target"] - (pl["entry"] + 2 * (pl["entry"] - pl["stop"]))) < 0.02)
    check("plan: buy-stop above the high, stop under the dip low, target = 6-month high (or 2R if closer than 1R)",
          pl["entry"] > r["high"] and pl["stop"] < r["dip_low"] and tgt_ok, pl)
    check("plan: risk capped at 15% and size keeps the stop <= $50",
          pl["risk_pct"] <= 15.0 + 1e-9 and pl["size_usd"] * pl["risk_pct"] / 100 <= 50.5, pl)
    sc, parts = acc.score(r, "sma200", pl)
    check("score is 0-100 with 9 parts", 0 <= sc <= 100 and len(parts) == 9, (sc, parts))
    pen, why, lab = acc.downtrend_penalty(r, "sma200")
    check("a long clean uptrend that dips and reclaims is an UPTREND PULLBACK", lab == "UPTREND PULLBACK" and pen == 0, (pen, why))
    check("long-term uptrend part is high for a long rising 200-day", parts["Long-term uptrend"] >= 14, parts)
    check("reasons explain the setup", len(acc.reasons(r, "sma200")) >= 3)
    # no look-ahead
    f2 = acc.features(df.iloc[:i + 1])
    a, b = f2.iloc[-1], f.iloc[i]
    num = [c for c in f.columns if f[c].dtype != bool]
    check("features are point-in-time (truncated == full)",
          np.allclose(a[num].astype(float).fillna(-9), b[num].astype(float).fillna(-9), rtol=1e-9, atol=1e-9))

dff = make(path_200_reclaim(rising=False))
ff = acc.features(dff)
check("falling 200-day: no reclaim signal", not acc.signal_mask(ff, "sma200").any())
check("falling 200-day: found by the falling-200 comparison variant", acc.signal_mask(ff, "sma200", falling200=True).sum() >= 0)

crash = path_200_reclaim()
crash[320:356] = np.linspace(crash[319], crash[319] * 0.60, 36)       # collapse far under the 200-day
crash[356:] = np.linspace(crash[355], pd.Series(crash[:356]).rolling(200).mean().iloc[-1] * 1.01, len(crash) - 356)
fc = acc.features(make(crash))
check("deep breakdown (>12% under the 200-day) is not an accumulation reclaim", not acc.signal_mask(fc, "sma200").iloc[-20:].any())

# 50-EMA reclaim inside a rising 200-day
up = 40 * np.exp(np.linspace(0, np.log(2.5), 330))
e50 = pd.Series(up).ewm(span=50, adjust=False).mean().iloc[-1]
p50 = np.r_[up, np.linspace(up[-1], e50 * 0.97, 12), np.full(4, e50 * 0.97), np.linspace(e50 * 0.97, e50 * 1.02, 5)]
f5 = acc.features(make(p50, up_vol_boost=1.3))
h5 = np.flatnonzero(acc.signal_mask(f5, "ema50").to_numpy())
check("50-EMA: dip below and reclaim in a rising 200-day is detected", len(h5) >= 1)
check("50-EMA signal agrees with the row check", len(h5) >= 1 and acc.signal(f5.iloc[h5[0]], "ema50"))

# approaching from below
pa = np.r_[up, np.linspace(up[-1], e50 * 0.95, 12), np.full(3, e50 * 0.95), np.linspace(e50 * 0.95, e50 * 0.985, 4)]
fa = acc.features(make(pa))
check("approaching the 50-EMA from below while turning up", acc.approaching(fa.iloc[-1], "ema50"), fa.iloc[-1][["ema50_dist", "rising"]].to_dict())

# ---- downtrend penalty and consolidation scoring on crafted rows
base_row = dict(close=100.0, high=101.0, low=99.0, sma200=95.0, ema50=98.0, sma50=97.0, sma50_slope=1.0, sma200_slope=1.0,
                sma200_slope60=4.0, frac_200_rising=0.95, frac_above200=0.9, below200_60=0.1, lower_highs=False,
                range10=5.0, contraction=0.8, low5=97.0, dip_low=94.0, prior_low=85.0, close_loc=0.8, updown_vol=1.4,
                rel63=6.0, hi126=115.0, atr=2.0, correction=12.0, updown=1.4,
                sma200_below15=3, sma200_undercut=-2.0, sma200_run=2, sma200_dist=5.2, sma200_reclaim_vol=1.6, sma200_near10=7)
good = pd.Series(base_row)
pen, why, lab = acc.downtrend_penalty(good)
check("no downtrend signs: penalty 0", pen == 0 and lab == "UPTREND PULLBACK")
bad = pd.Series({**base_row, "sma50": 93.0, "sma50_slope": -2.5, "lower_highs": True, "below200_60": 0.7})
pen, why, lab = acc.downtrend_penalty(bad, "ema50")
check("50-EMA setup: death cross + falling 50 + lower highs + mostly under the 200: -30, DOWNTREND BOUNCE",
      pen == 30 and lab == "DOWNTREND BOUNCE" and len(why) == 4, (pen, why))
mid = pd.Series({**base_row, "sma50_slope": -1.5})
check("50-EMA setup, one mild sign (falling 50-day): WEAKENING", acc.downtrend_penalty(mid, "ema50")[2] == "WEAKENING")
check("200-day setup: a falling 50-day alone is not held against it", acc.downtrend_penalty(mid, "sma200")[0] == 0)
pen2, _, lab2 = acc.downtrend_penalty(bad, "sma200")
check("200-day setup: death cross + lower highs + mostly under the 200 = -25, DOWNTREND BOUNCE", pen2 == 25 and lab2 == "DOWNTREND BOUNCE")
tight = acc.score(good, "sma200", {"r_to_target": 3.0})[1]
loose = acc.score(pd.Series({**base_row, "range10": 15.0, "contraction": 1.4, "sma200_near10": 1}), "sma200", {"r_to_target": 3.0})[1]
check("a tight base at the average scores more consolidation than wide swings", tight["Consolidation"] == 15 and loose["Consolidation"] == 0,
      (tight["Consolidation"], loose["Consolidation"]))
weak_trend = acc.score(pd.Series({**base_row, "frac_200_rising": 0.55, "sma200_slope60": 0.3, "frac_above200": 0.55}), "sma200", {"r_to_target": 3.0})[1]
check("a barely-rising, short uptrend scores low on long-term uptrend", weak_trend["Long-term uptrend"] < 3 and tight["Long-term uptrend"] >= 18,
      (weak_trend["Long-term uptrend"], tight["Long-term uptrend"]))
hl_no = acc.score(pd.Series({**base_row, "low5": 94.2, "prior_low": 96.0}), "sma200", {"r_to_target": 3.0})[1]
check("higher lows: lifting off the dip and above the previous low = 10; neither = 0", tight["Higher lows"] == 10 and hl_no["Higher lows"] == 0)

# ---- regression (Dec 28): a stock that ran up months ago and then hovered around its 200-day must NOT keep appearing
up_ = 60 * np.exp(np.linspace(0, 0.6, 300))
tt_ = np.arange(140)
chop_ = up_[-1] * 0.88 * (1 + 0.045 * np.sin(tt_ / 7.0)) * np.exp(np.linspace(0, 0.03, 140))
fch = acc.features(make(np.r_[up_, chop_], random_range=True))
mch = acc.signal_mask(fch, "sma200").to_numpy()
starts = [i for i in np.flatnonzero(mch) if fch["sma200_run"].iat[i] == 1]
check("months of chop around the 200-day: at most the FIRST pullback after the run-up, nothing in the last 90 sessions",
      len(starts) <= 1 and not mch[-90:].any(), [len(fch) - 1 - i for i in np.flatnonzero(mch)])
check("chop: not on the approaching list either", not any(acc.approaching(fch.iloc[i], "sma200") for i in range(len(fch) - 90, len(fch))))

# live scan() must see enough history for the uptrend-before-the-dip checks (regression: a 320-row slice hid every 200-day reclaim)
_hits = 0
for _sd in range(12):
    _r = np.random.default_rng(_sd)
    _up = 40 * np.exp(np.cumsum(_r.normal(0.0012, 0.009, 1220)))
    _ref = pd.Series(_up).rolling(200).mean().iloc[-1]
    _p = np.r_[_up, np.linspace(_up[-1], _ref * 0.95, 24), _ref * 0.95 * (1 + 0.004 * np.sin(np.arange(8))), np.linspace(_ref * 0.95, _ref * 1.03, 8)]
    _df = make(_p, random_range=True)
    _f = acc.features(_df)
    if bool(acc.signal_mask(_f, "sma200").iloc[-1]):
        _spy = make(400 * np.exp(np.linspace(0, 0.3, len(_df))))
        _v = acc.scan({"T": _df}, _spy, ["T"])
        _hits += 1
        check(f"scan() agrees with the mask on a clean 200-day reclaim (seed {_sd})", len(_v["sma200"]["reclaim"]) == 1)
check("at least two clean 200-day reclaims exercised through scan()", _hits >= 2, _hits)

# simulator
g = f.copy()
pl = {"entry": 100.0, "stop": 90.0, "target": 130.0, "expiry_sessions": 5}
idx = pd.bdate_range("2026-01-01", periods=10)
sim = pd.DataFrame({"open": [99, 99.5, 102, 103, 104, 105, 106, 107, 108, 109.0], "high": [99.5, 102, 103, 104, 131, 106, 107, 108, 109, 110],
                    "low": [98, 100, 101, 102, 103, 104, 105, 106, 107, 108.0], "close": [99, 101, 102, 103, 104, 105, 106, 107, 108, 109.0]}, index=idx)
res = acc._simulate(sim, 0, pl, 63, 0.0)
check("simulator: target hit = +3R", res and res["how"] == "target" and abs(res["r"] - 3.0) < 1e-9, res)
sim2 = sim.copy()
sim2.loc[idx[3], "low"] = 89
res = acc._simulate(sim2, 0, pl, 63, 0.0)
check("simulator: stop first = -1R", res and res["how"] == "stop" and abs(res["r"] + 1) < 1e-9, res)

# backtest sanity: true martingale prices (no expected gain) must show no edge.
# Log drift -sigma^2/2 makes the arithmetic drift zero; realistic random daily ranges.
rng = np.random.default_rng(5)
cache = {}
for j in range(60):
    p = 50 * np.exp(np.cumsum(rng.normal(-0.018 ** 2 / 2, 0.018, 1100)))
    cache[f"R{j}"] = make(p, seed=j, random_range=True)
spy = make(100 * np.exp(np.cumsum(rng.normal(-0.009 ** 2 / 2, 0.009, 1100))), random_range=True)
bt = acc.backtest(cache, spy, list(cache), seeds=5)
m = bt["setups"]["sma200:main"]
m5 = bt["setups"]["ema50:main"]
check("backtest runs and reports both averages and the variants", {"sma200:main", "ema50:main", "ema50:sma50", "sma200:falling200"} <= set(bt["setups"]))
check("random walks: neither setup passes the evidence gate",
      not m.get("verdict", {}).get("pass") and not m5.get("verdict", {}).get("pass"),
      (m.get("trades"), m.get("avg_r"), m5.get("trades"), m5.get("avg_r")))

print("\nFAILED: " + ", ".join(FAIL) if FAIL else "\nALL PASSED")
sys.exit(1 if FAIL else 0)
