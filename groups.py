"""Sector and industry leadership. Pure functions.

Two views, because each has a blind spot:
* ETFs (sector SPDRs + ~27 industry ETFs): the whole market's money flow, independent of
  your list, down to semiconductors vs software vs cybersecurity.
* Your universe grouped by Yahoo sector and industry: which of YOUR stocks lead, with the
  breadth inside each group (how many members are actually in an uptrend).

Group strength = weighted return 1 month 30% / 3 months 40% / 6 months 30% (industry
momentum: Moskowitz & Grinblatt 1999 show much of a stock's momentum is its industry's).
The point-in-time version feeds the swing filter and the backtest.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

GROUP_ETFS = {
    # sectors
    "XLK": ("Sector", "Technology"), "XLV": ("Sector", "Health Care"), "XLF": ("Sector", "Financials"),
    "XLY": ("Sector", "Consumer Discretionary"), "XLP": ("Sector", "Consumer Staples"), "XLI": ("Sector", "Industrials"),
    "XLE": ("Sector", "Energy"), "XLU": ("Sector", "Utilities"), "XLB": ("Sector", "Materials"),
    "XLRE": ("Sector", "Real Estate"), "XLC": ("Sector", "Communication Services"),
    # industries / themes
    "SMH": ("Technology", "Semiconductors"), "IGV": ("Technology", "Software"), "CIBR": ("Technology", "Cybersecurity"),
    "SKYY": ("Technology", "Cloud computing"), "BOTZ": ("Technology", "Robotics & AI"),
    "XBI": ("Health Care", "Biotech"), "IHI": ("Health Care", "Medical devices"),
    "KRE": ("Financials", "Regional banks"), "KBE": ("Financials", "Banks"), "IAI": ("Financials", "Brokers & exchanges"),
    "KIE": ("Financials", "Insurance"),
    "ITA": ("Industrials", "Aerospace & defense"), "IYT": ("Industrials", "Transports"), "JETS": ("Industrials", "Airlines"),
    "PAVE": ("Industrials", "Infrastructure"),
    "XHB": ("Consumer Discretionary", "Homebuilders"), "XRT": ("Consumer Discretionary", "Retail"),
    "KWEB": ("Communication Services", "China internet"),
    "XOP": ("Energy", "Oil & gas E&P"), "OIH": ("Energy", "Oil services"), "TAN": ("Energy", "Solar"),
    "URA": ("Energy", "Uranium"),
    "GDX": ("Materials", "Gold miners"), "XME": ("Materials", "Metals & mining"), "COPX": ("Materials", "Copper miners"),
}
MARKET_ETFS = ["IWM", "HYG", "IEF"]       # for the market score
MIN_MEMBERS = 3
W = ((21, 0.3), (63, 0.4), (126, 0.3))


def strength(c: pd.Series) -> pd.Series:
    out = 0.0
    for n, w in W:
        out = out + w * (c / c.shift(n) - 1)
    return out


def assign_groups(tickers: list[str], info: dict[str, tuple[str, str]]) -> dict[str, str]:
    """Industry when it has >= 3 of your stocks, else the sector (if >= 3), else none."""
    ind_n, sec_n = {}, {}
    for t in tickers:
        s, i = info.get(t, ("", ""))
        if i:
            ind_n[i] = ind_n.get(i, 0) + 1
        if s:
            sec_n[s] = sec_n.get(s, 0) + 1
    out = {}
    for t in tickers:
        s, i = info.get(t, ("", ""))
        if i and ind_n[i] >= MIN_MEMBERS:
            out[t] = i
        elif s and sec_n.get(s, 0) >= MIN_MEMBERS:
            out[t] = f"{s} (other)"
    return out


def group_rank_series(feats: dict[str, pd.DataFrame], group_of: dict[str, str]) -> pd.DataFrame:
    """dates x tickers: percentile (0-100) of the stock's group strength among all groups
    on that date. NaN for stocks without a group."""
    st = pd.DataFrame({t: strength(f["close"]) for t, f in feats.items() if t in group_of})
    if st.empty:
        return pd.DataFrame()
    groups = sorted(set(group_of[t] for t in st.columns))
    gs = pd.DataFrame({g: st[[t for t in st.columns if group_of[t] == g]].mean(axis=1, skipna=True) for g in groups})
    gp = gs.rank(axis=1, pct=True) * 100
    return pd.DataFrame({t: gp[group_of[t]] for t in st.columns})


def _ret(c: pd.Series, n: int):
    c = c.dropna()
    return None if len(c) <= n else float(c.iloc[-1] / c.iloc[-1 - n] - 1) * 100


def etf_table(etfs: dict[str, pd.DataFrame], spy: pd.DataFrame) -> list[dict]:
    rows = []
    s3 = _ret(spy["Close"], 63)
    for t, (parent, name) in GROUP_ETFS.items():
        df = etfs.get(t)
        if df is None or len(df) < 130:
            continue
        c = df["Close"]
        st = strength(c).iloc[-1]
        rows.append({"ticker": t, "kind": "Sector" if parent == "Sector" else "Industry", "parent": parent, "name": name,
                     "w1": _ret(c, 5), "m1": _ret(c, 21), "m3": _ret(c, 63), "m6": _ret(c, 126),
                     "vs_spy_3m": None if s3 is None or _ret(c, 63) is None else _ret(c, 63) - s3,
                     "above50": bool(c.iloc[-1] > c.rolling(50).mean().iloc[-1]),
                     "above200": bool(len(c) >= 200 and c.iloc[-1] > c.rolling(200).mean().iloc[-1]),
                     "strength": None if st != st else float(st) * 100})
    ok = [r for r in rows if r["strength"] is not None]
    ok.sort(key=lambda r: -r["strength"])
    for kind in ("Sector", "Industry"):              # rank sectors and industries separately
        mine = [r for r in ok if r["kind"] == kind]
        for i, r in enumerate(mine, 1):
            r["rank"] = i
            r["pct"] = round(100 * (len(mine) - i) / max(len(mine) - 1, 1))
    return ok


def universe_groups(records: list[dict], feats: dict[str, pd.DataFrame], info: dict[str, tuple[str, str]],
                    spy: pd.DataFrame, key: str) -> list[dict]:
    """Groups of your liquid stocks by 'sector' or 'industry' (>= 3 members), strongest
    first, with breadth and the top 3 stocks (trend template first, then RS)."""
    by = {}
    for r in records:
        s, i = info.get(r["ticker"], ("", ""))
        g = s if key == "sector" else i
        if g:
            by.setdefault(g, []).append(r)
    s3 = _ret(spy["Close"], 63)
    out = []
    for g, mem in by.items():
        if len(mem) < MIN_MEMBERS:
            continue
        cs = [feats[m["ticker"]]["close"] for m in mem if m["ticker"] in feats]
        st = [float(strength(c).iloc[-1]) for c in cs]
        st = [x for x in st if x == x]
        r = lambda n: [x for x in (_ret(c, n) for c in cs) if x is not None]
        avg = lambda xs: round(sum(xs) / len(xs), 1) if xs else None
        leaders = sorted(mem, key=lambda m: (not m.get("trend_template"), -m["rs_pct"]))[:3]
        out.append({"group": g, "sector": info.get(mem[0]["ticker"], ("", ""))[0], "n": len(mem),
                    "strength": round(sum(st) / len(st) * 100, 1) if st else None,
                    "w1": avg(r(5)), "m1": avg(r(21)), "m3": avg(r(63)), "m6": avg(r(126)),
                    "vs_spy_3m": None if s3 is None or avg(r(63)) is None else round(avg(r(63)) - s3, 1),
                    "pct_above50": round(100 * sum(1 for m in mem if m["above50_pct"] > 0) / len(mem)),
                    "pct_template": round(100 * sum(1 for m in mem if m.get("trend_template")) / len(mem)),
                    "pct_near_high": round(100 * sum(1 for m in mem if (m.get("from_high_pct") or 99) <= 10) / len(mem)),
                    "leaders": [{"ticker": m["ticker"], "rs": m["rs_pct"], "template": bool(m.get("trend_template")),
                                 "breakout": bool(m.get("breakout")), "from_high": m.get("from_high_pct")} for m in leaders]})
    out = [g for g in out if g["strength"] is not None]
    out.sort(key=lambda g: -g["strength"])
    for i, g in enumerate(out, 1):
        g["rank"] = i
        g["pct"] = round(100 * (len(out) - i) / max(len(out) - 1, 1))
    return out
