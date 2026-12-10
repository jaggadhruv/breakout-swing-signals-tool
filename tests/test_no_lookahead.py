"""Live signals on data cut at day k == backtest signals for day k. Run: python tests/test_no_lookahead.py ."""
import sys
sys.path.insert(0, sys.argv[1])
import numpy as np, pandas as pd
import swing, backtest
rng = np.random.default_rng(3)
idx = pd.bdate_range(end="2026-11-20", periods=900)
cache = {}
for k in range(80):
    c = 50 * np.exp(np.cumsum(rng.normal(rng.uniform(-0.0003, 0.0015), rng.uniform(0.01, 0.025), 900)))
    o = c * (1 + rng.normal(0, 0.003, 900))
    cache[f"T{k}"] = pd.DataFrame({"Open": o, "High": np.maximum(o, c) * 1.008, "Low": np.minimum(o, c) * 0.992, "Close": c, "Volume": 1e6}, index=idx)
feats = {t: swing.features(df) for t, df in cache.items()}
rs = swing.rs_percentiles(feats)
bars = {t: swing.Bars(f) for t, f in feats.items()}
bad, checked = 0, 0
for k in range(400, 900, 37):
    d = idx[k]
    live_feats = {t: swing.features(df.iloc[:k + 1]) for t, df in cache.items()}
    live = swing.scan_today(live_feats, swing.rs_percentiles(live_feats))
    for kind, key in (("breakout", "breakouts"), ("pullback", "pullbacks")):
        bt = backtest._candidates(feats, bars, rs, idx[0], kind, {d}, swing.CFG)
        a = sorted((r["ticker"], r["plan"]["entry"], r["plan"]["stop"]) for r in live[key])
        b = []
        for c in bt:
            f = feats[c["ticker"]]
            plan = (swing.breakout_setup if kind == "breakout" else swing.pullback_setup)(f.iloc[c["i"]], float(rs[c["ticker"]].iloc[c["i"]]))
            b.append((c["ticker"], plan["entry"], plan["stop"]))
        b.sort()
        checked += len(a) + len(b)
        if a != b:
            bad += 1
            print("MISMATCH", d.date(), kind, a[:3], b[:3])
print(f"compared {checked} signals on 14 dates: {'PASS' if not bad else 'FAIL'}")
sys.exit(1 if bad else 0)
