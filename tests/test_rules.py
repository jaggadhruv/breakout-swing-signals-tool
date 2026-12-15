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

# ---- 50/100-day pullback setup
def mp_row(**kw):
    base = dict(open=101, high=102.0, low=99.5, close=101.5, sma5=100, sma50=100.0, sma100=95.0, sma200=90.0, sma200_prev=88.0,
                ema20=101, atr=2.0, rsi2=50, hi252=115, pivot=110, base_low=95, stop_low=98, mom=0.1, ret_12_1=0.2, vol63=0.3,
                touch50=0.995, touch100=1.04, touch200=1.10, hi20=108.0, low10=99.0, low5=99.0, prev_high=101.0, gap20=-0.01)
    base.update(kw)
    return pd.Series(base)

p_ = swing.ma_pullback_setup(mp_row(), 70)
check("confirmed bounce off the 50-day gives a buy-stop above the day's high",
      p_ is not None and p_["ma"] == 50 and p_["entry_type"] == "buy_stop" and p_["entry"] >= 102.0 and p_["stop"] < 99.0, p_)
check("risk within 3-8% and >= 1 ATR", p_ and 3 <= p_["risk_pct"] <= 8 and p_["entry"] - p_["stop"] >= 2.0 - 1e-9, p_)
check("no confirmation close -> no order", swing.ma_pullback_setup(mp_row(close=100.5, prev_high=101.0), 70) is None)
check("still under the average -> no order", swing.ma_pullback_setup(mp_row(close=99.8, prev_high=99.0), 70) is None)
check("shallow drift (< 5% pullback) -> no order", swing.ma_pullback_setup(mp_row(hi20=103.0), 70) is None)
check("gap-down > 5% in 20 sessions -> no order", swing.ma_pullback_setup(mp_row(gap20=-0.07), 70) is None)
check("downtrend (200-day falling) -> no order", swing.ma_pullback_setup(mp_row(sma200_prev=91.0), 70) is None)
check("weak relative strength -> no order", swing.ma_pullback_setup(mp_row(), 50) is None)
p100 = swing.ma_pullback_setup(mp_row(close=97.0, high=97.5, prev_high=96.5, low=94.5, touch100=0.99, touch50=0.94, low5=94.5, low10=94.5, sma100=95.0), 70)
check("deeper pullback to the 100-day uses the 100-day", p100 is not None and p100["ma"] == 100, p100)
p200 = swing.ma_pullback_setup(mp_row(close=91.5, high=92.0, prev_high=91.0, low=89.5, touch200=0.995, touch100=0.94, touch50=0.90,
                                     low5=89.2, low10=89.2, hi20=100.0, sma100=95.0, sma200=90.0), 70)
check("pullback to a rising 200-day bounces off the 200-day", p200 is not None and p200["ma"] == 200, p200)
check("200-day ignored when the setting excludes it",
      swing.ma_pullback_setup(mp_row(close=91.5, high=92.0, prev_high=91.0, low=89.5, touch200=0.995, touch100=0.94, touch50=0.90,
                                     low5=89.2, low10=89.2, hi20=100.0), 70, dict(swing.CFG, mp_mas=(50, 100))) is None)
w200 = swing.ma_watch(mp_row(close=92.5, sma50=100.0, sma100=95.0, sma200=90.0), 70)
check("watch list: approaching the 200-day", w200 is not None and w200["ma"] == 200, w200)
liq = mp_row(avg_vol50=2.5e6, dvol50=250e6, range_pos=0.8)
check("liquidity filter passes 2.5M shares / $250M", swing.liquidity_ok(liq))
check("liquidity filter rejects 1.5M shares when the share rule is on",
      not swing.liquidity_ok(mp_row(avg_vol50=1.5e6, dvol50=250e6), dict(swing.CFG, min_avg_vol=2e6)))
check("liquidity filter rejects < $50M a day", not swing.liquidity_ok(mp_row(avg_vol50=2.5e6, dvol50=45e6)))
check("liquidity filter rejects price < $10", not swing.liquidity_ok(mp_row(close=9.5, avg_vol50=3e6, dvol50=150e6)))
check("momentum filter: above 50-day and top 30% of range", swing.momentum_ok(liq))
check("momentum filter rejects 65% of range", not swing.momentum_ok(mp_row(avg_vol50=2.5e6, dvol50=250e6, range_pos=0.65)))
check("momentum filter rejects below the 50-day", not swing.momentum_ok(mp_row(close=99.0, avg_vol50=2.5e6, dvol50=250e6, range_pos=0.9)))
check("100-day not used when it is below the 200-day",
      swing.ma_pullback_setup(mp_row(close=97.0, high=97.5, prev_high=96.5, touch100=0.99, touch50=0.94, low5=94.5, low10=94.5, sma100=89.0), 70) is None)
check("50-day-only setting ignores the 100-day",
      swing.ma_pullback_setup(mp_row(close=97.0, high=97.5, prev_high=96.5, touch100=0.99, touch50=0.94, low5=94.5, low10=94.5),
                              70, dict(swing.CFG, mp_mas=(50,))) is None)
nc = swing.ma_pullback_setup(mp_row(close=103.0, touch50=1.03), 70, dict(swing.CFG, mp_confirm=False))
check("unconfirmed variant: buy-limit at the average while approaching", nc is not None and nc["entry_type"] == "buy_limit"
      and abs(nc["entry"] - 101.0) < 0.01, nc)
w = swing.ma_watch(mp_row(close=102.5), 70)
check("watch list: within 4% above the 50-day", w is not None and w["ma"] == 50 and 2 < w["above_ma_pct"] < 3, w)
check("watch list skips extended names", swing.ma_watch(mp_row(close=106.0), 70) is None)

# ---- Dec 15 (v2): market score, candidates, growth, MA health, groups
import market, groups
check("market levels map to the scaling factor",
      [market.positions_for(x) for x in (90, 70, 50, 35, 10)] == [4, 3, 2, 1, 0] and market.level(60)[0] == "CONSTRUCTIVE")

def synth_index(drift, n=400, seed=1, vol=0.008):
    r = np.random.default_rng(seed)
    c = 100 * np.exp(np.cumsum(drift + r.normal(0, vol, n)))
    idx = pd.bdate_range(end="2026-11-20", periods=n)
    return pd.DataFrame({"Open": c, "High": c * 1.005, "Low": c * 0.995, "Close": c, "Volume": 1e8 * (1 + r.random(n))}, index=idx)

def synth_feats(drift, k=40, n=400):
    out = {}
    for j in range(k):
        df = synth_index(drift, n, seed=100 + j, vol=0.015)
        df["Volume"] = 3e6
        out[f"S{j}"] = swing.features(df)
    return out

up, dn = synth_index(0.0012), synth_index(-0.0012)
fu, fd = synth_feats(0.0012), synth_feats(-0.0012)
su = market.score_series(up, up, up, None, {}, market.breadth_series(fu, up.index))
sd = market.score_series(dn, dn, dn, None, {}, market.breadth_series(fd, dn.index))
check("market score high in a broad uptrend", su["score"].iloc[-1] >= 70, su["score"].iloc[-1])
check("market score low in a broad downtrend", sd["score"].iloc[-1] <= 30, sd["score"].iloc[-1])
part = market.score_series(up.iloc[:300], up.iloc[:300], up.iloc[:300], None, {}, market.breadth_series(
    {t: swing.features(synth_index(0.0012, 400, seed=100 + j, vol=0.015).assign(Volume=3e6).iloc[:300]) for j, t in enumerate(fu)}, up.index[:300]))
check("market score is point-in-time (truncated == full)", abs(part["score"].iloc[-1] - su["score"].iloc[299]) < 1e-9,
      (part["score"].iloc[-1], su["score"].iloc[299]))
tv = market.today_view(su, market.breadth_series(fu, up.index))
check("today view has components, history and positions", tv["positions"] in (3, 4) and len(tv["history"]) == 60
      and set(tv["components"]) >= {"Trend", "Breadth"})

row_ok = mp_row(sma150=94.0, trend_template=True, avg_vol50=3e6, dvol50=300e6, range_pos=0.85)
ch = swing.candidate_checks(row_ok, 75, 60)
check("candidate passes every rule", all(ch.values()), ch)
check("candidate fails on weak group", not swing.candidate_ok(row_ok, 75, 40))
check("candidate passes when group unknown", swing.candidate_ok(row_ok, 75, None))
check("candidate fails without the trend template", not swing.candidate_ok(mp_row(trend_template=False, avg_vol50=3e6, dvol50=300e6, range_pos=0.85), 75, 60))
check("candidate fails on RS 65", not swing.candidate_ok(row_ok, 65, 60))
check("liquidity: share-count rule off by default, $ volume >= $50M", swing.liquidity_ok(mp_row(avg_vol50=0.5e6, dvol50=60e6))
      and not swing.liquidity_ok(mp_row(avg_vol50=5e6, dvol50=40e6)))
g, why = swing.growth_points({"rev_q": 0.40, "rev_q_prev": 0.30, "rev_ttm": 0.30, "eps_q": 0.5, "rev_basis": "TTM"})
check("growth points: all four = 100", g == 100 and len(why) == 4, (g, why))
check("growth unknown = None", swing.growth_points({})[0] is None)
sc1 = swing.swing_score({"rs_pct": 90, "group_pct": 80, "from_high_pct": 2, "depth15": 6}, 100)
sc2 = swing.swing_score({"rs_pct": 72, "group_pct": 50, "from_high_pct": 20, "depth15": 18}, 0)
check("swing score ranks a tight leader in a strong group above a laggard", sc1 > 80 > sc2, (sc1, sc2))

# trend template on a steady uptrend
tt = swing.features(synth_index(0.0015, 400, seed=7, vol=0.004))
check("trend template true in a steady uptrend", bool(tt["trend_template"].iloc[-1]))

# MA health: consolidating on a rising 50-day with accumulation vs slicing through it
def ma_case(kind):
    n = 320
    idx = pd.bdate_range(end="2026-11-20", periods=n)
    base = 100 * np.exp(np.linspace(0, 0.45, n - 30))
    if kind == "hold":
        tail = np.full(30, base[-1]) * (1 + 0.004 * np.sin(np.arange(30)))      # sideways near the rising average
        c = np.r_[base, tail]
        v = np.where(np.diff(np.r_[c[0], c]) > 0, 3e6, 1.5e6)
    else:
        tail = base[-1] * np.exp(np.linspace(0, -0.10, 30))                       # falling through it
        c = np.r_[base, tail]
        v = np.where(np.diff(np.r_[c[0], c]) > 0, 1e6, 3e6)
    rng = np.linspace(0.01, 0.01, n)
    if kind == "hold":
        rng[-20:] = 0.004
    else:
        rng[-20:] = 0.03
    return pd.DataFrame({"Open": c, "High": c * (1 + rng), "Low": c * (1 - rng), "Close": c, "Volume": v}, index=idx)
spy_flat = pd.Series(100.0, index=pd.bdate_range(end="2026-11-20", periods=320))
hold = positional.ma_health_frame(ma_case("hold"), spy_flat).iloc[-1]
brk = positional.ma_health_frame(ma_case("break"), spy_flat)
brk_last = brk.dropna(subset=["ma"]).iloc[-1] if brk["ma"].notna().any() else None
check("health: consolidating on a rising average scores HOLDING", hold["ma"] == hold["ma"] and hold["health"] >= 70, hold.get("health"))
check("health: slicing through on heavy selling scores WEAK", brk_last is not None and brk_last["health"] < 50,
      None if brk_last is None else brk_last["health"])
h_full = positional.ma_health_frame(ma_case("hold"), spy_flat)
h_part = positional.ma_health_frame(ma_case("hold").iloc[:300], spy_flat)
check("health score is point-in-time", abs(h_full["health"].iloc[299] - h_part["health"].iloc[299]) < 1e-9
      or (h_full["health"].iloc[299] != h_full["health"].iloc[299] and h_part["health"].iloc[299] != h_part["health"].iloc[299]))

check("HOLDING needs <= 2 closes below the average", positional.health_label(85, 5)[0] == "TESTING"
      and positional.health_label(85, 15)[0] == "HOLDING" and positional.health_label(40, 15)[0] == "WEAK")

# groups
info = {f"S{j}": ("Tech", "Semis" if j < 5 else "Software" if j < 9 else "Solo" + str(j)) for j in range(12)}
go = groups.assign_groups(list(info), info)
check("groups: industries with >= 3 stocks, others fall back to the sector",
      go["S0"] == "Semis" and go["S6"] == "Software" and go["S10"] == "Tech (other)", go)
fg = {t: fu[t] for t in list(fu)[:12]}
fg = {f"S{j}": f for j, f in enumerate(fg.values())}
gr = groups.group_rank_series(fg, go)
fg_part = {t: f.iloc[:300] for t, f in fg.items()}
gr2 = groups.group_rank_series(fg_part, go)
check("group rank is point-in-time", np.allclose(gr.iloc[299].fillna(-1), gr2.iloc[-1].fillna(-1)))

print("\nFAILED: " + ", ".join(FAIL) if FAIL else "\nALL PASSED")
sys.exit(1 if FAIL else 0)
