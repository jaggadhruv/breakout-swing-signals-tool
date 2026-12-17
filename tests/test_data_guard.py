"""Tests for the last-bar data guard and the expected-session check.
Run from the repo root: python tests/test_data_guard.py ."""
import sys
sys.path.insert(0, sys.argv[1] if len(sys.argv) > 1 else ".")
from datetime import datetime, date
from zoneinfo import ZoneInfo
import numpy as np
import pandas as pd
import daily_scan as ds

FAIL = []


def check(name, cond, info=""):
    print(("PASS " if cond else "FAIL ") + name + (f"  [{info}]" if info and not cond else ""))
    if not cond:
        FAIL.append(name)


NY = ZoneInfo("America/New_York")
hol = ds.nyse_holidays(2026)
check("2026 NYSE holidays", hol == {date(2026, 1, 1), date(2026, 1, 19), date(2026, 2, 16), date(2026, 4, 3), date(2026, 5, 25),
                                    date(2026, 6, 19), date(2026, 7, 3), date(2026, 9, 7), date(2026, 11, 26), date(2026, 12, 25)},
      sorted(hol))
check("2027 Good Friday is Mar 26", date(2027, 3, 26) in ds.nyse_holidays(2027))
E = lambda y, m, d, hh, mm: ds.expected_last_session(datetime(y, m, d, hh, mm, tzinfo=NY))
check("after the close on a weekday: today", E(2026, 12, 16, 17, 0) == date(2026, 12, 16))
check("before the close: previous session", E(2026, 12, 16, 11, 0) == date(2026, 12, 15))
check("pre-market Monday: Friday", E(2026, 12, 14, 6, 0) == date(2026, 12, 11))
check("Saturday: Friday", E(2026, 12, 19, 10, 0) == date(2026, 12, 18))
check("Christmas evening: Dec 24", E(2026, 12, 25, 20, 0) == date(2026, 12, 24))
check("day after Thanksgiving pre-market: the Wednesday", E(2026, 11, 27, 8, 0) == date(2026, 11, 25))


def frame(last_rows, end="2026-12-16"):
    idx = pd.bdate_range(end=end, periods=120, tz=NY)
    c = np.linspace(100, 120, 120)
    df = pd.DataFrame({"Open": c, "High": c * 1.01, "Low": c * 0.99, "Close": c, "Volume": 1e6}, index=idx)
    for k, row in last_rows.items():
        df.loc[idx[k], list(row)] = list(row.values())
    return df


class FakeTicker:
    df = None
    def __init__(self, t): pass
    def history(self, **kw): return FakeTicker.df.copy()


ds.yf.Ticker = FakeTicker
def run(df, now):
    FakeTicker.df = df
    ds._ny_now = lambda: now
    return ds.fetch_prices("X")

after = datetime(2026, 12, 16, 18, 0, tzinfo=NY)
r = run(frame({}), after)
check("clean data: keeps today's finished bar", r.index[-1].date() == date(2026, 12, 16) and r.attrs["repaired_bars"] == 0)
r = run(frame({-1: {"Volume": np.nan}}), after)
check("finished session with missing volume: KEPT, volume filled",
      r.index[-1].date() == date(2026, 12, 16) and r.attrs["volume_filled"] and r["Volume"].iloc[-1] == 1e6 and r.attrs["repaired_bars"] == 0)
r = run(frame({-1: {"Volume": 0}}), after)
check("finished session with zero volume: KEPT, volume filled", r.index[-1].date() == date(2026, 12, 16) and r.attrs["volume_filled"])
r = run(frame({-1: {"Close": np.nan, "Open": np.nan}}), after)
check("finished session with NaN prices: dropped and counted", r.index[-1].date() == date(2026, 12, 15) and r.attrs["repaired_bars"] == 1
      and r.attrs["dropped_dates"] == ["2026-12-16"])
pre = datetime(2026, 12, 16, 7, 0, tzinfo=NY)
r = run(frame({-1: {"Open": np.nan, "High": np.nan, "Low": np.nan, "Close": np.nan, "Volume": np.nan}}), pre)
check("pre-market placeholder for today: dropped, NOT counted as broken",
      r.index[-1].date() == date(2026, 12, 15) and r.attrs["repaired_bars"] == 0 and r.attrs["expected_cut"] == 1, r.attrs)
mid = datetime(2026, 12, 16, 12, 0, tzinfo=NY)
r = run(frame({}), mid)
check("midday bar: dropped (unfinished), not counted", r.index[-1].date() == date(2026, 12, 15) and r.attrs["repaired_bars"] == 0)
fut = frame({}, end="2026-12-18")
fut.loc[fut.index[-2:], ["Open", "High", "Low", "Close", "Volume"]] = np.nan
r = run(fut, after)
check("rows dated after today (dividend placeholders): dropped, not counted",
      r.index[-1].date() == date(2026, 12, 16) and r.attrs["repaired_bars"] == 0, (r.index[-1], r.attrs))

# health: whole run a session behind is now detected
spy_like = {"A": frame({}).iloc[:-1], "B": frame({}).iloc[:-1]}
h = ds.assess_fetch_health(2, spy_like, [], date(2026, 12, 15), date(2026, 12, 16))
check("health flags a report that is one session behind", h["behind"] and h["level"] == "warn" and "one session behind" in h["warn"][0])
h = ds.assess_fetch_health(2, {"A": frame({}), "B": frame({})}, [], date(2026, 12, 16), date(2026, 12, 16))
check("health OK when on the expected session", h["level"] == "ok" and not h["behind"])

print("\nFAILED: " + ", ".join(FAIL) if FAIL else "\nALL PASSED")
sys.exit(1 if FAIL else 0)
