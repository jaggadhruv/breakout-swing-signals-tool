"""Walk-forward backtests of the two strategies on your own universe and real Yahoo bars.

Runs inside the daily scan (refreshed weekly) on the prices the scan already downloaded,
so it costs no extra data. Everything is point-in-time: signals on day t use bars <= t
only, relative strength is ranked across the universe as it stood on day t, orders fill
on later bars with gaps handled, and costs are charged on every fill.

Honest limits (shown on the page as well):
* Survivorship bias: the universe is today's list of stocks. Stocks that collapsed or
  were delisted are missing, which flatters any long strategy. That is why the yardsticks
  are a random-entry baseline and the equal-weight universe drawn from the SAME list,
  not only SPY.
* Earnings dates are not known historically for free, so the backtest cannot skip
  earnings the way the live plan does.
* The positional backtest can only test the price part (momentum, low volatility, trend
  rules, stops, rebalancing). Point-in-time fundamentals are not available for free.
"""
from __future__ import annotations

import math
import random

import numpy as np
import pandas as pd

import groups
import market
import positional
import swing

OOS_DAYS = 365
BASE_SEEDS = 20
CAPITAL_PER_SLOT = 500.0
RISK_PER_TRADE = 50.0

GATE = {"min_trades": 30, "min_avg_r": 0.15, "min_pf": 1.3, "min_edge_vs_random": 0.10, "min_oos_trades": 10,
        "min_t": 2.0}
BACKTEST_NOTE = "Universe filters applied point-in-time: price >= $10, 50-day avg volume >= 2M shares and >= $100M/day."   # average R at least 2 standard errors above zero (tested: random data passes ~2% of the time)


# ------------------------------------------------------------------ helpers

def _naive(df: pd.DataFrame | None) -> pd.DataFrame | None:
    """Yahoo bars carry a New York timezone; the backtest works on plain dates."""
    if df is None or df.index.tz is None:
        return df
    out = df.copy()
    out.index = out.index.tz_localize(None).normalize()
    return out


def _week_end_dates(idx: pd.DatetimeIndex) -> set:
    return {idx[i] for i in range(len(idx)) if swing._week_end(idx, i)}


def _metrics(trades: list[dict], years: float, slots: int) -> dict:
    closed = [t for t in trades if t["sim"].get("r") is not None]
    rs = [t["sim"]["r"] for t in closed]
    out = {"trades": len(closed), "open": sum(1 for t in trades if t["sim"].get("fill_i") is not None and t["sim"].get("r") is None)}
    if not rs:
        return {**out, "win_rate": None, "avg_r": None, "pf": None}
    wins, losses = [r for r in rs if r > 0], [r for r in rs if r <= 0]
    dollars = [t["usd"] for t in closed]
    capital = slots * CAPITAL_PER_SLOT
    # closed-trade equity curve in $ (ordered by exit date)
    eq, peak, dd = 0.0, 0.0, 0.0
    for t in sorted(closed, key=lambda x: x["exit_date"]):
        eq += t["usd"]
        peak = max(peak, eq)
        dd = min(dd, (eq - peak) / (capital + peak))
    total = sum(dollars)
    cagr = ((1 + total / capital) ** (1 / years) - 1) * 100 if years > 0 and total > -capital else None
    sd = float(np.std(rs, ddof=1)) if len(rs) > 1 else 0.0
    t_stat = float(np.mean(rs)) / (sd / math.sqrt(len(rs))) if sd > 0 else None
    return {**out, "win_rate": round(len(wins) / len(rs) * 100, 1), "avg_r": round(float(np.mean(rs)), 3),
            "t_stat": round(t_stat, 2) if t_stat is not None else None,
            "median_r": round(float(np.median(rs)), 3),
            "pf": round(sum(wins) / -sum(losses), 2) if losses and sum(losses) < 0 else None,
            "total_r": round(sum(rs), 1), "avg_hold": round(float(np.mean([t["sim"]["held"] for t in closed])), 1),
            "best_r": round(max(rs), 2), "worst_r": round(min(rs), 2),
            "pnl_usd": round(total, 0), "return_pct": round(total / capital * 100, 1),
            "cagr_pct": round(cagr, 1) if cagr is not None else None, "max_dd_pct": round(dd * 100, 1),
            "capital": capital}


def _select(cands: list[dict], cap_of, slots_max: int) -> list[dict]:
    """Chronological portfolio: at each signal date take the best-ranked candidates while
    open + resting orders < cap. A slot is busy from the signal until the exit (or until
    an unfilled order expires). One position per ticker."""
    by_date: dict = {}
    for c in cands:
        by_date.setdefault(c["date"], []).append(c)
    busy: list[tuple] = []          # (until_date, ticker)
    chosen = []
    for d in sorted(by_date):
        busy = [(u, t) for u, t in busy if u > d]
        cap = min(cap_of(d), slots_max)
        held = {t for _, t in busy}
        for c in sorted(by_date[d], key=lambda x: -x["rank"]):
            if len(busy) >= cap:
                break
            if c["ticker"] in held:
                continue
            chosen.append(c)
            busy.append((c["until"], c["ticker"]))
            held.add(c["ticker"])
    return chosen


def _finish(c: dict, f, plan: dict, sim: dict) -> dict:
    idx = f.index
    n = len(idx)
    if sim.get("exit_i") is not None:
        until = idx[sim["exit_i"]]
    elif sim.get("fill_i") is not None:
        until = pd.Timestamp.max
    else:
        until = idx[min(c["i"] + max(plan.get("expiry_sessions") or 1, 1), n - 1)]
        if sim["status"] == "Pending":
            until = pd.Timestamp.max
    c.update(sim=sim, until=until, exit_date=until if sim.get("exit_i") is not None else None)
    if sim.get("r") is not None:
        risk_ps = sim["fill_px"] - sim["stop0"]
        shares = min(CAPITAL_PER_SLOT / sim["fill_px"], RISK_PER_TRADE / risk_ps) if risk_ps > 0 else 0
        c["usd"] = shares * risk_ps * sim["r"]
    return c


# ------------------------------------------------------------------ swing backtest

SETUPS = {"breakout": swing.breakout_setup, "pullback": swing.pullback_setup, "ma_pullback": swing.ma_pullback_setup}

# Variants of the 50/100-day pullback tested next to the main rules. The "neighbours"
# nudge one setting each way: if the result only holds at the exact main setting, it is luck.
MA_VARIANTS = [
    ("50-day only", {"mp_mas": (50,)}, False),
    ("50 and 100-day only (no 200-day)", {"mp_mas": (50, 100)}, False),
    ("no confirmation (limit at the average)", {"mp_confirm": False}, False),
    ("no story check (gap-downs allowed)", {"mp_max_gap": 100.0}, False),
    ("touch within 0%", {"mp_touch_tol": 0.0}, True),
    ("touch within 2%", {"mp_touch_tol": 2.0}, True),
    ("pullback >= 3%", {"mp_min_depth": 3.0}, True),
    ("pullback >= 8%", {"mp_min_depth": 8.0}, True),
]


def _candidates(feats: dict, bars: dict, rs: pd.DataFrame, start, kind: str, dates_ok: set | None, cfg: dict,
                gp: pd.DataFrame | None = None) -> list[dict]:
    out = []
    for t, f in feats.items():
        r = rs[t].reindex(f.index)
        c = f["close"]
        if kind == "breakout":
            m = ((c >= cfg["min_price"]) & (r >= cfg["rs_min"]) & (c > f["sma50"]) & (f["sma50"] > f["sma200"])
                 & (f["sma200"] > f["sma200_prev"]) & (c >= f["hi252"] * (1 - cfg["max_from_high"] / 100)))
        elif kind == "ma_pullback":
            m = ((c >= cfg["min_price"]) & (r >= cfg["mp_rs_min"]) & (c > f["sma200"]) & (f["sma50"] > f["sma200"])
                 & (f["sma200"] > f["sma200_prev"]))
        else:
            m = ((c >= cfg["min_price"]) & (r >= cfg["pb_rs_min"]) & (c > f["sma200"]) & (f["sma50"] > f["sma200"])
                 & (f["rsi2"] < cfg["pb_rsi_max"]))
        # universe filters, point-in-time: $10+, 2M+ shares and $100M+ a day (50-day averages)
        m &= (f["avg_vol50"] >= cfg["min_avg_vol"]) & (f["dvol50"] >= cfg["min_dollar_vol"])
        # swing-candidate rules, point-in-time (each can be switched off for the comparison rows)
        if cfg.get("use_template", True):
            m &= f["trend_template"].fillna(False).astype(bool) & (f["range_pos"] >= cfg["mom_range_min"]) & (r >= cfg["cand_rs_min"])
        if cfg.get("use_group", True) and gp is not None and t in gp:
            g = gp[t].reindex(f.index)
            m &= (g >= cfg["cand_group_min"]) | g.isna()
        m &= f.index >= start
        for i in np.flatnonzero(m.to_numpy()):
            d = f.index[i]
            if dates_ok is not None and d not in dates_ok:
                continue
            row = f.iloc[i]
            plan = SETUPS[kind](row, float(r.iloc[i]), cfg)
            if not plan:
                continue
            sim = swing.simulate(bars[t], i, plan, kind, cfg)
            out.append(_finish({"ticker": t, "date": d, "i": i, "rank": float(r.iloc[i])}, bars[t], plan, sim))
    return out


def _baseline(feats: dict, bars: dict, pos: dict, dates: list, kind: str, cap_of, slots: int, seed: int,
              cfg: dict, per_date: int) -> list[dict]:
    """Random stocks from the same universe on the same dates and the same exit rules.
    Breakout baseline: entry at the next open with a 2-ATR stop (3%-8%). Pullback
    baseline: the same one-session buy-limit at the close and the same exits."""
    rnd = random.Random(seed)
    tick = sorted(feats)
    cands = []
    for d in dates:
        if cap_of(d) <= 0:
            continue
        for t in rnd.sample(tick, min(len(tick), per_date)):
            i = pos[t].get(d)
            if i is None:
                continue
            f = feats[t]
            close, a, s200 = f["close"].iat[i], f["atr"].iat[i], f["sma200"].iat[i]
            if not (close >= cfg["min_price"] and a == a and s200 == s200
                    and f["avg_vol50"].iat[i] >= cfg["min_avg_vol"] and f["dvol50"].iat[i] >= cfg["min_dollar_vol"]):
                continue
            if kind == "breakout":
                stop = close - min(max(2 * a, close * cfg["stop_min_pct"] / 100), close * cfg["stop_max_pct"] / 100)
                plan = {"entry_type": "next_open", "entry": close, "stop": stop, "expiry_sessions": 1}
            else:
                stop = max(close - cfg["pb_stop_atr"] * a, close * (1 - cfg["pb_stop_max_pct"] / 100))
                plan = {"entry_type": "buy_limit", "entry": close, "stop": stop, "expiry_sessions": 1}
            sim = swing.simulate(bars[t], i, plan, kind, cfg)
            cands.append(_finish({"ticker": t, "date": d, "i": i, "rank": rnd.random()}, bars[t], plan, sim))
    return _select(cands, cap_of, slots)


BREAKOUT_VARIANTS = [   # (name, cfg overrides, cap: "score" | "switch" | "none", neighbour?)
    ("without the group-strength filter", {"use_group": False}, "score", False),
    ("without trend template / RS 70 / 52w-range rules", {"use_template": False}, "score", False),
    ("old SPY/QQQ switch instead of the market score", {}, "switch", False),
    ("no market filter at all", {}, "none", False),
    ("base up to 10% deep", {"base_max_depth": 10.0}, "score", True),
    ("base up to 14% deep", {"base_max_depth": 14.0}, "score", True),
    ("close within 3% of the pivot", {"close_below_pivot": 3.0}, "score", True),
    ("close within 7% of the pivot", {"close_below_pivot": 7.0}, "score", True),
]


def run_swing(price_cache: dict, spy: pd.DataFrame, qqq: pd.DataFrame | None, tickers: list[str],
              cfg: dict = swing.CFG, seeds: int = BASE_SEEDS, oos_days: int = OOS_DAYS,
              group_of: dict | None = None, scores: pd.DataFrame | None = None) -> dict:
    """Tight-base breakouts in swing candidates (leaders in leading groups), positions
    capped by the market score. Variants show what each filter adds."""
    price_cache = {t: _naive(price_cache[t]) for t in tickers if t in price_cache}
    spy, qqq = _naive(spy), _naive(qqq)
    feats = {t: swing.features(price_cache[t], cfg) for t in tickers
             if t in price_cache and len(price_cache[t]) >= 260}
    if len(feats) < 20 or len(spy) < 300:
        return {"error": f"not enough history ({len(feats)} tickers with >= 260 bars, SPY {len(spy)} bars)"}
    rs = swing.rs_percentiles(feats)
    gp = groups.group_rank_series(feats, group_of) if group_of else None
    bars = {t: swing.Bars(f) for t, f in feats.items()}
    pos = {t: {d: i for i, d in enumerate(f.index)} for t, f in feats.items()}
    sw = swing.switch_series(spy, qqq)
    start = spy.index[252]
    end = spy.index[-1]
    years = (end - start).days / 365.25
    oos_start = end - pd.Timedelta(days=oos_days)
    weekly_dates = sorted(d for d in _week_end_dates(spy.index) if d >= start)
    weekly = set(weekly_dates)
    slots = market.MAX_SWING_POSITIONS
    caps = cfg["switch_caps"]
    sc = None
    if scores is not None and "score" in scores:
        sc = scores["score"].copy()
        if sc.index.tz is not None:
            sc.index = sc.index.tz_localize(None).normalize()
    cap_switch = lambda d: caps.get(sw.asof(d), 0) if d >= sw.index[0] else 0
    def cap_score(d):
        if sc is None:
            return cap_switch(d)
        v = sc.asof(d)
        return market.positions_for(v) if v == v else 0
    cap_none = lambda d: slots
    cap_of = {"score": cap_score, "switch": cap_switch, "none": cap_none}

    res = {"start": start.strftime("%Y-%m-%d"), "end": end.strftime("%Y-%m-%d"), "years": round(years, 2),
           "oos_start": oos_start.strftime("%Y-%m-%d"), "tickers": len(feats), "cost_pct": cfg["cost_pct"],
           "gate": "market score" if sc is not None else "SPY/QQQ switch", "groups": len(set((group_of or {}).values())),
           "switch_days": {k: int((sw[sw.index >= start] == k).sum()) for k in ("ON", "CAUTION", "OFF")},
           "strategies": {}}
    if sc is not None:
        lab = sc[sc.index >= start].dropna().map(lambda v: market.level(v)[0])
        res["score_days"] = {name: int((lab == name).sum()) for _, name, _ in market.LEVELS}

    kind = "breakout"
    cands = _candidates(feats, bars, rs, start, kind, weekly, cfg, gp)
    block = {"signals": len(cands)}
    for label, cap in (("gated", cap_score), ("ungated", cap_none)):
        chosen = _select(cands, cap, slots)
        base = [_metrics(_baseline(feats, bars, pos, weekly_dates, "breakout", cap, slots, s_, cfg, slots * 3), years, slots)
                for s_ in range(seeds)]
        b_r = [x["avg_r"] for x in base if x.get("avg_r") is not None]
        b_ret = [x["return_pct"] for x in base if x.get("return_pct") is not None]
        block[label] = {"all": _metrics(chosen, years, slots),
                        "in_sample": _metrics([c for c in chosen if c["date"] < oos_start], years - oos_days / 365.25, slots),
                        "out_of_sample": _metrics([c for c in chosen if c["date"] >= oos_start], oos_days / 365.25, slots),
                        "baseline": {"avg_r": round(float(np.mean(b_r)), 3) if b_r else None,
                                     "avg_r_p90": round(float(np.percentile(b_r, 90)), 3) if b_r else None,
                                     "return_pct": round(float(np.mean(b_ret)), 1) if b_ret else None,
                                     "win_rate": round(float(np.mean([x["win_rate"] for x in base if x.get("win_rate") is not None])), 1) if b_r else None,
                                     "seeds": len(b_r)}}
        if label == "ungated" and sc is not None:
            # average R by the market level on the signal day (does the score separate good and bad times?)
            by = {}
            for c in chosen:
                r_ = c["sim"].get("r")
                v = sc.asof(c["date"])
                if r_ is None or v != v:
                    continue
                by.setdefault(market.level(v)[0], []).append(r_)
            block["by_market_level"] = [{"level": name, "trades": len(by.get(name, [])),
                                         "avg_r": round(float(np.mean(by[name])), 3) if by.get(name) else None,
                                         "win_rate": round(100 * sum(1 for x in by[name] if x > 0) / len(by[name]), 1) if by.get(name) else None}
                                        for _, name, _ in market.LEVELS]
    block["recent_trades"] = [
        {"ticker": c["ticker"], "date": c["date"].strftime("%Y-%m-%d"), "status": c["sim"]["status"],
         "r": None if c["sim"].get("r") is None else round(c["sim"]["r"], 2), "held": c["sim"].get("held")}
        for c in sorted(_select(cands, cap_score, slots), key=lambda x: x["date"], reverse=True)[:15]]
    block["variants"] = []
    for name, over, cap, neighbour in BREAKOUT_VARIANTS:
        vc = dict(cfg, **over)
        vcands = cands if not over else _candidates(feats, bars, rs, start, kind, weekly, vc, gp)
        ch = _select(vcands, cap_of[cap], slots)
        block["variants"].append({"name": name, "neighbour": neighbour, "all": _metrics(ch, years, slots),
                                  "out_of_sample": _metrics([c for c in ch if c["date"] >= oos_start], oos_days / 365.25, slots)})
    nb = [v["all"].get("avg_r") for v in block["variants"] if v["neighbour"]]
    block["verdict"] = verdict(block["gated"], robust={"positive": sum(1 for x in nb if x is not None and x > 0), "of": len(nb)})
    res["strategies"][kind] = block
    res["benchmarks"] = benchmarks(price_cache, spy, list(feats), start, end, oos_start)
    if sc is not None:
        res["market_check"] = market_check(spy, sc, start)
    return res


def market_check(spy: pd.DataFrame, sc: pd.Series, start) -> list[dict]:
    """SPY's next-20-session return by market level on the day (point-in-time)."""
    c = spy["Close"]
    fwd = (c.shift(-20) / c - 1) * 100
    df = pd.DataFrame({"score": sc.reindex(c.index), "fwd": fwd})
    df = df[(df.index >= start)].dropna()
    out = []
    for _, name, f in market.LEVELS:
        x = df[df["score"].map(lambda v: market.level(v)[0]) == name]["fwd"]
        out.append({"level": name, "factor": f, "days": int(len(x)),
                    "avg_fwd20": round(float(x.mean()), 2) if len(x) else None,
                    "pct_up": round(float((x > 0).mean() * 100), 0) if len(x) else None,
                    "worst": round(float(x.min()), 1) if len(x) else None})
    return out


def run_ma_health(price_cache: dict, spy: pd.DataFrame, tickers: list[str], min_dollar_vol: float = 50e6,
                  step: int = 10, horizon: int = 63) -> dict:
    """Does the MA health score separate stocks that hold their average from those that
    break down? Every 10 sessions, every liquid stock near its 50/100/200-day is scored
    (price-only, point-in-time) and followed for 63 sessions."""
    price_cache = {t: _naive(price_cache[t]) for t in tickers if t in price_cache}
    spy = _naive(spy)
    sp = spy["Close"]
    rows = []
    for t, df in price_cache.items():
        if df is None or len(df) < 400:
            continue
        h = positional.ma_health_frame(df, sp)
        c = df["Close"]
        dvol = (c * df["Volume"]).rolling(50).mean() if "Volume" in df else pd.Series(np.inf, index=df.index)
        fwd = c.shift(-horizon) / c - 1
        minc = c[::-1].rolling(horizon, min_periods=1).min()[::-1].shift(-1)
        spf = (sp.shift(-horizon) / sp - 1).reindex(df.index)
        for i in range(260, len(df) - horizon, step):
            r = h.iloc[i]
            if r["ma"] != r["ma"] or not (dvol.iloc[i] >= min_dollar_vol):
                continue
            # "broke" = the holder's pain: a close 10% or more under the entry price within the horizon
            # (measured from the entry, not from the average, so a stock already below its
            # average is not counted as 'broken' just for being closer to a line)
            rows.append({"health": float(r["health"]), "level": positional.health_label(float(r["health"]), float(r["holding"]))[0],
                         "fwd": float(fwd.iloc[i]) * 100,
                         "broke": bool(minc.iloc[i] <= c.iloc[i] * 0.90), "spy": float(spf.iloc[i]) * 100,
                         "ma": int(r["ma"])})
    if not rows:
        return {"error": "no samples"}
    d = pd.DataFrame(rows)
    def stats(x):
        return {"n": int(len(x)), "avg_fwd": round(float(x["fwd"].mean()), 2), "median_fwd": round(float(x["fwd"].median()), 2),
                "pct_up": round(float((x["fwd"] > 0).mean() * 100), 1), "pct_broke": round(float(x["broke"].mean() * 100), 1),
                "vs_spy": round(float((x["fwd"] - x["spy"]).mean()), 2)} if len(x) else {"n": 0}
    out = {"all": stats(d), "horizon": horizon, "levels": []}
    for lo, name, txt in positional.HEALTH_LEVELS:
        out["levels"].append({"level": name, "text": txt, **stats(d[d["level"] == name])})
    out["by_ma"] = {str(m): stats(d[d["ma"] == m]) for m in (50, 100, 200)}
    lv = {x["level"]: x for x in out["levels"]}
    hold, weak = lv.get("HOLDING", {}), lv.get("WEAK", {})
    # useful only if HOLDING clearly beats WEAK on both counts (cases overlap, so demand a real gap)
    out["useful"] = bool(hold.get("n", 0) >= 50 and weak.get("n", 0) >= 50
                         and hold["avg_fwd"] - weak["avg_fwd"] >= 1.0 and weak["pct_broke"] - hold["pct_broke"] >= 3.0)
    return out


def verdict(b: dict, gate: dict = GATE, robust: dict | None = None) -> dict:
    """Does the strategy show an edge worth trading? All conditions must hold."""
    a, o, base = b["all"], b["out_of_sample"], b["baseline"]
    checks = []
    def chk(ok, text):
        checks.append({"ok": bool(ok), "text": text})
    n, r, pf = a.get("trades", 0), a.get("avg_r"), a.get("pf")
    chk(n >= gate["min_trades"], f"{n} closed trades (need >= {gate['min_trades']})")
    chk(r is not None and r >= gate["min_avg_r"], f"average {_f(r)}R per trade after costs (need >= {gate['min_avg_r']}R)")
    t = a.get("t_stat")
    chk(t is not None and t >= gate["min_t"], f"not luck: average is {'n/a' if t is None else f'{t:.1f}'} standard errors above zero "
                                              f"(need >= {gate['min_t']:.1f})")
    chk(pf is not None and pf >= gate["min_pf"], f"profit factor {'n/a' if pf is None else f'{pf:.2f}'} (need >= {gate['min_pf']})")
    br, p90 = base.get("avg_r"), base.get("avg_r_p90")
    edge = None if (r is None or br is None) else r - br
    chk(edge is not None and edge >= gate["min_edge_vs_random"] and p90 is not None and r > p90,
        f"beats random entries: {_f(r)}R vs random {_f(br)}R on average and {_f(p90)}R for the luckiest 10% of "
        f"{base.get('seeds')} random runs (need +{gate['min_edge_vs_random']}R and above the luckiest 10%)")
    on, orr = o.get("trades", 0), o.get("avg_r")
    if on >= gate["min_oos_trades"]:
        chk(orr is not None and orr > 0, f"last 12 months still positive: {_f(orr)}R over {on} trades")
    else:
        checks.append({"ok": None, "text": f"last 12 months: only {on} trades, too few to judge (not counted)"})
    if robust is not None:
        need = robust["of"] - 1
        chk(robust["positive"] >= need, f"robust: {robust['positive']} of {robust['of']} neighbouring settings are also "
                                        f"positive after costs (need >= {need})")
    ok = all(c["ok"] for c in checks if c["ok"] is not None)
    return {"pass": ok, "checks": checks}


def _f(x):
    return "n/a" if x is None else (f"{x:+.2f}" if isinstance(x, float) else str(x))


def benchmarks(price_cache: dict, spy: pd.DataFrame, tickers: list[str], start, end, oos_start) -> dict:
    def ret(c: pd.Series, a, b):
        c = c[(c.index >= a) & (c.index <= b)]
        return None if len(c) < 2 else float(c.iloc[-1] / c.iloc[0] - 1)
    years = (end - start).days / 365.25
    sp = ret(spy["Close"], start, end)
    ew = [ret(price_cache[t]["Close"], start, end) for t in tickers]
    ew = [x for x in ew if x is not None]
    ew_oos = [x for x in (ret(price_cache[t]["Close"], oos_start, end) for t in tickers) if x is not None]
    cagr = lambda x: None if x is None else round(((1 + x) ** (1 / years) - 1) * 100, 1)
    return {"spy_return_pct": None if sp is None else round(sp * 100, 1), "spy_cagr_pct": cagr(sp),
            "spy_oos_pct": None if ret(spy["Close"], oos_start, end) is None else round(ret(spy["Close"], oos_start, end) * 100, 1),
            "ew_return_pct": round(float(np.mean(ew)) * 100, 1) if ew else None,
            "ew_cagr_pct": cagr(float(np.mean(ew))) if ew else None,
            "ew_oos_pct": round(float(np.mean(ew_oos)) * 100, 1) if ew_oos else None}


# ------------------------------------------------------------------ positional backtest

def run_positional(price_cache: dict, spy: pd.DataFrame, tickers: list[str], cfg: dict = positional.CFG,
                   oos_days: int = OOS_DAYS) -> dict:
    """Price-only version of the positional rules, month by month, executed at the next
    open, with the -15% resting stop checked daily. Compared with SPY and the
    equal-weight universe over the same days. Variant 'no_filters' drops the trend,
    market and stop rules to show what they contribute."""
    price_cache = {t: _naive(price_cache[t]) for t in tickers if t in price_cache}
    spy = _naive(spy)
    data = {}
    for t in tickers:
        df = price_cache.get(t)
        if df is None or len(df) < 260:
            continue
        c = df["Close"]
        data[t] = pd.DataFrame({
            "open": df["Open"], "low": df["Low"], "close": c,
            "sma50": c.rolling(50).mean(), "sma200": c.rolling(200).mean(),
            "ret_12_1": c.shift(21) / c.shift(252) - 1, "ret_6_1": c.shift(21) / c.shift(126) - 1,
            "vol63": c.pct_change().rolling(63).std() * math.sqrt(252)})
    if len(data) < 20 or len(spy) < 300:
        return {"error": "not enough history"}
    idx = spy.index
    start_i = 252
    spy_c = spy["Close"]
    spy_ok = spy_c > spy_c.rolling(200).mean()
    out = {"start": idx[start_i].strftime("%Y-%m-%d"), "end": idx[-1].strftime("%Y-%m-%d"), "tickers": len(data)}
    for variant in ("rules", "no_filters"):
        out[variant] = _pos_sim(data, idx, start_i, spy_ok, cfg, filters=(variant == "rules"))
    # benchmarks: SPY buy & hold, equal-weight universe (daily rebalanced)
    rets = pd.DataFrame({t: d["close"].pct_change() for t, d in data.items()}).reindex(idx)
    ew = (1 + rets.iloc[start_i + 1:].mean(axis=1).fillna(0)).cumprod()
    sp = spy_c.iloc[start_i:] / spy_c.iloc[start_i]
    out["spy"] = _curve_stats(sp)
    out["ew"] = _curve_stats(pd.concat([pd.Series([1.0], index=[idx[start_i]]), ew]))
    oos = idx[-1] - pd.Timedelta(days=oos_days)
    for k in ("rules", "no_filters"):
        eqc = pd.Series(out[k].pop("_curve"))
        out[k]["oos_return_pct"] = _period_ret(eqc, oos)
    out["spy"]["oos_return_pct"] = _period_ret(sp, oos)
    out["ew"]["oos_return_pct"] = _period_ret(ew, oos)
    out["oos_start"] = oos.strftime("%Y-%m-%d")
    r, s, e = out["rules"], out["spy"], out["ew"]
    out["verdict"] = {
        "beats_spy": r["cagr_pct"] is not None and s["cagr_pct"] is not None and r["cagr_pct"] > s["cagr_pct"],
        "beats_ew": r["cagr_pct"] is not None and e["cagr_pct"] is not None and r["cagr_pct"] > e["cagr_pct"],
        "shallower_dd_than_spy": r["max_dd_pct"] > s["max_dd_pct"],
    }
    return out


def _period_ret(curve: pd.Series, since) -> float | None:
    c = curve[curve.index >= since]
    return None if len(c) < 2 else round(float(c.iloc[-1] / c.iloc[0] - 1) * 100, 1)


def _curve_stats(curve: pd.Series) -> dict:
    curve = curve.dropna()
    if len(curve) < 2:
        return {"cagr_pct": None, "max_dd_pct": None, "return_pct": None}
    years = (curve.index[-1] - curve.index[0]).days / 365.25
    tot = float(curve.iloc[-1] / curve.iloc[0])
    dd = float((curve / curve.cummax() - 1).min())
    dr = curve.pct_change().dropna()
    sharpe = float(dr.mean() / dr.std() * math.sqrt(252)) if dr.std() > 0 else None
    return {"return_pct": round((tot - 1) * 100, 1), "cagr_pct": round((tot ** (1 / years) - 1) * 100, 1) if years > 0 else None,
            "max_dd_pct": round(dd * 100, 1), "sharpe": round(sharpe, 2) if sharpe is not None else None}


def _pos_sim(data: dict, idx, start_i: int, spy_ok: pd.Series, cfg: dict, filters: bool) -> dict:
    cost = cfg["cost_pct"] / 100
    cash, hold = 1.0, {}                      # ticker -> {shares, stop, entry}
    curve, trades, turnover = {}, [], 0
    pending: dict | None = None               # decision made at a close, executed next open
    last_month = None
    first = True
    for i in range(start_i, len(idx)):
        d = idx[i]
        # execute yesterday's decision at today's open
        if pending:
            for t in pending["sell"]:
                if t in hold:
                    px = _px(data, t, d, "open")
                    if px is not None:
                        h = hold.pop(t)
                        cash += h["shares"] * px * (1 - cost)
                        trades.append(px * (1 - cost) / (h["entry"] * (1 + cost)) - 1)
                        turnover += 1
            equity = cash + sum(h["shares"] * (_px(data, t, d, "open") or h["last"]) for t, h in hold.items())
            for t in pending["buy"]:
                px = _px(data, t, d, "open")
                if px is None or t in hold:
                    continue
                dollars = min(equity / cfg["n_hold"], cash)
                if dollars <= equity / cfg["n_hold"] * 0.5:
                    continue
                sh = dollars / (px * (1 + cost))
                cash -= sh * px * (1 + cost)
                hold[t] = {"shares": sh, "entry": px, "stop": px * (1 - cfg["stop_pct"] / 100), "last": px}
                turnover += 1
            pending = None
        # resting stop orders
        if filters:
            for t in list(hold):
                row = _row(data, t, d)
                if row is None:
                    continue
                h = hold[t]
                if row["low"] <= h["stop"]:
                    px = row["open"] if row["open"] < h["stop"] else h["stop"]
                    cash += h["shares"] * px * (1 - cost)
                    trades.append(px * (1 - cost) / (h["entry"] * (1 + cost)) - 1)
                    hold.pop(t)
        for t, h in hold.items():
            p = _px(data, t, d, "close")
            if p is not None:
                h["last"] = p
        curve[d] = cash + sum(h["shares"] * h["last"] for h in hold.values())
        # month-start check after the close (first session of a new month)
        if d.month != last_month and i + 1 < len(idx):
            last_month = d.month
            prices = {}
            for t, df in data.items():
                row = _row(data, t, d)
                if row is None or row["ret_12_1"] != row["ret_12_1"] or row["sma200"] != row["sma200"]:
                    continue
                prices[t] = {"close": row["close"], "sma50": row["sma50"], "sma200": row["sma200"],
                             "ret_12_1": row["ret_12_1"], "ret_6_1": row["ret_6_1"], "vol63": row["vol63"],
                             "trend_ok": (row["close"] > row["sma200"]) if filters else True,
                             "in_zone": (row["close"] <= row["sma50"] * (1 + cfg["zone_above_sma50"] / 100)
                                         and row["close"] > row["sma200"]) if filters else True}
            ranking = positional.rank_price_only(prices, cfg)
            kind = "quarterly" if (first or d.month in cfg["rebalance_months"]) else ("monthly" if filters else None)
            first = False
            if kind:
                trend = {t: prices.get(t, {}).get("trend_ok", False) for t in hold}
                mk_ok = bool(spy_ok.asof(d)) if filters else True
                dec = positional.decide(list(hold), ranking, kind, mk_ok, trend, cfg)
                pending = {"sell": [t for t, _ in dec["sell"]], "buy": dec["buy"]}
    eq = pd.Series(curve)
    st = _curve_stats(eq)
    wins = [x for x in trades if x > 0]
    st.update({"closed_positions": len(trades), "win_rate": round(len(wins) / len(trades) * 100, 1) if trades else None,
               "avg_trade_pct": round(float(np.mean(trades)) * 100, 1) if trades else None,
               "trades_per_year": round(turnover / max((idx[-1] - idx[start_i]).days / 365.25, 0.1), 1), "_curve": eq})
    return st


def _row(data: dict, t: str, d):
    df = data[t]
    if d not in df.index:
        return None
    return df.loc[d]


def _px(data: dict, t: str, d, col: str):
    r = _row(data, t, d)
    if r is None:
        return None
    v = float(r[col])
    return v if v == v else None
