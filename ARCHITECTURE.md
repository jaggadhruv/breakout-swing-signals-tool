# Architecture

How the Breakout Swing Tool is put together: what runs, in what order, where state
lives, and where to change things. For setup and day-to-day use see `README.md`;
for the quarterly universe refresh see `SCREENING.md`.

---

## 1. Purpose and design principles

A daily, fully automated screen of a hand-curated US equity universe that surfaces a
small number of high-confluence swing-trade candidates (trend + momentum + volume +
relative strength + sector tailwind), published as a static HTML report.

| Principle | What it means in practice |
|---|---|
| Zero cost | GitHub Actions + GitHub Pages + `yfinance`. No paid APIs, no secrets. |
| Standalone | Independent of the weekly Positional Trading Tool. Shares only the Supertrend parameters (ATR 10 × 2.5) so both read the same signal. |
| Manual universe, automated scan | You curate ~500 tickers quarterly; the machine does everything daily. |
| Curated output | Strict "elite" filter and hard caps keep each daily section to 5–8 names. Everything that passes base gates is still archived. |
| State in git | All persistent state is committed JSON. No database. Daily commits also keep the workflow from being auto-disabled for inactivity. |
| Tunable in one place | Every threshold is a named constant at the top of `daily_scan.py`. |

---

## 2. Repository layout

```
breakout-swing-tool/
├── .github/workflows/daily-scan.yml   CI schedule and steps
├── input/manual_universe.csv          Your quarterly screen export (Ticker + Sector)
├── build_universe.py                  CSV → eligible_universe.json
├── daily_scan.py                      Orchestrator: fetch, filter, score, archive, render
├── patterns.py                        Pure indicator / pattern functions (no I/O)
├── report.py                          Pure HTML rendering (no I/O except write helpers)
├── verify.py                          Independent self-check of every signal (plain-loop EMA/RSI/Supertrend)
├── leaders.py                         Monthly leaders: metrics, gates, ranking, hysteresis, exits (pure)
├── eligible_universe.json             Generated each run from the CSV (committed)
├── data/                              Persistent state (committed by CI)
│   ├── report_history.json            Per-ticker appearance dates (14 d) + breadth history
│   ├── signals_archive.json           Breakout signals, rolling 7 d
│   ├── watchlist_archive.json         Watchlist entries, rolling 7 d
│   ├── supertrend_archive.json        Supertrend-long entries, rolling 7 d
│   ├── recovery_archive.json          Recovery entries, rolling 7 d
│   ├── setups_archive.json            S/R, retest, holding, reversal, MTF RSI, positional; rolling 7 d
│   ├── fundamentals_cache.json        Yahoo fundamentals per ticker, refreshed weekly
│   ├── monthly_leaders.json           This month's leader list (+ exits) and 12 past months
│   ├── trade_log.json                 Every recommendation's plan + tracked outcome, 45 d
│   └── earnings_cache.json            Next earnings date for Action Plan candidates (3-day cache)
├── reports/YYYY-MM-DD.html            One report per run (committed)
├── index.html                         Copy of the latest report (GitHub Pages landing)
├── requirements.txt                   pandas, numpy, requests, yfinance==0.2.65
├── README.md / SCREENING.md / ARCHITECTURE.md
```

**Module boundaries.** `patterns.py` and `report.py` are pure: they take DataFrames or
dicts and return values or HTML strings. All network access, file I/O, gating and
scoring policy live in `daily_scan.py`. Keep it that way: it makes indicators and
rendering testable without network access.

---

## 3. Runtime: the daily workflow

`.github/workflows/daily-scan.yml`, cron `0 22 * * 1-5` (22:00 UTC, Mon–Fri, after the
US close in both EST and EDT), plus manual `workflow_dispatch`. Timeout 30 min.

1. Checkout, set up Python 3.11, `pip install -r requirements.txt`
2. Fail fast if `input/manual_universe.csv` is missing
3. `python build_universe.py` → `eligible_universe.json`
4. `python daily_scan.py` → `reports/<date>.html`, updated `data/*.json`
5. Copy the newest `reports/*.html` to `index.html` (this overwrites the dashboard
   index that `daily_scan.py` also writes; the copy is what Pages serves)
6. Commit `eligible_universe.json reports/ data/ index.html` and push

Required repo settings: Actions → Workflow permissions → Read and write. Pages →
deploy from `main`, folder `/ (root)`.

---

## 4. Universe build (`build_universe.py`)

Reads the CSV with case-insensitive column aliases:

| Field | Accepted headers | Required |
|---|---|---|
| Ticker | `Ticker`, `Symbol` | Yes |
| Sector | `Sector`, `GICS Sector` | Strongly recommended |
| Name | `Name`, `Company`, `Company Name`, `Security Name` | No |

Normalises `BRK.B` → `BRK-B`, de-duplicates, drops malformed tickers, writes
`{"refreshed_at", "eligible": [{ticker, name, sector, piotroski_f_score}]}`.

**Sector matters.** Sector labels are mapped to SPDR ETFs via `SECTOR_TO_ETF` in
`daily_scan.py`. A ticker whose sector is missing or unmappable is never sector-gated
(rank `None` passes every sector check). If fewer than half the universe maps, the
scan logs `WARNING: only X/N tickers have a mappable sector`.

---

## 5. Scan pipeline (`daily_scan.py::main`)

```mermaid
flowchart TD
    U[eligible_universe.json] --> F[Fetch SPY, VIX, 11 sector ETFs<br/>rank sectors by 60d RS vs SPY]
    F --> P1{Pass 1 · per ticker}
    P1 -->|fetch 3y OHLCV<br/>partial-day guard| LQ[Liquidity filter<br/>all sections]
    LQ --> T[Trend filter]
    T --> B[Behavioral filter]
    B --> M[Momentum confluence ≥ 3/4]
    M --> RS1[Raw 12-week RS vs SPY]
    RS1 --> ST{Supertrend long?}
    ST -->|yes| RST[(raw_supertrend)]
    RS1 --> PAT{Breakout pattern fired?}
    PAT -->|yes| RBO[(raw_candidates)]
    PAT -->|no, clean trigger above| RWL[(raw_watchlist)]

    U --> P1B{Pass 1b · recovery<br/>all fetched tickers,<br/>no trend filter}
    P1B --> RREC[(raw_recovery)]
    U --> P1C{Pass 1c · all fetched tickers<br/>RS for everyone +<br/>quality base: above rising 200 SMA}
    P1C --> RSR[(raw S/R · retest · reversal)]

    RBO & RWL & RST & RREC & RSR --> PCT[RS percentiles across full universe]
    PCT --> P2[Pass 2 / 2b / 2c / 2d / 2e<br/>RS gate + sector gate + scoring]
    P2 --> AR[(7-day archives)]
    P2 --> EL[Elite filter + caps]
    AR --> RQ[Recent Quality rankings]
    EL & RQ & BR[Market breadth] --> R[report.render → HTML]
```

### 5.1 Data fetch

`fetch_prices()` pulls 3 years of daily OHLCV per ticker (needed for monthly RSI)
with a 0.3 s delay. **Bad-bar repair:** up to 3 trailing bars with missing,
non-positive or impossible prices (close outside the high-low range) are dropped
(`_bad_bar()`), and the count is stored in `df.attrs["repaired_bars"]`. Yahoo
occasionally returns such a row outside market hours; left in, it makes every
"close vs moving average" test fail and empties the whole report. **Partial-day
guard:** if the last bar's volume is under 30% of the prior 20-day average, the bar is
dropped as an incomplete session (protects manual runs during market hours). Fetched
frames are cached in `price_cache` and reused by Pass 1b, Pass 1c and breadth.

**Data-health check.** Right after Pass 1, `assess_fetch_health()` compares what
was downloaded against the universe, using SPY's latest bar as the reference date.
After breadth is computed, `assess_breadth_plausibility()` checks for internally
contradictory readings. Either can call `abort_unhealthy()`, which logs the reasons
and exits with code 1: the workflow then skips publish and commit, so the previous
report stays live and no state changes.

| Level | Condition | Effect |
|---|---|---|
| Fail | < 80% downloaded; > 40% of tickers behind SPY's latest bar; breadth contradictory (≥ 50 tickers): 0% above both averages, or new highs dominating with < 10% above the 50-day, or new lows dominating with > 90% above it | Stop, publish nothing |
| Warn | 80–95% downloaded; > 10% a session behind; > 10% needed a bar repaired | Publish with amber banner |
| OK | otherwise | Publish; green data line |

Every report shows a data line (downloaded, latest market bar, stale, repaired,
symbols with no data).

**Liquidity levels.** `liquidity_profile()` stores, for every fetched ticker, a tier
(Very high ≥ $100M/day, High ≥ $25M, Adequate ≥ $10M), average shares/day, average
dollar volume and 1% of ADV. Before rendering, these are attached to every displayed
row (including weekly lists) and shown under the ticker.

**Liquidity filter (every section).** Right after fetching, `passes_liquidity()`
requires price ≥ $10, 20-session average volume ≥ 500K shares and average dollar
volume ≥ $10M. Failing tickers go into an `illiquid` set that Pass 1b and Pass 1c
also skip. Breadth still uses them, so breadth reflects the whole universe.

### 5.2 Pass 1: shared pre-filters (breakouts, watchlist, Supertrend)

| Gate | Rule | Constants |
|---|---|---|
| Trend | Close > SMA50 and > SMA200; SMA200 rising over 20 bars; within 25% of 52W high | `TREND_*` |
| Behavioral | No overnight gap-down worse than −10% in last 20 sessions | `BEHAVIORAL_MAX_GAP_DOWN_PCT` |
| Momentum | ≥ 3 of 4: RSI(14) 50–75; ADX(14) ≥ 20; weekly MACD(12,26,9) histogram > 0; 52W range position ≥ 60% | `MOMENTUM_*` |

Survivors get a raw RS value, then branch. **The branches are not exclusive**: a
ticker can land in Supertrend and in either breakouts or watchlist. Multi-section
appearances are intended confluence.

- **Breakout**: `patterns.scan_all_patterns()` fires any of 20/55/252-session high,
  horizontal resistance break, or volatility-contraction break (each with volume
  confirmation).
- **Watchlist**: no pattern fired, and `compute_watchlist_setup()` finds a pending
  trigger above price (20-day high, falling back to 55-day). Tickers already above
  both are skipped.
- **Supertrend**: moved to Pass 1c (see below). It previously ran here, only on
  stocks that had passed the breakout trend + momentum filters, which favoured mature
  trends and let month-old flips through.

### 5.3 Pass 1b: Recovery (separate population)

Recovery candidates have just come out of a correction, so they usually fail the
"within 25% of 52W high" trend rule. Pass 1b therefore re-scans **every fetched
ticker**, skipping the trend filter:

1. Behavioral filter
2. `patterns.golden_cross_recovery()`: a **genuine** 20/200 EMA cross from below in the
   last 15 sessions (`ema_cross_up` with `CROSS_RULES["recovery"]`: ≥ 15 sessions and
   ≥ 1% below before the cross), gap ≤ 10%, 20 EMA higher than 5 bars ago. Before the
   Dec 2026 audit this only asked whether the 20 EMA was ≤ the 200 EMA on any bar of a
   30-bar window, so a one-day touch counted as a crossover.
3. Close above both EMAs and daily RSI ≥ 50. (The original 3-of-4 momentum gate
   is kept behind `RECOVERY_STRICT_MOMENTUM = True`; it was dropped by default
   because weekly MACD and 52-week range position lag a fresh cross.)

### 5.3b Pass 1c: full-universe RS and the S/R, retest and reversal setups

Pass 1c first computes raw 12-week RS for **every** fetched ticker, so percentiles
rank against the whole universe. (Before this, only trend-filter survivors were
ranked, which made "RS ≥ 75" mean the top quarter of the strongest quarter.)

It then applies a shared **quality base** (behavioral filter, close above a 200 SMA
that is higher than 20 sessions ago) and collects three setup types:

- **Support / resistance**: `patterns.nearest_support_resistance()` clusters swing
  highs and lows (5 bars each side, last 120 sessions, 1.5% clustering, ≥ 2 touches)
  and keeps tickers within 3% of the nearest level above or below.
- **Recent breakout**: `patterns.recent_breakout_status()` finds a close above the
  prior 55-session high on ≥ 1.5× volume 1–20 sessions ago, then classifies it as
  `retest` (pulled back ≥ 3%, recent low within 2% of the level, still holding) or
  `holding`. Breakouts closing > 3% back below the level are dropped as failed.
- **Reversal swing**: `patterns.reversal_swing_setup()` requires a 5–25% pullback
  from the 20-day high, RSI(14) ≤ 40 within 5 sessions, and a bullish engulfing,
  outside-reversal or hammer candle today.
- **Supertrend fresh flip**: `patterns.supertrend_state()` (ATR 10 × 2.5; a direct
  port of TradingView's `ta.supertrend`, verified against an independent Pine port on
  6,400 checkpoints: identical direction and flip age, line within 0.06%) now also
  returns `flip_date` and `prior_run_bars`. A quality-base ticker enters the
  Supertrend pool only if long, flipped within `SUPERTREND_MAX_FLIP_AGE_DAYS` (5), and
  the short phase before the flip lasted ≥ `SUPERTREND_MIN_PRIOR_BARS` (3); shorter
  prior phases are whipsaws inside an existing uptrend and are ignored. Counts of
  fresh / whipsaw / older trends are logged and shown in the funnel. Because the pool
  is fresh-only, the archive, trade log, weekly list and Action Plan never see old
  trends. Weekly-list names are re-validated daily by `supertrend_still_valid()`
  (still long, same flip, ≤ `SUPERTREND_STALE_AGE_DAYS` = 10) via the `still_valid`
  hook of `finalize_quality_list()`.
- **Early reversal** (`patterns.early_reversal_scan()`, a long-side, daily-candle port
  of the "Reversal Wave Toolkit" Pine script). Runs on every liquid ticker *before* the
  200-SMA quality base (reversal candidates are usually below their short-term
  averages), behind the behavioral filter (`REV_REQUIRE_BEHAVIORAL`). It replays the
  last 40 closed bars: a **warning** is a new 10-day low below the 20 EMA − 2 × ATR14
  band with ≥ `REV_MIN_CLUES` (3) of 5 clues (RSI ≤ 30 in 3 bars, ≥ 40% lower wick,
  close back inside the band, bullish RSI divergence, volume ≥ 1.5× average); a
  **BUY** is a close above the warning high within `REV_CONFIRM_BARS` (5); a close
  below the warning low fails it, a newer warning replaces it. SL = lowest low since
  the warning − 0.1 ATR (minimum 0.5 ATR risk; skipped above 3 ATR); TP1 2R, TP2 3R.
  ATR and RSI use Pine's RMA seeding. `higher_tf_trend()` evaluates the script's ALMA
  wave trend (ALMA 21/0.85/6 with a 1.8 × ATR14 trail, `wave_trend_direction()`) on
  the last completed weekly and monthly bars. Kept if a BUY confirmed within
  `REV_MAX_CONFIRM_AGE` (2) sessions and not stopped, or a warning is still live.
- **Multi-timeframe RSI**: `patterns.mtf_rsi_bounce()` requires monthly and weekly
  RSI(14) ≥ 60 and a daily RSI cross from below 50 within 3 sessions, with cross-day
  volume ≥ 1.0× average. Checked after the behavioral filter, before the 200 SMA
  quality base.

**EMA crossovers** (detected with `patterns.ema_cross_up()`; the cross bar's close
is the signal price, and levels use only data up to the cross bar):

- **20/50 EMA, uptrend only**: any liquid ticker whose 20 EMA made a genuine cross above
  its 50 EMA (≥ 5 sessions and ≥ 0.5% below it first) in the last 5 sessions, with close
  above both EMAs and the 20 EMA rising, *and* that is in an uptrend (`uptrend_state()`: close above the
  200 SMA, 200 SMA rising over 20 sessions, 50 EMA above the 200 EMA; switch off with
  `EMA2050_REQUIRE_UPTREND`). Detected before every other Pass 1c check; crosses that
  fail the trend test are counted in the funnel.
  `plan_ema2050_trade()`: stop = 10-day swing low − 1%, never more than 2.5 × ATR
  below entry; TP1 2R, TP2 3R; exit on a daily close below the 50 EMA. Ranked
  freshest first.
- **20/200 EMA golden cross (positional)**: cross in the last 10 sessions, close
  above both EMAs, 20 EMA rising, RSI > 50, behavioral filter, then (Pass 2g) RS ≥ 40
  and `fundamental_quality_value()`, i.e. the Positional quality and fair-value gates
  without its extension gates. Golden-cross tickers are fetched first in the
  fundamentals refresh. `plan_golden_cross_trade()`: stop = higher of (200 EMA at the
  cross − 3%) and (20-day low − 1%); TP1 2R; TP2 = larger of 3R and the prior 52-week
  high; exit on a weekly close below the 200 EMA.

**Trade plans and the trade log (every section).** After the elite filter,
`plan_trade()` gives every displayed recommendation an order type, entry, SL, TP1 and
TP2 (sections with their own levels keep them; watchlist and near-resistance become
pending buy-stops, holding-above a pending buy-limit; see the Methodology table).
`update_trade_log()` first re-evaluates every existing trade against today's bar (so
an order that filled today counts as live), then records new signals in
`trade_log.json` (key: strategy, ticker, signal date). Per strategy + ticker: a filled
trade (Open / TP1 hit) blocks new signals; an **unfilled pending order is cancelled
and replaced** when today's plan differs (newer trigger, or a confirmed BUY), and kept
if identical. Trades are kept 45 days, and every run re-evaluates all trades with
`patterns.evaluate_trade_outcome()`: pending orders fill when price reaches the entry
or expire after 10 sessions; after the fill, stop before TP1 = Stopped (stop checked
first on a bar touching both), TP1 = TP1 hit (half banked, runner continues), TP2 =
TP2 hit. `result_pct` is the plan's outcome. `trade_scoreboard()` aggregates per block
(`CATEGORY_STRATEGIES`) and per strategy. Each displayed and weekly-list row carries
its latest trade (`r["trade"]`) for the status chip. The older crossover-only log is
migrated automatically on first load. Crossover signals already Stopped are removed
from today's lists.

**Fake breakouts.** `recent_breakout_status()` now returns `failed` / `failing`
statuses instead of dropping them, plus `fake_flags` (weak breakout close, marginal
volume, no follow-through, heavy selling since, back below level) and
`resistance_touches` (swing highs at the level before the break).
`todays_breakout_risk()` flags same-day breakouts (weak close, marginal volume,
extended > 5%, gap-and-fade); an Adverse regime adds a flag after breadth is known.
Retest and holding rows lose 5 points per flag.

**Positional candidates.** Every quality-base member is also recorded with its
extension metrics (% above 200 SMA and 50 SMA, daily and weekly RSI). After Pass 1c,
`refresh_fundamentals()` fetches missing or stale entries (> 7 days; failed lookups
retry after 3 days) via `yf.Ticker(t).info`, at most 120 per run, into
`fundamentals_cache.json`. Pass 2f runs `evaluate_positional()`: hard gates for
financial quality (ROE ≥ 10%, positive margin and FCF, D/E ≤ 2×), fair valuation
(PEG ≤ 2, or forward P/E ≤ 30 without PEG) and not overextended (0–15% above the 200
SMA, ≤ 8% above the 50 SMA, RSI ≤ 65, weekly RSI ≤ 70), then scores quality (≤ 50),
valuation (≤ 30), extension (≤ 20), RS ÷ 5 and sector.

**Early reversals (Pass 2h).** Candidates need fundamentals (fetched first in the
refresh queue) that pass `financially_solid()`: ROE ≥ 10%, net margin > 0, FCF > 0 and
D/E ≤ 2× where reported (no valuation test), plus ≥ `REV_MIN_HTF_AGREE` (1) of the
weekly/monthly trends up. Score (`compute_early_reversal_score`, max ~120): 12 per
clue, weekly up +12, monthly up +8, quality ÷ 2, confirmation freshness 15/10/5, stop
≤ 1.5 ATR +5. Plans: confirmed → market at the confirmation close; warning → buy-stop
at the warning high with `expiry_sessions` = bars left in its 5-bar window (per-plan
expiry is honoured by the trade log, quality lists and Action Plan "valid until").
Archived in `setups_archive.json` as `early_reversal` (bar 65); block `earlyrev`.

**Fair value & golden cross 50/200 (Pass 2i).** *Dec 2026 audit:* own history is used only
when annual EPS stayed positive within 2× (`VAL_MAX_EPS_SWING`); forward P/E is compared
with it only when forward EPS ÷ trailing GAAP EPS is within `VAL_EPS_STEP_RANGE`
(0.85–1.40), otherwise trailing P/E vs history at half weight; fair price uses EPS on the
same basis and is capped at +40%. This fixed "350% to fair" readings for companies whose
adjusted forward EPS is several times their GAAP EPS (WDAY, CRM, ADSK). Original design: Candidates are collected in Pass 1c
after the behavioral filter: either the fair-value trend context holds (close ≥ 95% of
the 200 SMA when `VAL_REQUIRE_TREND`, ≤ 25% above it, RSI ≤ 70) or
`patterns.ema_cross_up(prices, 50, 200, 10)` finds a fresh 50/200 EMA cross with price
above both EMAs and the 50 EMA rising. `evaluate_value()` then applies the
fundamentals gate (`financially_solid()` + revenue growth ≥ 0 + forward P/E in (0, 60])
and values the stock against its **own** history: `historical_pe()` takes the close at
each fiscal year end ÷ that year's diluted EPS (from `fetch_eps_history()`, Yahoo's
annual income statement) inside the 3-year price window, adds today's trailing P/E,
drops artefacts (P/E > 150, or > 4× / < 0.25× today's) and returns the median of ≥ 3
points. Ratio = forward P/E ÷ that median; **fair = ratio ≤ `VAL_FAIR_MAX_RATIO` (1.00)**
(forward P/E already runs below trailing for growing companies, so the bar is not set
higher); without history, fair = forward P/E ≤ 20. Value score (0–100) gives forward P/E
55 points (vs history 30, level 15, vs trailing 10); quality ÷ 2, PEG, FCF yield,
revenue growth ≥ 10% and above-200-SMA make up 45. Each row gets `value_type` =
"Fair value", "Golden cross 50/200" or "Both"; crosses add freshness (20/12/6) and
"Both" +10; crosses valued > 1.5× history are skipped. Strategy keys: `fair_value`
(market entry at the close, SL = max(20-day low − 2%, close − 3 ATR) with 1.5 ATR–15%
of risk, TP2 = fair price capped at +40%) and `golden_cross_50` (cross-day close entry
via `plan_golden_cross_trade()`, TP2 = max(3R, 52-week high, capped fair price));
"Both" rows are logged as `golden_cross_50`. Archived in `setups_archive.json` with
`value_type` (bars 60 / 70); block `value`. Cache entries written before EPS history
existed are treated as stale once, so the section fills over the first 2–3 runs.

**High-probability retest** = retest + bounce today + resistance_touches ≥ 2 +
zero fake flags. It gets +15 score and a gold ★ row, both in its own subsection and
in Near Support when the support level matches the broken resistance.

### 5.3c Signal quality rules and the independent self-check (Dec 2026 audit)

The audit compared a live report (2026-12-02) against the code and found shared faults;
these rules now apply to every section:

- **Genuine crosses only.** `patterns.ema_cross_up(prices, fast, slow, max_age,
  min_below_bars, min_depth_pct, stats)` rejects a cross unless the fast EMA spent a real
  phase under the slow EMA first (`CROSS_RULES`: 20/50 5 sessions / 0.5%; 20/200 and
  Recovery 15 / 1%; 50/200 20 / 1%). Rejected whipsaws are counted per section. The
  old rule (one bar at or below) flagged EMAs that had been above for months as fresh
  crosses. Rows carry `below_bars` / `below_depth_pct`, and compact labels show the
  cross date (`20/200 × 11-24`) so it can be checked on a chart.
- **Completed sessions only.** `_session_unfinished()` drops a bar dated today (New
  York) until 16:20 ET. The volume heuristic alone kept midday bars for many tickers
  during a manual run at 17:19 UTC.
- **Stop hygiene** in `plan_trade().mk()`: stop ≥ `MIN_STOP_ATR` (1) × ATR(14) below entry,
  targets re-based to ≥ 2R / 3R. Plans with a stop > `MAX_RISK_PCT` (10%) or, for
  `POSITIONAL_TYPES`, > `MAX_RISK_PCT_POS` (12%) are removed by the self-check.
- **Near support needs confirmation**: buy-stop above today's high (valid
  `SUPPORT_CONFIRM_EXPIRY` = 3 sessions) unless today closed above yesterday's high.
- **Like-for-like valuation** (`evaluate_value`): see the fair-value paragraph.
- **Breadth highs/lows**: counted over 10 sessions, 5 pseudo-counts each side.

**Self-check (`verify.py`).** After every gated signal is planned, `verify_signal()`
re-tests it with separately written plain-loop implementations (`ema_loop` = Pine
ta.ema, `rsi_loop` = ta.rsi, `supertrend_loop` = ta.supertrend) and basic plan rules
(levels ordered, stop within cap, price above stop). Failures are removed in place from
every today list and gated list (so they never reach the trade log, archives, weekly
lists or Action Plan) and shown in Diagnostics with the reason. Weekly lists are
re-checked daily by `weekly_entry_problem()` (stop cap; cross setups re-verified on
their recorded `cross_date`; pre-audit cross entries without a date are dropped).
Verified offline: plain-loop EMA equals pandas EMA exactly, RSI agrees to < 0.0001,
Supertrend direction and flip date agree on 300/300 random paths.

### 5.3d Monthly leaders (leaders.py + run_monthly_leaders)

A shortlist of the strongest stocks for the month, shown right under the Action Plan.

- **Measure** (before fundamentals): `leaders.leader_metrics()` for every liquid ticker:
  3/6/9/12-month returns, weighted momentum (0.4·3m + 0.2·6m + 0.2·9m + 0.2·12m),
  6-month return ÷ volatility, R² of the 6-month log-price trend, 50-day up/down volume,
  distance from the 52-week high and 50 SMA, 3-month drawdown, and the stage-2 trend
  template. The top `LEADERS_PREWARM` (40) template passers are added to the
  fundamentals queue every day, so their data is cached before a selection.
- **Gates** (`rank_leaders`): template; 3m and 6m return above SPY; RS rating ≥ 70;
  drawdown from the 3-month high ≤ 25%; not unprofitable and revenue not shrinking > 5%
  (unknown fundamentals are scored neutral, not excluded).
- **Score** 0–100: RS 30, risk-adjusted momentum 20, smoothness 15, accumulation 10,
  fundamentals 15, near-high 10; −6 if > 25% above the 50 SMA, −6 if +30% in a month.
- **Schedule** (`run_monthly_leaders`): select when the latest completed session is in a
  new month AND on/after `next_rebalance` (first session of the next month that is ≥ 10
  sessions after the selection), or when no list exists. Skipped or failed runs just
  move the selection to the next healthy run; reruns on one day never reselect.
- **Size** by regime at selection: 8 / 6 / 4 (Favorable / Neutral / Adverse).
  **Hysteresis**: members ranked ≤ `LEADERS_HOLD_RANK` (20) keep their place. Max 2 per
  known sector.
- **Mid-month**: removal only, never replacement. In priority order: a gap down of ≥ 8%,
  a close > 12% below the high since selection, two closes below the 50 SMA.
- **Daily entry state** (`entry_state`): Breaking out (close above the 20-day high on
  ≥ 1.3× volume) or Bounce off 20 EMA (touched it in 3 sessions, closed up above it,
  EMA rising) = market entry; Below 20 EMA = buy-stop above today's high (3 sessions).
  These go to `today_lists["leader"]` (Action Plan, trade log, self-check). Near/Holding/
  Extended get a buy-limit at the 20 EMA (5 sessions) shown in the panel only. Stop =
  max(50 SMA − 1%, entry − 2.5 ATR) via `plan_trade`'s stop hygiene; prior 0.85.
  Other sections' ideas on a current leader get +8 conviction in the Action Plan.
- **Scoreboard**: equal-weight list return vs SPY since selection (removed members frozen
  at their exit close), 12 past months, and the "leader" trade-log scoreboard.

### 5.3e Bases at support and VCP forming (Pass 1c collection, Pass 2j scoring)

Pattern detectors in `patterns.py`, all built on `zigzag(prices, start, threshold_pct)`
(swing points confirmed by a reversal of max(4%, 2 ATR); 3% / 1.5 ATR for VCPs; the last
point is provisional):

- `double_bottom()`: two consecutive zigzag lows 15–50 sessions apart, within 3%; neckline
  = highest high between them, ≥ 8% above the lows; ≥ 10% decline into the first low; no
  close > 3% below the lows since. Stage: "At 2nd low", "Neckline buy-stop" or "Confirmed"
  (first close above the neckline ≤ 5 sessions ago, ≤ 5% above it). Target = measured move.
- `consolidation_at_support()`: longest 15–40 session window with range ≤ 12%, floor
  visited ≥ 2× (separate visits within 1.5%), 10-day volume ≤ 90% of the 50 sessions
  before the base, close in the lower 40% of the range.
- `vcp_forming()`: base from the highest high of the last 65 sessions (≥ 20 ago); ≥ 2
  contractions each ≤ 85% of the previous, first ≤ 35%, last ≤ 10%; rising lows; pivot
  within 8% of the base high; close within 6% below the pivot; volume drying up.

Collected in Pass 1c after the behavioral filter (needs a rising 200 SMA; consolidations
need close > 200 SMA; a double bottom's 2nd low ≥ 90% of the 200 SMA; VCPs need close >
50 SMA > 200 SMA and the pivot within 25% of the 52-week high). Support confluence: a 3+
touch `sr_levels` level or the 50/200 SMA within 2%. Pass 2j applies RS gates
(`BASE_RS_MIN` 40, `VCP_RS_MIN` 70) and sector gates, scores (formulas in the report's
methodology) and curates (bases ≥ 50 shown, top 10; VCP ≥ 55, top 8).

Strategies: `base_support` (block `bases`) and `vcp` (inside block `watch`, beside the
watchlist and near-resistance lists). Plans: at support / 2nd low = buy-stop above today's
high (3 sessions) unless today closed above yesterday's high; neckline = buy-stop 0.5% above
it (10 sessions), SL under the 2nd low; confirmed = close, SL 3% under the neckline; VCP =
buy-stop 0.2% above the pivot (10 sessions), SL 1% under the last contraction low. The
self-check (`verify.check_double_bottom / check_consolidation / check_vcp`) re-reads the
stated dates and levels from the bars. Archived in `setups_archive.json` (with `pattern`
and `stage`) for the weekly lists. Tested on hand-built charts (each stage detected; a
downtrend and 300 random walks give no consolidations or VCPs and 5% double bottoms before
the trend/RS gates) and in a full simulated run.

### 5.3f Swing structure and weekly execution (Dec 2026 review)

Section switches (top of daily_scan.py):
- `SWING_DISABLED` = ema2050, supertrend, recovery, support, reversal, mtf_rsi. Detection
  still runs (cheap) but the lists are dropped from `today_lists` / `all_lists` before
  planning, so they get no plans, trade-log rows, self-check, weekly lists in the Action
  Plan, or report blocks (`hidden_blocks` passed to `report.render`). Remove a key to
  re-enable a section.
- `POSITIONAL_AREA` = positional, golden_cross, fair_value, golden_cross_50: planned,
  logged and shown (bottom area `#positional-area`, `positional_blocks`), but skipped by
  `build_action_plan` together with the disabled sections and the baseline.
- The "breakout" category is rendered inside "watch" (Breakout setups); CATEGORY_STRATEGIES
  "watch" includes "breakout" so the block's scoreboard covers it.
- The MTF RSI idea lives on as `leaders.rsi_reset()` (weekly and monthly RSI > 60, daily
  RSI back above 50 within 3 sessions), a green trigger in `leaders.entry_state()`.

Orders (`plan_trade` wraps `_plan_trade_raw`):
- "market" becomes "buy_limit" at the signal close, `expiry_sessions` =
  `WEEKLY_ORDER_SESSIONS` (5); other orders get at least 5 sessions.
- buy-stops of `STOP_LIMIT_STRATEGIES` (watchlist, resistance, vcp) get `limit` =
  entry × (1 + `STOP_LIMIT_PCT` 1.5%).
- `mk()` enforces stop ≥ `MIN_RISK_PCT` (4%) below entry (TP1 2R ≥ 8%) besides ≥ 1 ATR;
  the self-check still drops stops > 10% (12% positional).

Outcome replay (`patterns.evaluate_trade_outcome(..., limit, time_stop)`): a buy-stop with
a limit does not fill on a bar that opens above the limit; after TP1 the stop on the rest
moves to entry (a later touch closes it as "TP1 hit", result = half TP1); TP2 = half TP1 +
half TP2; no TP1 within `TIME_STOP_SESSIONS` (15) → "Time exit" at that close. Rows carry
`closed`; closed rows no longer block a new signal for the same strategy and ticker. The
browser position panel gives the same time-exit advice.

Action Plan: earnings inside `EARNINGS_LOOKAHEAD_DAYS` (21; a duplicate constant that set it
to 10 was renamed `LAYER5_EARNINGS_DAYS`) benches an idea; at most `MAX_COUNTER_TREND` (1)
early-reversal idea is TAKE-eligible; the track-record bonus uses closed-trade average R
versus the baseline, after `TRACK_MIN_CLOSED` (30) closed trades.

Measurement: `TRADE_LOG_VERSION` 2; a log without it is copied to
`data/trade_log_pre_audit.json` once and scoring restarts. `trade_scoreboard` adds Time
exit counts, `closed` and `avg_r`. Baseline: `BASELINE_PER_DAY` (5) liquid tickers chosen
with `random.Random(today_str)`, planned with a 2-ATR stop under the same order and exit
rules, logged as strategy "baseline" (Diagnostics only, never in the Action Plan).

Near-resistance rows now need tightness: 10-day range ≤ 8% or ATR(14) ≤ 85% of its value
20 sessions ago (`resistance_not_tight` in the funnel).

### 5.4 Confluence gates and scoring (Pass 2, 2b, 2c, 2d, 2e)

RS percentiles are computed once, across the full universe (see Pass 1c).

| Pipeline | RS gate | Sector gate | Score function | Max ≈ |
|---|---|---|---|---|
| Breakouts | ≥ 75 | rank ≤ 6 | `compute_score` | 180 |
| Watchlist | ≥ 75 | rank ≤ 6 | `compute_watchlist_score` | 112 |
| Supertrend | ≥ 75 | rank ≤ 6 | `compute_supertrend_score` | 122 |
| Recovery | ≥ 60 | rank ≤ 7 | `compute_recovery_score` | 142 |
| Near support | ≥ 60 | rank ≤ 6 | `compute_support_score` | 122 |
| Near resistance | ≥ 70 | rank ≤ 6 | `compute_resistance_score` | 142 |
| Break & retest / holding | ≥ 70 | rank ≤ 6 | `compute_retest_score` | 132 |
| Reversal swing | ≥ 55 | rank ≤ 7 | `compute_reversal_score` | 147 |
| Fake / failed breakouts | ≥ 60 | none | most recent first | — |
| MTF RSI momentum | ≥ 60 | rank ≤ 7 | `compute_mtf_rsi_score` | 147 |
| Positional | ≥ 40 | none | `evaluate_positional` + RS ÷ 5 + sector | 132 |
| Golden cross | ≥ 40 | none | quality + valuation + freshness (6–20) + RS ÷ 5 + sector | 132 |
| EMA 20/50 cross | uptrend (above rising 200 SMA, 50 EMA > 200 EMA) | none | 100 − 15 × cross age − gap (freshest first) | 100 |

Score components (see docstrings and the report's Methodology section for detail):

- **Breakout**: pattern base (10–30), volume bonus (≤ 15), base length (≤ 10), trend
  context (+10), streak (+5/day, ≤ 15), RS ≥ 90 (+10), sector top 3 (+5), 4/4
  momentum (+5). Piotroski component is unused in manual-CSV mode.
- **Watchlist**: RS ÷ 2, momentum × 5, sector strength (≤ 12), accumulation days × 2
  (≤ 20), top-quartile 52W position (+10).
- **Supertrend**: flip recency (30/25/15/5 by age band), RS ÷ 2, momentum × 5, sector
  (≤ 12), accumulation days (≤ 10).
- **Recovery**: crossover freshness (30/25/15/5), EMA closeness (20/15/10/5), RS ÷ 2,
  momentum × 5, sector (≤ 12), accumulation days (≤ 10).

**Levels.** Breakouts: stop = tighter of breakout × 0.93 or 20-day swing low; TP1 = 2R,
TP2 = 3R. Watchlist: same math from the pending trigger. Supertrend: the trailing
Supertrend line is the stop. Recovery: reference EMAs only (no computed levels).

### 5.5 Market regime

`compute_market_breadth()` averages five 0–10 sub-scores into a weekly score: % above
200 SMA, % above 50 SMA, new 52W highs vs lows, SPY 14-day ROC, VIX (inverted). The
monthly score is the mean of the last 20 stored weekly scores (`_breadth` key in
`report_history.json`). Weekly score < 4.0 (Adverse) raises the breakout display bar
from 40 to 75. The report colour-codes each sub-score (green ≥ 7, amber 4–7, red < 4)
with a one-line interpretation.

### 5.6 Display curation

Applied only to the four "Today's" sections. Archives are unaffected.

| Section | Criteria | Cap |
|---|---|---|
| Breakouts | score ≥ regime bar, RS ≥ 85, momentum 4/4, sector ≤ 4 | 5 |
| Watchlist | score ≥ 60, RS ≥ 85, momentum 4/4, sector ≤ 4, accumulation days ≥ 5 | 8 |
| Supertrend | score ≥ 60, RS ≥ 80, momentum ≥ 3/4, sector ≤ 4, **flip ≤ 5 sessions, no whipsaw** | 6 |
| Recovery | score ≥ 55 (gates already looser upstream) | 6 |
| Near Support / Near Resistance | score ≥ 60 | 10 each |
| Break & Retest / Holding Above | score ≥ 60 | 8 each |
| Reversal Swing | score ≥ 55 | 6 |
| ★ High-Probability Retests | subset of Break & Retest rows | (within 8) |
| Fake / Failed Breakouts | RS ≥ 60 | 8 |
| Multi-Timeframe RSI Momentum | score ≥ 60 | 8 |
| Positional | score ≥ 70 | 8 |
| Golden cross (inside Positional block) | score ≥ 60, not already stopped | 8 |
| EMA 20/50 cross | not already stopped | 25 (dashboard shows top 10) |

The S/R, retest, holding, reversal, MTF RSI and positional rows are archived in
`setups_archive.json` (all gated rows, not only displayed ones) and ranked by
`compute_recent_setups()` into each panel's weekly quality list.

"Sector ≤ 4" passes when sector rank is unknown (`sector_rank_ok()`).

---

## 6. Persistent state

| File | Written by | Retention | Used for |
|---|---|---|---|
| `report_history.json` | `update_history()` | 14 d | `days_on_report` streak bonus; `_breadth` monthly score |
| `signals_archive.json` | `update_signals_archive()` | 7 d | Recent Quality Breakouts |
| `watchlist_archive.json` | `update_watchlist_archive()` | 7 d | Recent Quality Watchlist |
| `supertrend_archive.json` | `update_supertrend_archive()` | 7 d | Recent Quality Supertrend |
| `recovery_archive.json` | `update_recovery_archive()` | 7 d | Recent Quality Recovery |
| `setups_archive.json` | `update_setups_archive()` | 7 d | Weekly lists for S/R, retest/holding, pullback, positional |
| `fundamentals_cache.json` | `refresh_fundamentals()` | refreshed per ticker every 7 d | Positional, golden cross, early reversal, fair value (incl. `eps_history`) |
| `trade_log.json` | `update_trade_log()` | 45 d (by signal date) | Plans, outcomes, scoreboards and signal logs for every block |

Each archive update drops entries older than `ARCHIVE_RETENTION_DAYS` and replaces any
same-day entries, so re-running a scan on the same date is idempotent. Missing files
are created on first run.

**Weekly quality lists (live).** All plans are computed for every gated row (not only
displayed ones) and stored in each archive entry, together with `shown` (was it an
elite Today pick). After the archives are updated, each list is built in two steps:

1. The section's `compute_recent_*` function aggregates the 7-day archive per ticker
   (best-scoring day wins) and applies the quality bar: breakouts 95, watchlist 70,
   Supertrend 70, recovery 78, resistance 78, support 70, retest/holding 73, reversal
   80, MTF RSI 80, positional 75 (each roughly 55–60% of that section's score scale).
   A pool of up to `QUALITY_POOL_N` (60) is taken.
2. `finalize_quality_list()` re-ranks (`best_score` + recency: ≤ 1 day +15, ≤ 3 days
   +8 + appearances × 2, max 10 + `ELITE_HISTORY_BONUS` 10 if ever shown), attaches
   the plan from the best-scoring day, and replays it to today with
   `evaluate_trade_outcome()`. Stopped and Expired names are dropped. The rest get a
   live status: **Buy zone** (open, within `MAX_CHASE_PCT` of entry), **Order
   pending**, **Extended +x%**, **✓ TP1 / ✓ TP2**, or **No plan** (entries archived
   before plans were stored; they age out within 7 days). Actionable names sort
   first; top 10 kept. `quality_meta` carries listed / actionable / dropped counts
   per block for the line above each list.

Buy-zone and order-pending names are passed to `build_action_plan(history_lists=…)`
as extra candidates, with conviction reduced by `HISTORY_AGE_PENALTY` (3) per session
since the pick date.

---

## 6b. Action Plan (the daily decision layer)

Built just before rendering by `build_action_plan()`; the only part of the report
needed for daily decisions.

**Your rules** (constants at the top of `daily_scan.py`): `TRADE_SIZE_USD = 500`,
`RISK_PER_TRADE_USD = 50`, `MAX_POSITIONS = 5`, `REGIME_MAX_POSITIONS` (Favorable 5,
Neutral 3, Adverse 1), `ALLOW_FRACTIONAL_SHARES = False`, `MAX_PER_SECTOR = 2`,
`MAX_CHASE_PCT = 3`, `MARKET_ENTRY_VALID_SESSIONS = 2`, `EARNINGS_LOOKAHEAD_DAYS = 14`.

**Ranking.** Every displayed recommendation with a plan becomes a candidate, plus any
weekly quality-list name whose plan is still actionable today (aged −3 per session) (fake
breakouts excluded; signals whose logged trade already Stopped, hit TP2 or Expired are
skipped; market and buy-stop ideas already > 3% past their entry are skipped).
Conviction = strength within its section (score ÷ `STRATEGY_MAX_SCORE`) ×
`STRATEGY_PRIOR` (1.0 for confirmed gated setups down to 0.7 for the simple 20/50
cross) + up to 20 for multiple sections + 10 for ★ + liquidity (5/3) + track record
(±10 once a strategy has ≥ 15 resolved trades) + stop-distance adjustment. One
candidate per ticker (best section kept), max 2 per known sector.

**Sizing.** `size_position()`: shares = min($500 ÷ entry, $50 ÷ (entry − SL)), whole
shares unless fractional is enabled. With typical 3–8% stops the $500 cap binds, so
actual risk is often below $50.

**Warnings.** The top candidates (up to 20 lookups per run) get their next earnings
date from Yahoo's calendar (cached 3 days). Earnings within 14 days, or zero shares
affordable, make a candidate ineligible: it stays on the list as Bench with the reason.

**Output.** Up to 10 ranked candidates. The server labels the top `regime_cap` eligible
ones TAKE (as if you held nothing); the page's script relabels them using your stored
positions (Held / TAKE / Bench, TAKE count = free slots).

**Private positions.** Positions are stored only in the browser's `localStorage`
(key `swingTool.positions.v1`), never in the repo or the published page.
`build_market_data()` embeds each ticker's latest close/high/low, SMA50/200, EMA20,
10-day low and Supertrend level as JSON; the script computes per position: EXIT (low
≤ stop), TP2 reached, TP1 reached (sell half, stop to entry), Raise stop (only once
≥ 1R in profit or TP1 taken; to the higher of the Supertrend line and 10-day low − 1%,
never lower), else Hold. Buttons: I took this, TP1 taken, Edit SL, Apply, Close;
backup/restore via copy-paste text. Same origin across daily reports, so positions
persist day to day in the same browser.

The 8 strategy blocks are unchanged and sit in an **expanded** "All sections in detail" area below the plan
(collapsible with one click). Each idea's setup name links to its strategy block.

---

## 7. Report (`report.py`)

`render()` builds one self-contained HTML dashboard (embedded CSS, no scripts, no
external assets):

1. Masthead and colour-coded breadth panel
2. **At a glance**: one card per category (colour, today count, week count, top
   tickers); cards link to their block
3. **Multi-section chips and legend**: tickers appearing in 2+ sections today, plus
   the colour key
4. **One block per category**, each in its own colour (`PANEL_COLORS`), laid out in
   three columns: *What it is / How to use it* (`CATEGORY_GUIDE`), **Today** (compact
   list: ticker, setup, score, entry, stop, target) and **This week's quality list**
   (compact: ticker, setup, best score, times seen, pick date, level). The original
   wide tables, with full liquidity levels, sit under a collapsible *Full detail
   tables* in each block.
5. Diagnostics and Methodology, collapsed

| Block | Colour | Today | This week |
|---|---|---|---|
| Breakouts | blue | breakouts | `signals_archive` |
| Pre-breakout watch | teal | watchlist, near resistance | `watchlist_archive`, setups: resistance |
| Break & retest | gold | ★ retests, retests, holding (+ avoid line for fakes) | setups: retest, holding |
| Trend following | purple | Supertrend flips | `supertrend_archive` |
| Pullback & reversal | green | near support, reversal, MTF RSI | setups: support, reversal, mtf_rsi |
| Recovery | orange | recovery | `recovery_archive` |
| Positional | navy | quality at a fair price, golden crosses | setups: positional + golden-cross log & scoreboard |
| Early reversals | brown | confirmed BUYs (≤ 2 sessions) and live ⚠ warnings, financially solid names | setups: early_reversal |
| Fair value & golden cross 50/200 | raspberry | strong fundamentals at or below their own historical P/E, fresh 50/200 EMA crosses; each row typed Fair value / Golden cross 50/200 / Both | setups: fair_value, golden_cross_50 |
| EMA 20/50 crossover | olive | 20/50 crosses in uptrending stocks | 20/50 signal log & scoreboard (45 d) |

**Multi-section highlighting.** `render()` maps each ticker to the set of today
sections it appears in (11 sections; Fake/failed and the ★ subset are excluded).
Every row for that ticker, in compact lists, weekly lists and full tables, gets a
badge (`_cf_badge`), and CSS `tr:has(.cf2)` / `tr:has(.cf3)` colours the row: violet
for 2 sections, pink for 3+. ★ high-probability rows keep a gold left stripe.

**Trade tracking in the report.** Every ticker cell goes through `_tk()`, which adds
the multi-section badge, the trade status chip (`_trade_chip`: New, Open ±x%, ✓ TP1,
✓ TP2, ✗ SL, Pending, Expired; hover for the logged levels), the plan line
(`_plan_line`, full tables) and the liquidity line. Each block's right column starts
with its scoreboard; its Full detail ends with per-strategy scoreboards and the
block's complete signal log (`_render_signal_log_table`).

Compact lists take entry/SL/TP from `r["plan"]`; `_TODAY_FIELDS` supplies the setup
label and `_WEEK_FIELDS` the weekly level. Adding a section means: a full table
renderer, a `render()` keyword argument, a `plan_trade()` rule, entries in
`_TODAY_FIELDS`, `CATEGORY_STRATEGIES` / `CAT_STRATS` and `_STRAT_LABELS`, adding it to
the right `cats` block, `section_rows` and `today_lists`, funnel rows, and a
methodology block.

---

## 8. Configuration

All knobs are module-level constants at the top of `daily_scan.py`, grouped by
pipeline. The ones you are most likely to touch:

| Constant | Default | Effect |
|---|---|---|
| `MAX_*_SHOWN` | 5 / 8 / 6 / 6 | Rows per Today's section |
| `ELITE_RS_PERCENTILE_MIN` | 85 | Elite RS bar |
| `ELITE_MOMENTUM_PASSES_MIN` | 4 | Elite momentum bar (3 is the main loosening lever) |
| `ELITE_SECTOR_RANK_MAX` | 4 | Elite sector bar |
| `SUPERTREND_MAX_FLIP_AGE_DAYS` / `SUPERTREND_MIN_PRIOR_BARS` | 5 / 3 | How fresh a flip must be, and how long the prior short phase must have lasted |
| `SUPERTREND_STALE_AGE_DAYS` | 10 | Weekly-list Supertrend names drop off after this |
| `REV_MIN_CLUES` / `REV_CONFIRM_BARS` / `REV_MIN_HTF_AGREE` | 3 / 5 / 1 | Early-reversal warning strength, confirmation window, higher-timeframe agreement |
| `REV_REQUIRE_BEHAVIORAL` | True | Skip early reversals after a −10% gap (often bad news) |
| `VAL_FAIR_MAX_RATIO` / `VAL_NO_HISTORY_MAX_FWD_PE` | 1.00 / 20 | Fair = forward P/E ≤ this × own historical P/E (or ≤ 20 without history) |
| `VAL_REQUIRE_TREND` | True | Fair-value rows need close ≥ 95% of the 200 SMA (set False to include deeper value names) |
| `VAL_GC_MAX_AGE` / `VAL_GC_MAX_RATIO` | 10 / 1.5 | 50/200 cross freshness; skip crosses valued above 1.5× history |
| `VAL_MAX_TP2_PCT` / `VAL_MIN_SHOW_SCORE` / `MAX_VALUE_SHOWN` | 40 / 45 / 10 | Valuation-target cap, display bar, row cap |
| `RECOVERY_MAX_DISTANCE_PCT` | 10.0 | Max 20/200 EMA gap |
| `RS_PERCENTILE_MIN` / `SECTOR_MAX_RANK` | 75 / 6 | Base gates (affect archives too) |
| `ARCHIVE_RETENTION_DAYS` | 7 | History window |
| `SUPERTREND_ATR_PERIOD` / `_MULTIPLIER` | 10 / 2.5 | Keep in sync with the Positional Trading Tool |
| `SR_NEAR_PCT` / `SR_MIN_TOUCHES` | 3.0 / 2 | How close counts as "near", and level strength |
| `RETEST_MAX_AGE_BARS` / `RETEST_BAND_PCT` | 20 / 2.0 | Breakout lookback and retest tolerance |
| `REVERSAL_RSI_OVERSOLD` | 40 | How oversold the pullback must get |
| `patterns.VOLUME_MULTIPLE_THRESHOLD` | 1.5 | Volume confirmation for every breakout detector |
| `MIN_PRICE` / `MIN_AVG_VOLUME` / `MIN_AVG_DOLLAR_VOLUME` | 10 / 500K / 10M | Liquidity filter for all sections |
| `HP_MIN_RESISTANCE_TOUCHES` / `FAKE_FLAG_PENALTY` | 2 / 5 | High-probability rule and fakeout penalty |
| `MTF_RSI_MONTHLY_MIN` / `_WEEKLY_MIN` / `_DAILY_LEVEL` | 60 / 60 / 50 | Multi-timeframe RSI thresholds |
| `PRICE_HISTORY_PERIOD` | "3y" | Must stay ≥ 2y for monthly RSI |
| `LIQUIDITY_TIERS` | 100M / 25M / 10M | Tier labels on the liquidity line |
| `POS_MAX_PEG` / `POS_MAX_PCT_ABOVE_200SMA` / `POS_MAX_DAILY_RSI` | 2.0 / 15 / 65 | Positional valuation and extension limits |
| `FUNDAMENTALS_MAX_REFRESH_PER_RUN` | 120 | Yahoo lookups per run (runtime vs cache fill speed) |
| `GC_MAX_CROSS_AGE` / `EMA2050_MAX_CROSS_AGE` | 10 / 5 | How recent a cross must be to show |
| `EMA2050_REQUIRE_UPTREND` | True | 20/50 crosses only in stocks above a rising 200 SMA with 50 EMA > 200 EMA |
| `CROSSOVER_LOG_RETENTION_DAYS` | 45 | How long trades and outcomes are kept (all sections) |
| `PENDING_EXPIRY_SESSIONS` | 10 | Unfilled buy-stop / buy-limit orders expire after this |
| `RECOVERY_STRICT_MOMENTUM` | False | True restores Recovery's original 3-of-4 momentum gate |
| `HEALTH_FAIL_FETCH_RATE` / `HEALTH_FAIL_STALE_SHARE` | 0.80 / 0.40 | When a run refuses to publish |
| `HEALTH_WARN_*` | 0.95 / 0.10 / 0.10 | When the amber partial-data banner appears |
| `TRADE_SIZE_USD` / `RISK_PER_TRADE_USD` | 500 / 50 | Position size cap and max loss per trade |
| `MAX_POSITIONS` / `REGIME_MAX_POSITIONS` | 5 / 5-3-1 | Open-position limits overall and by market regime |
| `ALLOW_FRACTIONAL_SHARES` | False | True if your broker buys fractional US shares |
| `STRATEGY_PRIOR` | 1.0 … 0.6 | How much each section counts in the Action Plan before its own track record |
| `HIGH_QUALITY_THRESHOLD`, `*_QUALITY_THRESHOLD`, `SETUP_QUALITY_THRESHOLDS` | 95 / 70–80 | Bar a name's best score must clear to enter a weekly quality list |
| `ELITE_HISTORY_BONUS` / `HISTORY_AGE_PENALTY` | 10 / 3 | Quality-list bonus for ever-elite names; Action Plan discount per session of age |

When a section is empty, read the funnel before tuning: it shows whether candidates
died at pattern detection, a base gate, or the elite filter.

---

## 9. Testing

There is no unit-test suite in the repo yet. The Dec 2026 audit added targeted checks
(whipsaw vs genuine cross, recovery touch, EMA/RSI/Supertrend agreement between
`patterns.py` and `verify.py`, in-session bar, WDAY-like valuation, breadth sample size,
stop widening and caps, support confirmation). Two checks are used before every release:

1. **Parse check**: `python -c "import ast; [ast.parse(open(f).read()) for f in
   ['build_universe.py','patterns.py','report.py','daily_scan.py']]"`
2. **Offline end-to-end run**: monkeypatch `daily_scan.fetch_prices` and
   `fetch_sector_etfs` to return synthetic OHLCV, then call `daily_scan.main()` in a
   scratch copy of the repo. Run it twice: once with a sector-less universe, once with
   sectors, and once with `BREADTH_ADVERSE_THRESHOLD` forced high to exercise the
   Adverse path. Rendering-only tests are not sufficient; they missed runtime errors
   in `main()` in the past. Synthetic prices must use a **timezone-aware
   `America/New_York` index**, exactly as yfinance returns it: tz-naive test data
   once hid a date-comparison crash in the crossover outcome replay.

---

## 10. Known limitations and technical debt

- **Sector depends on the CSV.** No sector lookup happens at scan time. A CSV without
  a Sector column turns all sector logic off (with a log warning).
- **`yfinance` is unofficial.** Pinned to 0.2.65; breakages show up as `no_data` in
  the funnel.
- **Earnings proximity check is disabled** (`ENABLE_EARNINGS_CHECK = False`): no
  reliable free source. Check earnings dates manually before entering.
- **Piotroski** is carried through the data model and report but is always blank in
  manual-CSV mode.
- **Duplicate helpers in `patterns.py`.** `rsi()` and `adx()` are defined twice; the
  later definitions win at import. `patterns.check_momentum_confluence()` (RSI band
  50–70) is unused; the live momentum gate is `daily_scan.passes_momentum_confluence()`
  (RSI 50–75). Safe to delete the earlier duplicates and the unused function in a
  cleanup pass.
- **Recovery has no computed stop/targets**, only EMA reference levels.
- **Monthly RSI uses the in-progress month** (as TradingView does) and 3 years of
  history, so early-month values can move and may differ from charting tools by a
  few points.
- **Fundamentals depend on Yahoo's unofficial `info` endpoint.** It is slow (one call
  per ticker) and occasionally fails or rate-limits; the cache and per-run cap contain
  this, but a Yahoo outage simply leaves the Positional panel thin. Figures can be
  stale or restated: verify in filings.
- **A failed health check means no report that day.** That is deliberate (no report
  beats a misleading one); re-run from the Actions tab once Yahoo recovers. GitHub
  emails the repo owner on failed workflow runs by default.
- **Positions live in one browser.** They don't sync between devices; use the backup
  text to move them. Clearing browser data deletes them.
- **Earnings dates are best-effort.** Yahoo's free calendar can be missing or wrong;
  a missing date is not a guarantee there is no report.
- **Tracked results are idealised.** Fills are assumed exactly at the planned price
  (no slippage; a gap through a buy-stop still fills at the trigger) and there are no
  costs. Treat the scoreboards as a comparison between sections, not exact P&L.
- **Outcome tracking uses daily bars only.** If one bar touches both the stop and a
  target, the stop is assumed to have come first. After TP1 the remaining position is
  treated as a runner and the stop is no longer counted, so "TP1 hit" can include
  trades that later fell back.
- **Own-history P/E is approximate.** It uses ~3 annual EPS points (diluted, GAAP,
  including one-off items) against year-end prices, while the comparison value is a
  forward (analyst-estimate) P/E. Cyclical companies look cheapest at peak earnings.
  Treat "Below history" as a reason to look, not a verdict.
- **Positional fills gradually.** With ~250 quality-base names and a 120-per-run cap,
  the cache is complete after about three runs.
- **Tight elite Supertrend combination.** A fresh flip after a pullback often still
  has a negative weekly MACD, so "flip ≤ 20 d" plus "momentum 4/4" can leave the
  section empty in otherwise healthy markets. Loosen `ELITE_MOMENTUM_PASSES_MIN` first
  if this happens persistently.

## 11. Strategy v3 (Dec 2026 rebuild): tested strategy, evidence gate, positional page

Why: the old Action Plan mixed ~10 setup types, used a breadth gauge of the universe as the
market regime (it read "Neutral" during a 20% Nasdaq correction), capped winners at 3R and
had no sector/industry concentration limit. Picks such as PANW, DOCU and NET (software in an
AI-disruption sell-off) were the result.

New modules (pure, no I/O):

| Module | Role |
|---|---|
| `swing.py` | indicators (`features`, point-in-time), `rs_percentiles` (cross-sectional per date), `market_switch` / `switch_series`, `is_leader`, `breakout_setup`, `pullback_setup`, `simulate` (one trade, bar by bar), `scan_today` |
| `backtest.py` | `run_swing` (candidates → portfolio selection with switch caps → metrics, splits, random baseline, `verdict`), `run_positional` (price-only replay vs SPY / equal-weight universe) |
| `positional.py` | `price_metrics`, `fundamentals_view`, `solid_problems`, `rank_universe` (QVM), `rank_price_only` (backtest proxy), `decide` (quarterly / monthly rules), `live_update` (forward model portfolio), `performance` |
| `report_positional.py` | `positional.html` |

Glue in `daily_scan.py`: `run_strategy` (switch, today's signals, weekly backtest via
`load_backtest`, forward log via `update_strategy_log`), `build_strategy_plan` (the Action
Plan), `run_positional`. `build_action_plan` (old) is no longer called.

Key invariants (tested):
- `features(df[:k]).iloc[-1] == features(df).iloc[k-1]`; live signals on data cut at day k
  equal the backtest's signals for day k (`lookahead_test.py`).
- The live forward log, the backtest and the browser's position advice use the same exit
  rules (`swing.simulate`; JS `actionV3`).
- Fills: buy-stop triggers at max(open, entry); above the limit it rests as a limit; a
  stop and a target in the same bar count as the stop; gaps through the stop fill at the
  open; partial at 2R; weekly trailing at 1% under EMA20 (after the partial); time exit at
  the weekend review; costs 0.1% per side on each share.
- Sanity on synthetic markets (`bt_synth.py`): random walks → both setups fail the gate;
  planted momentum → breakout passes; planted short-term reversal → pullback passes.

State files: `data/backtest_results.json` (weekly, keyed by a hash of the rules),
`data/strategy_log.json` (180 days of live signals), `data/positional_portfolio.json`
(model portfolio, NAV vs SPY, events). Price history is now 5 years (`PRICE_HISTORY_PERIOD`).
Fundamentals add ROA, gross/operating margin, revenue, EBITDA, EV, sector, industry; the
cache refreshes old entries automatically (120 per run), and the positional model waits
until 80% of the universe has fundamentals.

Known limits: survivorship bias (today's universe), no historical earnings dates, prices
not dividend-adjusted, fundamentals not point-in-time (positional backtest is price-only).


### 11b. Pullbacks to the 50 / 100-day (Dec 14) and a stricter gate

- `swing.ma_pullback_setup` (confirmed bounce, or the limit-at-the-average variant via
  `mp_confirm=False`) and `swing.ma_watch` (approaching the zone). Features added:
  `sma100`, `touch50/100` (5-session min of low / average), `hi20`, `low10`, `low5`,
  `prev_high`, `gap20` (worst open-vs-previous-close gap in 20 sessions).
- `backtest.MA_VARIANTS`: 50-only, unconfirmed, no story check, and four neighbours
  (touch 0% / 2%, depth 3% / 8%). Robustness check in `verdict(..., robust=)`. Weekly
  setups share one random baseline.
- Gate gained `min_t = 2.0` (t-statistic of R). Without it, 2 of 27 setups on random-walk
  universes passed; with it, 0 of 27, while planted edges still pass.
- Live-only story checks in `daily_scan.ma_story_checks`: financially solid
  (`positional.solid_problems`) and forward-EPS change from `data/eps_snapshots.json`
  (`update_eps_snapshots`, `estimate_change`). Failing checks bench the idea.
- Action Plan conviction = RS percentile × (0.5 + setup's backtested avg R), max
  `PLAN_PER_SETUP` = 5 ideas per setup, so setups interleave.
- Swing page only (`report._render_ma_pullbacks`, `#p-mapb`); the positional page is unchanged.


### 11c. Dec 15: three selection sections replace the old swing page

- `swing.CFG`: `min_avg_vol` 2M, `min_dollar_vol` $100M, `min_mcap` $1B, `growth_min` 25%,
  `mom_range_min` 0.70, `mom_top` 25; `mp_mas` now (50, 100, 200).
- `swing.features` adds `avg_vol50`, `dvol50`, `low252`, `range_pos`, `touch200`;
  `liquidity_ok`, `momentum_ok`; `scan_today` returns `universe` (one record per liquid
  ticker with its breakout / bounce / watch status) and only liquid entries.
- `daily_scan.fetch_revenue_growth`: quarter YoY (statement q0/q4, else Yahoo
  `revenueGrowth`), previous quarter YoY, TTM (8 quarters) or fiscal-year fallback;
  `eps_q_yoy`. Cache refreshes automatically (`rev_q_yoy` key).
- `daily_scan.build_sections` builds CANSLIM / momentum / MA zone, tags entries with
  their sections and drops breakouts outside every section; `finish_strategy_log` logs
  only section entries. `SETUP_KINDS` = breakout, ma_pullback. `CANSLIM_BONUS` = 10.
- Backtest: universe filters point-in-time in candidates and the random baseline; RSI(2)
  no longer tested; MA variants: 50 only, 50+100 (no 200), no confirmation, no story
  check, four neighbours.
- Report: `_render_canslim`, `_render_momentum`, `_render_zone`, `_render_forward`,
  `_render_ma_variants`, `_render_selection_method`; old panels no longer rendered.
- Not backtestable: sales growth and market cap (no free history). The backtest tests
  the buy points on the liquidity-filtered universe; the growth filter is applied live.


### 11d. Dec 15 (v2): market score, groups, swing candidates, MA health

- `market.py`: `breadth_series`, `distribution_days`, `score_series` (point-in-time,
  fixed weights), `level`, `positions_for`, `today_view`. Inputs fetched by
  `daily_scan.fetch_market_etfs` (IWM, HYG, IEF, ^VIX, sector + industry ETFs, 5 years).
- `groups.py`: `assign_groups` (industry with >= 3 stocks, else sector), `group_rank_series`
  (point-in-time percentile), `etf_table`, `universe_groups` (breadth + 3 leaders).
- `swing.py`: `sma150`, `trend_template`; `candidate_checks` / `candidate_ok`,
  `growth_points`, `swing_score`; `scan_today(feats, rs, gp)` returns universe records,
  candidates and breakouts (candidates only). Liquidity: $50M/day, share rule off.
- `backtest.run_swing(..., group_of, scores)`: breakout only, candidates point-in-time,
  capped by the market score; `BREAKOUT_VARIANTS` (no group filter, no template rules,
  old switch, no market filter, four neighbours); `by_market_level`; `market_check`
  (SPY next-20-session return by level). `run_ma_health`: health level vs next-63-session
  return and 10%+ falls from entry.
- `positional.py`: `ma_health_frame` (8 parts), `health_label` (HOLDING capped by
  closes below), `near_ma_list`. Page: `report_positional._near_ma`, `_health_evidence`.
- Validation: random walks fail the breakout gate and the health test; planted momentum
  passes the breakout gate (+0.37R, t 2.5); planted short-term reversal makes the health
  score useful (HOLDING +6.2% vs WEAK +1.1% over 3 months).


### 11e. Dec 17: data guard, theme leadership, readable chips

- `fetch_prices`: future rows and unfinished-session rows dropped (attrs `expected_cut`);
  finished sessions with missing volume kept with the previous volume (`volume_filled`);
  bad prices dropped (`repaired_bars`, `dropped_dates`). `_bad_prices` replaces `_bad_bar`
  in the cleaner. `nyse_holidays`, `is_trading_day`, `expected_last_session`.
- `main()`: one retry pass (`RETRY_MIN_TICKERS`, `RETRY_WAIT_SECONDS`) for broken / behind
  tickers and SPY / QQQ. `assess_fetch_health(..., expected_date)` adds `behind`,
  `volume_filled`, `info`.
- `groups.THEMES` (Yahoo industries + pure-play tickers per industry ETF), `SECTOR_ETF`,
  `theme_table`, `sector_table` (ordered by ETF rank, only groups with your stocks),
  `uncovered_industries`. Report: `_chips`, `_CHIP_LEGEND`, new `.lc` chip styles (the old
  `.cf2` chips shaded whole rows lavender).
- Positional: `HEALTH_PARTS`, `_health_bar` (fixed slots per part), `_health_legend`.


### 11f. Dec 28: accumulation zones page

- `accumulation.py` (pure): `features` (point-in-time; per average: closes below in 15
  sessions, undercut, run above, distance, reclaim-day volume), `signal` / `signal_mask`
  (vectorised pre-filter, re-checked row by row), `approaching`, `plan`, `score`,
  `reasons`, `scan`, `_simulate`, `backtest` (rising 200 SMA, 50 EMA, 50 SMA variant,
  falling 200 SMA; random baseline with the same risk / target multiple; score split).
- `daily_scan.run_accumulation` (sector, RS, quality, financially-solid flag);
  backtest stored under `accumulation` in `data/backtest_results.json` (version 5).
- `report_accumulation.render` -> `accumulation.html` (root + reports/); links from the
  swing masthead, the market banner and the positional page; workflow commits it.
- Validation: true martingale prices -> centred on zero, 0 of 24 passes; a planted
  dips-get-bought edge -> 200-day reclaim passes (+0.59R vs +0.18R random). Note: synthetic
  data with fixed intraday ranges produced a fake +0.23R edge (stops under recent lows
  interact with the fixed offsets); tests use random ranges.
- `tests/e2e_simulation.py`: full daily_scan run on synthetic Yahoo data and a fake clock.

- Dec 28 (later): `accumulation.score` rebuilt around technical quality (9 parts) and
  `downtrend_penalty(r, k)` with `TREND_LABELS`; features `sma50`, `sma50_slope`,
  `sma200_slope60`, `frac_200_rising`, `frac_above200`, `below200_60`, `range10`,
  `contraction`, `low5`, `prior_low`, `lower_highs`, `<avg>_near10`. Backtest adds
  `by_label`. The falling-50-day penalty applies to the 50-EMA setup only (a falling
  50-day is normal in a correction to the 200-day).
- Dec 28 (fix, "stocks that ran up long ago and hovered around the 200-day kept appearing"): a test stock that
  rallied and then chopped around a flat-ish 200-day for 6 months produced 15 "reclaims". Added to `signal`,
  `signal_mask` and `approaching` (`_prior_ok`), all measured up to the recent high (`peak_age`, the 90-session
  high where the correction started): `{k}_prior_above` (share of closes above the average over the 120 sessions
  up to that high; 200-day ≥ 75%, 50-EMA ≥ 55% of 60), `{k}_prior_max_dist` (run-up into that high; ≥ 10% / ≥ 4%
  above), `{k}_crosses` (crossings of the average in 120 sessions; ≤ 3 / ≤ 10; approaching counts the reclaim's
  own crossing) and `sma200_slope60 ≥ 2%`. `hi126` is now the 90-session high (the high the stock corrected from,
  also the target). `scan()` slices 480 rows (was 320, too short for the new windows). Each row carries a 6-month
  `chart` (close, 200-day, 50-EMA) drawn as an SVG mini chart. Tests: chop → 0 signals; clean reclaims still
  signal through `scan()`. BACKTEST_VERSION 6.
