"""Backtest sanity on synthetic markets. Run: python tests/backtest_sanity.py . rw|mom|mr [n_tickers]  (rw: must fail; mom: breakout should pass)"""
import sys, time, json
sys.path.insert(0, sys.argv[1])
import numpy as np
import pandas as pd
import backtest

mode = sys.argv[2]
N = int(sys.argv[3]) if len(sys.argv) > 3 else 150
BARS = 1255
import os
rng = np.random.default_rng(int(os.environ.get("SEED", 0)) or {"rw": 7, "mom": 11, "mr": 13}[mode])
idx = pd.bdate_range(end="2026-12-09", periods=BARS)


def mk(rets, p0=50.0):
    c = p0 * np.exp(np.cumsum(rets))
    gap = rng.normal(0, 0.004, len(c))
    o = np.r_[c[0], c[:-1]] * np.exp(gap)
    rng_ = np.abs(rng.normal(0, 0.012, len(c)))
    h = np.maximum(o, c) * (1 + rng_)
    l = np.minimum(o, c) * (1 - np.abs(rng.normal(0, 0.012, len(c))))
    return pd.DataFrame({"Open": o, "High": h, "Low": l, "Close": c, "Volume": 3e6}, index=idx)


cache = {}
market = rng.normal(0.0004, 0.009, BARS)
for k in range(N):
    sig = rng.uniform(0.012, 0.03)
    beta = rng.uniform(0.6, 1.4)
    if mode == "rw":
        drift = np.zeros(BARS)
    else:
        # persistent, slowly changing stock-specific drift: momentum exists
        drift = np.zeros(BARS)
        d = rng.normal(0, 0.0012)
        for i in range(BARS):
            if rng.random() < 1 / 150:
                d = rng.normal(0, 0.0012)
            drift[i] = d
    eps = rng.normal(0, sig, BARS)
    if mode == "mr":       # short-term reversal: part of each move is given back over the next 3 days
        eps = eps - 0.3 * (np.r_[0, eps[:-1]] + np.r_[0, 0, eps[:-2]] + np.r_[0, 0, 0, eps[:-3]]) / 1.5
    rets = beta * market + drift + eps
    cache[f"S{k:03d}"] = mk(rets, rng.uniform(20, 200))
spy = mk(market, 400.0)
qqq = mk(market * 1.2, 300.0)

t0 = time.time()
res = backtest.run_swing(cache, spy, qqq, list(cache))
t1 = time.time()
pos = backtest.run_positional(cache, spy, list(cache)) if not os.environ.get("NOPOS") else None
t2 = time.time()
print(f"swing backtest {t1 - t0:.1f}s, positional {t2 - t1:.1f}s; switch days {res['switch_days']}")
for kind, b in res["strategies"].items():
    for lab in ("gated", "ungated"):
        a, base, oos = b[lab]["all"], b[lab]["baseline"], b[lab]["out_of_sample"]
        print(f"{kind:9s} {lab:8s} n={a['trades']:4d} win={a.get('win_rate')} avgR={a.get('avg_r')} pf={a.get('pf')} "
              f"ret={a.get('return_pct')}% dd={a.get('max_dd_pct')}% hold={a.get('avg_hold')} | random avgR={base['avg_r']} "
              f"(p90 {base['avg_r_p90']}) ret={base['return_pct']}% | OOS n={oos['trades']} avgR={oos.get('avg_r')}")
    print(f"   verdict: {'PASS' if b['verdict']['pass'] else 'fail'}; " + "; ".join(
        ("✓ " if c["ok"] else "✗ " if c["ok"] is False else "· ") + c["text"] for c in b["verdict"]["checks"]))
print("benchmarks", res["benchmarks"])
for k in (("rules", "no_filters", "spy", "ew") if pos else ()):
    print(f"positional {k:10s}", {x: pos[k].get(x) for x in ("return_pct", "cagr_pct", "max_dd_pct", "sharpe", "oos_return_pct", "closed_positions", "win_rate", "trades_per_year")})
print("positional verdict", pos["verdict"]) if pos else None
json.dumps(res, default=str); json.dumps(pos, default=str)
