"""Unit tests for the strategy rules. Run from the repo root: python tests/test_rules.py ."""
import sys
sys.path.insert(0, sys.argv[1] if len(sys.argv) > 1 else ".")
import numpy as np
import pandas as pd
import swing
import positional

FAIL = []


def check(name, cond, info=""):
    print(("PASS " if cond else "FAIL ") + name + (f"  [{info}]" if info and not cond else ""))
    if not cond:
        FAIL.append(name)


def frame(bars, start="2025-01-06"):
    """bars: list of (open, high, low, close). Business days."""
    idx = pd.bdate_range(start, periods=len(bars))
    df = pd.DataFrame(bars, columns=["Open", "High", "Low", "Close"], index=idx)
    df["Volume"] = 1e6
    return df


def feats_of(df):
    return swing.features(df)


cfg = dict(swing.CFG, cost_pct=0.0)

# ---- breakout: fill at the stop trigger, stop-out
pre = [(100, 101, 99, 100)] * 30
df = frame(pre + [(100, 106, 100, 105), (105, 105, 93, 94)])
f = feats_of(df)
plan = {"entry_type": "buy_stop", "entry": 102.0, "limit": 103.53, "stop": 95.0, "expiry_sessions": 5}
s = swing.simulate(f, 29, plan, "breakout", cfg)
check("breakout fills at trigger", s["fill_i"] == 30 and abs(s["fill_px"] - 102) < 1e-9, s)
check("breakout stop-out = -1R", s["status"] == "Stopped" and abs(s["r"] + 1) < 1e-9, s)

# ---- gap above the limit, never comes back: no fill, expires
df = frame(pre + [(110, 112, 108, 111)] * 6)
f = feats_of(df)
s = swing.simulate(f, 29, plan, "breakout", cfg)
check("gap above limit does not fill", s["fill_i"] is None and s["status"] == "Expired", s)

# ---- gap above limit, later pulls back to the limit: fills at the limit
df = frame(pre + [(110, 112, 108, 111), (109, 110, 103, 104)] + [(104, 105, 103.6, 104)] * 3)
f = feats_of(df)
s = swing.simulate(f, 29, plan, "breakout", cfg)
check("triggered stop-limit fills when price returns to the limit", s["fill_i"] == 31 and abs(s["fill_px"] - 103.53) < 1e-9, s)

# ---- pending while the window is still open at the end of data
df = frame(pre + [(100, 101, 99, 100)] * 2)
s = swing.simulate(feats_of(df), 29, plan, "breakout", cfg)
check("unfilled order inside its window = Pending", s["status"] == "Pending", s)

# ---- partial at +2R then stop moves to entry: breakeven exit
# entry 102, stop 95 -> risk 7, 2R target 116
df = frame(pre + [(100, 103, 101, 102.5), (103, 117, 102, 116), (115, 115, 101, 101.5)])
s = swing.simulate(feats_of(df), 29, plan, "breakout", cfg)
r_exp = (1 / 3) * (116 - 102) / 7 + (2 / 3) * 0
check("partial 1/3 at 2R then breakeven", s["status"] == "Breakeven" and abs(s["r"] - r_exp) < 1e-9, (s, r_exp))

# ---- trailing stop: after the partial, stop rises to 1% below EMA20 at each week end
rise = [(100 + k, 101 + k, 99.5 + k, 100.5 + k) for k in range(40)]
df = frame(pre + [(100, 103, 101, 102.5), (103, 117, 102, 116)] + [(116 + k, 118 + k, 115 + k, 117 + k) for k in range(15)]
           + [(125, 125, 100, 101)])
f = feats_of(df)
s = swing.simulate(f, 29, plan, "breakout", cfg)
check("trailing exit after the partial", s["status"] == "Trail exit" and s["r"] > 1.0, s)
trail_level = s["stop_now"]
check("trail stop sits above entry", trail_level > 102, trail_level)

# ---- time stop: still below +1R after 15 sessions -> exit next open after a week end
flat = [(102.5, 103.5, 101.5, 103)] * 25
df = frame(pre + [(100, 103, 101, 102.5)] + flat)
f = feats_of(df)
s = swing.simulate(f, 29, plan, "breakout", cfg)
check("time exit for a trade that does nothing", s["status"] == "Time exit" and s["held"] >= 15, s)

# ---- gap below the stop fills at the open (worse than the stop)
df = frame(pre + [(100, 103, 101, 102.5), (90, 91, 88, 89)])
s = swing.simulate(feats_of(df), 29, plan, "breakout", cfg)
check("gap below stop exits at the open", s["status"] == "Stopped" and abs(s["exit_px"] - 90) < 1e-9, s)

# ---- costs are charged on both sides
cfg_c = dict(swing.CFG, cost_pct=0.1)
df = frame(pre + [(100, 106, 100, 105), (105, 105, 93, 94)])
s = swing.simulate(feats_of(df), 29, plan, "breakout", cfg_c)
check("costs make a stop-out worse than -1R", s["r"] < -1.0 and abs(s["r"] - (-(7 + 0.001 * (102 + 95)) / 7)) < 1e-9, s)

# ---- pullback: limit at the close for one session; exit next open after a close above SMA5
down = [(100 - k, 100.5 - k, 99 - k, 99.5 - k) for k in range(8)]
df = frame([(100, 101, 99, 100)] * 30 + down + [(92, 92.5, 91.5, 92), (92.5, 96, 92, 95.5), (96, 97, 95, 96)])
f = feats_of(df)
sig = 37
pplan = {"entry_type": "buy_limit", "entry": float(f["close"].iloc[sig]), "stop": float(f["close"].iloc[sig]) - 6, "expiry_sessions": 1}
s = swing.simulate(f, sig, pplan, "pullback", cfg)
check("pullback fills next session at the limit", s["fill_i"] == 38, s)
check("pullback exits next open after close > SMA5", s["status"] == "Exit" and s["exit_i"] == 40 and abs(s["exit_px"] - 96) < 1e-9, s)

# pullback limit not reached next session -> expires
df2 = frame([(100, 101, 99, 100)] * 30 + down + [(95, 96, 94.9, 95.5), (95, 96, 94.9, 95.5)])
s = swing.simulate(feats_of(df2), sig, pplan, "pullback", cfg)
check("pullback limit unfilled -> Expired", s["status"] == "Expired", s)

# pullback max hold 7 sessions
fl = [(92, 92.4, 91.6, 92 - 0.01 * k) for k in range(12)]
df3 = frame([(100, 101, 99, 100)] * 30 + down + fl)
f3 = feats_of(df3)
pplan3 = {"entry_type": "buy_limit", "entry": float(f3["close"].iloc[sig]), "stop": 80.0, "expiry_sessions": 1}
s = swing.simulate(f3, sig, pplan3, "pullback", cfg)
check("pullback time exit after 7 sessions", s["status"] == "Time exit" and s["held"] == 7, s)

# ---- RSI(2) sanity
c = pd.Series([10, 11, 12, 11, 10, 9, 8.0])
r = swing.rsi(c, 2)
check("RSI(2) low after a 4-day decline", r.iloc[-1] < 10, r.iloc[-1])

# ---- no look-ahead: features on truncated data equal features on full data
rng = np.random.default_rng(1)
p = 100 * np.exp(np.cumsum(rng.normal(0.0005, 0.02, 600)))
o = p * (1 + rng.normal(0, 0.003, 600)); h = np.maximum(p, o) * 1.01; l = np.minimum(p, o) * 0.99
df = frame(list(zip(o, h, l, p)))
full = swing.features(df)
ok = True
for k in (260, 333, 450, 599):
    part = swing.features(df.iloc[:k])
    a, b = part.iloc[-1], full.iloc[k - 1]
    if not np.allclose(a.fillna(-9).to_numpy(float), b.fillna(-9).to_numpy(float), rtol=1e-9, atol=1e-9):
        ok = False
        print((a - b).abs().sort_values().tail(3))
check("features are point-in-time (truncated == full)", ok)

# ---- market switch
spy = frame([(100 + k * 0.1, 101 + k * 0.1, 99 + k * 0.1, 100 + k * 0.1) for k in range(260)])
check("switch ON in a steady uptrend", swing.market_switch(spy, spy)["state"] == "ON")
spy_dn = frame([(100 + k * 0.1, 101 + k * 0.1, 99 + k * 0.1, 100 + k * 0.1) for k in range(230)]
               + [(120 - k, 121 - k, 119 - k, 120 - k) for k in range(30)])
check("switch OFF below the 200-day", swing.market_switch(spy_dn, spy_dn)["state"] == "OFF")
ser = swing.switch_series(spy_dn, spy_dn)
check("vectorised switch agrees", ser.iloc[-1] == "OFF" and ser.iloc[229] == swing.market_switch(spy_dn, spy_dn, 229)["state"])

# ---- positional decision rules
rank = [{"ticker": f"T{i}", "eligible": True, "rank": i, "in_zone": i != 2, "problems": []} for i in range(1, 40)]
d = positional.decide(["T5", "T30", "T7"], rank, "quarterly", True, {"T5": True, "T30": True, "T7": False})
check("quarterly sells trend breaks and names outside the top 25",
      {t for t, _ in d["sell"]} == {"T30", "T7"} and "T5" in d["keep"], d)
check("buys fill the free slots in rank order, skipping extended names",
      d["buy"] == ["T1", "T3", "T4", "T6", "T8", "T9", "T10", "T11", "T12"] and "T2" in d["wait"], d)
d = positional.decide(["T5", "T30"], rank, "monthly", True, {"T5": True, "T30": True})
check("monthly check keeps rank-30 holding (hysteresis only at quarter)", not d["sell"], d)
d = positional.decide([], rank, "quarterly", False, {})
check("no new buys when the market filter is off", d["buy"] == [], d)
check("position size respects $50 risk at a 15% stop", abs(positional.position_size() - 333.33) < 0.01)

print("\nFAILED: " + ", ".join(FAIL) if FAIL else "\nALL PASSED")
sys.exit(1 if FAIL else 0)
