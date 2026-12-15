"""Positional strategy (3-12 month holds): quality + value + momentum with a trend filter.

Pure functions. daily_scan.py feeds prices and fundamentals; backtest.py replays the
price-only part of the same rules on history.

Why this design
---------------
* Quality: profitable, cash-generating, not over-levered companies earn higher returns
  per unit of risk (Novy-Marx 2013, gross profitability; Asness et al., quality minus junk).
* Value: buying them at a reasonable multiple adds return and is negatively correlated
  with momentum (Asness, Moskowitz & Pedersen 2013), so the combination is steadier than
  either alone. Cheapness is measured within the stock's own sector where there are
  enough peers, so the screen is not just "buy energy, avoid software".
* Momentum: 12-1 and 6-1 month returns. Stops you buying cheap stocks that keep falling.
* Trend filter: only hold stocks above their 200-day average, and only open new positions
  while SPY is above its own 200-day average (Faber 2007: cuts the deep drawdowns).
* Stop-loss: a -15% resting stop per position (Han, Zhou & Zhu 2016 show stop-losses cut
  momentum crash risk).
* Slow and rule-based: full re-rank once a quarter (first scan of Jan, Apr, Jul, Oct);
  a holding is only sold at a re-rank if it drops out of the top 25 (hysteresis keeps
  turnover and taxes low). A short monthly check sells trend breaks and refills empty
  slots. New buys only inside the buy zone (no more than 8% above the 50-day average).
"""
from __future__ import annotations

import math

import numpy as np
import pandas as pd

CFG = {
    "n_hold": 10,
    "keep_rank": 25,
    "min_mcap": 2e9,
    "max_de": 200.0,            # debt / equity in %, as Yahoo reports it
    "q_min": 50.0, "m_min": 50.0, "v_min": 25.0,
    "zone_above_sma50": 8.0,    # buy only up to 8% above the 50-day average
    "stop_pct": 15.0,
    "position_usd": 500.0,
    "risk_usd": 50.0,
    "cost_pct": 0.10,
    "rebalance_months": (1, 4, 7, 10),
}

FINANCIAL = ("Financial Services", "Financials", "Real Estate")


def position_size(cfg: dict = CFG) -> float:
    """$ per position: the smaller of position_usd and risk_usd / stop%."""
    return round(min(cfg["position_usd"], cfg["risk_usd"] / (cfg["stop_pct"] / 100)), 2)


# ---------------------------------------------------------------- scoring

def _pct(vals: dict[str, float | None], higher_better: bool = True) -> dict[str, float]:
    s = pd.Series({k: v for k, v in vals.items() if v is not None and v == v and not math.isinf(v)}, dtype=float)
    if s.empty:
        return {}
    r = s.rank(pct=True) * 100 if higher_better else (-s).rank(pct=True) * 100
    return r.to_dict()


def _mean(xs):
    xs = [x for x in xs if x is not None]
    return sum(xs) / len(xs) if xs else None


def price_metrics(df: pd.DataFrame) -> dict | None:
    """Trend and momentum facts used by both the live ranking and the backtest."""
    c = df["Close"]
    if len(c) < 253:
        return None
    sma50, sma200 = c.rolling(50).mean().iloc[-1], c.rolling(200).mean().iloc[-1]
    close = float(c.iloc[-1])
    return {"close": close, "sma50": float(sma50), "sma200": float(sma200),
            "ret_12_1": float(c.iloc[-22] / c.iloc[-253] - 1), "ret_6_1": float(c.iloc[-22] / c.iloc[-127] - 1),
            "vol63": float(c.pct_change().iloc[-63:].std() * math.sqrt(252)),
            "trend_ok": close > sma200, "in_zone": close <= sma50 * (1 + CFG["zone_above_sma50"] / 100) and close > sma200}


def fundamentals_view(f: dict | None, hist_pe_ratio: float | None) -> dict | None:
    """The fundamentals the strategy uses, with obviously broken values removed."""
    if not f or f.get("error"):
        return None
    g = lambda k: f.get(k)
    roe = g("roe")
    if roe is not None and (roe > 1.0 or (g("debt_to_equity") is None and roe > 0.6)):
        roe = None                      # negative / tiny equity makes ROE meaningless
    rev, fcf, mcap = g("total_revenue"), g("free_cashflow"), g("market_cap")
    ev, ebitda = g("enterprise_value"), g("ebitda")
    fpe = g("forward_pe")
    fin = (g("sector") or "") in FINANCIAL
    return {
        "sector": g("sector") or "Unknown", "financial": fin,
        "roe": roe, "roa": g("roa"), "gross_margin": None if fin else g("gross_margin"),
        "operating_margin": g("operating_margin"), "profit_margin": g("profit_margin"),
        "fcf_margin": fcf / rev if (fcf is not None and rev and rev > 0) else None,
        "debt_to_equity": None if fin else g("debt_to_equity"),
        "fcf_yield": fcf / mcap if (fcf is not None and mcap and mcap > 0) else None,
        "fwd_ey": (1 / fpe if fpe and fpe > 0 else (-0.05 if fpe is not None else None)),
        "ebitda_ev": ebitda / ev if (not fin and ebitda and ev and ev > 0) else None,
        "own_pe": hist_pe_ratio,
        "market_cap": mcap, "forward_pe": fpe, "trailing_pe": g("trailing_pe"),
        "fcf": fcf, "trailing_eps": g("trailing_eps"),
    }


def solid_problems(v: dict, cfg: dict = CFG) -> list[str]:
    """Hard 'financially solid' gate. Missing data fails: no data, no buy."""
    p = []
    if v["market_cap"] is None or v["market_cap"] < cfg["min_mcap"]:
        p.append("market cap < $2B or unknown")
    if v["fcf"] is None or v["fcf"] <= 0:
        p.append("free cash flow not positive")
    om = v["operating_margin"] if v["operating_margin"] is not None else v["profit_margin"]
    if om is None or om <= 0:
        p.append("not profitable (operating margin)")
    if v["trailing_eps"] is None or v["trailing_eps"] <= 0:
        p.append("trailing EPS not positive")
    if v["debt_to_equity"] is not None and v["debt_to_equity"] > cfg["max_de"]:
        p.append(f"debt/equity {v['debt_to_equity']:.0f}% > {cfg['max_de']:.0f}%")
    return p


def rank_universe(prices: dict[str, dict], fund: dict[str, dict], cfg: dict = CFG) -> list[dict]:
    """prices: ticker -> price_metrics(); fund: ticker -> fundamentals_view().
    Returns every ticker with both, scored and sorted (eligible first, by composite)."""
    tks = [t for t in prices if t in fund and prices[t] and fund[t]]
    Q = {}
    for k, hb in (("roe", True), ("roa", True), ("gross_margin", True), ("operating_margin", True),
                  ("fcf_margin", True), ("debt_to_equity", False)):
        Q[k] = _pct({t: fund[t][k] for t in tks}, hb)
    # value: within sector where the sector has >= 5 names, else across the universe
    by_sector: dict[str, list] = {}
    for t in tks:
        by_sector.setdefault(fund[t]["sector"], []).append(t)
    V = {k: {} for k in ("fcf_yield", "fwd_ey", "ebitda_ev", "own_pe")}
    for k in V:
        V[k].update(_pct({t: fund[t][k] for t in tks}))
        for sec, members in by_sector.items():
            if len(members) >= 5 and sec != "Unknown":
                V[k].update(_pct({t: fund[t][k] for t in members}))
    M = {"ret_12_1": _pct({t: prices[t]["ret_12_1"] for t in tks}),
         "ret_6_1": _pct({t: prices[t]["ret_6_1"] for t in tks})}
    rows = []
    for t in tks:
        q = _mean([Q[k].get(t) for k in Q]) if sum(Q[k].get(t) is not None for k in Q) >= 3 else None
        v = _mean([V[k].get(t) for k in V]) if sum(V[k].get(t) is not None for k in V) >= 2 else None
        m = _mean([M[k].get(t) for k in M])
        pm, fv = prices[t], fund[t]
        problems = solid_problems(fv, cfg)
        if q is None:
            problems.append("too little quality data")
        if v is None:
            problems.append("too little valuation data")
        if q is not None and q < cfg["q_min"]:
            problems.append(f"quality {q:.0f} < {cfg['q_min']:.0f}")
        if v is not None and v < cfg["v_min"]:
            problems.append(f"value {v:.0f} < {cfg['v_min']:.0f} (expensive for its sector)")
        if m is not None and m < cfg["m_min"]:
            problems.append(f"momentum {m:.0f} < {cfg['m_min']:.0f}")
        if not pm["trend_ok"]:
            problems.append("below its 200-day average")
        comp = _mean([q, v, m]) if None not in (q, v, m) else None
        rows.append({"ticker": t, "sector": fv["sector"], "q": q, "v": v, "m": m, "composite": comp,
                     "eligible": not problems and comp is not None, "problems": problems,
                     "in_zone": pm["in_zone"], **{k: pm[k] for k in ("close", "sma50", "sma200", "ret_12_1")},
                     "roe": fv["roe"], "operating_margin": fv["operating_margin"], "fcf_yield": fv["fcf_yield"],
                     "forward_pe": fv["forward_pe"], "debt_to_equity": fv["debt_to_equity"]})
    rows.sort(key=lambda r: (not r["eligible"], -(r["composite"] or -1)))
    for i, r in enumerate(rows, 1):
        r["rank"] = i
    return rows


def rank_price_only(prices: dict[str, dict], cfg: dict = CFG) -> list[dict]:
    """Backtestable proxy: momentum (12-1, 6-1) + low volatility, same trend gate."""
    tks = [t for t in prices if prices[t]]
    m12, m6 = _pct({t: prices[t]["ret_12_1"] for t in tks}), _pct({t: prices[t]["ret_6_1"] for t in tks})
    lv = _pct({t: prices[t]["vol63"] for t in tks}, higher_better=False)
    rows = []
    for t in tks:
        m = _mean([m12.get(t), m6.get(t)])
        comp = _mean([m, lv.get(t)])
        ok = prices[t]["trend_ok"] and m is not None and m >= cfg["m_min"]
        rows.append({"ticker": t, "composite": comp, "eligible": bool(ok and comp is not None),
                     "in_zone": prices[t]["in_zone"], "close": prices[t]["close"], "sma200": prices[t]["sma200"]})
    rows.sort(key=lambda r: (not r["eligible"], -(r["composite"] or -1)))
    for i, r in enumerate(rows, 1):
        r["rank"] = i
    return rows


# ---------------------------------------------------------------- portfolio rules

def decide(holdings: list[str], ranking: list[dict], kind: str, market_ok: bool,
           trend_ok: dict[str, bool], cfg: dict = CFG) -> dict:
    """The rebalance / monthly-check decision, shared by the backtest and the live model.
    kind: 'quarterly' (full re-rank) or 'monthly' (trend exits + refill).
    Returns {'sell': [(ticker, reason)], 'buy': [ticker], 'wait': [ticker]}."""
    by = {r["ticker"]: r for r in ranking}
    sell = []
    for t in holdings:
        if not trend_ok.get(t, False):
            sell.append((t, "closed below its 200-day average"))
        elif kind == "quarterly":
            r = by.get(t)
            if r is None or not r["eligible"]:
                why = (r["problems"][0] if r and r.get("problems") else "no longer passes the rules")
                sell.append((t, why))
            elif r["rank"] > cfg["keep_rank"]:
                sell.append((t, f"fell to rank {r['rank']} (keep while in the top {cfg['keep_rank']})"))
    sold = {s for s, _ in sell}
    keep = [t for t in holdings if t not in sold]
    buy, wait = [], []
    free = cfg["n_hold"] - len(keep)
    if free > 0 and market_ok:
        for r in ranking:
            if not r["eligible"] or r["ticker"] in keep or r["ticker"] in sold:
                continue
            if r["rank"] > cfg["keep_rank"]:
                break
            if r["in_zone"]:
                if len(buy) < free:
                    buy.append(r["ticker"])
            elif len(buy) + len(wait) < free + 3:
                wait.append(r["ticker"])
    return {"sell": sell, "buy": buy, "wait": wait, "keep": keep}


def is_rebalance_month(month: int, cfg: dict = CFG) -> bool:
    return month in cfg["rebalance_months"]


# ---------------------------------------------------------------- live model portfolio

def new_state(today: str, cfg: dict = CFG) -> dict:
    size = position_size(cfg)
    return {"version": 1, "started": today, "capital": round(size * cfg["n_hold"], 2), "cash": round(size * cfg["n_hold"], 2),
            "holdings": [], "closed": [], "nav": [], "last_check": None, "last_rebalance": None, "events": []}


def mark(state: dict, last: dict[str, dict]) -> float:
    v = state["cash"]
    for h in state["holdings"]:
        px = (last.get(h["ticker"]) or {}).get("close", h.get("last_px", h["entry_px"]))
        h["last_px"] = px
        v += h["shares"] * px
    return v


def live_update(state: dict | None, today: str, ranking: list[dict], last: dict[str, dict],
                market_ok: bool, spy_close: float, cfg: dict = CFG) -> tuple[dict, dict]:
    """Advance the forward-tracked model portfolio to today's close.
    last: ticker -> {'close','low','sma200'} for today. Orders execute at today's close
    (you will place them for the next session; the small difference is noted on the page).
    Returns (state, today's decision with kind and actions)."""
    cost = cfg["cost_pct"] / 100
    size = position_size(cfg)
    if state is None:
        state = new_state(today, cfg)
    events = []
    # 1) resting -15% stops (checked on today's low)
    for h in list(state["holdings"]):
        m = last.get(h["ticker"])
        if m and m["low"] <= h["stop"]:
            o = m.get("open")
            px = o if (o is not None and o < h["stop"]) else h["stop"]     # gap below the stop fills at the open
            _sell(state, h, px, today, "stop -15% hit", cost)
            events.append(f"SOLD {h['ticker']} at {px:.2f}: stop hit")
    # 2) scheduled check: first scan of a month (quarterly in Jan/Apr/Jul/Oct, or the first run)
    ym = today[:7]
    kind = None
    if state["last_rebalance"] is None:
        kind = "quarterly"
    elif state.get("last_check") != ym:
        kind = "quarterly" if is_rebalance_month(int(today[5:7]), cfg) else "monthly"
    decision = {"kind": kind, "sell": [], "buy": [], "wait": []}
    if kind:
        held = [h["ticker"] for h in state["holdings"]]
        trend = {t: (last.get(t) or {}).get("close", 0) > (last.get(t) or {}).get("sma200", float("inf")) for t in held}
        decision = {"kind": kind, **decide(held, ranking, kind, market_ok, trend, cfg)}
        for t, why in decision["sell"]:
            h = next(x for x in state["holdings"] if x["ticker"] == t)
            px = last.get(t, {}).get("close", h.get("last_px", h["entry_px"]))
            _sell(state, h, px, today, why, cost)
            events.append(f"SOLD {t} at {px:.2f}: {why}")
        for t in decision["buy"]:
            px = last[t]["close"]
            dollars = min(size, state["cash"])
            if dollars < size * 0.5:
                break
            sh = dollars / (px * (1 + cost))
            state["cash"] -= sh * px * (1 + cost)
            state["holdings"].append({"ticker": t, "entry_date": today, "entry_px": round(px, 2), "shares": round(sh, 4),
                                      "stop": round(px * (1 - cfg["stop_pct"] / 100), 2), "last_px": px})
            events.append(f"BOUGHT {t} at {px:.2f}")
        state["last_check"] = ym
        if kind == "quarterly":
            state["last_rebalance"] = today
    value = mark(state, last)
    if not state["nav"] or state["nav"][-1][0] != today:
        state["nav"].append([today, round(value, 2), round(spy_close, 2)])
    else:
        state["nav"][-1] = [today, round(value, 2), round(spy_close, 2)]
    if events:
        state["events"] = ([[today, e] for e in events] + state.get("events", []))[:60]
    state["cash"] = round(state["cash"], 2)
    return state, decision


def _sell(state: dict, h: dict, px: float, day: str, why: str, cost: float) -> None:
    state["cash"] += h["shares"] * px * (1 - cost)
    state["holdings"].remove(h)
    state["closed"].append({"ticker": h["ticker"], "entry_date": h["entry_date"], "entry_px": h["entry_px"],
                            "exit_date": day, "exit_px": round(px, 2), "reason": why,
                            "return_pct": round((px * (1 - cost) / (h["entry_px"] * (1 + cost)) - 1) * 100, 2)})
    state["closed"] = state["closed"][-200:]


def performance(state: dict) -> dict | None:
    nav = state.get("nav") or []
    if len(nav) < 2:
        return {"days": len(nav), "ret": 0.0, "spy": 0.0} if nav else None
    v0, s0 = nav[0][1], nav[0][2]
    v1, s1 = nav[-1][1], nav[-1][2]
    peak, dd = 0.0, 0.0
    for _, v, _s in nav:
        peak = max(peak, v)
        dd = min(dd, v / peak - 1)
    return {"days": len(nav), "since": nav[0][0], "ret": round((v1 / v0 - 1) * 100, 2),
            "spy": round((s1 / s0 - 1) * 100, 2), "max_dd": round(dd * 100, 2)}


# ---------------------------------------------------------------- near the 50 / 100 / 200-day: health score

MA_ZONE = (-3.0, 5.0)        # "near" = from 3% below to 5% above the average
HEALTH_LEVELS = ((70, "HOLDING", "consolidating on support"), (50, "TESTING", "wait for a bounce close"),
                 (0, "WEAK", "likely to break down"))


def _atr(df: pd.DataFrame, n: int) -> pd.Series:
    pc = df["Close"].shift(1)
    tr = pd.concat([df["High"] - df["Low"], (df["High"] - pc).abs(), (df["Low"] - pc).abs()], axis=1).max(axis=1)
    return tr.rolling(n).mean()


def ma_health_frame(df: pd.DataFrame, spy_close: pd.Series | None) -> pd.DataFrame:
    """Per bar (point-in-time): the nearest of the 50/100/200-day within the zone and a
    0-100 health score of how the stock behaves at it.
      MA slope (15)          the average itself rising over 20 sessions
      Structure (10)         50 > 100 > 200 and close > 200 (10); 50 > 200 (5)
      Holding (15)           closes below the average in the last 10 sessions; no undercut > 4%
      Calm approach (10)     how fast it fell into the average (10-session move): a drift is a
                             test, a slide of more than 6% is a breakdown in progress
      Contraction (15)       10-day ATR vs 50-day ATR: tightening = sellers drying up
      Volume (15)            up-day vs down-day volume over 20 sessions (accumulation)
      Relative strength (10) stock vs SPY over 20 sessions
      Proven support (10)    earlier touches of this average in the past year that led to +5%"""
    c, l, v = df["Close"], df["Low"], df["Volume"] if "Volume" in df else pd.Series(1.0, index=df.index)
    sma = {n: c.rolling(n).mean() for n in (50, 100, 200)}
    out = pd.DataFrame(index=df.index)
    dist = pd.DataFrame({n: (c / sma[n] - 1) * 100 for n in sma})
    inzone = (dist >= MA_ZONE[0]) & (dist <= MA_ZONE[1])
    absd = dist.abs().where(inzone).fillna(np.inf)
    nearest = absd.idxmin(axis=1).where(inzone.any(axis=1))
    out["ma"] = nearest
    atr10, atr50 = _atr(df, 10), _atr(df, 50)
    contraction = atr10 / atr50
    up = (c.diff() > 0)
    upv = (v.where(up, 0)).rolling(20).sum()
    dnv = (v.where(~up, 0)).rolling(20).sum()
    udr = upv / dnv.replace(0, np.nan)
    if spy_close is not None:
        sp = spy_close.reindex(df.index).ffill()
        rel = (c / c.shift(20)) / (sp / sp.shift(20)) - 1
    else:
        rel = pd.Series(np.nan, index=df.index)
    stack = np.where((sma[50] > sma[100]) & (sma[100] > sma[200]) & (c > sma[200]), 10,
                     np.where(sma[50] > sma[200], 5, 0))
    r10 = c / c.shift(10) - 1
    approach = pd.Series(np.select([r10 >= -0.03, r10 >= -0.06], [10, 5], 0), index=df.index).astype(float).where(r10.notna())
    comp = {}
    for n, m in sma.items():
        slope = m / m.shift(20) - 1
        below10 = (c < m).astype(float).rolling(10).sum()
        under = (l / m).rolling(10).min() - 1
        hold = np.select([below10 == 0, below10 <= 2, below10 <= 4], [15, 10, 5], 0)
        hold = np.where(under < -0.04, 0, hold)
        touch = (l <= m * 1.02) & (l >= m * 0.97)
        first = touch & ~touch.shift(1, fill_value=False)
        fwd = c[::-1].rolling(20, min_periods=1).max()[::-1].shift(-1)
        worked = (first & (fwd >= c * 1.05)).astype(float)
        support = worked.shift(20).rolling(230, min_periods=1).sum()
        comp[n] = pd.DataFrame({
            "slope": ((slope + 0.01) / 0.03).clip(0, 1) * 15,
            "structure": pd.Series(stack, index=df.index).astype(float),
            "holding": pd.Series(hold, index=df.index).astype(float),
            "approach": approach, "ret10_pct": r10 * 100,
            "contraction": pd.Series(np.select([contraction <= 0.8, contraction <= 1.0, contraction <= 1.2], [15, 10, 5], 0),
                                     index=df.index).astype(float),
            "volume": pd.Series(np.select([udr >= 1.3, udr >= 1.0, udr >= 0.8], [15, 10, 5], 0), index=df.index).astype(float),
            "rel_strength": pd.Series(np.select([rel >= 0, rel >= -0.03], [10, 5], 0), index=df.index).astype(float).where(rel.notna(), 5.0),
            "support": np.select([support >= 2, support >= 1], [10, 5], 0).astype(float),
            "slope_pct": slope * 100, "below10": below10, "undercut_pct": under * 100, "contraction_x": contraction,
            "updown_vol": udr, "rel20_pct": rel * 100, "support_n": support, "dist_pct": (c / m - 1) * 100, "ma_level": m})
    cols = list(comp[50].columns)
    for col in cols:
        out[col] = np.nan
    for n in (50, 100, 200):
        mask = out["ma"] == n
        for col in cols:
            out.loc[mask, col] = comp[n].loc[mask, col]
    pts = ["slope", "structure", "holding", "approach", "contraction", "volume", "rel_strength", "support"]
    out["health"] = out[pts].sum(axis=1).where(out["ma"].notna())
    out["atr14"] = _atr(df, 14)
    return out


def health_label(score: float, holding_pts: float | None = None) -> tuple[str, str]:
    """Score level; a stock that closed below the average more than twice in 10 sessions
    is not 'holding' it, whatever the other parts say (capped at TESTING)."""
    for lo, name, txt in HEALTH_LEVELS:
        if score >= lo:
            if name == "HOLDING" and holding_pts is not None and holding_pts < 10:
                return HEALTH_LEVELS[1][1], HEALTH_LEVELS[1][2]
            return name, txt
    return "WEAK", "likely to break down"


def health_reasons(row: pd.Series) -> list[str]:
    r = []
    r.append(f"{int(row['ma'])}-day {'rising' if row['slope_pct'] > 0.5 else 'flat' if row['slope_pct'] > -0.5 else 'falling'} "
             f"({row['slope_pct']:+.1f}% in 20 sessions)")
    r.append("held: no close below it in 10 sessions" if row["below10"] == 0 else
             f"{int(row['below10'])} closes below it in 10 sessions" + (f", undercut {row['undercut_pct']:.1f}%" if row["undercut_pct"] < -2 else ""))
    if row["ret10_pct"] == row["ret10_pct"]:
        r10 = row["ret10_pct"]
        r.append("calm drift into the average" if r10 >= -3 else f"slid {r10:.1f}% in 10 sessions into it"
                 + (" (breakdown risk)" if r10 < -6 else ""))
    cx = row["contraction_x"]
    r.append(f"range {'tightening' if cx <= 0.9 else 'normal' if cx <= 1.1 else 'widening'} (ATR 10/50 = {cx:.2f})")
    uv = row["updown_vol"]
    if uv == uv:
        r.append(f"{'accumulation' if uv >= 1.1 else 'balanced' if uv >= 0.9 else 'distribution'} (up/down volume {uv:.2f})")
    if row["rel20_pct"] == row["rel20_pct"]:
        r.append(f"{'stronger' if row['rel20_pct'] >= 0 else 'weaker'} than SPY over 20 sessions ({row['rel20_pct']:+.1f}%)")
    n = int(row["support_n"]) if row["support_n"] == row["support_n"] else 0
    r.append(f"this average held {n}× in the past year" if n else "no proven bounce off this average in the past year")
    return r


def near_ma_list(price_cache: dict, ranking: list[dict], fund: dict, spy_close: pd.Series,
                 cfg: dict = CFG) -> list[dict]:
    """Quality stocks (financially solid, quality score >= 50) near their 50/100/200-day,
    with the health score and a positional plan (stop 1.5 ATR under the average, 5-12%)."""
    out = []
    by = {r["ticker"]: r for r in ranking}
    for t, r in by.items():
        if r.get("q") is None or r["q"] < cfg["q_min"] or t not in fund:
            continue
        if solid_problems(fund[t], cfg):
            continue
        df = price_cache.get(t)
        if df is None or len(df) < 260:
            continue
        h = ma_health_frame(df.iloc[-300:], spy_close)
        row = h.iloc[-1]
        if row["ma"] != row["ma"]:
            continue
        score = float(row["health"])
        lab, txt = health_label(score, float(row["holding"]))
        close = float(df["Close"].iloc[-1])
        ma = float(row["ma_level"])
        stop = ma - 1.5 * float(row["atr14"])
        stop = min(max(stop, close * 0.88), close * 0.95)
        risk = (close - stop) / close
        size = min(cfg["position_usd"], cfg["risk_usd"] / risk) if risk > 0 else 0
        out.append({"ticker": t, "sector": r.get("sector"), "ma": int(row["ma"]), "ma_level": round(ma, 2),
                    "dist_pct": round(float(row["dist_pct"]), 1), "close": round(close, 2), "health": round(score),
                    "label": lab, "label_text": txt, "reasons": health_reasons(row),
                    "parts": {k: float(row[k]) for k in ("slope", "structure", "holding", "approach", "contraction", "volume", "rel_strength", "support")},
                    "q": r.get("q"), "v": r.get("v"), "m": r.get("m"), "composite": r.get("composite"), "rank": r.get("rank"),
                    "stop": round(stop, 2), "risk_pct": round(risk * 100, 1), "size_usd": round(size, 0)})
    out.sort(key=lambda x: -x["health"])
    return out
