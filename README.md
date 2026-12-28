# Breakout Swing Trading Tool

Standalone US-market breakout scanner. Discovery-focused: surfaces swing trade
candidates from your curated universe of ~300–600 fundamentally-solid stocks.

Two parts, one input, one output:

```
build_universe.py  (quarterly, manual, <1 min)
  Your CSV export from a stock screener → eligible_universe.json

daily_scan.py  (Mon-Fri after US close, ~10 min via GitHub Actions)
  eligible_universe.json → 5 years of daily bars → market switch → tested momentum
  strategy (+ weekly backtest) → Action Plan → reports/YYYY-MM-DD.html
  and the positional strategy → positional.html
```

Reports live in `reports/`. Multi-day streak state lives in `data/report_history.json`.
Both are committed by CI so history is visible in the repo.

Zero paid services. Zero secrets. All data from yfinance (free, no key needed).

## The strategy (Dec 2026 rebuild)

The tool now trades **one tested swing strategy** and has a **separate positional page**.
Everything else is kept as research and never feeds the Action Plan.

**Swing selection (Dec 15, v2: leaders in leading groups in a healthy market)**

1. **Market score 0-100, daily** (`market.py`): trend of SPY / QQQ / IWM (30), breadth of
   your stocks (35: % above 50 / 200-day, net new highs, A/D line, % in full uptrends),
   stress (20: VIX, distribution days), risk appetite (15: XLY/XLP, HYG/IEF, IWM/SPY).
   Levels and scaling factor: ≥ 75 bullish ×1 (4 positions), ≥ 60 constructive ×0.75 (3),
   ≥ 45 neutral ×0.5 (2), ≥ 30 cautious ×0.25 (1), < 30 bearish ×0 (cash).
2. **Sector and industry leadership** (`groups.py`): 11 sector SPDRs and 25 industry /
   theme ETFs (semis, software, cybersecurity, biotech, regional banks, homebuilders,
   uranium, gold miners, ...) plus your own stocks grouped by Yahoo sector and industry,
   each with breadth and its 3 leading stocks.
3. **Swing candidates** (all must pass): price ≥ $10, ≥ $50M a day, cap ≥ $1B; Minervini's
   trend template; relative strength ≥ 70; top 30% of the 52-week range; industry (or
   sector) in the stronger half of groups. Ranked by a swing score: RS 35, group 20,
   growth 20 (your CANSLIM C / A: sales ≥ 25% quarter and TTM, acceleration, EPS), near
   the high 15, tightness 10.
4. **Buy point: breakout from a tight base** (kept): base ≤ 12% deep, close within 5% under
   a pivot near the high, RS ≥ 80; buy-stop-limit above the pivot; stop 3-8%; sell 1/3 at
   +2R, trail the 20-day EMA, time exit after 15 sessions under +1R.
5. **Action Plan**: breakouts in candidates only, capped by the market score, ranked by
   swing score, max 2 per sector / 1 per industry, no earnings within ~3 weeks.

Changes to your Dec 15 spec, and why: the 2M-share minimum is off (dollar volume is the
real liquidity test; the share rule only removes high-priced stocks; set `min_avg_vol`
to restore it); $ volume ≥ $50M instead of $100M (ample for $500 positions, keeps good
mid-caps); sales growth is a score component, not a gate (growth alone has a poor record;
growth plus price leadership is what works).

**Positional page additions**: quality stocks (financially solid, quality ≥ 50) within
−3% / +5% of their 50, 100 or 200-day, with a 0-100 health score from price action
(average rising, structure, holding, calm approach, range contraction, up/down volume,
strength vs SPY, proven support). HOLDING ≥ 70 (and ≤ 2 closes below the average in 10
sessions), TESTING 50-69, WEAK < 50. A backtest on your stocks shows whether HOLDING
names actually did better than WEAK ones.

**The evidence gate** (`backtest.py`): every week the scan replays both setups on your own
stocks over ~4 years of real daily bars, point-in-time, after 0.1% cost per side, with the
same simulator the live log uses. A setup feeds the Action Plan only if it has ≥ 30
trades, ≥ +0.15R per trade, an average at least 2 standard errors above zero ("not luck"),
profit factor ≥ 1.3, beats random entries from the same universe by ≥ 0.1R **and** beats
the luckiest 10% of 20 random runs, and is still positive over the last 12 months. The
50/100-day pullback must also be robust: at least 3 of 4 neighbouring settings positive.
Tested on 9 random-walk universes: 0 of 27 setups passed (before the "not luck" check, 2
did); planted momentum and planted short-term reversal edges still pass. If nothing passes, the Action Plan stays empty: that is the
honest answer. (`REQUIRE_BACKTEST_PASS = False` turns the gate off.)

**Positional: quality + value + momentum, 3-12 months** (`positional.py`, `positional.html`)

Financially solid (cap ≥ $2B, positive FCF, operating margin and EPS, debt/equity ≤ 200%),
then percentile scores for quality (ROE, ROA, margins, FCF margin, low leverage), value
(FCF yield, forward earnings yield, EBITDA/EV, P/E vs own history; within the sector) and
momentum (12-1, 6-1 months). Hold 10 equal positions above their 200-day average; buy only
in the buy zone (≤ 8% above the 50-day) and only while SPY is above its 200-day; −15%
resting stop. Full re-rank in Jan, Apr, Jul, Oct (keep while in the top 25); a monthly
check sells trend breaks and refills. A model portfolio is tracked forward from its first
day against SPY (`data/positional_portfolio.json`; no personal positions).

## Your weekly routine (about 10 minutes, at the weekend)

1. Open the latest report (GitHub Pages). Read the **market switch** first.
2. **Action Plan → My open positions**: do what the Action column says (exit, sell 1/3 at
   +2R, raise the stop to the 20-day EMA level shown, time exit).
3. Place the TAKE orders exactly as shown: **buy-stop-limit ↑** above the pivot, valid a
   week. After a fill: stop good-till-cancelled plus a limit sell for 1/3 at the 2R level.
   Click "I took this" (positions stay in your browser only).
4. Once a month (first weekend of the month) open **positional.html** and do the "What to
   do" list, if there is one. Quarterly re-ranks are in Jan, Apr, Jul, Oct.

## What the report contains

- **Market switch** and **Action Plan** (top): only the tested strategy, sized to $500 /
  $50 risk, max 2 per sector and 1 per industry, no earnings inside ~3 weeks.
- **Momentum swing setups**: today's breakout orders, the daily-check pullback list,
  today's leaders, and the forward record of every live signal.
- **Evidence**: the backtest table per setup (with and without the switch, before and
  during the last 12 months, random entries) and the pass/fail checks.
- **Monthly leaders**: watchlist of the month's strongest stocks.
- **Research** (collapsed): the older sections (breakout setups, retest, bases, early
  reversals) with their scoreboards. Not used for trades.
- **Diagnostics**: universe breadth, random baseline, self-check, funnel.
- **positional.html**: the positional strategy, model portfolio, ranking, evidence, and
  the older positional / fair-value screens for reference.

---

## Quarterly workflow — build your eligible universe

Every ~3 months, refresh your stock list from a free screener. **Full step-by-step: [SCREENING.md](SCREENING.md).**

Quick reference:

1. Screen on **Stockanalysis.com** (free CSV export) or Finviz (better filters, manual copy for free tier)
2. Apply the filter recipe (see SCREENING.md — country, market cap, price, volume, sector, EPS, revenue growth, D/E, ROE)
3. Save the export as `input/manual_universe.csv` (overwrite the previous quarter's file)
4. Commit and push — the next daily scan auto-rebuilds `eligible_universe.json` and runs

Expected result: 300–600 stocks. Takes 5 min end-to-end.

---

## Setup (one-time)

### Local

```bash
git clone <your-fork-url>
cd breakout-swing-tool
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
```

### GitHub Actions

Push to your GitHub repo. Under the **Actions** tab, enable workflows if prompted.

Grant workflow write permission so the daily scan can commit reports back:
**Settings → Actions → General → Workflow permissions → Read and write permissions**.

That's it. **No secrets needed.** The tool doesn't hit any authenticated APIs.

The **Daily Scan** workflow runs Mon–Fri at 22:00 UTC. It won't run until
`eligible_universe.json` exists in the repo (build it locally first).

### First run

```bash
# 1. Screen and export from your chosen tool (see SCREENING.md for the recipe)
# 2. Save the CSV as input/manual_universe.csv (already-provided sample works too)

# 3. (Optional local test) Build and scan locally to verify:
python build_universe.py
python daily_scan.py
open reports/*.html

# 4. Commit and push
git add input/ eligible_universe.json reports/ data/
git commit -m "Initial universe and first scan"
git push
```

From here, GitHub Actions runs the daily scan every weekday at 22:00 UTC.
It auto-rebuilds `eligible_universe.json` from your CSV, runs the scan,
and commits everything back. You just review `reports/YYYY-MM-DD.html`
on weekends.

---

## What each layer does

**Universe (Script 1: build_universe.py)**

Reads your manual CSV export and normalises it. All fundamental screening
happens in your screener before you export — the tool trusts your picks.

**Daily scan (Script 2: daily_scan.py)**

| Layer | Filter | Notes |
|-------|--------|-------|
| 4     | Above 50 & 200 SMA; 200 SMA rising; within 25% of 52-week high | Recomputed daily via yfinance |
| 5     | No -10% gap-down in last 20 sessions; earnings-check disabled by default | Toggle `ENABLE_EARNINGS_CHECK` in `daily_scan.py` |
| Detect | 20 / 55 / 252-week high; horizontal resistance break; VCP break | All require volume ≥ 1.5x 20-day avg |
| Score  | See scoring rubric below | 0–100+, only score ≥ 40 shown in report |
| Stops  | Stop = tighter of (breakout × 0.93) or 20-day swing low; TP1 = 2R; TP2 = 3R | Caps risk at ~7% while respecting a tight base |

---

## Setup scoring rubric

| Component                       | Points                                          |
|---------------------------------|-------------------------------------------------|
| N-week-20 high                  | +10                                             |
| N-week-55 high                  | +20 (in addition to 20 if both trigger)         |
| N-week-252 (52-week) high       | +30 (in addition to 20 and 55)                  |
| Horizontal resistance break     | +25                                             |
| Volatility contraction break    | +25                                             |
| Volume bonus                    | (vol_multiple − 1.5) × 10, capped at 15         |
| Base length bonus               | days_in_consolidation / 5, capped at 10         |
| Piotroski bonus                 | piotroski × 2, capped at 18 (not applied in manual mode — Piotroski isn't computed) |
| Trend context bonus             | +10 if 200 SMA rising AND within 15% of 52W high |
| Multi-day streak bonus          | +5 per consecutive day on report, capped at 15  |

**Multi-day streak** is where the hybrid cadence (daily runs, weekend review) earns
its keep. A stock that appears 3 days in a row is a materially stronger signal than
a one-day flash — genuine breakouts tend to hold, false starts don't.

Without the Piotroski bonus, max realistic score is ~130 instead of ~145. Adjust
`min_show_score` in `daily_scan.py` if you want to see more/fewer candidates.

---

## Market breadth (0–10, weekly + monthly)

Five sub-indicators, each normalised to 0–10, then averaged:

| Sub-indicator                     | Normalisation                          |
|-----------------------------------|----------------------------------------|
| % of eligible above 200 SMA       | Linear: 0% → 0, 100% → 10              |
| % of eligible above 50 SMA        | Linear: 0% → 0, 100% → 10              |
| New 52W highs vs lows             | Ratio-based: 5:1 → 10, 1:1 → 5, 1:5 → 0 |
| SPY 14-day rate of change         | Linear: −5% → 0, 0 → 5, +5% → 10       |
| VIX (inverted)                    | VIX 10 → 10, VIX 40 → 0                |

- **Weekly** = today's snapshot.
- **Monthly** = rolling average of the last 20 trading days' weekly scores.
- **Verdict**: Adverse (<4), Neutral (4–7), Favorable (>7). Shown in the header.

---

## Reading the report

Ranked candidate table columns:

| Column      | Meaning                                                                 |
|-------------|-------------------------------------------------------------------------|
| Ticker      | Symbol                                                                  |
| Score       | 0–100+ composite; higher = stronger setup                               |
| Patterns    | Which breakout patterns triggered today                                 |
| Entry       | Current close (your reference entry)                                    |
| Stop        | Suggested initial stop-loss                                             |
| TP1 / TP2   | Take-profit targets at 2R and 3R                                        |
| R:R         | Reward-to-risk multiple of TP1                                          |
| Piotroski   | 0–9 fundamental quality (— in manual mode)                              |
| Streak      | Days appearing on the report (×N means N consecutive)                   |
| Sector      | From your CSV                                                           |

Below the table:
- Sector distribution across all breakout signals today
- Funnel: eligible → trend-pass → behavioral-pass → signals → shown

---

## Configuration knobs

The tested strategy's rules live in `swing.CFG` (swing) and `positional.CFG` (positional);
the evidence gate in `backtest.GATE`. Changing any of them reruns the backtest on the next
scan. Switches in `daily_scan.py`: `PULLBACK_IN_ACTION_PLAN`, `REQUIRE_BACKTEST_PASS`,
`MAX_PER_INDUSTRY`, `TRADE_SIZE_USD`, `RISK_PER_TRADE_USD`, `ALLOW_FRACTIONAL_SHARES`.

Older research sections use the other top-of-file constants in `daily_scan.py`:

- Trend filter: `TREND_*`
- Behavioral filter: `BEHAVIORAL_*`, `ENABLE_EARNINGS_CHECK`
- Scoring weights: `SCORING` dict
- Stops/targets: `STOP_*`, `TP*_R_MULTIPLE`
- Breadth normalisation: `_normalize_*` functions

---

## Deliberate v1 limitations

- **US only.**
- **No cup-and-handle or flag/pennant detection.** Automated detection false-positive rate is too high without visual review.
- **No Piotroski score in manual mode.** The screener you use before export can filter on similar quality metrics; the scoring bonus is just skipped.
- **Earnings check off by default.** Toggle `ENABLE_EARNINGS_CHECK = True` if you want it — yfinance earnings dates are unreliable and roughly double scan runtime.
- **No intraday.** End-of-day close data only.

---

## Not investment advice

For personal research. All signals require your own judgment. Backtest before
sizing up. The scoring rubric is opinionated and unbacktested — treat the
score as a heuristic ranking, not a probability.

## Accumulation zones page (Dec 28): `accumulation.html`

Stocks in a rising trend that corrected below their **200-day SMA** or **50-day EMA** and
started to rise back above it (`accumulation.py`, `report_accumulation.py`):
- trend still up (200-day rising; for the 50-EMA also close > rising 200-day, 50-EMA >
  200-day), a real correction (>= 8% from the 6-month high, >= 2 closes below the
  average), not broken (undercut <= 12% / 8%), reclaimed within the last week, not more
  than 6% / 5% above it, and turning up (close above a rising 10-day EMA);
- ranked by a 0-100 technical-quality score: long-term uptrend (20), consolidation at the
  average (15), higher lows (10), shakeout (10), reclaim power (10), accumulation volume
  (10), strength vs SPY (10), room to target (10), not extended (5); minus a downtrend
  penalty up to -30 (death cross, lower highs, mostly under the 200-day, and for the
  50-EMA a falling 50-day). Labels: UPTREND PULLBACK / WEAKENING / DOWNTREND BOUNCE
  (downtrend bounces listed separately, never ranked). Financially solid stocks first;
- an order per stock: buy-stop above the latest high, stop under the dip (cap 15% / 10%),
  target the 6-month high (2R if that is under 1R away), size so the stop costs <= $50;
- "approaching from below" alert lists;
- a weekly backtest on your stocks that answers "which average is better": 200-day SMA vs
  50-day EMA vs 50-day SMA vs a FALLING 200-day, against random entries with the same
  risk, plus whether the score ranks well (top vs bottom half).


**Uptrend-first rule (Dec 28 fix).** A reclaim only counts when the stock was in an established uptrend before the
correction: up to the recent high, at least 75% of the previous 120 closes above the 200-day, a run-up at least 10%
above it, at most 3 crossings of the 200-day in 6 months, and the 200-day up at least 2% over 60 sessions (50-EMA:
55%, 4%, 10 crossings). Stocks that ran up long ago and have been weaving around the line for months no longer
appear. Each row has a 6-month mini chart (price, 200-day red, 50-EMA blue) so you can check the shape in a glance.

## Data guard (Dec 17)

Yahoo's last daily row comes in four kinds, and the scan treats them differently:
- dated after today (announced dividend) or today's unfinished session (run before or
  during US hours): dropped quietly, nothing lost;
- a finished session with missing / zero volume: kept, the previous day's volume used for
  that one day and noted ("volume filled");
- a finished session with impossible prices: dropped and counted.
The scan knows which session should be complete (US holidays included). If even SPY lacks
it, the report says "this report is a session behind" and the download is retried once.

## Tests

```bash
python tests/test_accumulation.py .   # 200-day / 50-EMA reclaims, plan, simulator, no edge on martingale prices
python tests/test_data_guard.py .     # last-bar cleaning, holidays, "session behind" detection
python tests/test_rules.py .          # fills, stops, partials, trailing, time exits, costs, switch, positional rules
python tests/test_no_lookahead.py .   # live signals == backtest signals on the same day
python tests/backtest_sanity.py . rw  # random walks: both setups must FAIL the evidence gate
python tests/backtest_sanity.py . mom # planted momentum: the breakout setup should pass
```
