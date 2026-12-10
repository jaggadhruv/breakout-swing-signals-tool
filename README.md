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

**Swing: momentum leaders in a healthy market** (`swing.py`)

1. **Market switch** on SPY and QQQ. ON (both above their 200-day, SPY above its 50-day,
   50-day above 200-day) → up to 4 positions. CAUTION → 2. OFF (SPY below its 200-day)
   → no new trades.
2. **Leaders only**: top 20% relative strength in your universe (weighted 3/6/9/12-month
   return, ranked point-in-time), within 15% of the 52-week high, above a rising 50 and
   200-day average.
3. **Breakout entry** (weekend orders): a tight base (≤ 12% deep over 15 sessions) right
   under a pivot near the high. Buy-stop-limit above the pivot, valid 5 sessions. Stop
   under the last 7 lows, risk 3%-8% (and at least 1 ATR).
4. **Exits**: sell 1/3 at +2R and move the stop to entry; then every weekend raise the
   stop to 1% under the 20-day EMA. No fixed upper target. Close a trade still under +1R
   after 15 sessions.
5. **RSI(2) pullback** (Connors) in leaders is a second, daily-check setup: buy-limit at
   the close for the next session, exit at the next open after a close above the 5-day
   average or after 7 sessions. It is listed but kept out of the weekend Action Plan
   (`PULLBACK_IN_ACTION_PLAN = False`) because it needs a check after every US close.

**The evidence gate** (`backtest.py`): every week the scan replays both setups on your own
stocks over ~4 years of real daily bars, point-in-time, after 0.1% cost per side, with the
same simulator the live log uses. A setup feeds the Action Plan only if it has ≥ 30
trades, ≥ +0.15R per trade, profit factor ≥ 1.3, beats random entries from the same
universe by ≥ 0.1R **and** beats the luckiest 10% of 20 random runs, and is still positive
over the last 12 months. If nothing passes, the Action Plan stays empty: that is the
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

## Tests

```bash
python tests/test_rules.py .          # fills, stops, partials, trailing, time exits, costs, switch, positional rules
python tests/test_no_lookahead.py .   # live signals == backtest signals on the same day
python tests/backtest_sanity.py . rw  # random walks: both setups must FAIL the evidence gate
python tests/backtest_sanity.py . mom # planted momentum: the breakout setup should pass
```
