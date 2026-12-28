"""End-to-end harness: run daily_scan.main() on synthetic Yahoo data with a fake clock.
Usage: copy the tool to a scratch folder, run build_universe.py there, then: python ../tests/e2e_simulation.py 0
(never in your real repo: it writes reports and data)."""
import sys, os, json, zlib, datetime as _dt
import numpy as np, pandas as pd
sys.path.insert(0, ".")
import daily_scan as ds

OFFSET = int(sys.argv[1]) if len(sys.argv) > 1 else 0
NB = 1260
DATES = pd.bdate_range(end="2026-12-24", periods=NB).tz_localize("America/New_York")
sim_day = (DATES[-1] - pd.offsets.BDay(OFFSET)).to_pydatetime().replace(tzinfo=None)


class FakeDT(_dt.datetime):
    @classmethod
    def utcnow(cls):
        return cls(sim_day.year, sim_day.month, sim_day.day, 22, 0, 0)

    @classmethod
    def now(cls, tz=None):
        return cls(sim_day.year, sim_day.month, sim_day.day, 22, 0, 0, tzinfo=tz)


ds.datetime = FakeDT
ds.YFINANCE_DELAY_SECONDS = 0
ds.RETRY_WAIT_SECONDS = 0
ds.REQUIRE_BACKTEST_PASS = os.environ.get("FORCE_PASS") != "1"

u = json.load(open("eligible_universe.json"))
u["eligible"] = u["eligible"][:200]
json.dump(u, open("eligible_universe.json", "w"))
TICKERS = [e["ticker"] if isinstance(e, dict) else e for e in u["eligible"]]


def ohlc(c, rng, vol=None):
    c = np.asarray(c, float)
    o = np.r_[c[0], c[:-1]] * np.exp(rng.normal(0, 0.003, len(c)))
    h = np.maximum(o, c) * (1 + np.abs(rng.normal(0, 0.008, len(c))))
    l = np.minimum(o, c) * (1 - np.abs(rng.normal(0, 0.008, len(c))))
    v = rng.integers(1_500_000, 6_000_000, len(c)).astype(float) if vol is None else vol
    return pd.DataFrame({"Open": o, "High": h, "Low": l, "Close": c, "Volume": v, "Dividends": 0.0, "Stock Splits": 0.0},
                        index=DATES[-len(c):])


def reclaim_path(rng, which):
    """Uptrend, correction below the rising 200-day SMA (or 50-EMA), then a reclaim ending today."""
    up = 40 * np.exp(np.cumsum(rng.normal(0.0012, 0.009, NB - 40)))
    s = pd.Series(up)
    ref = s.rolling(200).mean().iloc[-1] if which == "200" else s.ewm(span=50, adjust=False).mean().iloc[-1]
    low = ref * (0.95 if which == "200" else 0.97)
    down = np.linspace(up[-1], low, 24)
    base = low * (1 + 0.004 * np.sin(np.arange(8)))
    back = np.linspace(low, ref * 1.03, 8)
    return np.r_[up, down, base, back]


_cache = {}


def base(t):
    if t in _cache:
        return _cache[t]
    seed = zlib.crc32(t.encode())
    r = np.random.default_rng(seed)
    if t in ("SPY", "QQQ", "IWM"):
        drift = np.full(NB, 0.0005); drift[-300:-200] = -0.0015
        df = ohlc(400 * np.exp(np.cumsum(drift + r.normal(0, 0.008, NB))), r, vol=np.full(NB, 8e7))
    elif t == "^VIX":
        df = ohlc(16 + 3 * np.sin(np.arange(NB) / 40) + r.normal(0, 0.5, NB), r)
    elif t in PLANT_200:
        df = ohlc(reclaim_path(r, "200"), r)
    elif t in PLANT_50:
        df = ohlc(reclaim_path(r, "50"), r)
    else:
        c = 60 * np.exp(np.cumsum(r.normal(r.uniform(-0.0003, 0.0010), r.uniform(0.012, 0.025), NB)))
        df = ohlc(c, r)
    _cache[t] = df
    return df


PLANT_200 = set(TICKERS[20:24])
PLANT_50 = set(TICKERS[30:34])


class FakeTicker:
    calendar = {}
    earnings_dates = None
    info = {}

    def __init__(self, t):
        self.t = t

    def history(self, period=None, auto_adjust=False, **kw):
        df = base(self.t)
        return df.iloc[:len(df) - OFFSET] if OFFSET else df


ds.yf.Ticker = FakeTicker
SECTORS = ["Technology", "Healthcare", "Industrials", "Consumer Cyclical", "Financial Services", "Energy", "Communication Services"]
INDUSTRIES = ["Software - Infrastructure", "Semiconductors", "Biotechnology", "Aerospace & Defense", "Banks - Diversified",
              "Oil & Gas E&P", "Internet Retail", "Software - Application"]


def fake_fund(t):
    r = np.random.default_rng(zlib.crc32((t + "f").encode()))
    df = base(t)
    close = float(df["Close"].iloc[-1])
    tpe, fpe = float(r.uniform(12, 40)), float(r.uniform(10, 35))
    return {"ticker": t, "market_cap": float(r.uniform(5e9, 4e11)), "roe": float(r.uniform(0.05, 0.4)),
            "profit_margin": float(r.uniform(0.02, 0.3)), "debt_to_equity": float(r.uniform(10, 180)),
            "free_cashflow": float(r.uniform(-2e8, 8e9)), "trailing_pe": tpe, "forward_pe": fpe,
            "revenue_growth": float(r.uniform(-0.05, 0.4)), "earnings_growth": float(r.uniform(-0.1, 0.5)),
            "trailing_eps": close / tpe, "forward_eps": close / fpe, "eps_history": [],
            "roa": float(r.uniform(0.01, 0.2)), "gross_margin": float(r.uniform(0.2, 0.8)), "operating_margin": float(r.uniform(-0.05, 0.4)),
            "rev_q_yoy": float(r.uniform(-0.1, 0.6)), "rev_q_prev_yoy": float(r.uniform(-0.1, 0.6)),
            "rev_ttm_yoy": float(r.uniform(-0.05, 0.5)), "rev_ttm_basis": "fiscal year", "eps_q_yoy": float(r.uniform(-0.3, 0.9)),
            "total_revenue": 2e10, "ebitda": float(r.uniform(1e9, 6e9)), "enterprise_value": 4.5e10,
            "sector": SECTORS[int(r.integers(0, len(SECTORS)))], "industry": INDUSTRIES[int(r.integers(0, len(INDUSTRIES)))],
            "fetched": sim_day.strftime("%Y-%m-%d")}


ds.fetch_fundamentals = fake_fund
print("planted 200-day reclaims:", sorted(PLANT_200), "50-EMA reclaims:", sorted(PLANT_50))
ds.main()
