"""
daily_scan.py

Daily scan for breakout swing trading candidates.

Runs after US market close (~22:00 UTC). Loads the eligible pool from
refresh_universe.py's output, applies trend context and behavioral filters,
detects breakout patterns, scores each setup, computes stops and targets,
computes market breadth, and writes a dated HTML report to reports/.

Cadence: Mon-Fri via GitHub Actions cron.

Inputs:
  eligible_universe.json  (produced by refresh_universe.py)
  data/report_history.json (multi-day streak tracking; created if absent)

Outputs:
  reports/YYYY-MM-DD.html  (the dated report)
  data/report_history.json (updated with today's signals)
"""

from __future__ import annotations

import json
import random
import sys
import time
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo
from pathlib import Path

import numpy as np
import pandas as pd
import yfinance as yf

import patterns
import verify
import leaders
import report
import report_positional
import swing
import positional
import backtest
import market
import groups
import accumulation
import report_accumulation


# ============================================================================
# Configuration
# ============================================================================

ELIGIBLE_UNIVERSE_PATH = Path("eligible_universe.json")
HISTORY_PATH = Path("data/report_history.json")
SIGNALS_ARCHIVE_PATH = Path("data/signals_archive.json")
WATCHLIST_ARCHIVE_PATH = Path("data/watchlist_archive.json")
SUPERTREND_ARCHIVE_PATH = Path("data/supertrend_archive.json")
RECOVERY_ARCHIVE_PATH = Path("data/recovery_archive.json")
SETUPS_ARCHIVE_PATH = Path("data/setups_archive.json")          # S/R, retest, reversal, RSI, positional
FUNDAMENTALS_CACHE_PATH = Path("data/fundamentals_cache.json")
CROSSOVER_LOG_PATH = Path("data/crossover_log.json")             # legacy (migrated into trade_log.json)
TRADE_LOG_PATH = Path("data/trade_log.json")                     # every recommendation + tracked outcome
LEADERS_PATH = Path("data/monthly_leaders.json")                  # this month's leader list + 12 months of past lists
EARNINGS_CACHE_PATH = Path("data/earnings_cache.json")           # next earnings date for Action Plan candidates
REPORTS_DIR = Path("reports")

YFINANCE_DELAY_SECONDS = 0.3
PRICE_HISTORY_PERIOD = "5y"   # 5y: the backtest needs 2022's bear market; monthly RSI(14) needs >= 3y

# ----------------------------------------------------------------------------
# STRATEGY v3 — the tested strategy (swing.py, positional.py, backtest.py)
# ----------------------------------------------------------------------------
QQQ_SYMBOL               = "QQQ"
SETUP_KINDS              = ("breakout",)   # the tested swing entry: breakout from a tight base
MARKET_HISTORY_PERIOD    = "5y"
CANSLIM_BONUS            = 10     # conviction bonus for stocks in the CANSLIM growth section (your preference; untested)
PULLBACK_IN_ACTION_PLAN  = False  # RSI(2) pullbacks need a check after every US close; off the weekend plan
REQUIRE_BACKTEST_PASS    = True   # a setup feeds the Action Plan only if its backtest shows an edge
MAX_PER_INDUSTRY         = 1      # e.g. not two "Software - Infrastructure" names at once
PLAN_PER_SETUP           = 5      # at most 5 ideas per setup in the Action Plan list
BACKTEST_PATH            = Path("data/backtest_results.json")
BACKTEST_MAX_AGE_DAYS    = 7      # rerun weekly (or at once when a rule changes)
BACKTEST_VERSION         = 5
STRATEGY_LOG_PATH        = Path("data/strategy_log.json")   # forward record of every live signal
STRATEGY_LOG_DAYS        = 180
EPS_SNAPSHOTS_PATH       = Path("data/eps_snapshots.json")   # forward-EPS history we record ourselves
EST_CUT_PCT              = 3.0    # story check: forward EPS estimate cut > 3% vs ~1-3 months ago
EST_CUT_MIN_AGE_DAYS     = 21
POSITIONAL_STATE_PATH    = Path("data/positional_portfolio.json")
POSITIONAL_PAGE          = Path("positional.html")
ACCUMULATION_PAGE        = Path("accumulation.html")
POSITIONAL_MIN_COVERAGE  = 0.80   # model portfolio waits until 80% of names have fundamentals

# Recent-quality section: rolling 1-week archive of past signals (same rollover
# cadence as the Positional Trading Tool — each run drops entries > 7 days old).
ARCHIVE_RETENTION_DAYS = 7
HIGH_QUALITY_THRESHOLD = 95    # ~53% of the breakout scale (was 60, which barely filtered)
RECENT_TOP_N = 10

# Watchlist: swing-ready stocks that pass all quality gates but haven't
# triggered a breakout pattern yet. Scored differently from breakouts since
# there's no entry trigger — these are "stalking list" candidates.
WATCHLIST_MIN_SHOW_SCORE = 60       # minimum composite watchlist score to display
WATCHLIST_QUALITY_THRESHOLD = 70    # bar for inclusion in Recent Quality Watchlist history
WATCHLIST_RECENT_TOP_N = 10
ACCUMULATION_LOOKBACK_DAYS = 25     # IBD-style accumulation day count window

# ----------------------------------------------------------------------------
# Elite display filter — strict curation of "today" sections
# ----------------------------------------------------------------------------
# Both archives (signals + watchlist) still record EVERYTHING that passes the
# base gates, so Recent Quality sections keep building a rolling 7-day history.
# The elite filter only applies to the two "today" sections on each report.
# Rationale: avoid reviewing 20+ names daily; focus on the highest-confluence
# handful. Historical quality lists let you still see broader context.

MAX_BREAKOUTS_SHOWN         = 5     # hard cap on Today's Breakouts rows
MAX_WATCHLIST_SHOWN         = 8     # hard cap on Today's Watchlist rows

ELITE_RS_PERCENTILE_MIN     = 85    # top 15% of universe (vs base gate of 75)
ELITE_MOMENTUM_PASSES_MIN   = 4     # all 4 momentum checks (vs base gate of 3)
ELITE_SECTOR_RANK_MAX       = 4     # top 4 sectors only (vs base gate of 6)
ELITE_WATCHLIST_MIN_ACC_DAYS = 5    # watchlist entries need 5+ accumulation days

# ----------------------------------------------------------------------------
# Supertrend (daily chart) — trend-following signal, parameters match the
# weekly Positional Trading Tool so the two stay consistent.
# ----------------------------------------------------------------------------
SUPERTREND_ATR_PERIOD        = 10   # matches TradingView free tier
SUPERTREND_MULTIPLIER        = 2.5  # matches TradingView free tier
SUPERTREND_MIN_SHOW_SCORE    = 60   # minimum composite to display
SUPERTREND_QUALITY_THRESHOLD = 70   # bar for history inclusion
SUPERTREND_RECENT_TOP_N      = 10   # top N in Recent Quality Supertrend
MAX_SUPERTREND_SHOWN         = 6    # hard cap on today's section
SUPERTREND_MAX_FLIP_AGE_DAYS = 5    # a "flip" is only a signal for 5 sessions (was 20, which let month-old trends in)
SUPERTREND_MIN_PRIOR_BARS    = 3    # the short phase before the flip must last >= 3 bars; 1-2 bars = whipsaw, not a new trend
SUPERTREND_STALE_AGE_DAYS    = 10   # weekly-list names drop off once their flip is older than this
SUPERTREND_ELITE_RS_MIN      = 80   # Today list: fresh flips rarely have top-15% RS yet, so slightly looser than other sections
SUPERTREND_ELITE_MOMENTUM_MIN = 3   # ...and 3 of 4 momentum checks (weekly MACD usually lags a fresh flip)

# ----------------------------------------------------------------------------
# Recovery (20 EMA crossing above 200 EMA from below) — "coming out of correction"
# ----------------------------------------------------------------------------
# Looser gates than elite because recovery stocks by definition had recent
# weakness, so RS is still rebuilding. Still gated on momentum improving + sector.
RECOVERY_SHORT_EMA_PERIOD    = 20   # 20 EMA
RECOVERY_LONG_EMA_PERIOD     = 200  # 200 EMA
RECOVERY_MAX_DISTANCE_PCT    = 10.0 # 20 EMA max 10% above 200 EMA (else too extended)
RECOVERY_CROSSOVER_LOOKBACK  = 15   # genuine 20/200 cross within the last 15 sessions (was 30: too stale for "just crossed")
RECOVERY_RISING_LOOKBACK     = 5    # 20 EMA must be rising vs 5 bars ago
RECOVERY_RS_MIN              = 60   # looser than base RS gate (75) and elite (85)
RECOVERY_SECTOR_RANK_MAX     = 7    # looser than elite (4)
RECOVERY_MOMENTUM_PASSES_MIN = 3    # at least 3/4 momentum checks
RECOVERY_MIN_SHOW_SCORE      = 55   # modest display bar given looser gates
RECOVERY_QUALITY_THRESHOLD   = 78   # ~55% of the recovery scale (was 65)
RECOVERY_RECENT_TOP_N        = 10
MAX_RECOVERY_SHOWN           = 6

# ----------------------------------------------------------------------------
# Shared "quality base" for S/R, break-retest and reversal sections (Pass 1c):
# behavioral filter + close above a rising 200 SMA. These setups are often in
# pullbacks, so they skip the main trend/momentum gates and use their own.
# ----------------------------------------------------------------------------
SR_LOOKBACK_BARS        = 120   # ~6 months of pivots
SR_PIVOT_WING           = 5     # bars each side to confirm a swing high/low
SR_CLUSTER_PCT          = 1.5   # pivots within 1.5% merge into one level
SR_MIN_TOUCHES          = 2     # a level needs ≥ 2 touches
SR_NEAR_PCT             = 3.0   # "near" = within 3% of the level
SR_SUPPORT_RS_MIN       = 60    # pullbacks to support have softer RS
SR_RESISTANCE_RS_MIN    = 70
SR_SECTOR_RANK_MAX      = 6
SR_MIN_SHOW_SCORE       = 60
MAX_SUPPORT_SHOWN       = 10
MAX_RESISTANCE_SHOWN    = 10

RETEST_MAX_AGE_BARS     = 20    # breakout must be 1-20 sessions old
RETEST_LEVEL_WINDOW     = 55    # breakout = close above prior 55-session high
RETEST_BAND_PCT         = 2.0   # pullback low within 2% above the level = retest
RETEST_FAIL_PCT         = 3.0   # close > 3% below level = failed, excluded
RETEST_RS_MIN           = 70
RETEST_SECTOR_RANK_MAX  = 6
RETEST_MIN_SHOW_SCORE   = 60
MAX_RETEST_SHOWN        = 8
MAX_HOLDING_SHOWN       = 8

REVERSAL_MIN_PULLBACK_PCT = 5.0
REVERSAL_MAX_PULLBACK_PCT = 25.0
REVERSAL_RSI_OVERSOLD     = 40.0
REVERSAL_RS_MIN           = 55   # pullbacks dent RS; long-term trend is the real filter
REVERSAL_SECTOR_RANK_MAX  = 7
REVERSAL_MIN_SHOW_SCORE   = 55
MAX_REVERSAL_SHOWN        = 6

# Fake-breakout handling and high-probability retests
FAKE_RS_MIN               = 60   # only show fakeouts in names you'd otherwise care about
MAX_FAKE_SHOWN            = 8
HP_MIN_RESISTANCE_TOUCHES = 2    # breakout level must be an old resistance tested ≥ 2×
HP_SCORE_BONUS            = 15
FAKE_FLAG_PENALTY         = 5    # per fake-breakout flag on retest / holding rows

# ----------------------------------------------------------------------------
# Liquidity filter — applied to EVERY section (before any pipeline runs).
# Thin names give unreliable breakouts, wide spreads and slippage.
# ----------------------------------------------------------------------------
MIN_PRICE                 = 10.0
MIN_AVG_VOLUME            = 500_000      # 20-session average shares/day
MIN_AVG_DOLLAR_VOLUME     = 10_000_000   # 20-session average close × volume

# ----------------------------------------------------------------------------
# Multi-timeframe RSI momentum bounce
# ----------------------------------------------------------------------------
MTF_RSI_MONTHLY_MIN       = 60
MTF_RSI_WEEKLY_MIN        = 60
MTF_RSI_DAILY_LEVEL       = 50
MTF_RSI_CROSS_LOOKBACK    = 3     # daily cross above 50 within last 3 sessions
MTF_RSI_MIN_CROSS_VOL     = 1.0   # volume on the cross day ≥ 1.0× 20-day average
MTF_RSI_RS_MIN            = 60
MTF_RSI_SECTOR_RANK_MAX   = 7
MTF_RSI_MIN_SHOW_SCORE    = 60
MAX_MTF_RSI_SHOWN         = 8

# Liquidity tiers shown on every suggestion (20-session average dollar volume)
LIQUIDITY_TIERS = [(100_000_000, "Very high"), (25_000_000, "High"), (MIN_AVG_DOLLAR_VOLUME, "Adequate")]

# 7-day quality lists for the setup types that previously had no history.
# Threshold = best score a ticker must reach this week to appear in the list.
SETUP_QUALITY_THRESHOLDS = {      # each ~55-60% of that section's score scale
    "resistance": 78, "support": 70, "retest": 73, "holding": 73,
    "reversal": 80, "mtf_rsi": 80, "positional": 75, "early_reversal": 65,
    "fair_value": 60, "golden_cross_50": 70, "base_support": 62, "vcp": 65,
}

# Quality-list ranking and live status
QUALITY_POOL_N        = 60   # candidates considered before the live check trims to the top 10
ELITE_HISTORY_BONUS   = 10   # name was an elite "Today" pick at least once this week
HISTORY_AGE_PENALTY   = 3    # Action Plan conviction lost per session since the pick date

# ----------------------------------------------------------------------------
# Positional: financially strong companies at a fair valuation, not overextended
# ----------------------------------------------------------------------------
FUNDAMENTALS_MAX_AGE_DAYS        = 7     # refresh weekly
FUNDAMENTALS_ERROR_RETRY_DAYS    = 3     # retry failed lookups after 3 days
FUNDAMENTALS_MAX_REFRESH_PER_RUN = 120   # keeps the daily run inside the CI timeout
FUNDAMENTALS_DELAY_SECONDS       = 0.5
POS_MIN_ROE                      = 0.10  # 10%
POS_MAX_DEBT_TO_EQUITY           = 200   # Yahoo reports D/E in percent (200 = 2.0×)
POS_MAX_PEG                      = 2.0
POS_MAX_FORWARD_PE_NO_PEG        = 30    # fallback when PEG is unavailable
POS_MAX_PCT_ABOVE_200SMA         = 15.0  # not overextended vs long-term trend
POS_MAX_PCT_ABOVE_50SMA          = 8.0   # not stretched vs medium-term trend
POS_MAX_DAILY_RSI                = 65
POS_MAX_WEEKLY_RSI               = 70
POS_RS_MIN                       = 40    # trend matters less for positional; avoid clear laggards
POS_SECTOR_RANK_MAX              = 11    # no sector gate (valuation-led)
POS_MIN_SHOW_SCORE               = 70
MAX_POSITIONAL_SHOWN             = 8

# ----------------------------------------------------------------------------
# Recovery momentum gate. The 3-of-4 confluence (RSI, ADX, weekly MACD, 52W range)
# often fails right at a fresh 20/200 cross (weekly MACD and 52W position lag).
# False = simpler fresh-cross checks: close above both EMAs and daily RSI >= 50.
# ----------------------------------------------------------------------------
RECOVERY_STRICT_MOMENTUM   = False

# ----------------------------------------------------------------------------
# Positional golden cross: 20 EMA crosses 200 EMA from below (daily candles)
# ----------------------------------------------------------------------------
GC_MAX_CROSS_AGE           = 10     # cross within the last 10 sessions
GC_MIN_DAILY_RSI           = 50
GC_RS_MIN                  = 40
GC_MIN_SHOW_SCORE          = 60
MAX_GOLDEN_CROSS_SHOWN     = 8

# ----------------------------------------------------------------------------
# Simple 20/50 EMA crossover: no quality gates, only an uptrend filter (+ global liquidity)
# ----------------------------------------------------------------------------
EMA2050_MAX_CROSS_AGE      = 5      # cross within the last 5 sessions
MAX_EMA2050_SHOWN          = 25     # full table cap (dashboard shows top 10)
EMA2050_REQUIRE_UPTREND    = True   # only show crosses in stocks that are in an uptrend:
                                    #   close > 200 SMA, 200 SMA rising over 20 sessions,
                                    #   and 50 EMA > 200 EMA (the 20/50 cross is a dip-buy, not a bottom call)

# ----------------------------------------------------------------------------
# Early reversals (long only), ported from the "Reversal Wave Toolkit" Pine script
# and restricted to financially solid companies.
# ----------------------------------------------------------------------------
REV_MIN_CLUES          = 3      # reversal clues needed for a warning (of 5)
REV_CONFIRM_BARS       = 5      # a close above the warning high must come within 5 bars
REV_RR                 = 2.0    # TP1 = 2R (TP2 = 3R)
REV_MAX_RISK_ATR       = 3.0    # skip if the stop is wider than 3 x ATR
REV_SWING_LEN          = 10     # warning bar must be a new 10-day low...
REV_BAND_LEN           = 20     # ...below the 20 EMA - 2 x ATR band
REV_BAND_MULT          = 2.0
REV_RSI_OVERSOLD       = 30
REV_WICK_RATIO         = 0.4
REV_VOL_MULT           = 1.5
REV_WAVE_LEN           = 21     # higher-timeframe trend line (ALMA) and its ATR trail
REV_WAVE_MULT          = 1.8
REV_MIN_HTF_AGREE      = 1      # weekly / monthly trends that must point up (of 2)
REV_MAX_CONFIRM_AGE    = 2      # confirmed BUYs stay on the Today list for 2 sessions
REV_REQUIRE_BEHAVIORAL = True   # skip names with a -10% gap in 20 sessions (often bad news)
REV_MIN_SHOW_SCORE     = 55
MAX_EARLYREV_SHOWN     = 8

# ----------------------------------------------------------------------------
# Fair value & 50/200 golden cross: fundamentally strong companies valued fairly
# against their OWN past P/E (forward P/E carries the most weight), plus fresh
# 50/200 EMA golden crosses in the same strong companies. Each row is typed:
#   "Fair value", "Golden cross 50/200" or "Both".
# ----------------------------------------------------------------------------
VAL_FAIR_MAX_RATIO        = 1.00   # forward P/E <= its own historical (trailing) P/E = fair. Not 1.10:
                                   # forward P/E already runs below trailing for any company growing EPS
VAL_NO_HISTORY_MAX_FWD_PE = 20     # no usable P/E history: forward P/E <= 20 counts as fair
VAL_MAX_FWD_PE            = 60     # sanity cap (forward P/E must also be > 0)
VAL_MIN_REVENUE_GROWTH    = 0.0    # revenue must not be shrinking (missing = allowed)
VAL_HIST_MIN_POINTS       = 3      # P/E points (fiscal year ends + today's trailing) for a history
VAL_HIST_MAX_PE           = 150    # P/E points above this are one-off earnings dips, ignored
VAL_REQUIRE_TREND         = True   # fair-value rows need close >= 95% of the 200 SMA (no falling knives)
VAL_TREND_TOLERANCE       = 0.95
VAL_MAX_PCT_ABOVE_200SMA  = 25.0   # ...and not stretched far above it
VAL_MAX_DAILY_RSI         = 70
VAL_GC_MAX_AGE            = 10     # 50/200 EMA cross within the last 10 sessions
VAL_GC_MAX_RATIO          = 1.5    # golden-cross rows: skip if forward P/E > 1.5x its history
VAL_MAX_TP2_PCT           = 40     # valuation target used as TP2 is capped at +40%
VAL_MAX_EPS_SWING         = 2.0    # history only trusted if annual EPS stayed positive and max/min <= 2x
                                   # (cyclicals and one-off charges make "own history" meaningless)
VAL_EPS_STEP_RANGE        = (0.85, 1.40)  # forward EPS / trailing GAAP EPS. Outside this, analysts'
                                   # (adjusted) forward EPS is not comparable with GAAP history
VAL_MIN_SHOW_SCORE        = 45
MAX_VALUE_SHOWN           = 10

# ----------------------------------------------------------------------------
# Signal quality rules shared by every section (Dec 2026 audit)
# ----------------------------------------------------------------------------
# A cross only counts if it is a GENUINE cross from below: before the cross bar the
# fast EMA sat under the slow EMA for at least N sessions and was at least D% below it.
# A 1-3 day dip-and-lift of an EMA that has been above for weeks is a whipsaw, not a
# crossover, and is how the tool used to flag "fresh" crosses that never happened.
#                 (min sessions below, min depth % below)
CROSS_RULES = {
    "ema2050":         (5, 0.5),
    "golden_cross":    (15, 1.0),   # 20/200
    "golden_cross_50": (20, 1.0),   # 50/200
    "recovery":        (15, 1.0),   # 20/200
}
# Stops: never inside one day's normal range, never so wide the trade stops being a swing.
MIN_STOP_ATR      = 1.0     # stop at least 1 x ATR(14) below entry (tighter stops get hit by noise)
MAX_RISK_PCT      = 10.0    # swing sections: skip a signal whose stop is > 10% below entry
MAX_RISK_PCT_POS  = 12.0    # positional-type sections (weeks-months holds)
POSITIONAL_TYPES  = {"positional", "golden_cross", "golden_cross_50", "fair_value"}
SUPPORT_CONFIRM_EXPIRY = 5  # confirmation buy-stops stay valid a full week (you review weekly)
# Partial-bar guard: a bar dated today (New York) is only used once the session is over.
US_CLOSE_SETTLE = (16, 20)  # 16:20 New York
RETRY_MIN_TICKERS = 10        # retry the download once if this many stocks came back broken / behind
RETRY_WAIT_SECONDS = 60

# ----------------------------------------------------------------------------
# Monthly leaders: the strongest stocks of the month for swing trading (leaders.py)
# ----------------------------------------------------------------------------
# Selection is ONCE A MONTH, on the first completed session of a new month, and never
# less than LEADERS_MIN_SESSIONS sessions after the previous selection. Mid-month the
# list only shrinks (trend breaks); it is never topped up.
LEADERS_SIZE           = {"Favorable": 8, "Neutral": 6, "Adverse": 4}   # list size by market regime at selection
LEADERS_HOLD_RANK      = 20     # a member stays at the next selection while ranked inside the top 20 (hysteresis)
LEADERS_MIN_SESSIONS   = 10     # a list lives at least 10 sessions (a list built late in a month is kept through the next)
LEADERS_MIN_RS         = 70     # RS rating gate (percentile of weighted 3/6/9/12-month momentum)
LEADERS_MAX_DRAWDOWN   = 25     # % below the 3-month high: deeper = broken base, not a leader
LEADERS_MAX_DROP_PCT   = 12     # mid-month removal: close > 12% below the high since selection
LEADERS_GAP_DOWN_PCT   = 8      # mid-month removal: single-day gap down >= 8%
LEADERS_MAX_PER_SECTOR = 2
LEADERS_HISTORY_MONTHS = 12
LEADERS_PREWARM        = 40     # top template passers whose fundamentals are kept cached for the next selection
LEADERS_EARNINGS_DAYS  = 10     # flag members reporting within 10 calendar days
LEADER_LIMIT_EXPIRY    = 5      # pullback buy-limit at the 20 EMA stays valid 5 sessions

# ----------------------------------------------------------------------------
# Bases at support (consolidation / double bottom) and VCP forming (patterns.py)
# ----------------------------------------------------------------------------
BASE_RS_MIN            = 40     # bases often form after a pullback, so RS gate is looser than breakouts
BASE_DB_MIN_SMA200     = 0.90   # double bottom: 2nd low >= 90% of the (rising) 200 SMA: a dip in an uptrend
BASE_CONFLUENCE_PCT    = 2.0    # support counts as "strong" when a 3+ touch level or the 50/200 SMA is within 2%
BASE_MIN_SHOW_SCORE    = 50
MAX_BASES_SHOWN        = 10
NECKLINE_ORDER_EXPIRY  = 10     # double-bottom neckline buy-stop valid 10 sessions
VCP_RS_MIN             = 70     # VCPs are leaders' patterns: top 30% RS only
VCP_MAX_FROM_HIGH_PCT  = 25     # pivot within 25% of the 52-week high
VCP_MIN_SHOW_SCORE     = 55
MAX_VCP_SHOWN          = 8
VCP_ORDER_EXPIRY       = 10     # pivot buy-stop valid 10 sessions

# ----------------------------------------------------------------------------
# Swing tool structure and weekly execution (Dec 2026 review)
# ----------------------------------------------------------------------------
# Sections switched off (no plans, no trade log, no Action Plan, not shown). Their
# detection code is kept, so any of them can be re-enabled by removing it here.
SWING_DISABLED   = {"ema2050", "supertrend", "recovery", "support", "reversal", "mtf_rsi"}
# Positional trading: shown in a separate area at the end, with their own scoreboards,
# but they never feed the swing Action Plan.
POSITIONAL_AREA  = {"positional", "golden_cross", "fair_value", "golden_cross_50"}
COUNTER_TREND    = {"early_reversal"}
MAX_COUNTER_TREND = 1            # at most one counter-trend idea among the TAKE picks
WEEKLY_ORDER_SESSIONS = 5        # every order is valid at least a full week
MIN_RISK_PCT     = 4.0           # stop >= 4% below entry -> TP1 (2R) >= 8%: moves worth the costs
STOP_LIMIT_PCT   = 1.5           # breakout buy-stops become stop-limits 1.5% above the trigger
STOP_LIMIT_STRATEGIES = {"watchlist", "resistance", "vcp"}
TIME_STOP_SESSIONS = 15          # close a trade that has not reached TP1 within 15 sessions
TRACK_MIN_CLOSED = 30            # a section's record counts in the Action Plan only after 30 closed trades
BASELINE_PER_DAY = 5             # random liquid stocks "bought" daily with the same rules, as a yardstick
TRADE_LOG_VERSION = 2            # v2 = log restarted on the audited logic; v1 kept in trade_log_pre_audit.json
RESISTANCE_MAX_RANGE_10D = 8.0   # near-resistance needs tightness: 10-day range <= 8% ...
RESISTANCE_ATR_CONTRACTION = 0.85  # ... or ATR(14) <= 85% of its value 20 sessions ago

# Trade log with outcome tracking for every section
CROSSOVER_LOG_RETENTION_DAYS = 45   # retention (by signal date) for the whole trade log
PENDING_EXPIRY_SESSIONS      = 10   # unfilled buy-stop / buy-limit orders expire after this

# ----------------------------------------------------------------------------
# ACTION PLAN — your trading rules. The plan turns all sections into at most a
# handful of ready-to-place orders sized to these inputs.
# ----------------------------------------------------------------------------
TRADE_SIZE_USD           = 500    # position size per trade (notional cap)
RISK_PER_TRADE_USD       = 50     # maximum loss per trade if the stop is hit
MAX_POSITIONS            = 5      # never more than this many open trades
REGIME_MAX_POSITIONS     = {"Favorable": 5, "Neutral": 3, "Adverse": 1}   # cap by market regime
ALLOW_FRACTIONAL_SHARES  = False  # True if your broker buys fractional US shares
ACTION_PLAN_CANDIDATES   = 10     # ranked list shown (picks + bench); your browser trims to free slots
MAX_PER_SECTOR           = 2      # diversification (ignored for unknown sectors)
MARKET_ENTRY_VALID_SESSIONS = 2   # "enter at market" ideas go stale after 2 sessions
MAX_CHASE_PCT            = 3.0    # skip if price already > 3% beyond the planned entry
EARNINGS_LOOKAHEAD_DAYS  = 21     # no new swing entry with earnings inside ~3 weeks (a full holding period)
EARNINGS_MAX_LOOKUPS     = 20     # Yahoo calendar calls per run (top candidates only)
EARNINGS_CACHE_DAYS      = 3

# Score scale per strategy, so different sections can be ranked on one scale
STRATEGY_MAX_SCORE = {
    "breakout": 180, "watchlist": 112, "resistance": 142, "retest": 132, "holding": 132,
    "supertrend": 122, "support": 122, "reversal": 147, "mtf_rsi": 147, "recovery": 142,
    "positional": 132, "golden_cross": 132, "ema2050": 100, "early_reversal": 120,
    "fair_value": 100, "golden_cross_50": 130, "leader": 100, "base_support": 100, "vcp": 100,
}

# Prior quality weight per strategy: how much a section's raw strength counts before
# its own track record exists. Gated, confirmed setups weigh 1.0; looser or earlier-
# stage ones less. The simple 20/50 cross (uptrend filter only) is discounted most, so a merely fresh cross
# cannot outrank a filtered breakout. The scoreboard bonus (±10) adjusts this over time.
STRATEGY_PRIOR = {
    "breakout": 1.0, "retest": 1.0, "watchlist": 0.9, "supertrend": 0.9, "positional": 0.9,
    "golden_cross": 0.9, "resistance": 0.85, "holding": 0.85, "support": 0.85, "mtf_rsi": 0.85,
    "reversal": 0.8, "recovery": 0.75, "ema2050": 0.7, "early_reversal": 0.8,
    "fair_value": 0.8, "golden_cross_50": 0.9, "leader": 0.85, "base_support": 0.85, "vcp": 0.95,
}

# Which strategies feed each dashboard block's scoreboard and signal log
CATEGORY_STRATEGIES = {
    "breakout": ["breakout"], "watch": ["breakout", "watchlist", "resistance", "vcp"],   # breakouts shown inside "watch" "retest": ["retest", "holding"],
    "trend": ["supertrend"], "pullback": ["support", "reversal", "mtf_rsi"], "recovery": ["recovery"],
    "positional": ["positional", "golden_cross"], "ema2050": ["ema2050"], "earlyrev": ["early_reversal"],
    "value": ["fair_value", "golden_cross_50"],
    "leaders": ["leader"],
    "bases": ["base_support"],
    "baseline": ["baseline"],
}

# ----------------------------------------------------------------------------
# Data-health check. FAIL = stop before publishing (the workflow then commits
# nothing, so the previous good report stays live and no state is changed).
# WARN = publish with an amber banner describing the gaps.
# ----------------------------------------------------------------------------
HEALTH_FAIL_FETCH_RATE     = 0.80   # < 80% of tickers downloaded -> fail
HEALTH_WARN_FETCH_RATE     = 0.95   # < 95% -> warn
HEALTH_FAIL_STALE_SHARE    = 0.40   # > 40% of tickers behind SPY's latest bar -> fail
HEALTH_WARN_STALE_SHARE    = 0.10
HEALTH_WARN_REPAIRED_SHARE = 0.10   # > 10% needed a broken last bar removed -> warn
HEALTH_MIN_BREADTH_SAMPLE  = 50     # breadth plausibility checks need this many tickers

# Layer 4: trend context filter — a stock passes if all four hold
TREND_ABOVE_50_SMA = True
TREND_ABOVE_200_SMA = True
TREND_200_SMA_RISING = True
TREND_MAX_DISTANCE_FROM_52W_HIGH_PCT = 0.25   # within 25% of 52-week high

# Layer 5: behavioral filter
BEHAVIORAL_MAX_GAP_DOWN_PCT = -10.0            # exclude if any -10% gap in last 20 sessions
# Earnings-in-next-10-days filter: OFF by default. yfinance's earnings_dates
# is unreliable and adds ~1 extra network call per ticker (doubles scan time).
# Enable if you want the extra check; add your own delay if you hit rate limits.
ENABLE_EARNINGS_CHECK = False
LAYER5_EARNINGS_DAYS = 10        # (was a second EARNINGS_LOOKAHEAD_DAYS that silently overrode the one above)

# Setup scoring
SCORING = {
    "n_week_20":              10,
    "n_week_55":              20,
    "n_week_252":             30,
    "horizontal_resistance":  25,
    "volatility_contraction": 25,
    "vol_bonus_slope":        10,      # (vol_mult - 1.5) * slope, capped
    "vol_bonus_cap":          15,
    "base_length_divisor":    5,       # days_in_consolidation / divisor, capped
    "base_length_cap":        10,
    "piotroski_multiplier":   2,       # piotroski * multiplier, capped
    "piotroski_cap":          18,
    "trend_context_bonus":    10,      # if 200 SMA rising AND close within 15% of 52w high
    "streak_per_day":         5,
    "streak_cap":             15,
    "rs_elite_bonus":         10,      # if ticker RS percentile >= 90
    "sector_top3_bonus":      5,       # if ticker's sector ranks top 3 of 11
    "momentum_full_bonus":    5,       # if all 4 momentum confluence checks pass
    "min_show_score":         40,
    "min_show_score_adverse": 75,      # raised bar when market breadth is Adverse
}

# ----------------------------------------------------------------------------
# Confluence layer thresholds
# ----------------------------------------------------------------------------

# Momentum confluence: RSI in-range, ADX trending, weekly MACD positive,
# price in upper 40% of 52W range. Require this many of 4 to pass.
MOMENTUM_MIN_PASS           = 3
MOMENTUM_RSI_MIN            = 50
MOMENTUM_RSI_MAX            = 75
MOMENTUM_ADX_MIN            = 20
MOMENTUM_RANGE_POSITION_MIN = 0.60  # top 40% of 52w range

# Relative strength percentile gate (vs eligible pool, 12-week return)
RS_LOOKBACK_WEEKS      = 12
RS_PERCENTILE_MIN      = 75   # top 25% of universe
RS_PERCENTILE_ELITE    = 90   # top 10% gets scoring bonus

# Sector regime gating via Sector SPDR ETFs
SECTOR_GATING_ENABLED  = True
SECTOR_RS_LOOKBACK_DAYS = 60
SECTOR_MAX_RANK        = 6   # only tickers in top 6 of 11 sectors
SECTOR_TOP_RANK        = 3   # top 3 sectors get scoring bonus

# Market regime gate (uses weekly breadth score)
BREADTH_ADVERSE_THRESHOLD = 4.0

# Sector SPDR ETFs — one per GICS sector
SECTOR_ETFS = {
    "XLK":  "Technology",
    "XLV":  "Health Care",
    "XLF":  "Financials",
    "XLY":  "Consumer Discretionary",
    "XLP":  "Consumer Staples",
    "XLI":  "Industrials",
    "XLE":  "Energy",
    "XLU":  "Utilities",
    "XLB":  "Materials",
    "XLRE": "Real Estate",
    "XLC":  "Communication Services",
}

# Map screener sector labels → ETF ticker. Covers common variants from
# Finviz, Stockanalysis, GICS. Lowercase match.
SECTOR_TO_ETF = {
    "technology": "XLK",
    "information technology": "XLK",
    "tech": "XLK",
    "health care": "XLV",
    "healthcare": "XLV",
    "financial": "XLF",
    "financials": "XLF",
    "financial services": "XLF",
    "consumer discretionary": "XLY",
    "consumer cyclical": "XLY",
    "consumer staples": "XLP",
    "consumer defensive": "XLP",
    "industrials": "XLI",
    "industrial": "XLI",
    "energy": "XLE",
    "utilities": "XLU",
    "basic materials": "XLB",
    "materials": "XLB",
    "real estate": "XLRE",
    "communication services": "XLC",
    "communications": "XLC",
}

# Stops and targets
STOP_PCT_BELOW_BREAKOUT = 0.07     # min(breakout * (1 - 0.07), 20-day swing low)
STOP_SWING_LOW_LOOKBACK = 20
TP1_R_MULTIPLE = 2.0
TP2_R_MULTIPLE = 3.0

# Market breadth score construction
BREADTH_ROC_LOOKBACK_DAYS = 14

# Report history retention
HISTORY_RETENTION_DAYS = 14

# Market index and volatility symbols
SPY_SYMBOL = "SPY"
VIX_SYMBOL = "^VIX"


# ============================================================================
# Utilities
# ============================================================================

def log(msg: str) -> None:
    ts = datetime.now().strftime("%H:%M:%S")
    print(f"[{ts}] {msg}", flush=True)


def load_eligible_universe() -> dict:
    if not ELIGIBLE_UNIVERSE_PATH.exists():
        sys.exit(
            f"ERROR: {ELIGIBLE_UNIVERSE_PATH} not found. "
            "Run refresh_universe.py first."
        )
    return json.loads(ELIGIBLE_UNIVERSE_PATH.read_text())


def _ny_now() -> datetime:
    return datetime.now(ZoneInfo("America/New_York"))


def nyse_holidays(year: int) -> set:
    """NYSE full-day holidays (weekend dates moved to the observed weekday)."""
    from datetime import date as _d
    def nth(month, weekday, n):            # n-th weekday of month (n = -1: last)
        if n > 0:
            d = _d(year, month, 1)
            d += timedelta(days=(weekday - d.weekday()) % 7)
            return d + timedelta(weeks=n - 1)
        d = _d(year, month + 1, 1) - timedelta(days=1) if month < 12 else _d(year, 12, 31)
        return d - timedelta(days=(d.weekday() - weekday) % 7)
    def observed(d):
        return d - timedelta(days=1) if d.weekday() == 5 else d + timedelta(days=1) if d.weekday() == 6 else d
    # Easter Sunday (anonymous Gregorian algorithm); Good Friday is two days earlier
    a = year % 19; b, c = divmod(year, 100); d, e = divmod(b, 4)
    f = (b + 8) // 25; g = (b - f + 1) // 3
    h = (19 * a + b - d - g + 15) % 30
    i, k = divmod(c, 4)
    l = (32 + 2 * e + 2 * i - h - k) % 7
    m = (a + 11 * h + 22 * l) // 451
    easter = _d(year, (h + l - 7 * m + 114) // 31, (h + l - 7 * m + 114) % 31 + 1)
    hol = {observed(_d(year, 1, 1)), nth(1, 0, 3), nth(2, 0, 3), easter - timedelta(days=2), nth(5, 0, -1),
           observed(_d(year, 6, 19)), observed(_d(year, 7, 4)), nth(9, 0, 1), nth(11, 3, 4), observed(_d(year, 12, 25))}
    return hol


def is_trading_day(d) -> bool:
    return d.weekday() < 5 and d not in nyse_holidays(d.year)


def expected_last_session(now_ny: datetime | None = None):
    """The most recent US session that should be complete and published by now."""
    now_ny = now_ny or _ny_now()
    d = now_ny.date()
    if not (is_trading_day(d) and (now_ny.hour, now_ny.minute) >= US_CLOSE_SETTLE):
        d -= timedelta(days=1)
        while not is_trading_day(d):
            d -= timedelta(days=1)
    return d


def fetch_prices(ticker: str, period: str = PRICE_HISTORY_PERIOD) -> pd.DataFrame | None:
    """Fetch daily OHLCV and clean the last rows. Yahoo's last row comes in four kinds:
      * a row dated after today (an announced dividend / event)  -> dropped, harmless
      * today's bar while the session is unfinished (manual run during or before US
        hours: a pre-market placeholder or a midday 'close')       -> dropped, harmless
      * a finished session whose volume is missing or zero         -> KEPT, previous
        day's volume filled in and flagged (dropping it would put the whole report a
        session behind for no reason)
      * a finished session with impossible prices (NaN, zero, close outside the
        day's range)                                               -> dropped, counted
    attrs: repaired_bars (genuinely broken), dropped_dates, volume_filled, expected_cut."""
    try:
        hist = yf.Ticker(ticker).history(period=period, auto_adjust=False)
        if hist is None or hist.empty or len(hist) < 60:
            return None
        today_ny = _ny_now().date()
        expected_cut = 0
        while len(hist) > 60 and pd.Timestamp(hist.index[-1]).date() > today_ny:
            hist = hist.iloc[:-1]
            expected_cut += 1
        if len(hist) > 60 and _session_unfinished(hist.index[-1]):
            hist = hist.iloc[:-1]
            expected_cut += 1
        repaired, dropped = 0, []
        volume_filled = False
        while repaired < 3 and len(hist) > 60:
            row = hist.iloc[-1]
            if _bad_prices(row):
                dropped.append(str(pd.Timestamp(hist.index[-1]).date()))
                hist = hist.iloc[:-1]
                repaired += 1
                continue
            v = row.get("Volume")
            if v is None or pd.isna(v) or v <= 0:
                prev = hist["Volume"].iloc[-2]
                if pd.notna(prev) and prev > 0:
                    hist = hist.copy()
                    hist.iloc[-1, hist.columns.get_loc("Volume")] = prev
                    volume_filled = True
                else:
                    dropped.append(str(pd.Timestamp(hist.index[-1]).date()))
                    hist = hist.iloc[:-1]
                    repaired += 1
                    continue
            break
        if len(hist) < 60 or _bad_prices(hist.iloc[-1]):
            return None
        # Partial-day guard for runs shortly after the close: a bar dated today with
        # under 30% of normal volume is still filling in; use the previous session.
        if len(hist) >= 22 and pd.Timestamp(hist.index[-1]).date() == today_ny and not volume_filled:
            avg_vol_20d = float(hist["Volume"].iloc[-21:-1].mean())
            last_vol = float(hist["Volume"].iloc[-1])
            if avg_vol_20d > 0 and last_vol < avg_vol_20d * 0.30:
                hist = hist.iloc[:-1]
                expected_cut += 1
        hist.attrs.update(repaired_bars=repaired, dropped_dates=dropped, volume_filled=volume_filled,
                          expected_cut=expected_cut)
        return hist
    except Exception:
        return None


def _session_unfinished(last_ts) -> bool:
    """True when `last_ts` is today's (New York) bar and the session has not settled yet."""
    try:
        now_ny = _ny_now()
        bar_day = pd.Timestamp(last_ts).date()
    except Exception:
        return False
    settled = (now_ny.hour, now_ny.minute) >= US_CLOSE_SETTLE
    return bar_day == now_ny.date() and not settled


def _bad_prices(row: pd.Series) -> bool:
    """True if a daily bar has missing/non-positive prices or a close outside its range."""
    o, h, l, c = (row.get(k) for k in ("Open", "High", "Low", "Close"))
    if any(v is None or pd.isna(v) or v <= 0 for v in (o, h, l, c)):
        return True
    return c > h * 1.02 or c < l * 0.98 or h < l


def _bad_bar(row: pd.Series) -> bool:
    """Kept for older callers: bad prices or missing volume."""
    return _bad_prices(row) or pd.isna(row.get("Volume"))


def assess_fetch_health(eligible_n: int, fetched: dict, no_data: list[str],
                        reference_date, expected_date=None) -> dict:
    """Run-level data checks after downloading. Returns level ok/warn/fail + reasons.
    reference_date = SPY's latest bar; expected_date = the session that should be
    complete by the clock (US holidays included)."""
    got = len(fetched)
    rate = got / eligible_n if eligible_n else 0.0
    stale = sorted(t for t, df in fetched.items() if df.index[-1].date() < reference_date)
    repaired = sorted(t for t, df in fetched.items() if df.attrs.get("repaired_bars", 0) > 0)
    vol_filled = sorted(t for t, df in fetched.items() if df.attrs.get("volume_filled"))
    stale_share = len(stale) / got if got else 1.0
    rep_share = len(repaired) / got if got else 0.0
    behind = expected_date is not None and reference_date < expected_date
    fail, warn, info = [], [], []
    if rate < HEALTH_FAIL_FETCH_RATE:
        fail.append(f"only {got}/{eligible_n} tickers downloaded ({rate:.0%}); Yahoo is likely throttling or down")
    elif rate < HEALTH_WARN_FETCH_RATE:
        warn.append(f"{eligible_n - got} of {eligible_n} tickers returned no data ({1 - rate:.0%})")
    if behind:
        warn.append(f"this report is one session behind: Yahoo had not published the {expected_date} session when the scan "
                    f"ran, so everything uses the {reference_date} close. Weekend orders stay valid; re-run the workflow later "
                    f"for fresh numbers")
    if stale_share > HEALTH_FAIL_STALE_SHARE:
        fail.append(f"{len(stale)}/{got} tickers' latest bar is older than SPY's ({reference_date}); prices are stale")
    elif stale_share > HEALTH_WARN_STALE_SHARE:
        warn.append(f"{len(stale)} tickers have no bar for {reference_date} yet (scored on their previous session)")
    if rep_share > HEALTH_WARN_REPAIRED_SHARE:
        warn.append(f"{len(repaired)} tickers had a broken bar for a finished session (impossible prices; removed, previous "
                    f"session used for those stocks only)")
    if vol_filled:
        info.append(f"{len(vol_filled)} tickers came without the latest session's volume; prices are current, the previous "
                    f"day's volume was used for that one day (no effect on the signals)")
    return {
        "level": "fail" if fail else ("warn" if warn else "ok"),
        "fail": fail, "warn": warn, "info": info,
        "eligible": eligible_n, "fetched": got, "fetch_rate": round(rate * 100, 1),
        "no_data": sorted(no_data), "stale": stale, "repaired": repaired, "volume_filled": vol_filled,
        "reference_date": str(reference_date), "expected_date": None if expected_date is None else str(expected_date),
        "behind": bool(behind),
    }

def assess_breadth_plausibility(breadth: dict) -> list[str]:
    """Catch internally contradictory breadth (a sign of broken price data)."""
    raw = breadth.get("raw", {})
    n = raw.get("sample_size", 0)
    if n < HEALTH_MIN_BREADTH_SAMPLE:
        return []
    a50, a200 = raw.get("pct_above_50_sma", 50), raw.get("pct_above_200_sma", 50)
    hi, lo = raw.get("new_52w_highs", 0), raw.get("new_52w_lows", 0)
    problems = []
    if a50 == 0 and a200 == 0:
        problems.append(f"0% of {n} stocks are above their 50- or 200-day average, which is implausible")
    share_hi = hi / (hi + lo) if (hi + lo) else 0.5
    if hi + lo >= 10 and share_hi >= 0.83 and a50 < 10:
        problems.append(f"new highs dominate ({hi} vs {lo} lows) while only {a50}% are above the 50-day average")
    if hi + lo >= 10 and share_hi <= 0.17 and a50 > 90:
        problems.append(f"new lows dominate ({lo} vs {hi} highs) while {a50}% are above the 50-day average")
    return problems


def abort_unhealthy(reasons: list[str]) -> None:
    log("=" * 70)
    log("DATA HEALTH CHECK FAILED — not publishing this run:")
    for r in reasons:
        log(f"  • {r}")
    log("Nothing is committed: the previous good report stays live and no history,")
    log("archive or log is changed. Re-run later from the Actions tab.")
    log("=" * 70)
    print(f"::error::Data health check failed: {'; '.join(reasons)}")
    sys.exit(1)


# ============================================================================
# Layer 4: Trend context filter
# ============================================================================

def passes_trend_filter(prices: pd.DataFrame, spy: pd.DataFrame) -> tuple[bool, dict]:
    """All four trend conditions must hold."""
    ctx = {}
    close_now = float(prices["Close"].iloc[-1])

    sma_50 = patterns.sma(prices["Close"], 50)
    sma_200 = patterns.sma(prices["Close"], 200)
    if sma_50.isna().iloc[-1] or sma_200.isna().iloc[-1]:
        return False, ctx

    above_50 = close_now > float(sma_50.iloc[-1])
    above_200 = close_now > float(sma_200.iloc[-1])
    sma_200_rising = patterns.is_sma_rising(sma_200, lookback=20)
    high_prox = patterns.high_52w_proximity(prices)
    near_52w = high_prox is not None and (1 - high_prox) <= TREND_MAX_DISTANCE_FROM_52W_HIGH_PCT

    ctx = {
        "above_50_sma": above_50,
        "above_200_sma": above_200,
        "sma_200_rising": sma_200_rising,
        "high_52w_proximity": round(high_prox, 3) if high_prox else None,
        "rs_12w_vs_spy_pct": patterns.relative_strength_pct(prices, spy, 12),
        "rs_26w_vs_spy_pct": patterns.relative_strength_pct(prices, spy, 26),
    }

    passes = (
        (not TREND_ABOVE_50_SMA or above_50)
        and (not TREND_ABOVE_200_SMA or above_200)
        and (not TREND_200_SMA_RISING or sma_200_rising)
        and near_52w
    )
    return passes, ctx


# ============================================================================
# Layer 5: Behavioral filter
# ============================================================================

def _has_earnings_soon(ticker: str) -> bool:
    """Best-effort check via yfinance.earnings_dates.
    Returns True only if we're confident earnings are within lookahead window.
    On any uncertainty (empty data, exceptions), returns False to keep the stock in.
    """
    try:
        edates = yf.Ticker(ticker).earnings_dates
        if edates is None or edates.empty:
            return False
        now = pd.Timestamp.now(tz=edates.index.tz) if edates.index.tz else pd.Timestamp.now()
        horizon = now + pd.Timedelta(days=LAYER5_EARNINGS_DAYS)
        upcoming = edates[(edates.index >= now) & (edates.index <= horizon)]
        return not upcoming.empty
    except Exception:
        return False


def passes_behavioral_filter(prices: pd.DataFrame, ticker: str) -> tuple[bool, dict]:
    worst_gap = patterns.worst_recent_gap_down_pct(prices)
    earnings_soon = _has_earnings_soon(ticker) if ENABLE_EARNINGS_CHECK else False
    ctx = {"worst_gap_down_pct_20d": round(worst_gap, 2), "earnings_within_10d": earnings_soon}
    passes = (worst_gap > BEHAVIORAL_MAX_GAP_DOWN_PCT) and (not earnings_soon)
    return passes, ctx


# ============================================================================
# Confluence layer: momentum, relative strength, sector regime
# ============================================================================

def passes_momentum_confluence(prices: pd.DataFrame) -> tuple[bool, dict]:
    """4-check momentum confluence. Returns (bool, dict of per-check results).

    Pass requires >= MOMENTUM_MIN_PASS of 4:
      1. RSI(14) in [50, 75] range (strong but not extended)
      2. ADX(14) >= 20 (actually trending)
      3. Weekly MACD histogram > 0 (higher-timeframe alignment)
      4. Price in top 40% of 52-week range (already in strength)
    """
    checks = {"rsi": False, "adx": False, "weekly_macd": False, "range_pos": False}

    # RSI
    try:
        rsi_series = patterns.rsi(prices["Close"], 14)
        rsi_val = float(rsi_series.iloc[-1])
        checks["rsi"] = MOMENTUM_RSI_MIN <= rsi_val <= MOMENTUM_RSI_MAX
    except Exception:
        rsi_val = None

    # ADX
    try:
        adx_series = patterns.adx(prices, 14)
        adx_val = float(adx_series.iloc[-1])
        checks["adx"] = adx_val >= MOMENTUM_ADX_MIN
    except Exception:
        adx_val = None

    # Weekly MACD histogram
    try:
        weekly_closes = prices["Close"].resample("W").last().dropna()
        if len(weekly_closes) >= 30:
            _, _, hist = patterns.macd(weekly_closes)
            hist_val = float(hist.iloc[-1])
            checks["weekly_macd"] = hist_val > 0
        else:
            hist_val = None
    except Exception:
        hist_val = None

    # 52-week range position
    range_pos = patterns.range_position_52w(prices)
    checks["range_pos"] = (range_pos is not None and range_pos >= MOMENTUM_RANGE_POSITION_MIN)

    pass_count = sum(checks.values())
    ctx = {
        "checks": checks,
        "pass_count": pass_count,
        "rsi_14": round(rsi_val, 2) if rsi_val is not None else None,
        "adx_14": round(adx_val, 2) if adx_val is not None else None,
        "weekly_macd_hist": round(hist_val, 4) if hist_val is not None else None,
        "range_position_52w": round(range_pos, 3) if range_pos is not None else None,
    }
    return pass_count >= MOMENTUM_MIN_PASS, ctx


def compute_ticker_rs(stock: pd.DataFrame, spy: pd.DataFrame) -> float | None:
    """Stock total return minus SPY total return over RS_LOOKBACK_WEEKS."""
    sessions = RS_LOOKBACK_WEEKS * 5
    if len(stock) < sessions + 1 or len(spy) < sessions + 1:
        return None
    stock_ret = float(stock["Close"].iloc[-1] / stock["Close"].iloc[-(sessions + 1)] - 1)
    spy_ret = float(spy["Close"].iloc[-1] / spy["Close"].iloc[-(sessions + 1)] - 1)
    return (stock_ret - spy_ret) * 100


def compute_rs_percentiles(ticker_rs: dict[str, float]) -> dict[str, float]:
    """Convert raw RS values to percentile ranks (0-100) across the universe."""
    valid = {t: v for t, v in ticker_rs.items() if v is not None}
    if not valid:
        return {}
    sorted_items = sorted(valid.items(), key=lambda kv: kv[1])
    n = len(sorted_items)
    if n == 1:
        return {sorted_items[0][0]: 50.0}
    return {t: round(100.0 * i / (n - 1), 1) for i, (t, _) in enumerate(sorted_items)}


def fetch_sector_etfs() -> dict[str, pd.DataFrame]:
    """Fetch prices for all 11 Sector SPDR ETFs."""
    etfs: dict[str, pd.DataFrame] = {}
    for ticker in SECTOR_ETFS:
        prices = fetch_prices(ticker, period="6mo")
        if prices is not None:
            etfs[ticker] = prices
        time.sleep(YFINANCE_DELAY_SECONDS)
    return etfs


def compute_sector_rs(sector_etfs: dict[str, pd.DataFrame], spy: pd.DataFrame) -> dict[str, float]:
    """Return {etf_ticker: 60-day return minus SPY 60-day return} in percent."""
    if spy is None or len(spy) < SECTOR_RS_LOOKBACK_DAYS + 1:
        return {}
    spy_ret = float(spy["Close"].iloc[-1] / spy["Close"].iloc[-(SECTOR_RS_LOOKBACK_DAYS + 1)] - 1)
    out: dict[str, float] = {}
    for etf, prices in sector_etfs.items():
        if prices is None or len(prices) < SECTOR_RS_LOOKBACK_DAYS + 1:
            continue
        etf_ret = float(prices["Close"].iloc[-1] / prices["Close"].iloc[-(SECTOR_RS_LOOKBACK_DAYS + 1)] - 1)
        out[etf] = round((etf_ret - spy_ret) * 100, 2)
    return out


def rank_sectors(sector_rs: dict[str, float]) -> dict[str, int]:
    """Rank ETFs 1 (strongest) to N (weakest) by RS."""
    if not sector_rs:
        return {}
    sorted_etfs = sorted(sector_rs.items(), key=lambda kv: kv[1], reverse=True)
    return {etf: rank + 1 for rank, (etf, _) in enumerate(sorted_etfs)}


def sector_etf_for(sector_label: str) -> str | None:
    """Map a free-text sector label (from the CSV) to an ETF ticker. None if unknown."""
    if not sector_label:
        return None
    return SECTOR_TO_ETF.get(sector_label.strip().lower())


def passes_sector_gate(sector_label: str, sector_ranks: dict[str, int]) -> tuple[bool, int | None]:
    """True if ticker's sector ranks <= SECTOR_MAX_RANK. Unmapped sectors pass."""
    etf = sector_etf_for(sector_label)
    if etf is None:
        return True, None  # don't gate what we can't measure
    rank = sector_ranks.get(etf)
    if rank is None:
        return True, None
    return rank <= SECTOR_MAX_RANK, rank



def sector_rank_ok(rank: int | None, max_rank: int) -> bool:
    """Sector check for elite / recovery filters. A missing rank (sector not in
    the CSV, or not mappable to a SPDR ETF) is NOT gated, consistent with
    passes_sector_gate. Without this, a CSV lacking a Sector column makes every
    elite filter fail and the "today" sections are permanently empty."""
    return rank is None or rank <= max_rank

# ============================================================================
# Setup scoring
# ============================================================================

def compute_score(
    patterns_result: dict,
    piotroski: int | None,
    trend_ctx: dict,
    days_in_consolidation: int,
    days_on_report: int,
    *,
    rs_percentile: float | None = None,
    sector_rank: int | None = None,
    momentum_pass_count: int = 0,
) -> tuple[float, dict]:
    """Composite 0-100+ score with confluence bonuses. Returns (score, breakdown)."""
    breakdown = {}
    total = 0.0

    # Pattern base points (summed if multiple triggered)
    for key in ("n_week_20", "n_week_55", "n_week_252",
                "horizontal_resistance", "volatility_contraction"):
        if patterns_result[key]["triggered"]:
            pts = SCORING[key]
            breakdown[key] = pts
            total += pts

    # Volume bonus (use the max volume multiple across triggered patterns)
    vol_mults = [
        p["volume_multiple"]
        for p in patterns_result.values()
        if p.get("triggered") and "volume_multiple" in p
    ]
    if vol_mults:
        max_vol = max(vol_mults)
        vol_bonus = min((max_vol - 1.5) * SCORING["vol_bonus_slope"], SCORING["vol_bonus_cap"])
        vol_bonus = max(0, vol_bonus)
        breakdown["volume_bonus"] = round(vol_bonus, 1)
        total += vol_bonus

    # Base length bonus
    base_bonus = min(days_in_consolidation / SCORING["base_length_divisor"], SCORING["base_length_cap"])
    breakdown["base_length_bonus"] = round(base_bonus, 1)
    total += base_bonus

    # Piotroski bonus
    if piotroski is not None:
        p_bonus = min(piotroski * SCORING["piotroski_multiplier"], SCORING["piotroski_cap"])
        breakdown["piotroski_bonus"] = round(p_bonus, 1)
        total += p_bonus

    # Trend-context bonus (only if 200 SMA rising AND close within 15% of 52W high)
    hp = trend_ctx.get("high_52w_proximity")
    if trend_ctx.get("sma_200_rising") and hp is not None and hp >= 0.85:
        breakdown["trend_context_bonus"] = SCORING["trend_context_bonus"]
        total += SCORING["trend_context_bonus"]

    # Multi-day streak bonus
    if days_on_report > 1:
        streak_bonus = min((days_on_report - 1) * SCORING["streak_per_day"], SCORING["streak_cap"])
        breakdown["streak_bonus"] = streak_bonus
        total += streak_bonus

    # Confluence bonuses
    if rs_percentile is not None and rs_percentile >= RS_PERCENTILE_ELITE:
        breakdown["rs_elite_bonus"] = SCORING["rs_elite_bonus"]
        total += SCORING["rs_elite_bonus"]
    if sector_rank is not None and sector_rank <= SECTOR_TOP_RANK:
        breakdown["sector_top3_bonus"] = SCORING["sector_top3_bonus"]
        total += SCORING["sector_top3_bonus"]
    if momentum_pass_count >= 4:
        breakdown["momentum_full_bonus"] = SCORING["momentum_full_bonus"]
        total += SCORING["momentum_full_bonus"]

    return round(total, 1), breakdown


# ============================================================================
# Stops and targets
# ============================================================================

def compute_stop_and_targets(prices: pd.DataFrame, patterns_result: dict) -> dict:
    """Stop = the TIGHTER of (breakout * 0.93) and (20-day swing low).

    Rationale: 7% below the breakout is a hard risk cap; the swing low is used
    if it sits ABOVE that level (tighter stop, better R:R). If the swing low
    is far below breakout, we ignore it — a 15%+ stop is too much risk for a
    swing trade. TPs at 2R and 3R off entry (current close).
    """
    close_now = float(prices["Close"].iloc[-1])
    # Prefer the highest triggered breakout level as reference
    breakout_levels = []
    for p in patterns_result.values():
        if not p.get("triggered"):
            continue
        for key in ("breakout_level", "resistance_level", "range_high"):
            if key in p:
                breakout_levels.append(p[key])
    breakout_level = max(breakout_levels) if breakout_levels else close_now

    stop_pct = breakout_level * (1 - STOP_PCT_BELOW_BREAKOUT)
    swing_low_val = patterns.swing_low(prices, STOP_SWING_LOW_LOOKBACK) or stop_pct
    # Take the tighter (higher) of the two — caps risk while respecting a tight base
    stop = max(stop_pct, swing_low_val)
    # Guard: stop must be strictly below current close
    if stop >= close_now:
        stop = close_now * (1 - STOP_PCT_BELOW_BREAKOUT)

    risk = close_now - stop
    tp1 = close_now + TP1_R_MULTIPLE * risk
    tp2 = close_now + TP2_R_MULTIPLE * risk

    return {
        "entry": round(close_now, 2),
        "stop": round(stop, 2),
        "tp1": round(tp1, 2),
        "tp2": round(tp2, 2),
        "breakout_level_used": round(breakout_level, 2),
    }


# ============================================================================
# Watchlist — swing-ready stocks without a fired pattern
# ============================================================================

def compute_watchlist_setup(prices: pd.DataFrame, lookback: int = 20) -> dict | None:
    """Compute the pending breakout setup for a watchlist ticker.

    Trigger = nearest resistance (20-day high; falls back to 55-day if already
    above). Stop = tighter of (trigger × 0.93) or 20-day swing low. TPs at 2R
    and 3R from the pending trigger. Returns None if we can't locate a sensible
    trigger above current price.
    """
    if len(prices) < 60:
        return None
    close_now = float(prices["Close"].iloc[-1])

    trigger = float(prices["High"].iloc[-(lookback + 1):-1].max())
    if trigger <= close_now:
        # Already above 20-day high — try 55-day as the next natural resistance
        trigger = float(prices["High"].iloc[-(55 + 1):-1].max())
        if trigger <= close_now:
            return None  # trading above all nearby resistance; no clean pending trigger

    swing_low = float(prices["Low"].iloc[-lookback:].min())
    stop = max(trigger * 0.93, swing_low)
    if stop >= trigger:
        stop = trigger * 0.93
    risk = trigger - stop
    pct_to_trigger = (trigger - close_now) / close_now * 100

    return {
        "current": round(close_now, 2),
        "trigger": round(trigger, 2),
        "stop_pending": round(stop, 2),
        "tp1_pending": round(trigger + 2 * risk, 2),
        "tp2_pending": round(trigger + 3 * risk, 2),
        "pct_to_trigger": round(pct_to_trigger, 2),
    }


def compute_watchlist_score(
    *,
    rs_percentile: float | None,
    momentum_passes: int,
    sector_rank: int | None,
    accumulation_days: int,
    range_52w_position: float | None,
) -> tuple[float, dict]:
    """Composite watchlist quality score (0 to ~112).

    Weights:
      RS strength         up to 50 (rs_percentile / 2)
      Momentum confluence up to 20 (5 per check passed)
      Sector strength     up to 12 (based on rank 1-7)
      Accumulation days   up to 20 (2 per day, cap 10 days)
      52W position bonus      +10 if ≥ 75% up the range
    """
    breakdown = {}
    total = 0.0

    if rs_percentile is not None:
        pts = round(rs_percentile / 2, 1)
        breakdown["rs_strength"] = pts
        total += pts

    mom_pts = momentum_passes * 5
    breakdown["momentum"] = mom_pts
    total += mom_pts

    if sector_rank is not None and sector_rank <= 7:
        sec_pts = (8 - sector_rank) * 2
        # Rank 1 -> 14, rank 7 -> 2. Clamp at 12 for consistency.
        sec_pts = min(sec_pts, 12)
        breakdown["sector_strength"] = sec_pts
        total += sec_pts

    acc_pts = min(accumulation_days, 10) * 2
    breakdown["accumulation"] = acc_pts
    total += acc_pts

    if range_52w_position is not None and range_52w_position >= 0.75:
        breakdown["range_52w_bonus"] = 10
        total += 10

    return round(total, 1), breakdown


# ============================================================================
# Watchlist archive (parallel to signals_archive)
# ============================================================================

def load_watchlist_archive() -> list[dict]:
    if not WATCHLIST_ARCHIVE_PATH.exists():
        return []
    try:
        data = json.loads(WATCHLIST_ARCHIVE_PATH.read_text())
        return data.get("watchlist", []) if isinstance(data, dict) else []
    except Exception:
        return []


def save_watchlist_archive(archive: list[dict]) -> None:
    WATCHLIST_ARCHIVE_PATH.parent.mkdir(parents=True, exist_ok=True)
    WATCHLIST_ARCHIVE_PATH.write_text(json.dumps({"watchlist": archive}, indent=2))


def update_watchlist_archive(
    archive: list[dict], todays_watchlist: list[dict], today_str: str
) -> list[dict]:
    cutoff = (
        datetime.utcnow() - timedelta(days=ARCHIVE_RETENTION_DAYS)
    ).strftime("%Y-%m-%d")
    archive = [
        s for s in archive
        if s.get("date", "") >= cutoff and s.get("date") != today_str
    ]
    for w in todays_watchlist:
        archive.append({
            "date": today_str,
            "ticker": w["ticker"],
            "name": w.get("name", ""),
            "sector": w.get("sector", "Unknown"),
            "sector_rank": w.get("sector_rank"),
            "watchlist_score": w["watchlist_score"],
            "rs_percentile": w.get("rs_percentile"),
            "momentum_passes": w.get("momentum_passes", 0),
            "accumulation_days": w.get("accumulation_days", 0),
            "range_52w_position": w.get("range_52w_position"),
            "current": w.get("current"),
            "trigger": w.get("trigger"),
            "stop_pending": w.get("stop_pending"),
            "tp1_pending": w.get("tp1_pending"),
            "tp2_pending": w.get("tp2_pending"),
            "pct_to_trigger": w.get("pct_to_trigger"),
            "piotroski": w.get("piotroski"),
            "plan": w.get("plan"), "shown": bool(w.get("shown")),
        })
    return archive


def compute_recent_quality_watchlist(archive: list[dict], n: int = WATCHLIST_RECENT_TOP_N) -> list[dict]:
    """Composite-ranked top N unique watchlist tickers from the archive.

    Only tickers whose best watchlist_score ever met WATCHLIST_QUALITY_THRESHOLD
    are eligible. Uses the same recency + appearance + accumulation weighting
    philosophy as compute_recent_high_quality, adapted for watchlist fields.
    """
    if not archive:
        return []

    today = datetime.utcnow().date()
    by_ticker: dict[str, dict] = {}
    for s in archive:
        t = s.get("ticker")
        if not t:
            continue
        score = float(s.get("watchlist_score", 0))
        date_str = s.get("date", "")

        if t not in by_ticker:
            by_ticker[t] = {
                "ticker": t,
                "name": s.get("name", ""),
                "sector": s.get("sector", "Unknown"),
                "sector_rank": s.get("sector_rank"),
                "best_score": score,
                "best_score_date": date_str,
                "peak_current": s.get("current"),
                "peak_trigger": s.get("trigger"),
                "peak_stop_pending": s.get("stop_pending"),
                "peak_tp1_pending": s.get("tp1_pending"),
                "peak_tp2_pending": s.get("tp2_pending"),
                "peak_pct_to_trigger": s.get("pct_to_trigger"),
                "peak_rs_percentile": s.get("rs_percentile"),
                "peak_momentum_passes": s.get("momentum_passes", 0),
                "peak_accumulation_days": s.get("accumulation_days", 0),
                "piotroski": s.get("piotroski"),
                "appearances": 1,
                "latest_date": date_str,
            }
        else:
            agg = by_ticker[t]
            agg["appearances"] += 1
            if date_str > agg["latest_date"]:
                agg["latest_date"] = date_str
            if score > agg["best_score"]:
                agg["best_score"] = score
                agg["best_score_date"] = date_str
                agg["peak_current"] = s.get("current")
                agg["peak_trigger"] = s.get("trigger")
                agg["peak_stop_pending"] = s.get("stop_pending")
                agg["peak_tp1_pending"] = s.get("tp1_pending")
                agg["peak_tp2_pending"] = s.get("tp2_pending")
                agg["peak_pct_to_trigger"] = s.get("pct_to_trigger")
                agg["peak_rs_percentile"] = s.get("rs_percentile")
                agg["peak_momentum_passes"] = s.get("momentum_passes", 0)
                agg["peak_accumulation_days"] = s.get("accumulation_days", 0)
                if s.get("piotroski") is not None:
                    agg["piotroski"] = s.get("piotroski")

    eligible = [c for c in by_ticker.values() if c["best_score"] >= WATCHLIST_QUALITY_THRESHOLD]

    for c in eligible:
        try:
            latest = datetime.strptime(c["latest_date"], "%Y-%m-%d").date()
            days_since = (today - latest).days
        except (ValueError, TypeError):
            days_since = 999

        if days_since <= 7:
            recency = 15
        elif days_since <= 21:
            recency = 5
        else:
            recency = 0

        appearance_bonus = min(c["appearances"] * 2, 15)
        acc_bonus = min(c["peak_accumulation_days"], 10)

        c["keep_score"] = round(c["best_score"] + recency + appearance_bonus + acc_bonus, 1)

    eligible.sort(key=lambda c: c["keep_score"], reverse=True)
    return eligible[:n]


# ============================================================================
# Supertrend — daily chart, long state detection + scoring + archive
# ============================================================================

def compute_supertrend_score(
    *,
    st_state: dict,
    rs_percentile: float | None,
    momentum_passes: int,
    sector_rank: int | None,
    accumulation_days: int,
) -> tuple[float, dict]:
    """Composite Supertrend-long quality score (0 to ~122).

    Fresher flips are worth more (recent entries have the longest runway).
    Weights:
      Flip recency           up to 30 (today=30, 1-3d=25, 4-7d=15, 8-15d=5)
      RS strength            up to 50 (rs_percentile ÷ 2)
      Momentum confluence    up to 20 (5 per check passed)
      Sector strength        up to 12 (based on rank 1-7)
      Accumulation days      up to 10 (1 per day, cap at 10)
    """
    breakdown: dict = {}
    total = 0.0

    days_since = st_state.get("days_since_flip", 999)
    if days_since <= 1:
        recency = 30
    elif days_since <= 3:
        recency = 25
    elif days_since <= 7:
        recency = 15
    elif days_since <= 15:
        recency = 5
    else:
        recency = 0
    breakdown["flip_recency"] = recency
    total += recency

    if rs_percentile is not None:
        pts = round(rs_percentile / 2, 1)
        breakdown["rs_strength"] = pts
        total += pts

    mom_pts = momentum_passes * 5
    breakdown["momentum"] = mom_pts
    total += mom_pts

    if sector_rank is not None and sector_rank <= 7:
        sec_pts = (8 - sector_rank) * 2
        sec_pts = min(sec_pts, 12)
        breakdown["sector_strength"] = sec_pts
        total += sec_pts

    acc_pts = min(accumulation_days, 10)
    breakdown["accumulation"] = acc_pts
    total += acc_pts

    return round(total, 1), breakdown


def load_supertrend_archive() -> list[dict]:
    if not SUPERTREND_ARCHIVE_PATH.exists():
        return []
    try:
        data = json.loads(SUPERTREND_ARCHIVE_PATH.read_text())
        return data.get("supertrend", []) if isinstance(data, dict) else []
    except Exception:
        return []


def save_supertrend_archive(archive: list[dict]) -> None:
    SUPERTREND_ARCHIVE_PATH.parent.mkdir(parents=True, exist_ok=True)
    SUPERTREND_ARCHIVE_PATH.write_text(json.dumps({"supertrend": archive}, indent=2))


def update_supertrend_archive(
    archive: list[dict], todays_entries: list[dict], today_str: str
) -> list[dict]:
    cutoff = (
        datetime.utcnow() - timedelta(days=ARCHIVE_RETENTION_DAYS)
    ).strftime("%Y-%m-%d")
    archive = [
        s for s in archive
        if s.get("date", "") >= cutoff and s.get("date") != today_str
    ]
    for e in todays_entries:
        archive.append({
            "date": today_str,
            "ticker": e["ticker"],
            "name": e.get("name", ""),
            "sector": e.get("sector", "Unknown"),
            "sector_rank": e.get("sector_rank"),
            "supertrend_score": e["supertrend_score"],
            "rs_percentile": e.get("rs_percentile"),
            "momentum_passes": e.get("momentum_passes", 0),
            "accumulation_days": e.get("accumulation_days", 0),
            "close": e.get("close"),
            "supertrend_level": e.get("supertrend_level"),
            "stop_distance_pct": e.get("stop_distance_pct"),
            "days_since_flip": e.get("days_since_flip"),
            "flip_date": e.get("flip_date"),
            "piotroski": e.get("piotroski"),
            "plan": e.get("plan"), "shown": bool(e.get("shown")),
        })
    return archive


def compute_recent_quality_supertrend(archive: list[dict], n: int = SUPERTREND_RECENT_TOP_N) -> list[dict]:
    """Composite-ranked top N unique Supertrend-long tickers from the archive.

    Only tickers whose peak supertrend_score ever met SUPERTREND_QUALITY_THRESHOLD
    are eligible. Keep score adds recency, appearance, and accumulation bonuses.
    """
    if not archive:
        return []

    today = datetime.utcnow().date()
    by_ticker: dict[str, dict] = {}
    for s in archive:
        t = s.get("ticker")
        if not t:
            continue
        score = float(s.get("supertrend_score", 0))
        date_str = s.get("date", "")

        if t not in by_ticker:
            by_ticker[t] = {
                "ticker": t,
                "name": s.get("name", ""),
                "sector": s.get("sector", "Unknown"),
                "sector_rank": s.get("sector_rank"),
                "best_score": score,
                "best_score_date": date_str,
                "peak_close": s.get("close"),
                "peak_supertrend_level": s.get("supertrend_level"),
                "peak_stop_distance_pct": s.get("stop_distance_pct"),
                "peak_days_since_flip": s.get("days_since_flip"),
                "flip_date": s.get("flip_date"),
                "peak_rs_percentile": s.get("rs_percentile"),
                "peak_momentum_passes": s.get("momentum_passes", 0),
                "peak_accumulation_days": s.get("accumulation_days", 0),
                "piotroski": s.get("piotroski"),
                "appearances": 1,
                "latest_date": date_str,
            }
        else:
            agg = by_ticker[t]
            agg["appearances"] += 1
            if date_str > agg["latest_date"]:
                agg["latest_date"] = date_str
            if score > agg["best_score"]:
                agg["best_score"] = score
                agg["best_score_date"] = date_str
                agg["peak_close"] = s.get("close")
                agg["peak_supertrend_level"] = s.get("supertrend_level")
                agg["peak_stop_distance_pct"] = s.get("stop_distance_pct")
                agg["peak_days_since_flip"] = s.get("days_since_flip")
                agg["flip_date"] = s.get("flip_date")
                agg["peak_rs_percentile"] = s.get("rs_percentile")
                agg["peak_momentum_passes"] = s.get("momentum_passes", 0)
                agg["peak_accumulation_days"] = s.get("accumulation_days", 0)
                if s.get("piotroski") is not None:
                    agg["piotroski"] = s.get("piotroski")

    eligible = [c for c in by_ticker.values() if c["best_score"] >= SUPERTREND_QUALITY_THRESHOLD]

    for c in eligible:
        try:
            latest = datetime.strptime(c["latest_date"], "%Y-%m-%d").date()
            days_since = (today - latest).days
        except (ValueError, TypeError):
            days_since = 999

        if days_since <= 7:
            recency = 15
        elif days_since <= 21:
            recency = 5
        else:
            recency = 0

        appearance_bonus = min(c["appearances"] * 2, 15)
        acc_bonus = min(c["peak_accumulation_days"], 10)
        c["keep_score"] = round(c["best_score"] + recency + appearance_bonus + acc_bonus, 1)

    eligible.sort(key=lambda c: c["keep_score"], reverse=True)
    return eligible[:n]


# ============================================================================
# Recovery — 20 EMA crossing above 200 EMA from below, within distance window
# ============================================================================

def compute_recovery_score(
    *,
    recovery_state: dict,
    rs_percentile: float | None,
    momentum_passes: int,
    sector_rank: int | None,
    accumulation_days: int,
) -> tuple[float, dict]:
    """Composite recovery quality score (0 to ~142).

    Freshness and closeness to the 200 EMA weigh heavily — the whole point of
    this section is "stock just recovered, not yet extended".
    """
    breakdown: dict = {}
    total = 0.0

    days_since = recovery_state.get("days_since_cross", 999)
    if days_since <= 5:
        freshness = 30
    elif days_since <= 10:
        freshness = 25
    elif days_since <= 20:
        freshness = 15
    elif days_since <= 30:
        freshness = 5
    else:
        freshness = 0
    breakdown["freshness"] = freshness
    total += freshness

    dist = recovery_state.get("distance_pct", 999)
    if dist <= 3:
        closeness = 20
    elif dist <= 5:
        closeness = 15
    elif dist <= 7:
        closeness = 10
    elif dist <= 10:
        closeness = 5
    else:
        closeness = 0
    breakdown["closeness"] = closeness
    total += closeness

    if rs_percentile is not None:
        pts = round(rs_percentile / 2, 1)
        breakdown["rs_strength"] = pts
        total += pts

    mom_pts = momentum_passes * 5
    breakdown["momentum"] = mom_pts
    total += mom_pts

    if sector_rank is not None and sector_rank <= 7:
        sec_pts = (8 - sector_rank) * 2
        sec_pts = min(sec_pts, 12)
        breakdown["sector_strength"] = sec_pts
        total += sec_pts

    acc_pts = min(accumulation_days, 10)
    breakdown["accumulation"] = acc_pts
    total += acc_pts

    return round(total, 1), breakdown


def load_recovery_archive() -> list[dict]:
    if not RECOVERY_ARCHIVE_PATH.exists():
        return []
    try:
        data = json.loads(RECOVERY_ARCHIVE_PATH.read_text())
        return data.get("recovery", []) if isinstance(data, dict) else []
    except Exception:
        return []


def save_recovery_archive(archive: list[dict]) -> None:
    RECOVERY_ARCHIVE_PATH.parent.mkdir(parents=True, exist_ok=True)
    RECOVERY_ARCHIVE_PATH.write_text(json.dumps({"recovery": archive}, indent=2))


def update_recovery_archive(
    archive: list[dict], todays_entries: list[dict], today_str: str
) -> list[dict]:
    cutoff = (datetime.utcnow() - timedelta(days=ARCHIVE_RETENTION_DAYS)).strftime("%Y-%m-%d")
    archive = [s for s in archive if s.get("date", "") >= cutoff and s.get("date") != today_str]
    for e in todays_entries:
        archive.append({
            "date": today_str,
            "ticker": e["ticker"],
            "name": e.get("name", ""),
            "sector": e.get("sector", "Unknown"),
            "sector_rank": e.get("sector_rank"),
            "recovery_score": e["recovery_score"],
            "rs_percentile": e.get("rs_percentile"),
            "momentum_passes": e.get("momentum_passes", 0),
            "accumulation_days": e.get("accumulation_days", 0),
            "close": e.get("close"),
            "short_ema": e.get("short_ema"),
            "long_ema": e.get("long_ema"),
            "distance_pct": e.get("distance_pct"),
            "days_since_cross": e.get("days_since_cross"),
            "cross_date": e.get("recovery_cross_date"),
            "piotroski": e.get("piotroski"),
            "plan": e.get("plan"), "shown": bool(e.get("shown")),
        })
    return archive


def compute_recent_quality_recovery(archive: list[dict], n: int = RECOVERY_RECENT_TOP_N) -> list[dict]:
    """Composite-ranked top N unique recovery tickers from the 7-day archive."""
    if not archive:
        return []

    today = datetime.utcnow().date()
    by_ticker: dict[str, dict] = {}
    for s in archive:
        t = s.get("ticker")
        if not t:
            continue
        score = float(s.get("recovery_score", 0))
        date_str = s.get("date", "")

        if t not in by_ticker:
            by_ticker[t] = {
                "ticker": t,
                "name": s.get("name", ""),
                "sector": s.get("sector", "Unknown"),
                "sector_rank": s.get("sector_rank"),
                "best_score": score,
                "best_score_date": date_str,
                "peak_close": s.get("close"),
                "peak_short_ema": s.get("short_ema"),
                "peak_long_ema": s.get("long_ema"),
                "peak_distance_pct": s.get("distance_pct"),
                "peak_days_since_cross": s.get("days_since_cross"),
                "peak_rs_percentile": s.get("rs_percentile"),
                "peak_momentum_passes": s.get("momentum_passes", 0),
                "peak_accumulation_days": s.get("accumulation_days", 0),
                "piotroski": s.get("piotroski"),
                "appearances": 1,
                "latest_date": date_str,
            }
        else:
            agg = by_ticker[t]
            agg["appearances"] += 1
            if date_str > agg["latest_date"]:
                agg["latest_date"] = date_str
            if score > agg["best_score"]:
                agg["best_score"] = score
                agg["best_score_date"] = date_str
                agg["peak_close"] = s.get("close")
                agg["peak_short_ema"] = s.get("short_ema")
                agg["peak_long_ema"] = s.get("long_ema")
                agg["peak_distance_pct"] = s.get("distance_pct")
                agg["peak_days_since_cross"] = s.get("days_since_cross")
                agg["peak_rs_percentile"] = s.get("rs_percentile")
                agg["peak_momentum_passes"] = s.get("momentum_passes", 0)
                agg["peak_accumulation_days"] = s.get("accumulation_days", 0)
                if s.get("piotroski") is not None:
                    agg["piotroski"] = s.get("piotroski")

    eligible = [c for c in by_ticker.values() if c["best_score"] >= RECOVERY_QUALITY_THRESHOLD]

    for c in eligible:
        try:
            latest = datetime.strptime(c["latest_date"], "%Y-%m-%d").date()
            days_since = (today - latest).days
        except (ValueError, TypeError):
            days_since = 999
        recency = 15 if days_since <= 7 else (5 if days_since <= 21 else 0)
        appearance_bonus = min(c["appearances"] * 2, 15)
        acc_bonus = min(c["peak_accumulation_days"], 10)
        c["keep_score"] = round(c["best_score"] + recency + appearance_bonus + acc_bonus, 1)

    eligible.sort(key=lambda c: c["keep_score"], reverse=True)
    return eligible[:n]



# ============================================================================
# Support / resistance, break-and-retest, reversal — scoring helpers
# ============================================================================

def _sector_points(rank: int | None) -> float:
    if rank is None or rank > 7:
        return 0
    return min((8 - rank) * 2, 12)


def _closeness_points(distance_pct: float) -> float:
    if distance_pct <= 1.0:
        return 20
    if distance_pct <= 2.0:
        return 15
    if distance_pct <= SR_NEAR_PCT:
        return 10
    return 0


def passes_liquidity(prices: pd.DataFrame) -> tuple[bool, dict]:
    """Minimum price, share volume and dollar volume (20-session averages)."""
    if len(prices) < 21:
        return False, {}
    close = float(prices["Close"].iloc[-1])
    avg_vol = float(prices["Volume"].iloc[-20:].mean())
    avg_dollar = float((prices["Close"].iloc[-20:] * prices["Volume"].iloc[-20:]).mean())
    ok = close >= MIN_PRICE and avg_vol >= MIN_AVG_VOLUME and avg_dollar >= MIN_AVG_DOLLAR_VOLUME
    return ok, {"close": close, "avg_vol": avg_vol, "avg_dollar_vol": avg_dollar}


def liquidity_profile(ctx: dict) -> dict:
    """Display-ready liquidity levels for a ticker (from passes_liquidity ctx)."""
    dollar = ctx.get("avg_dollar_vol", 0.0)
    tier = next((name for floor, name in LIQUIDITY_TIERS if dollar >= floor), "Below minimum")
    return {
        "tier": tier,
        "avg_vol": ctx.get("avg_vol", 0.0),
        "avg_dollar_vol": dollar,
        "one_pct_adv": dollar * 0.01,   # position-size ceiling to avoid moving the price
    }


# ---------------- Fundamentals (positional section) ----------------

def load_fundamentals_cache() -> dict:
    if not FUNDAMENTALS_CACHE_PATH.exists():
        return {}
    try:
        return json.loads(FUNDAMENTALS_CACHE_PATH.read_text())
    except Exception:
        return {}


def save_fundamentals_cache(cache: dict) -> None:
    FUNDAMENTALS_CACHE_PATH.parent.mkdir(parents=True, exist_ok=True)
    FUNDAMENTALS_CACHE_PATH.write_text(json.dumps(cache, indent=1, sort_keys=True))


def fetch_fundamentals(ticker: str) -> dict | None:
    """Valuation and quality fields from Yahoo's info endpoint, plus annual EPS
    (income statement) for the historical-P/E comparison. None on failure."""
    try:
        tk = yf.Ticker(ticker)
        info = tk.info or {}
    except Exception:
        return None
    if len(info) < 10:
        return None
    def num(key):
        v = info.get(key)
        return float(v) if isinstance(v, (int, float)) and v == v else None  # drop NaN
    peg = num("pegRatio") or num("trailingPegRatio")
    return {
        "trailing_pe": num("trailingPE"), "forward_pe": num("forwardPE"), "peg": peg,
        "roe": num("returnOnEquity"), "profit_margin": num("profitMargins"),
        "revenue_growth": num("revenueGrowth"), "earnings_growth": num("earningsGrowth"),
        "debt_to_equity": num("debtToEquity"), "free_cashflow": num("freeCashflow"),
        "market_cap": num("marketCap"),
        "trailing_eps": num("trailingEps"), "forward_eps": num("forwardEps"),
        "roa": num("returnOnAssets"), "gross_margin": num("grossMargins"), "operating_margin": num("operatingMargins"),
        "total_revenue": num("totalRevenue"), "ebitda": num("ebitda"), "enterprise_value": num("enterpriseValue"),
        "sector": info.get("sector") if isinstance(info.get("sector"), str) else None,
        "industry": info.get("industry") if isinstance(info.get("industry"), str) else None,
        "eps_history": fetch_eps_history(tk),
        "eps_q_yoy": num("earningsQuarterlyGrowth"),
        **fetch_revenue_growth(tk, num("revenueGrowth")),
    }


def _revenue_series(df) -> list[float]:
    """Total revenue newest first from a yfinance income statement (columns = periods)."""
    if df is None or getattr(df, "empty", True):
        return []
    for row in ("Total Revenue", "Operating Revenue"):
        if row in df.index:
            vals = []
            for d, v in sorted(df.loc[row].items(), key=lambda kv: pd.Timestamp(kv[0]), reverse=True):
                try:
                    v = float(v)
                except (TypeError, ValueError):
                    v = float("nan")
                vals.append(v)
            return vals
    return []


def fetch_revenue_growth(tk, info_q_yoy: float | None) -> dict:
    """Sales growth for the CANSLIM section.
    rev_q_yoy: latest quarter vs the same quarter a year earlier (statement q0 vs q4,
      else Yahoo's revenueGrowth).
    rev_ttm_yoy: last 4 quarters vs the 4 before when Yahoo returns 8 quarters; otherwise
      the latest fiscal year vs the year before (basis 'fiscal year'). Yahoo usually gives
      only 5-6 quarters, so the fiscal-year fallback is common; the page says which."""
    out = {"rev_q_yoy": info_q_yoy, "rev_q_prev_yoy": None, "rev_ttm_yoy": None, "rev_ttm_basis": None}
    try:
        q = _revenue_series(tk.quarterly_income_stmt)
        ok = lambda *xs: all(x == x and x > 0 for x in xs)
        if len(q) >= 5 and ok(q[0], q[4]):
            out["rev_q_yoy"] = round(q[0] / q[4] - 1, 4)
        if len(q) >= 6 and ok(q[1], q[5]):
            out["rev_q_prev_yoy"] = round(q[1] / q[5] - 1, 4)
        if len(q) >= 8 and ok(*q[:8]):
            out["rev_ttm_yoy"] = round(sum(q[:4]) / sum(q[4:8]) - 1, 4)
            out["rev_ttm_basis"] = "TTM"
    except Exception:
        pass
    if out["rev_ttm_yoy"] is None:
        try:
            a = _revenue_series(tk.income_stmt)
            if len(a) >= 2 and a[0] == a[0] and a[1] == a[1] and a[1] > 0:
                out["rev_ttm_yoy"] = round(a[0] / a[1] - 1, 4)
                out["rev_ttm_basis"] = "fiscal year"
        except Exception:
            pass
    return out


def fetch_eps_history(tk) -> list:
    """[[fiscal year end, EPS], ...] oldest first, from the annual income statement
    (Diluted EPS, else Basic EPS). Empty list when Yahoo has none."""
    try:
        inc = tk.income_stmt
        if inc is None or inc.empty:
            return []
        for row in ("Diluted EPS", "Basic EPS"):
            if row not in inc.index:
                continue
            out = []
            for d, v in inc.loc[row].items():
                try:
                    v = float(v)
                except (TypeError, ValueError):
                    continue
                if v == v:
                    out.append([pd.Timestamp(d).strftime("%Y-%m-%d"), round(v, 4)])
            if out:
                return sorted(out)
    except Exception:
        pass
    return []


def refresh_fundamentals(cache: dict, tickers: list[str], today_str: str) -> tuple[int, int]:
    """Refresh missing/stale cache entries (capped per run). Returns (refreshed, failed)."""
    today = datetime.strptime(today_str, "%Y-%m-%d").date()
    def stale(t):
        e = cache.get(t)
        if not e:
            return True
        try:
            age = (today - datetime.strptime(e["fetched"], "%Y-%m-%d").date()).days
        except (KeyError, ValueError):
            return True
        if not e.get("error") and ("eps_history" not in e or "operating_margin" not in e or "rev_q_yoy" not in e):
            return True        # cached before the historical-P/E / positional-strategy fields existed
        return age >= (FUNDAMENTALS_ERROR_RETRY_DAYS if e.get("error") else FUNDAMENTALS_MAX_AGE_DAYS)
    todo = sorted((t for t in tickers if stale(t)), key=lambda t: (t in cache, cache.get(t, {}).get("fetched", "")))
    refreshed = failed = 0
    for t in todo[:FUNDAMENTALS_MAX_REFRESH_PER_RUN]:
        f = fetch_fundamentals(t)
        time.sleep(FUNDAMENTALS_DELAY_SECONDS)
        if f is None:
            cache[t] = {"fetched": today_str, "error": True}
            failed += 1
        else:
            cache[t] = {**f, "fetched": today_str}
            refreshed += 1
    return refreshed, failed


def financially_solid(f: dict | None) -> dict | None:
    """Quality-only gate (no valuation): ROE >= 10%, positive net margin, positive free
    cash flow and debt/equity <= 2x where reported. Returns quality points, or None."""
    if not f or f.get("error"):
        return None
    roe, margin, fcf, de = f.get("roe"), f.get("profit_margin"), f.get("free_cashflow"), f.get("debt_to_equity")
    if roe is None or margin is None or roe < POS_MIN_ROE or margin <= 0:
        return None
    if fcf is not None and fcf <= 0:
        return None
    if de is not None and de > POS_MAX_DEBT_TO_EQUITY:
        return None
    pts = (12 if roe >= 0.20 else 8 if roe >= 0.15 else 4) + (10 if margin >= 0.20 else 6 if margin >= 0.10 else 2)
    pts += 0 if de is None else (8 if de <= 50 else 5 if de <= 100 else 2)
    pts += 10 if (fcf is not None and fcf > 0) else 0
    return {"quality_pts": pts, "roe": roe, "profit_margin": margin, "debt_to_equity": de}


def historical_pe(eps_history: list | None, prices: pd.DataFrame | None, trailing_pe: float | None) -> dict | None:
    """The stock's own P/E history: close at each fiscal year end ÷ that year's EPS
    (years inside the price history), plus today's trailing P/E. Points that look like
    one-off earnings dips or split artefacts are dropped (P/E > 150, or more than 4x /
    less than 0.25x today's trailing P/E). Returns the median, or None if < 3 points."""
    pts = []
    if eps_history and prices is not None and len(prices):
        close, tz = prices["Close"], prices.index.tz
        for d, eps in eps_history:
            try:
                ts = pd.Timestamp(d)
                if tz is not None:
                    ts = ts.tz_localize(tz) if ts.tzinfo is None else ts.tz_convert(tz)
            except Exception:
                continue
            if eps is None or eps <= 0 or ts < prices.index[0] or ts > prices.index[-1]:
                continue
            upto = close[close.index <= ts]
            if upto.empty:
                continue
            pe = float(upto.iloc[-1]) / eps
            if not (0 < pe <= VAL_HIST_MAX_PE):
                continue
            if trailing_pe and trailing_pe > 0 and not (0.25 <= pe / trailing_pe <= 4):
                continue
            pts.append(pe)
    if trailing_pe and 0 < trailing_pe <= VAL_HIST_MAX_PE:
        pts.append(float(trailing_pe))
    if len(pts) < VAL_HIST_MIN_POINTS:
        return None
    return {"median": round(float(np.median(pts)), 1), "points": len(pts),
            "low": round(min(pts), 1), "high": round(max(pts), 1)}


def evaluate_value(f: dict | None, prices: pd.DataFrame, tech: dict) -> dict | None:
    """Fundamentally strong gate + valuation against the stock's own past, like for like.

    Gate: financially_solid (ROE >= 10%, profitable, FCF > 0, D/E <= 2x), revenue not
    shrinking, forward P/E between 0 and 60. Returns None when it fails.

    Comparability (Dec 2026 audit): the historical P/E is built from reported (GAAP)
    annual EPS, while Yahoo's forward P/E uses analysts' adjusted EPS. For companies with
    large stock-based pay or one-off charges the two differ several-fold, which made
    WDAY/CRM/ADSK look "350% below fair value". So:
      - own history is only used when annual EPS was positive and stable
        (max/min <= VAL_MAX_EPS_SWING); otherwise "No reliable history" (cyclicals too);
      - forward P/E is compared with that history only when forward EPS / trailing GAAP
        EPS is within VAL_EPS_STEP_RANGE (same earnings basis). Otherwise the comparison
        falls back to trailing P/E vs history (same GAAP basis) at half weight;
      - without reliable history a row counts as fair only if forward P/E <= 20 AND the
        earnings bases agree.

    Value score (0-100), forward P/E = 55 of the 100 points:
      forward P/E vs own history  <=0.70x 30, <=0.80x 24, <=0.90x 16, <=1.00x 8 (halved on trailing basis)
      forward P/E level           <=12 15, <=18 11, <=25 6 (halved when bases disagree)
      forward vs trailing P/E     <=0.85 10, <1.0 5 (only when bases agree)
      PEG <=1 8, <=1.5 5, <=2 2;  financial quality / 2 (up to 20);
      FCF yield >=5% 7, >=3% 4, >=1.5% 2;  revenue growth >=10% +5;  above 200 SMA +5."""
    fq = financially_solid(f)
    if fq is None:
        return None
    growth = f.get("revenue_growth")
    if growth is not None and growth < VAL_MIN_REVENUE_GROWTH:
        return None
    fpe, tpe, peg = f.get("forward_pe"), f.get("trailing_pe"), f.get("peg")
    if fpe is None or not (0 < fpe <= VAL_MAX_FWD_PE):
        return None
    close = float(prices["Close"].iloc[-1])
    t_eps = f.get("trailing_eps") or (close / tpe if (tpe and tpe > 0) else None)
    f_eps = f.get("forward_eps") or close / fpe
    eps_pts = [e for _, e in (f.get("eps_history") or [])][-4:]
    stable = bool(len(eps_pts) >= 2 and t_eps and t_eps > 0 and all(e > 0 for e in eps_pts)
                  and max(eps_pts + [t_eps]) / min(eps_pts + [t_eps]) <= VAL_MAX_EPS_SWING)
    eps_step = (f_eps / t_eps) if (t_eps and t_eps > 0) else None
    basis_ok = eps_step is not None and VAL_EPS_STEP_RANGE[0] <= eps_step <= VAL_EPS_STEP_RANGE[1]
    hist = historical_pe(f.get("eps_history"), prices, tpe) if stable else None

    if hist and basis_ok:
        ratio, basis = fpe / hist["median"], "forward"
    elif hist and tpe and tpe > 0:
        ratio, basis = tpe / hist["median"], "trailing"
    else:
        ratio, basis = None, None
    if ratio is None:
        label = "No reliable history"
        fair = fpe <= VAL_NO_HISTORY_MAX_FWD_PE and basis_ok
    else:
        label = ("Below history" if ratio <= 0.80 else "In line" if ratio <= VAL_FAIR_MAX_RATIO
                 else "Above history" if ratio <= VAL_GC_MAX_RATIO else "Well above history")
        fair = ratio <= VAL_FAIR_MAX_RATIO

    fwd = 0.0
    if ratio is not None:
        hp = 30 if ratio <= 0.70 else 24 if ratio <= 0.80 else 16 if ratio <= 0.90 else 8 if ratio <= VAL_FAIR_MAX_RATIO else 0
        fwd += hp if basis == "forward" else hp / 2
    lvl = 15 if fpe <= 12 else 11 if fpe <= 18 else 6 if fpe <= 25 else 0
    fwd += lvl if basis_ok else lvl / 2
    fvt = fpe / tpe if (tpe and tpe > 0) else None
    if basis_ok and fvt is not None:
        fwd += 10 if fvt <= 0.85 else 5 if fvt < 1 else 0

    other = fq["quality_pts"] / 2
    if peg is not None and peg > 0:
        other += 8 if peg <= 1 else 5 if peg <= 1.5 else 2 if peg <= 2 else 0
    fcf, mcap = f.get("free_cashflow"), f.get("market_cap")
    fcf_yield = (fcf / mcap) if (fcf and mcap) else None
    if fcf_yield is not None:
        other += 7 if fcf_yield >= 0.05 else 4 if fcf_yield >= 0.03 else 2 if fcf_yield >= 0.015 else 0
    other += 5 if (growth is not None and growth >= 0.10) else 0
    other += 5 if tech["pct_above_200"] >= 0 else 0

    fair_price = upside = None
    capped = False
    if hist:
        raw = (f_eps if basis == "forward" else t_eps) * hist["median"]   # same earnings basis as the multiple
        cap = close * (1 + VAL_MAX_TP2_PCT / 100)
        capped = raw > cap
        fair_price = min(raw, cap)
        upside = (fair_price / close - 1) * 100
    return {
        "value_score": round(fwd + other, 1), "forward_pe_pts": round(fwd, 1), "fair": fair,
        "valuation_label": label, "pe_basis": basis, "eps_stable": stable,
        "eps_step": round(eps_step, 2) if eps_step else None, "basis_ok": basis_ok,
        "pe_ratio_vs_hist": round(ratio, 2) if ratio else None,
        "hist_pe": hist["median"] if hist else None, "hist_pe_points": hist["points"] if hist else 0,
        "hist_pe_range": [hist["low"], hist["high"]] if hist else None,
        "fwd_vs_trailing": round(fvt, 2) if fvt else None, "fcf_yield": fcf_yield,
        "fair_price": round(fair_price, 2) if fair_price else None,
        "upside_pct": round(upside, 1) if upside is not None else None, "upside_capped": capped,
        "quality_pts": fq["quality_pts"],
    }


def uptrend_state(prices: pd.DataFrame) -> dict:
    """Long-term uptrend check used by the 20/50 cross: close above the 200 SMA, the
    200 SMA rising over the last 20 sessions, and the 50 EMA above the 200 EMA."""
    c = prices["Close"]
    if len(c) < 221:
        return {"ok": False, "above_200": False, "sma200_rising": False, "ema50_over_200": False, "pct_above_200": None}
    sma200 = c.rolling(200).mean()
    ema50 = float(c.ewm(span=50, adjust=False).mean().iloc[-1])
    ema200 = float(c.ewm(span=200, adjust=False).mean().iloc[-1])
    last, s_now, s_prev = float(c.iloc[-1]), float(sma200.iloc[-1]), float(sma200.iloc[-21])
    st = {"above_200": last > s_now, "sma200_rising": s_now > s_prev, "ema50_over_200": ema50 > ema200,
          "pct_above_200": round((last / s_now - 1) * 100, 1), "sma200": round(s_now, 2)}
    st["ok"] = st["above_200"] and st["sma200_rising"] and st["ema50_over_200"]
    return st


def compute_early_reversal_score(*, sig: dict, confirmed: bool, htf: dict, quality_pts: float) -> float:
    """0 to ~120: clues 12 each, weekly trend up +12, monthly up +8, quality / 2,
    freshness for confirmed BUYs (today 15, 1 day 10, 2 days 5), tight stop +5."""
    score = 12 * sig["clue_count"]
    score += 12 if htf.get("weekly") == 1 else 0
    score += 8 if htf.get("monthly") == 1 else 0
    score += quality_pts / 2
    if confirmed:
        score += {0: 15, 1: 10, 2: 5}.get(sig["age"], 0)
    score += 5 if sig["risk_atr"] <= 1.5 else 0
    return round(score, 1)


def fundamental_quality_value(f: dict) -> dict | None:
    """Financial-quality and fair-valuation gates + points (no technical gates).
    Shared by the Positional section and the golden-cross subsection."""
    return evaluate_positional(f, None)


def evaluate_positional(f: dict, tech: dict | None) -> dict | None:
    """Quality + valuation (+ extension when `tech` is given). Returns scored
    components or None if it fails a hard gate (unprofitable, over-levered,
    expensive, or — with tech — overextended)."""
    roe, margin, fcf = f.get("roe"), f.get("profit_margin"), f.get("free_cashflow")
    de, growth = f.get("debt_to_equity"), f.get("revenue_growth")
    fpe, tpe, peg, mcap = f.get("forward_pe"), f.get("trailing_pe"), f.get("peg"), f.get("market_cap")

    # Hard gates: financially sound
    if roe is None or margin is None or roe < POS_MIN_ROE or margin <= 0:
        return None
    if fcf is not None and fcf <= 0:
        return None
    if de is not None and de > POS_MAX_DEBT_TO_EQUITY:
        return None
    # Hard gates: fair valuation
    if fpe is None or fpe <= 0:
        return None
    if peg is not None and peg > 0:
        if peg > POS_MAX_PEG:
            return None
        valuation_label = "Undervalued" if peg <= 1.0 else "Fair"
    else:
        peg = None
        if fpe > POS_MAX_FORWARD_PE_NO_PEG:
            return None
        valuation_label = "Undervalued" if fpe <= 15 else "Fair"
    # Hard gates: not overextended (skipped when tech is None)
    if tech is not None and not (0 <= tech["pct_above_200"] <= POS_MAX_PCT_ABOVE_200SMA):
        return None
    if tech is not None and tech["pct_above_50"] > POS_MAX_PCT_ABOVE_50SMA:
        return None
    if tech is not None and (tech["rsi"] > POS_MAX_DAILY_RSI
                             or (tech["weekly_rsi"] is not None and tech["weekly_rsi"] > POS_MAX_WEEKLY_RSI)):
        return None

    quality = (12 if roe >= 0.20 else 8 if roe >= 0.15 else 4)
    quality += (10 if margin >= 0.20 else 6 if margin >= 0.10 else 2)
    if growth is not None:
        quality += (10 if growth >= 0.15 else 6 if growth >= 0.05 else 2 if growth > 0 else 0)
    if de is not None:
        quality += (8 if de <= 50 else 5 if de <= 100 else 2)
    if fcf is not None and fcf > 0:
        quality += 10

    fcf_yield = (fcf / mcap) if (fcf and mcap) else None
    valuation = 0
    if peg is not None:
        valuation += 15 if peg <= 1.0 else 10 if peg <= 1.5 else 5
    else:
        valuation += 10 if fpe <= 15 else 5 if fpe <= 25 else 0
    if fcf_yield is not None:
        valuation += 10 if fcf_yield >= 0.05 else 6 if fcf_yield >= 0.03 else 3 if fcf_yield >= 0.015 else 0
    if tpe and fpe < tpe:
        valuation += 5   # earnings expected to grow

    ext = 0
    if tech is not None:
        ext = (10 if tech["pct_above_200"] <= 5 else 6 if tech["pct_above_200"] <= 10 else 3)
        ext += (10 if 40 <= tech["rsi"] <= 55 else 5 if tech["rsi"] <= 65 else 0)
    return {"quality_pts": quality, "valuation_pts": valuation, "extension_pts": ext,
            "valuation_label": valuation_label, "fcf_yield": fcf_yield, "peg_used": peg}


# ---------------- Trade plans + trade log with outcome tracking (all sections) ----------------

def plan_trade(strategy: str, r: dict, prices: pd.DataFrame) -> dict | None:
    """Section rule (_plan_trade_raw) turned into an order you can leave with a broker
    for a week: "buy at the close" becomes a buy-limit at that close (fills only if price
    comes back to it, never chased), every order is valid >= WEEKLY_ORDER_SESSIONS, and
    breakout buy-stops become stop-limits so a gap far above the trigger does not fill."""
    plan = _plan_trade_raw(strategy, r, prices)
    if not plan:
        return None
    if plan["entry_type"] == "market":
        plan["entry_type"] = "buy_limit"
        plan["expiry_sessions"] = WEEKLY_ORDER_SESSIONS
    else:
        plan["expiry_sessions"] = max(plan.get("expiry_sessions") or PENDING_EXPIRY_SESSIONS, WEEKLY_ORDER_SESSIONS)
    if plan["entry_type"] == "buy_stop" and strategy in STOP_LIMIT_STRATEGIES:
        plan["limit"] = round(plan["entry"] * (1 + STOP_LIMIT_PCT / 100), 2)
    return plan


def _plan_trade_raw(strategy: str, r: dict, prices: pd.DataFrame) -> dict | None:
    """Entry / stop / TP1 / TP2 and order type for one recommendation.
    Uses a section's own levels where it has them; otherwise the rules below.
    Returns None if the plan is invalid (stop not below entry)."""
    close = float(prices["Close"].iloc[-1])
    a = float(patterns.atr(prices, 14).iloc[-1])

    def mk(entry, stop, tp2=None, etype="market", tp1=None):
        if entry is None or stop is None or not (0 < stop < entry):
            return None
        # A stop inside one day's normal range gets hit by noise: keep >= MIN_STOP_ATR x ATR,
        # and >= MIN_RISK_PCT so that TP1 (2R) is a move worth trading (>= 8%).
        if a == a and a > 0 and entry - stop < MIN_STOP_ATR * a:
            stop = entry - MIN_STOP_ATR * a
        stop = min(stop, entry * (1 - MIN_RISK_PCT / 100))
        if stop <= 0:
            return None
        risk = entry - stop
        # targets never below 2R / 3R of the (possibly widened) risk
        t1 = max(tp1, entry + 2 * risk) if (tp1 and tp1 > entry) else entry + 2 * risk
        t2 = tp2 if (tp2 and tp2 > t1) else max(entry + 3 * risk, t1 * 1.0001)
        return {"entry": round(entry, 2), "stop": round(stop, 2), "tp1": round(t1, 2), "tp2": round(t2, 2),
                "entry_type": etype, "risk_pct": round(risk / entry * 100, 2)}

    if strategy in ("breakout", "reversal", "mtf_rsi", "golden_cross", "ema2050"):
        return mk(r.get("entry"), r.get("stop"), r.get("tp2"), tp1=r.get("tp1"))
    if strategy == "watchlist":       # pending breakout: buy-stop at the trigger
        return mk(r.get("trigger"), r.get("stop_pending"), r.get("tp2_pending"), "buy_stop", r.get("tp1_pending"))
    if strategy == "resistance":      # pending breakout: buy-stop just above the level
        entry = r["level"] * 1.005
        sb = r.get("support_below")
        stop = max(sb * 0.99 if (sb and sb * 0.99 < entry) else 0.0, entry - 2.5 * a)
        return mk(entry, stop, etype="buy_stop")
    if strategy == "retest":
        return mk(r.get("close"), r.get("stop"), tp1=r.get("tp1"))
    if strategy == "holding":         # wait for the retest: buy-limit just above the breakout level
        entry = r["breakout_level"] * 1.01
        if close > entry:
            return mk(entry, r["breakout_level"] * 0.97, etype="buy_limit")
        return mk(close, r["breakout_level"] * 0.97)
    if strategy == "supertrend":      # the Supertrend line is the stop
        return mk(r.get("close"), r.get("supertrend_level"))
    if strategy == "support":
        # Resting on support is not a signal by itself: buy only once price confirms the
        # bounce. Today already closed above yesterday's high -> enter now; otherwise a
        # buy-stop just above today's high, valid SUPPORT_CONFIRM_EXPIRY sessions.
        if close > float(prices["High"].iloc[-2]):
            return mk(close, r.get("stop"), tp2=r.get("target"))
        plan = mk(float(prices["High"].iloc[-1]) * 1.001, r.get("stop"), tp2=r.get("target"), etype="buy_stop")
        if plan:
            plan["expiry_sessions"] = SUPPORT_CONFIRM_EXPIRY
        return plan
    if strategy == "recovery":
        stop = max(r["long_ema"] * 0.97, float(prices["Low"].iloc[-20:].min()) * 0.99)
        if stop >= close:
            stop = close - 2 * a
        return mk(close, stop)
    if strategy == "positional":
        return mk(r.get("close"), r.get("stop"), tp2=r.get("target"))
    if strategy == "baseline":            # random entry, plain 2-ATR stop: the yardstick
        return mk(close, close - 2 * a)
    if strategy == "base_support":
        stage, tgt = r["stage"], r.get("target")
        if stage == "Confirmed":                         # double bottom: closed above the neckline
            return mk(close, max(r["neckline"] * 0.97, close - 2.5 * a), tp2=tgt)
        if stage == "Neckline buy-stop":                 # buy only on the neckline break
            e = r["neckline"] * 1.005
            plan = mk(e, max(r["low2"] * 0.985, e - 2.5 * a), tp2=tgt, etype="buy_stop")
            if plan:
                plan["expiry_sessions"] = NECKLINE_ORDER_EXPIRY
            return plan
        # At support / at the 2nd low: buy only once price confirms the bounce
        stop = r["support"] * 0.985
        if close > float(prices["High"].iloc[-2]):
            return mk(close, stop, tp2=tgt)
        plan = mk(float(prices["High"].iloc[-1]) * 1.001, stop, tp2=tgt, etype="buy_stop")
        if plan:
            plan["expiry_sessions"] = SUPPORT_CONFIRM_EXPIRY
        return plan
    if strategy == "vcp":                                # buy-stop at the pivot; stop under the last contraction
        plan = mk(r["pivot"] * 1.002, r["last_low"] * 0.99, etype="buy_stop")
        if plan:
            plan["expiry_sessions"] = VCP_ORDER_EXPIRY
        return plan
    if strategy == "leader":
        # Leaders are bought on pullbacks or breakouts, never chased. Stop = the higher of
        # the 50 SMA - 1% and entry - 2.5 ATR (the trend's own support, but not miles away).
        stop_for = lambda e: max(r["sma50"] * 0.99, e - 2.5 * a)
        mode = r.get("entry_mode")
        if mode == "market":
            return mk(close, stop_for(close))
        if mode == "limit_20ema":
            plan = mk(r["ema20"], stop_for(r["ema20"]), etype="buy_limit")
            if plan:
                plan["expiry_sessions"] = LEADER_LIMIT_EXPIRY
            return plan
        if mode == "stop_above_high":
            e = r["high_today"] * 1.001
            plan = mk(e, stop_for(e), etype="buy_stop")
            if plan:
                plan["expiry_sessions"] = SUPPORT_CONFIRM_EXPIRY
            return plan
        return None
    if strategy == "fair_value":       # enter now; stop under the recent swing low; TP2 = fair price
        stop = max(float(prices["Low"].iloc[-20:].min()) * 0.98, close - 3 * a)
        stop = min(stop, close - 1.5 * a)               # at least 1.5 ATR of room
        stop = max(stop, close * 0.85)                  # never more than 15% risk
        fp = r.get("fair_price")
        return mk(close, stop, tp2=min(fp, close * (1 + VAL_MAX_TP2_PCT / 100)) if fp else None)
    if strategy == "golden_cross_50":  # cross-day close entry; TP2 = max(3R / 52W high, fair price)
        fp, e0 = r.get("fair_price"), r.get("entry")
        fp = min(fp, e0 * (1 + VAL_MAX_TP2_PCT / 100)) if (fp and e0) else fp
        return mk(e0, r.get("stop"), max(r.get("tp2") or 0, fp or 0) or None, tp1=r.get("tp1"))
    if strategy == "early_reversal":
        if r.get("status") == "confirmed":     # BUY confirmed: enter at the confirmation close
            return mk(r["entry"], r["stop"], r["tp2"], tp1=r["tp1"])
        plan = mk(r["trigger"], r["stop"], r["tp2"], "buy_stop", r["tp1"])   # warning: buy-stop at its high
        if plan:
            plan["expiry_sessions"] = max(1, int(r.get("bars_left", REV_CONFIRM_BARS)))
        return plan
    return None


ACTIVE_STATUSES = ("Pending", "Open", "TP1 hit")


def load_trade_log() -> list[dict]:
    """Trade log. A log from before TRADE_LOG_VERSION (written by the pre-audit logic:
    whipsaw crosses, midday bars, wide stops) is moved to trade_log_pre_audit.json once,
    and scoring restarts from zero, so every scoreboard measures the current rules."""
    if not TRADE_LOG_PATH.exists():
        return []
    try:
        data = json.loads(TRADE_LOG_PATH.read_text())
    except Exception:
        return []
    if data.get("version") != TRADE_LOG_VERSION:
        old = TRADE_LOG_PATH.parent / "trade_log_pre_audit.json"
        if not old.exists():
            old.write_text(json.dumps(data, indent=1))
        log(f"Trade log restarted (v{TRADE_LOG_VERSION}); the previous log was kept in {old}.")
        return []
    rows = data.get("trades", [])
    for r in rows:
        r.setdefault("entry_type", "market")
    return rows


def save_trade_log(rows: list[dict]) -> None:
    TRADE_LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
    TRADE_LOG_PATH.write_text(json.dumps({"version": TRADE_LOG_VERSION, "trades": rows}, indent=1))


def update_trade_log(log_rows: list[dict], new_signals: list[tuple], price_cache: dict,
                     today_str: str) -> list[dict]:
    """new_signals: (strategy, row, signal_date, plan). Levels are frozen at logging and
    every run replays the bars since the signal to update the outcome.

    Order of work matters: existing trades are evaluated against today's bar FIRST, so a
    pending order that filled today counts as a live trade before new signals are added.
    Then, per strategy + ticker:
      - a filled trade (Open / TP1 hit) is kept and the new signal is skipped (already in it);
      - an UNFILLED pending order is cancelled and replaced when today's plan differs
        (a newer trigger, or a confirmed BUY), exactly as you would amend a broker order;
      - otherwise the signal is logged once per signal date."""
    def evaluate(r: dict) -> None:
        prices = price_cache.get(r["ticker"])
        if prices is None:
            return  # keep last known outcome
        r.update(patterns.evaluate_trade_outcome(
            prices, r["signal_date"], r["entry"], r["stop"], r["tp1"], r["tp2"],
            r.get("entry_type", "market"), r.get("expiry_sessions", PENDING_EXPIRY_SESSIONS),
            limit=r.get("limit"), time_stop=TIME_STOP_SESSIONS))

    cutoff = (datetime.utcnow() - timedelta(days=CROSSOVER_LOG_RETENTION_DAYS)).strftime("%Y-%m-%d")
    log_rows = [r for r in log_rows if r.get("signal_date", "") >= cutoff]
    for r in log_rows:
        evaluate(r)
    keys = {(r["strategy"], r["ticker"], r["signal_date"]) for r in log_rows}
    for strategy, row, sig_date, plan in new_signals:
        t = row["ticker"]
        if (strategy, t, sig_date) in keys:
            continue
        active = [r for r in log_rows if r["strategy"] == strategy and r["ticker"] == t
                  and r.get("status", "Open") in ACTIVE_STATUSES and not r.get("closed")]
        if any(r.get("status") != "Pending" for r in active):
            continue                                  # already in this trade
        same = lambda r: (r.get("entry_type") == plan["entry_type"] and abs(r["entry"] - plan["entry"]) < 1e-6
                          and abs(r["stop"] - plan["stop"]) < 1e-6)
        if active and all(same(r) for r in active):
            continue                                  # identical order already resting
        log_rows = [r for r in log_rows if r not in active]   # cancel + replace stale pending orders
        keys.add((strategy, t, sig_date))
        new = {"strategy": strategy, "ticker": t, "sector": row.get("sector", "Unknown"),
               "signal_date": sig_date, "logged": today_str, **plan}
        evaluate(new)
        log_rows.append(new)
    return log_rows


def trade_scoreboard(log_rows: list[dict], strategies: list[str]) -> dict:
    """Counts by status, hit rate, average % result, and the measure that matters:
    average R (result ÷ initial risk) over CLOSED trades, i.e. what one unit of risk
    earned. A section needs a positive closed avg R, ideally above the random baseline."""
    rows = [r for r in log_rows if r["strategy"] in strategies and "status" in r]
    count = {k: sum(1 for r in rows if r["status"] == k)
             for k in ("Pending", "Expired", "Open", "TP1 hit", "TP2 hit", "Stopped", "Time exit")}
    winners = count["TP1 hit"] + count["TP2 hit"]
    resolved = winners + count["Stopped"]
    results = [r["result_pct"] for r in rows if r.get("result_pct") is not None]
    closed = [r for r in rows if r.get("closed") and r.get("result_pct") is not None and r.get("risk_pct")]
    rs = [r["result_pct"] / r["risk_pct"] for r in closed]
    return {"signals": len(rows), **{k.lower().replace(" ", "_"): v for k, v in count.items()},
            "hit_rate": round(winners / resolved * 100) if resolved else None,
            "avg_result": round(sum(results) / len(results), 2) if results else None,
            "closed": len(closed), "avg_r": round(sum(rs) / len(rs), 2) if rs else None,
            "days": CROSSOVER_LOG_RETENTION_DAYS}


# ---------------- Quality lists: fair ranking + live status ----------------

def supertrend_still_valid(r: dict, prices: pd.DataFrame) -> bool:
    """A weekly Supertrend name stays listed only while that same flip is still in force
    (trend still long, no newer flip) and no older than SUPERTREND_STALE_AGE_DAYS."""
    st = patterns.supertrend_state(prices, SUPERTREND_ATR_PERIOD, SUPERTREND_MULTIPLIER)
    if not st or st["direction"] != 1 or st["days_since_flip"] > SUPERTREND_STALE_AGE_DAYS:
        return False
    if r.get("flip_date") and r["flip_date"] != st["flip_date"]:
        return False
    r["flip_date"], r["flip_age_now"] = st["flip_date"], st["days_since_flip"]
    return True


def verify_config() -> dict:
    return {"cross_rules": CROSS_RULES, "risk_cap": MAX_RISK_PCT, "risk_cap_pos": MAX_RISK_PCT_POS,
            "positional_types": POSITIONAL_TYPES, "st_period": SUPERTREND_ATR_PERIOD,
            "st_mult": SUPERTREND_MULTIPLIER, "st_min_prior": SUPERTREND_MIN_PRIOR_BARS,
            "mtf_level": MTF_RSI_DAILY_LEVEL, "mtf_lookback": MTF_RSI_CROSS_LOOKBACK}


_CROSS_WEEKLY = {"recovery": (20, 200, "recovery"), "golden_cross_50": (50, 200, "golden_cross_50")}


def weekly_entry_problem(strategy: str, src: dict, plan: dict | None, prices: pd.DataFrame) -> str | None:
    """Re-check a weekly-list name with today's bars: stop within the section's cap and,
    for cross setups, a genuine cross on the recorded date. Entries recorded before the
    Dec 2026 audit have no cross date and are dropped (they used the old, loose rule)."""
    if plan:
        cap = MAX_RISK_PCT_POS if strategy in POSITIONAL_TYPES else MAX_RISK_PCT
        if plan.get("risk_pct", 0) > cap:
            return "stop too wide"
    if strategy in _CROSS_WEEKLY:
        fast, slow, rule = _CROSS_WEEKLY[strategy]
        if strategy == "golden_cross_50" and src.get("value_type") == "Fair value":
            return None
        if not src.get("cross_date"):
            return "cross recorded before the audit (unverified)"
        return verify.check_cross(prices, fast, slow, src["cross_date"], *CROSS_RULES[rule])
    return None


def finalize_quality_list(rows: list[dict], entries: list[dict], strategy_of, price_cache: dict,
                          n: int, still_valid=None) -> tuple[list[dict], dict]:
    """Turn a weekly quality list from a frozen snapshot into a live, actionable one.

    For each name: attach the trade plan from its best-scoring day, replay it against
    the prices since, and label it. Stopped-out and expired names are removed (they
    are no longer quality setups). Ranking: best score + recency (≤1 day +15, ≤3 days
    +8) + repeat appearances (+2 each, max 10) + a bonus if it was ever an elite Today
    pick. Actionable names sort first."""
    by_key, ever_shown = {}, set()
    for e in entries:
        st = strategy_of(e)
        by_key[(st, e["ticker"], e.get("date"))] = e
        if e.get("shown"):
            ever_shown.add((st, e["ticker"]))
    today = datetime.utcnow().date()
    out, dropped, no_plan = [], 0, 0
    for r in rows:
        st = strategy_of(r)
        src = by_key.get((st, r["ticker"], r.get("best_score_date")), {})
        plan = src.get("plan")
        r["strategy"] = st
        r["ever_shown"] = (st, r["ticker"]) in ever_shown
        try:
            days = (today - datetime.strptime(r.get("latest_date", ""), "%Y-%m-%d").date()).days
        except ValueError:
            days = 99
        r["keep_score"] = round(r["best_score"] + (15 if days <= 1 else 8 if days <= 3 else 0)
                                + min(int(r.get("appearances", 1)) * 2, 10)
                                + (ELITE_HISTORY_BONUS if r["ever_shown"] else 0), 1)
        r["trade"] = None
        prices = price_cache.get(r["ticker"])
        if still_valid is not None and prices is not None and not still_valid(r, prices):
            dropped += 1
            continue
        if prices is not None and weekly_entry_problem(st, src, plan, prices):
            dropped += 1
            continue
        if not plan or prices is None:
            no_plan += 1
            r["live"] = {"status": None, "label": "No plan", "cls": "st-exp", "actionable": False, "result_pct": None}
            out.append(r)
            continue
        o = patterns.evaluate_trade_outcome(prices, r["best_score_date"], plan["entry"], plan["stop"], plan["tp1"],
                                            plan["tp2"], plan.get("entry_type", "market"), plan.get("expiry_sessions", PENDING_EXPIRY_SESSIONS),
                                            limit=plan.get("limit"), time_stop=TIME_STOP_SESSIONS)
        if o["status"] in ("Stopped", "Expired", "Time exit") or o.get("closed"):
            dropped += 1
            continue
        close = float(prices["Close"].iloc[-1])
        ext = (close / plan["entry"] - 1) * 100
        if o["status"] == "Pending":
            live = {"label": "Order pending", "cls": "st-pend", "actionable": True}
        elif o["status"] == "Open" and ext <= MAX_CHASE_PCT:
            live = {"label": "Buy zone", "cls": "st-buy", "actionable": True}
        elif o["status"] == "Open":
            live = {"label": f"Extended +{ext:.0f}%", "cls": "st-ext", "actionable": False}
        else:
            live = {"label": "✓ TP1" if o["status"] == "TP1 hit" else "✓ TP2",
                    "cls": "st-tp1" if o["status"] == "TP1 hit" else "st-tp2", "actionable": False}
        r["plan"] = plan
        r["live"] = {**live, "status": o["status"], "result_pct": o["result_pct"], "current": round(close, 2)}
        out.append(r)
    out.sort(key=lambda r: (not r["live"]["actionable"], -r["keep_score"]))
    out = out[:n]
    return out, {"listed": len(out), "actionable": sum(r["live"]["actionable"] for r in out),
                 "dropped": dropped, "no_plan": sum(r["live"]["label"] == "No plan" for r in out)}


# ---------------- Action Plan: sizing, earnings, conviction ranking ----------------

def size_position(entry: float, stop: float) -> dict:
    """Shares = min($ size / entry, $ risk / (entry - stop)); whole shares unless fractional allowed."""
    risk_ps = entry - stop
    shares = min(TRADE_SIZE_USD / entry, RISK_PER_TRADE_USD / risk_ps) if risk_ps > 0 else 0.0
    shares = round(shares, 3) if ALLOW_FRACTIONAL_SHARES else float(int(shares))
    return {"shares": shares, "position_usd": round(shares * entry, 2), "risk_usd": round(shares * risk_ps, 2)}


def _row_score(r: dict) -> float:
    for k in ("score", "watchlist_score", "supertrend_score", "recovery_score"):
        if r.get(k) is not None:
            return float(r[k])
    return 0.0


def load_earnings_cache() -> dict:
    try:
        return json.loads(EARNINGS_CACHE_PATH.read_text()) if EARNINGS_CACHE_PATH.exists() else {}
    except Exception:
        return {}


def next_earnings_date(ticker: str, cache: dict, today_str: str, budget: list) -> str | None:
    """Next earnings date (YYYY-MM-DD) from Yahoo's calendar, cached for a few days.
    Free calendar data is unreliable: used as a warning only. budget = [remaining lookups]."""
    e = cache.get(ticker)
    today = datetime.strptime(today_str, "%Y-%m-%d").date()
    if e:
        try:
            if (today - datetime.strptime(e["fetched"], "%Y-%m-%d").date()).days < EARNINGS_CACHE_DAYS:
                return e.get("next")
        except (KeyError, ValueError):
            pass
    if budget[0] <= 0:
        return e.get("next") if e else None
    budget[0] -= 1
    nxt = None
    try:
        cal = yf.Ticker(ticker).calendar
        dates = cal.get("Earnings Date") if isinstance(cal, dict) else None
        if dates is None and hasattr(cal, "loc"):
            dates = list(cal.loc["Earnings Date"].values)
        if dates is not None and not isinstance(dates, (list, tuple)):
            dates = [dates]
        future = sorted(pd.Timestamp(d).date() for d in (dates or []) if pd.Timestamp(d).date() >= today)
        nxt = future[0].isoformat() if future else None
    except Exception:
        nxt = None
    cache[ticker] = {"fetched": today_str, "next": nxt}
    return nxt


def _first_session_of_next_month(day: str) -> str:
    d = pd.Timestamp(day)
    first = (d + pd.offsets.MonthBegin(1)).normalize()
    return (first if first.dayofweek < 5 else first + pd.offsets.BDay(1)).strftime("%Y-%m-%d")


def next_leaders_rebalance(selected_on: str) -> str:
    """First session of the next month that is at least LEADERS_MIN_SESSIONS after selection."""
    nxt = _first_session_of_next_month(selected_on)
    while np.busday_count(selected_on, nxt) < LEADERS_MIN_SESSIONS:
        nxt = _first_session_of_next_month(nxt)
    return nxt


def run_monthly_leaders(ranked: list[dict], rank_stats: dict, price_cache: dict, eligible_lookup: dict,
                        liquidity_info: dict, regime: str, spy: pd.DataFrame, today_str: str) -> dict:
    """Keep the month's leader list: select on schedule, otherwise only check exits.

    Schedule: the list is (re)built when the latest completed session belongs to a new
    calendar month AND at least LEADERS_MIN_SESSIONS sessions have passed since the
    last selection (or no list exists yet). Because the check is "is the current list
    from an earlier month", a failed or skipped run simply moves the selection to the
    next healthy run. Running twice on one day never rebuilds twice."""
    try:
        state = json.loads(LEADERS_PATH.read_text()) if LEADERS_PATH.exists() else {}
    except Exception:
        state = {}
    cur, hist = state.get("current"), state.get("history", [])
    bar = spy.index[-1].strftime("%Y-%m-%d")
    spy_close = float(spy["Close"].iloc[-1])
    sector_of = lambda t: (eligible_lookup.get(t) or {}).get("sector", "Unknown")
    reason = None
    if not cur:
        reason = "initial list"
    elif bar[:7] != cur["month"] and bar >= cur.get("next_rebalance", bar):
        reason = "monthly rebalance"

    if reason:
        previous = [m["ticker"] for m in cur["members"] if not m.get("removed_on")] if cur else []
        if cur:                       # close the old list at today's prices
            rets = []
            for m in cur["members"]:
                px = price_cache.get(m["ticker"])
                last = m.get("exit_close") or (float(px["Close"].iloc[-1]) if px is not None else None)
                if last:
                    m["return_pct"] = round((last / m["entry_close"] - 1) * 100, 2)
                    rets.append(m["return_pct"])
            cur["list_return_pct"] = round(float(np.mean(rets)), 2) if rets else None
            cur["spy_return_pct"] = round((spy_close / cur["spy_close_at_selection"] - 1) * 100, 2)
            hist.insert(0, {k: cur[k] for k in ("month", "selected_on", "regime", "list_return_pct",
                                                 "spy_return_pct", "closed_on") if k in cur}
                        | {"closed_on": bar, "members": [{k: m.get(k) for k in ("ticker", "return_pct", "removed_on",
                                                                               "removed_reason")} for m in cur["members"]]})
            hist = hist[:LEADERS_HISTORY_MONTHS]
        n = LEADERS_SIZE.get(regime, 6)
        chosen = leaders.select_members(ranked, previous, n, LEADERS_HOLD_RANK, sector_of, LEADERS_MAX_PER_SECTOR)
        keys = ("rank", "score", "rs_rating", "r1m", "r3m", "r6m", "vs_spy_3m", "vs_spy_6m", "smoothness",
                "ud_vol", "pct_from_high", "pct_above_50", "fund_pts", "fund_known", "flags", "kept")
        cur = {
            "month": bar[:7], "selected_on": bar, "reason": reason, "regime": regime, "size": n,
            "spy_close_at_selection": spy_close, "pool": rank_stats, "ranked_count": len(ranked),
            "next_rebalance": next_leaders_rebalance(bar),
            "dropped": [t for t in previous if t not in {c["ticker"] for c in chosen}],
            "reserve": [r["ticker"] for r in ranked if r["ticker"] not in {c["ticker"] for c in chosen}][:5],
            "members": [{"ticker": c["ticker"], "name": (eligible_lookup.get(c["ticker"]) or {}).get("name", ""),
                         "sector": sector_of(c["ticker"]), "entry_close": c["close"],
                         **{k: (round(c[k], 4) if isinstance(c[k], float) else c[k]) for k in keys}}
                        for c in chosen],
        }
        log(f"Monthly leaders: {reason} on {bar} ({regime}, size {n}) → "
            + ", ".join(f"{m['ticker']}#{m['rank']}{'(kept)' if m['kept'] else ''}" for m in cur["members"])
            + (f"; dropped {', '.join(cur['dropped'])}" if cur["dropped"] else "")
            + f". Next selection: {cur['next_rebalance']}.")
    else:
        for m in cur["members"]:
            if m.get("removed_on") or m["ticker"] not in price_cache:
                continue
            why = leaders.exit_reason(price_cache[m["ticker"]], cur["selected_on"], m["entry_close"],
                                      LEADERS_MAX_DROP_PCT, LEADERS_GAP_DOWN_PCT)
            if why:
                m.update({"removed_on": bar, "removed_reason": why,
                          "exit_close": round(float(price_cache[m["ticker"]]["Close"].iloc[-1]), 2)})
                log(f"Monthly leaders: {m['ticker']} removed ({why}); not replaced until {cur['next_rebalance']}.")

    # Daily view: performance since selection, entry situation and plan inputs
    earn_cache, budget = load_earnings_cache(), [12]
    today = datetime.strptime(today_str, "%Y-%m-%d").date()
    rets, rows = [], []
    for m in cur["members"]:
        prices = price_cache.get(m["ticker"])
        last = m.get("exit_close") or (round(float(prices["Close"].iloc[-1]), 2) if prices is not None else None)
        if last is not None:
            m["return_pct"] = round((last / m["entry_close"] - 1) * 100, 2)
            rets.append(m["return_pct"])
        row = {**m, "last_close": last, "liquidity": liquidity_info.get(m["ticker"])}
        if not m.get("removed_on") and prices is not None:
            row.update(leaders.entry_state(prices))
            nxt = next_earnings_date(m["ticker"], earn_cache, today_str, budget)
            if nxt:
                row["next_earnings"] = nxt
                row["earnings_soon"] = 0 <= (datetime.strptime(nxt, "%Y-%m-%d").date() - today).days <= LEADERS_EARNINGS_DAYS
        rows.append(row)
    EARNINGS_CACHE_PATH.write_text(json.dumps(earn_cache, indent=1, sort_keys=True))
    cur["list_return_pct"] = round(float(np.mean(rets)), 2) if rets else None
    cur["spy_return_pct"] = round((spy_close / cur["spy_close_at_selection"] - 1) * 100, 2)
    cur["sessions_held"] = int(np.busday_count(cur["selected_on"], bar))
    LEADERS_PATH.write_text(json.dumps({"current": cur, "history": hist}, indent=1, default=float))
    return {**cur, "rows": rows, "history": hist, "rebuilt_today": bool(reason), "as_of": bar}


def build_action_plan(today_lists: dict, price_cache: dict, liquidity_info: dict,
                      strategy_scoreboards: dict, breadth: dict, today_str: str,
                      history_lists: list | None = None, leader_tickers: set | None = None) -> dict:
    """Rank every planned recommendation on one conviction scale, apply your rules,
    and return the top candidates with sizing, validity and warnings."""
    regime = report.verdict_from_score(breadth["weekly_score"])
    regime_cap = min(MAX_POSITIONS, REGIME_MAX_POSITIONS.get(regime, 3))

    sections_by_ticker: dict[str, set] = {}
    for strategy, rows in today_lists.items():
        if strategy == "baseline" or strategy in SWING_DISABLED:
            continue                      # the random baseline is a yardstick, not a signal
        for r in rows:
            sections_by_ticker.setdefault(r["ticker"], set()).add(strategy)

    def track_bonus(strategy: str) -> float:
        """± up to 10 from the section's closed-trade avg R, relative to the random
        baseline, once it has TRACK_MIN_CLOSED closed trades (fewer is noise)."""
        sb = strategy_scoreboards.get(strategy) or {}
        if sb.get("closed", 0) < TRACK_MIN_CLOSED or sb.get("avg_r") is None:
            return 0.0
        base = (strategy_scoreboards.get("baseline") or {}).get("avg_r") or 0.0
        return max(-10.0, min(10.0, (sb["avg_r"] - base) * 20))

    best: dict[str, dict] = {}

    def consider(strategy: str, r: dict, score: float, picked: str | None) -> None:
        pl, t = r.get("plan"), r["ticker"]
        prices = price_cache.get(t)
        if not pl or prices is None:
            return
        trade = r.get("trade") or {}
        if trade.get("status") in ("Stopped", "TP2 hit", "Expired"):
            return                        # this signal already played out
        close = float(prices["Close"].iloc[-1])
        if pl["entry_type"] in ("market", "buy_stop") and close > pl["entry"] * (1 + MAX_CHASE_PCT / 100):
            return                        # already ran away from the planned entry
        last_bar = pd.Timestamp(prices.index[-1].strftime("%Y-%m-%d"))
        age = int(np.busday_count(picked, last_bar.strftime("%Y-%m-%d"))) if picked else 0
        liq = liquidity_info.get(t) or {}
        risk = pl["risk_pct"]
        conviction = min(score / STRATEGY_MAX_SCORE.get(strategy, 120) * 100, 100) * STRATEGY_PRIOR.get(strategy, 0.8)
        conviction += min((len(sections_by_ticker.get(t, ())) - 1) * 10, 20) if t in sections_by_ticker else 0
        conviction += 10 if r.get("high_probability") else 0
        conviction += {"Very high": 5, "High": 3}.get(liq.get("tier"), 0)
        conviction += track_bonus(strategy)
        conviction += 8 if (leader_tickers and t in leader_tickers and strategy != "leader") else 0
        conviction += 5 if 2 <= risk <= 8 else (0 if risk <= 12 else -10)
        conviction -= 5 if risk < 1.5 else 0
        conviction -= HISTORY_AGE_PENALTY * max(age, 0)
        if pl["entry_type"] == "market":
            valid_until = (last_bar + pd.offsets.BDay(MARKET_ENTRY_VALID_SESSIONS)).strftime("%Y-%m-%d")
        else:
            start = pd.Timestamp(picked) if picked else last_bar
            valid_until = (start + pd.offsets.BDay(pl.get("expiry_sessions", PENDING_EXPIRY_SESSIONS))).strftime("%Y-%m-%d")
        cand = {
            "ticker": t, "strategy": strategy, "sector": r.get("sector", "Unknown"),
            "sections": sorted(sections_by_ticker.get(t, {strategy})), "conviction": round(conviction, 1),
            "plan": pl, "close": round(close, 2), "valid_until": valid_until,
            "picked": picked if (picked and age > 0) else None,
            "high_probability": bool(r.get("high_probability")), "liquidity": liq, "trade": r.get("trade"),
            "monthly_leader": bool(leader_tickers and t in leader_tickers),
            **size_position(pl["entry"], pl["stop"]),
        }
        if t not in best or cand["conviction"] > best[t]["conviction"]:
            best[t] = cand

    not_swing = POSITIONAL_AREA | SWING_DISABLED | {"baseline"}
    for strategy, rows in today_lists.items():
        if strategy in not_swing:
            continue
        for r in rows:
            consider(strategy, r, _row_score(r), None)
    # Names from this week's quality lists that are still validly tradeable today
    for rows in history_lists or []:
        for r in rows:
            if (r.get("live") or {}).get("actionable") and r.get("strategy") not in not_swing:
                consider(r["strategy"], r, float(r["best_score"]), r.get("best_score_date"))

    ranked = sorted(best.values(), key=lambda c: c["conviction"], reverse=True)
    earnings_cache, budget = load_earnings_cache(), [EARNINGS_MAX_LOOKUPS]
    today = datetime.strptime(today_str, "%Y-%m-%d").date()
    out, per_sector, counter = [], {}, 0
    for c in ranked:
        if len(out) >= ACTION_PLAN_CANDIDATES:
            break
        notes = []
        sec = c["sector"]
        if sector_etf_for(sec):
            if per_sector.get(sec, 0) >= MAX_PER_SECTOR:
                continue                      # diversification: max 2 per sector
        nxt = next_earnings_date(c["ticker"], earnings_cache, today_str, budget)
        c["earnings"] = nxt
        if nxt and (datetime.strptime(nxt, "%Y-%m-%d").date() - today).days <= EARNINGS_LOOKAHEAD_DAYS:
            notes.append(f"Earnings {nxt}: gap risk inside the holding period")
        if c["shares"] <= 0:
            notes.append(f"Price ${c['plan']['entry']:.0f} > ${TRADE_SIZE_USD} per trade (fractional shares off)")
        if c["strategy"] in COUNTER_TREND:
            if counter >= MAX_COUNTER_TREND and not notes:
                notes.append(f"Counter-trend: max {MAX_COUNTER_TREND} at a time")
            elif not notes:
                counter += 1
        c["notes"] = notes
        c["eligible"] = not notes
        if sector_etf_for(sec):
            per_sector[sec] = per_sector.get(sec, 0) + 1
        out.append(c)
    EARNINGS_CACHE_PATH.parent.mkdir(parents=True, exist_ok=True)
    EARNINGS_CACHE_PATH.write_text(json.dumps(earnings_cache, indent=1, sort_keys=True))
    out.sort(key=lambda c: (not c["eligible"], -c["conviction"]))
    for i, c in enumerate(out, 1):
        c["rank"] = i
    return {"regime": regime, "regime_cap": regime_cap, "candidates": out,
            "sizing": {"trade_size": TRADE_SIZE_USD, "risk": RISK_PER_TRADE_USD,
                       "max_positions": MAX_POSITIONS, "fractional": ALLOW_FRACTIONAL_SHARES},
            "sector_data": any(sector_etf_for(c["sector"]) for c in ranked)}


def build_market_data(price_cache: dict) -> dict:
    """Latest levels per ticker, embedded in the report so YOUR BROWSER can manage
    the positions you store locally (nothing about your positions is uploaded)."""
    md = {}
    for t, df in price_cache.items():
        try:
            c = df["Close"]
            st = patterns.supertrend_state(df, SUPERTREND_ATR_PERIOD, SUPERTREND_MULTIPLIER)
            md[t] = {
                "d": df.index[-1].strftime("%Y-%m-%d"),
                "c": round(float(c.iloc[-1]), 2), "h": round(float(df["High"].iloc[-1]), 2),
                "l": round(float(df["Low"].iloc[-1]), 2),
                "sma50": round(float(c.rolling(50).mean().iloc[-1]), 2),
                "sma200": round(float(c.rolling(200).mean().iloc[-1]), 2) if len(c) >= 200 else None,
                "ema20": round(float(c.ewm(span=20, adjust=False).mean().iloc[-1]), 2),
                "sma5": round(float(c.rolling(5).mean().iloc[-1]), 2),
                "low10": round(float(df["Low"].iloc[-10:].min()), 2),
                "st": st["level"] if st and st["direction"] == 1 else None,
            }
        except Exception:
            continue
    return md


# ============================================================================
# STRATEGY v3: the tested momentum swing strategy (swing.py) drives the Action
# Plan; the positional strategy (positional.py) gets its own page.
# ============================================================================

def load_json(path: Path, default):
    try:
        return json.loads(path.read_text()) if path.exists() else default
    except Exception:
        return default


def write_json(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=1, default=str))


def sector_of(t: str, eligible_lookup: dict, fundamentals: dict) -> tuple[str, str]:
    """Sector (CSV first, else Yahoo) and industry (Yahoo) for diversification rules."""
    f = fundamentals.get(t) or {}
    sec = (eligible_lookup.get(t) or {}).get("sector") or ""
    if not sector_etf_for(sec):
        sec = f.get("sector") or sec or "Unknown"
    return sec, f.get("industry") or ""


def load_backtest(price_cache: dict, spy: pd.DataFrame, qqq: pd.DataFrame | None, tickers: list[str],
                  today_str: str, group_of: dict | None = None, scores: pd.DataFrame | None = None) -> dict:
    """Backtest results, recomputed once a week (or when the rules change) so the
    verdict that gates the Action Plan does not flip from day to day."""
    cached = load_json(BACKTEST_PATH, {})
    sig = json.dumps({"swing": swing.CFG, "pos": positional.CFG, "gate": backtest.GATE, "acc": accumulation.CFG,
                      "acc_setups": accumulation.SETUPS, "v": BACKTEST_VERSION},
                     sort_keys=True, default=str)
    try:
        age = (datetime.strptime(today_str, "%Y-%m-%d") - datetime.strptime(cached.get("run_date", "1900-01-01"), "%Y-%m-%d")).days
    except ValueError:
        age = 999
    if cached.get("config") == sig and age < BACKTEST_MAX_AGE_DAYS and not cached.get("swing", {}).get("error"):
        log(f"Backtest: using results from {cached['run_date']} ({age} days old; refreshed weekly).")
        return cached
    t0 = time.time()
    log(f"Backtest: running on {len(tickers)} tickers ({PRICE_HISTORY_PERIOD} of daily bars)...")
    try:
        sw = backtest.run_swing(price_cache, spy, qqq, tickers, group_of=group_of, scores=scores)
    except Exception as e:                      # never let the evidence step kill the daily scan
        sw = {"error": f"{type(e).__name__}: {e}"}
    try:
        po = backtest.run_positional(price_cache, spy, tickers)
    except Exception as e:
        po = {"error": f"{type(e).__name__}: {e}"}
    try:
        mh = backtest.run_ma_health(price_cache, spy, tickers, swing.CFG["min_dollar_vol"])
    except Exception as e:
        mh = {"error": f"{type(e).__name__}: {e}"}
    try:
        ac = accumulation.backtest(price_cache, spy, tickers)
    except Exception as e:
        ac = {"error": f"{type(e).__name__}: {e}"}
    res = {"run_date": today_str, "config": sig, "swing": sw, "positional": po, "ma_health": mh, "accumulation": ac,
           "seconds": round(time.time() - t0, 1)}
    write_json(BACKTEST_PATH, res)
    for k, b in (sw.get("strategies") or {}).items():
        a = b["gated"]["all"]
        log(f"  {k}: {a.get('trades')} trades, avg {a.get('avg_r')}R, PF {a.get('pf')}, random {b['gated']['baseline'].get('avg_r')}R "
            f"→ {'PASS' if b['verdict']['pass'] else 'not proven'}")
    if sw.get("error"):
        log(f"  swing backtest error: {sw['error']}")
    log(f"Backtest done in {res['seconds']}s.")
    return res


def update_strategy_log(today: dict, feats: dict, today_str: str) -> list[dict]:
    """Forward record of every live signal of the tested strategy, replayed with the
    same simulator as the backtest. One active signal per (setup, ticker): an unfilled
    order whose levels changed is replaced (as you would amend it at the broker)."""
    rows = load_json(STRATEGY_LOG_PATH, {}).get("signals", [])
    cutoff = (datetime.strptime(today_str, "%Y-%m-%d") - timedelta(days=STRATEGY_LOG_DAYS)).strftime("%Y-%m-%d")
    rows = [r for r in rows if r["date"] >= cutoff]

    def replay(r):
        f = feats.get(r["ticker"])
        if f is None:
            return
        ts = pd.Timestamp(r["date"])
        if f.index.tz is not None:
            ts = ts.tz_localize(f.index.tz)
        if ts not in f.index:
            return
        sim = swing.simulate(f, f.index.get_loc(ts), r["plan"], r["kind"])
        r["status"], r["r"], r["held"] = sim["status"], sim.get("r"), sim.get("held")
        r["fill_px"], r["exit_px"] = sim.get("fill_px"), sim.get("exit_px")
        r["r_open"] = sim.get("r_open")

    for r in rows:
        replay(r)
    for kind, key in (("breakout", "breakouts"),):
        for s in today[key]:
            t = s["ticker"]
            f = feats.get(t)
            if f is None:
                continue
            date = f.index[-1].strftime("%Y-%m-%d")
            mine = [r for r in rows if r["kind"] == kind and r["ticker"] == t]
            if any(r["date"] == date for r in mine):
                continue
            live = [r for r in mine if r.get("status") in ("Pending", "Open", "Partial")]
            if any(r["status"] != "Pending" for r in live):
                continue                                    # already in this trade
            rows = [r for r in rows if r not in live]       # replace a resting order
            new = {"kind": kind, "ticker": t, "date": date, "plan": s["plan"], "rs_pct": s["rs_pct"]}
            replay(new)
            rows.append(new)
    write_json(STRATEGY_LOG_PATH, {"version": 1, "signals": rows})
    return rows


def strategy_scoreboard(rows: list[dict], kind: str) -> dict:
    mine = [r for r in rows if r["kind"] == kind]
    closed = [r for r in mine if r.get("r") is not None]
    rs = [r["r"] for r in closed]
    count = {}
    for r in mine:
        count[r.get("status", "?")] = count.get(r.get("status", "?"), 0) + 1
    wins = [x for x in rs if x > 0]
    losses = [x for x in rs if x <= 0]
    return {"signals": len(mine), "closed": len(closed), "status": count,
            "win_rate": round(len(wins) / len(rs) * 100) if rs else None,
            "avg_r": round(sum(rs) / len(rs), 2) if rs else None,
            "pf": round(sum(wins) / -sum(losses), 2) if losses and sum(losses) < 0 else None,
            "days": STRATEGY_LOG_DAYS}


def update_eps_snapshots(fundamentals: dict, today_str: str) -> dict:
    """Record each stock's forward EPS estimate whenever its fundamentals were refreshed
    (weekly). Free data has no estimate history, so we build our own from now on."""
    snaps = load_json(EPS_SNAPSHOTS_PATH, {})
    cutoff = (datetime.strptime(today_str, "%Y-%m-%d") - timedelta(days=400)).strftime("%Y-%m-%d")
    for t, f in fundamentals.items():
        if not f or f.get("error") or f.get("forward_eps") is None:
            continue
        day = str(f.get("fetched") or today_str)[:10]
        hist = [x for x in snaps.get(t, []) if x[0] >= cutoff]
        if not hist or hist[-1][0] != day:
            hist.append([day, f["forward_eps"]])
        snaps[t] = hist
    write_json(EPS_SNAPSHOTS_PATH, snaps)
    return snaps


def estimate_change(snaps: dict, t: str, today_str: str) -> tuple[float | None, str | None]:
    """% change of the forward EPS estimate versus the oldest snapshot 21-90 days old."""
    hist = snaps.get(t) or []
    if len(hist) < 2:
        return None, None
    today = datetime.strptime(today_str, "%Y-%m-%d")
    old = [x for x in hist if EST_CUT_MIN_AGE_DAYS <= (today - datetime.strptime(x[0], "%Y-%m-%d")).days <= 90]
    if not old or not old[0][1]:
        return None, None
    base, now = old[0][1], hist[-1][1]
    if base <= 0:
        return None, old[0][0]
    return round((now / base - 1) * 100, 1), old[0][0]


def ma_story_checks(row: dict, fundamentals: dict, snaps: dict, today_str: str) -> list[dict]:
    """The 'story still intact' checks shown next to each 50/100-day pullback.
    ok True/False blocks or passes; ok None = not known yet (does not block)."""
    pl = row["plan"] if "plan" in row else row
    out = [{"name": "No big gap-down", "ok": True,
            "text": f"worst gap in 20 sessions {pl.get('gap20', 0):+.1f}%"}] if "gap20" in pl else []
    f = fundamentals.get(row["ticker"])
    v = positional.fundamentals_view(f, None)
    if v is None:
        out.append({"name": "Financially solid", "ok": False, "text": "no fundamentals yet"})
    else:
        probs = positional.solid_problems(v, dict(positional.CFG, min_mcap=swing.CFG["min_mcap"]))
        out.append({"name": "Financially solid", "ok": not probs,
                    "text": "passes (cap, FCF, margin, EPS, debt)" if not probs else f"not solid: {probs[0]}"})
    ch, since = estimate_change(snaps, row["ticker"], today_str)
    if ch is None:
        out.append({"name": "Estimates not cut", "ok": None, "text": "estimate history still building"})
    else:
        out.append({"name": "Estimates not cut", "ok": ch > -EST_CUT_PCT,
                    "text": f"forward EPS {ch:+.1f}% since {since}" + ("" if ch > -EST_CUT_PCT else ": analysts cut estimates")})
    return out


def group_info(tickers: list[str], eligible_lookup: dict, fundamentals: dict) -> dict[str, tuple[str, str]]:
    """(sector, industry) per ticker: Yahoo's classification, else the CSV sector."""
    out = {}
    for t in tickers:
        f = fundamentals.get(t) or {}
        sec = f.get("sector") or (eligible_lookup.get(t) or {}).get("sector") or ""
        out[t] = (sec, f.get("industry") or "")
    return out


def fetch_market_etfs() -> dict[str, pd.DataFrame]:
    """IWM, HYG, IEF, VIX and the sector / industry ETFs (5 years, for the market score
    history and the group tables)."""
    out = {}
    for t in [*groups.MARKET_ETFS, VIX_SYMBOL, *groups.GROUP_ETFS]:
        df = fetch_prices(t, period=MARKET_HISTORY_PERIOD)
        if df is not None:
            out[t] = df
        time.sleep(YFINANCE_DELAY_SECONDS)
    log(f"Market / group ETFs: {len(out)} of {len(groups.MARKET_ETFS) + 1 + len(groups.GROUP_ETFS)} downloaded.")
    return out


def run_strategy(price_cache: dict, spy: pd.DataFrame, qqq: pd.DataFrame | None, illiquid: set,
                 today_str: str, etfs: dict | None = None, eligible_lookup: dict | None = None,
                 fundamentals: dict | None = None) -> dict:
    """Market score, sector / industry leadership, swing candidates and tight-base
    breakouts, the weekly backtest verdict."""
    etfs = etfs or {}
    tickers = sorted(t for t in price_cache if t not in illiquid)
    feats = {t: swing.features(price_cache[t]) for t in tickers if len(price_cache[t]) >= 210}
    rs = swing.rs_percentiles(feats) if feats else pd.DataFrame()
    info = group_info(list(feats), eligible_lookup or {}, fundamentals or {})
    group_of = groups.assign_groups(list(feats), info)
    gp = groups.group_rank_series(feats, group_of) if group_of else None
    # ---- market score (point-in-time series; today's view)
    breadth = market.breadth_series(feats, spy.index)
    scores = market.score_series(spy, qqq, etfs.get("IWM"), etfs.get(VIX_SYMBOL),
                                 {k: etfs.get(k) for k in ("XLY", "XLP", "HYG", "IEF", "IWM")}, breadth)
    mview = market.today_view(scores, breadth)
    switch = swing.market_switch(spy, qqq)
    if mview.get("score") is not None:
        switch = {**switch, "state": mview["label"], "cap": mview["positions"]}
    today = swing.scan_today(feats, rs, gp)
    bt = load_backtest(price_cache, spy, qqq, tickers, today_str, group_of=group_of, scores=scores)
    strategies = (bt.get("swing") or {}).get("strategies") or {}
    verdict = {k: (strategies.get(k) or {}).get("verdict") for k in SETUP_KINDS}
    log(f"Market score {mview.get('score')} {mview.get('label')} (x{mview.get('factor')} → {mview.get('positions')} positions); "
        f"{len(today['universe'])} liquid, {len(today['candidates'])} swing candidates, {len(today['breakouts'])} tight-base breakouts; "
        f"{len(set(group_of.values()))} groups; verdict: "
        + ", ".join(f"{k} {'PASS' if (v or {}).get('pass') else 'not proven' if v else 'n/a'}" for k, v in verdict.items()))
    return {"switch": switch, "market": mview, "today": today, "backtest": bt, "verdict": verdict, "scoreboard": {}, "log": [],
            "feats": feats, "info": info, "group_of": group_of, "etfs": etfs, "spy": spy,
            "pullback_in_plan": False, "require_pass": REQUIRE_BACKTEST_PASS}


def finish_strategy_log(strat: dict, today_str: str) -> None:
    """Forward record of the entries that are allowed into the plan (section members only)."""
    rows = update_strategy_log(strat["today"], strat["feats"], today_str)
    strat["scoreboard"] = {k: strategy_scoreboard(rows, k) for k in SETUP_KINDS}
    strat["log"] = sorted(rows, key=lambda r: (r["date"], r["ticker"]), reverse=True)[:60]


def build_swing_view(strat: dict, fundamentals: dict) -> dict:
    """Candidates with growth + swing score, sector / industry tables with leaders, ETFs."""
    td = strat["today"]
    for r in td["universe"]:
        f = fundamentals.get(r["ticker"]) or {}
        ok_f = bool(f) and not f.get("error")
        g = {"rev_q": f.get("rev_q_yoy"), "rev_q_prev": f.get("rev_q_prev_yoy"), "rev_ttm": f.get("rev_ttm_yoy"),
             "rev_basis": f.get("rev_ttm_basis"), "eps_q": f.get("eps_q_yoy")} if ok_f else {}
        r.update(g)
        mcap = f.get("market_cap") if ok_f else None
        r["mcap_b"] = round(mcap / 1e9, 1) if mcap else None
        r["mcap_ok"] = mcap is None or mcap >= swing.CFG["min_mcap"]
        pts, why = swing.growth_points(g)
        r["growth"], r["growth_why"] = pts, why
        r["score"] = swing_score = swing.swing_score(r, pts)
        r["group"] = strat["group_of"].get(r["ticker"])
        sec, ind = strat["info"].get(r["ticker"], ("", ""))
        r["sector"], r["industry"] = sec or r.get("sector"), ind or r.get("industry")
    cands = [r for r in td["universe"] if r["candidate"] and r["mcap_ok"]]
    cands.sort(key=lambda r: -r["score"])
    td["candidates"] = cands
    names = {r["ticker"] for r in cands}
    by_t = {r["ticker"]: r for r in cands}
    td["breakouts"] = [{**b, "score": by_t[b["ticker"]]["score"], "sector": by_t[b["ticker"]]["sector"],
                        "industry": by_t[b["ticker"]]["industry"], "growth_why": by_t[b["ticker"]]["growth_why"]}
                       for b in td["breakouts"] if b["ticker"] in names]
    td["pullbacks"] = []
    sectors = groups.universe_groups(td["universe"], strat["feats"], strat["info"], strat["spy"], "sector")
    industries = groups.universe_groups(td["universe"], strat["feats"], strat["info"], strat["spy"], "industry")
    etf_rows = groups.etf_table(strat["etfs"], strat["spy"])
    themes = groups.theme_table(td["universe"], strat["info"], etf_rows)
    sector_rows = groups.sector_table(td["universe"], strat["info"], etf_rows)
    other_ind = groups.uncovered_industries(td["universe"], strat["info"])
    near = [r for r in td["universe"] if not r["candidate"] and r["trend_template"] and r["mcap_ok"]]
    near.sort(key=lambda r: -r["score"])
    log(f"Swing view: {len(cands)} candidates, {len(td['breakouts'])} breakouts; {len(sectors)} sectors, "
        f"{len(industries)} industries (>= 3 stocks), {len(etf_rows)} ETFs.")
    return {"candidates": cands[:30], "n_candidates": len(cands), "sectors": sectors, "industries": industries,
            "themes": themes, "sector_rows": sector_rows, "other_industries": other_ind, "etfs": etf_rows, "almost": near[:15], "n_liquid": len(td["universe"]), "illiquid": td["illiquid"]}

def strategy_allowed(strat: dict, kind: str) -> tuple[bool, str]:
    v = strat["verdict"].get(kind)
    if kind == "pullback" and not strat["pullback_in_plan"]:
        return False, "daily-check setup: kept out of the weekend plan (PULLBACK_IN_ACTION_PLAN = False)"
    if not strat["require_pass"]:
        return True, ""
    if v is None:
        return False, "backtest not available yet"
    if not v.get("pass"):
        return False, "has not proven an edge in the backtest on your universe"
    return True, ""


def build_strategy_plan(strat: dict, price_cache: dict, liquidity_info: dict, eligible_lookup: dict,
                        fundamentals: dict, today_str: str) -> dict:
    """The Action Plan: only the tested strategy, capped by the market switch, sized to
    your rules, one per ticker, max 2 per sector and 1 per industry, no earnings inside
    the holding period, no share price above the position size."""
    sw = strat["switch"]
    cap = min(MAX_POSITIONS, sw["cap"])
    rows = []
    bt = ((strat.get("backtest") or {}).get("swing") or {}).get("strategies") or {}
    edge = {}
    for kind, key in (("breakout", "breakouts"),):
        ok, why = strategy_allowed(strat, kind)
        # conviction = relative strength x (0.5 + the setup's backtested average R), so a setup
        # with a stronger tested edge is not crowded out by one that only has higher-RS stocks
        avg_r = ((bt.get(kind) or {}).get("gated") or {}).get("all", {}).get("avg_r")
        edge[kind] = max(0.0, avg_r if avg_r is not None else 0.15)
        taken = 0
        for s in strat["today"][key]:
            s["allowed"], s["blocked_reason"] = ok, why
            if ok and taken < PLAN_PER_SETUP:
                rows.append((kind, s))
                taken += 1
    rows.sort(key=lambda ks: -ks[1].get("score", ks[1]["rs_pct"]))
    earnings_cache, budget = load_earnings_cache(), [EARNINGS_MAX_LOOKUPS]
    today = datetime.strptime(today_str, "%Y-%m-%d").date()
    out, per_sector, per_industry, seen = [], {}, {}, set()
    for kind, s in rows:
        t = s["ticker"]
        if t in seen or len(out) >= ACTION_PLAN_CANDIDATES:
            continue
        seen.add(t)
        pl = dict(s["plan"])
        prices = price_cache[t]
        last_bar = pd.Timestamp(prices.index[-1].strftime("%Y-%m-%d"))
        valid_until = (last_bar + pd.offsets.BDay(pl["expiry_sessions"])).strftime("%Y-%m-%d")
        sec, ind = sector_of(t, eligible_lookup, fundamentals)
        notes = []
        if sector_etf_for(sec) and per_sector.get(sec, 0) >= MAX_PER_SECTOR:
            notes.append(f"Already {MAX_PER_SECTOR} ideas in {sec}")
        if ind and per_industry.get(ind, 0) >= MAX_PER_INDUSTRY:
            notes.append(f"Already {MAX_PER_INDUSTRY} idea in {ind}")
        nxt = next_earnings_date(t, earnings_cache, today_str, budget)
        if nxt and (datetime.strptime(nxt, "%Y-%m-%d").date() - today).days <= EARNINGS_LOOKAHEAD_DAYS:
            notes.append(f"Earnings {nxt}: gap risk inside the holding period")
        story = s.get("checks")
        for chk in (story if isinstance(story, list) else []):      # story checks (list); candidate rules are a dict
            if chk["ok"] is False:
                notes.append(chk["text"])
        size = size_position(pl["entry"], pl["stop"])
        if size["shares"] <= 0:
            notes.append(f"Price ${pl['entry']:.0f} > ${TRADE_SIZE_USD} per trade (fractional shares off)")
        if not notes:
            per_sector[sec] = per_sector.get(sec, 0) + 1
            if ind:
                per_industry[ind] = per_industry.get(ind, 0) + 1
        pl.setdefault("tp2", None)
        strat_id = {"breakout": "mom_breakout", "pullback": "mom_pullback", "ma_pullback": "ma_pullback"}[kind]
        out.append({
            "ticker": t, "strategy": strat_id, "rule": "pb" if kind == "pullback" else "mom",
            "sector": sec, "industry": ind, "sections": [strat_id],
            "conviction": round(s.get("score", s["rs_pct"]), 1), "plan": pl, "in_sections": s.get("growth_why") or [], "close": s["close"], "valid_until": valid_until, "picked": None,
            "high_probability": False, "liquidity": liquidity_info.get(t), "trade": None, "monthly_leader": False,
            "earnings": nxt, "notes": notes, "eligible": not notes, **size,
            "detail": (f"base {pl.get('base_depth')}% deep, {pl.get('from_pivot_pct')}% under the pivot" if kind == "breakout"
                       else f"bounced off the {pl.get('ma')}-day ({pl.get('ma_level')}) after a {pl.get('depth')}% pullback"
                       if kind == "ma_pullback"
                       else f"RSI(2) {pl.get('rsi2')}, exit after a close above the 5-day average ({pl.get('sma5')})")})
    EARNINGS_CACHE_PATH.parent.mkdir(parents=True, exist_ok=True)
    EARNINGS_CACHE_PATH.write_text(json.dumps(earnings_cache, indent=1, sort_keys=True))
    out.sort(key=lambda c: (not c["eligible"], -c["conviction"]))
    for i, c in enumerate(out, 1):
        c["rank"] = i
    blocked = {k: strategy_allowed(strat, k)[1] for k in SETUP_KINDS}
    return {"regime": sw["state"], "regime_cap": cap, "candidates": out, "blocked": blocked, "switch": sw,
            "sizing": {"trade_size": TRADE_SIZE_USD, "risk": RISK_PER_TRADE_USD,
                       "max_positions": MAX_POSITIONS, "fractional": ALLOW_FRACTIONAL_SHARES},
            "sector_data": True, "v3": True}


# ---------------- positional strategy (own page) ----------------

def run_accumulation(price_cache: dict, illiquid: set, spy: pd.DataFrame, strat: dict, pos: dict,
                     fundamentals: dict) -> dict:
    """Today's reclaims and near-reclaims, with sector, relative strength and quality.
    Financially solid stocks are ranked first; the rest are listed separately."""
    tickers = sorted(t for t in price_cache if t not in illiquid)
    try:
        view = accumulation.scan(price_cache, spy, tickers)
    except Exception as e:
        log(f"Accumulation scan failed: {type(e).__name__}: {e}")
        return {"error": str(e)}
    rs = {r["ticker"]: r for r in strat["today"]["universe"]}
    rank = {r["ticker"]: r for r in pos.get("ranking", [])}
    solid_cfg = dict(positional.CFG, min_mcap=swing.CFG["min_mcap"])
    for k in view:
        for kind in view[k]:
            for r in view[k][kind]:
                t = r["ticker"]
                sec, ind = strat["info"].get(t, ("", ""))
                r["sector"], r["industry"] = sec, ind
                r["rs_pct"] = (rs.get(t) or {}).get("rs_pct")
                q = rank.get(t) or {}
                r["q"], r["v"], r["m"] = q.get("q"), q.get("v"), q.get("m")
                fv = positional.fundamentals_view(fundamentals.get(t), None)
                probs = positional.solid_problems(fv, solid_cfg) if fv else ["no fundamentals yet"]
                r["solid"], r["solid_why"] = not probs, probs[:1]
    n = {k: {kind: len(v) for kind, v in view[k].items()} for k in view}
    log(f"Accumulation: 200-day reclaims {n['sma200']['reclaim']} (+{n['sma200']['approaching']} approaching), "
        f"50-EMA reclaims {n['ema50']['reclaim']} (+{n['ema50']['approaching']} approaching).")
    return {"view": view, "market": strat.get("market"), "n_liquid": len(tickers)}


def run_positional(price_cache: dict, illiquid: set, fundamentals: dict, spy: pd.DataFrame,
                   today_str: str, eps_snaps: dict | None = None) -> dict:
    """Rank the universe on quality + value + momentum, advance the forward-tracked
    model portfolio, and collect what the positional page shows."""
    pm, fv, last = {}, {}, {}
    for t, df in price_cache.items():
        if t in illiquid:
            continue
        m = positional.price_metrics(df)
        if not m:
            continue
        pm[t] = m
        f = fundamentals.get(t)
        hp = None
        if f and not f.get("error"):
            h = historical_pe(f.get("eps_history"), df, f.get("trailing_pe"))
            if h and f.get("trailing_pe"):
                hp = h["median"] / f["trailing_pe"] if isinstance(h, dict) and h.get("median") else None
        v = positional.fundamentals_view(f, hp)
        if v:
            fv[t] = v
        last[t] = {"close": m["close"], "open": float(df["Open"].iloc[-1]), "low": float(df["Low"].iloc[-1]), "sma200": m["sma200"]}
    coverage = len(fv) / len(pm) if pm else 0.0
    ranking = positional.rank_universe(pm, fv)
    try:
        near = positional.near_ma_list({t: price_cache[t] for t in pm}, ranking, fv, spy["Close"])
        for r in near:
            ch, since = estimate_change(eps_snaps or {}, r["ticker"], today_str)
            r["est_change"], r["est_since"] = ch, since
    except Exception as e:
        log(f"  near-MA list failed: {type(e).__name__}: {e}")
        near = []
    spy_c = spy["Close"]
    spy_ok = bool(spy_c.iloc[-1] > spy_c.rolling(200).mean().iloc[-1])
    state = load_json(POSITIONAL_STATE_PATH, None)
    decision = {"kind": None, "sell": [], "buy": [], "wait": []}
    if coverage >= POSITIONAL_MIN_COVERAGE:
        state, decision = positional.live_update(state, today_str, ranking, last, spy_ok, float(spy_c.iloc[-1]))
        write_json(POSITIONAL_STATE_PATH, state)
    elif state:
        positional.mark(state, last)
    log(f"Positional: fundamentals for {len(fv)}/{len(pm)} liquid names ({coverage:.0%}); "
        f"{sum(r['eligible'] for r in ranking)} pass every rule; SPY {'above' if spy_ok else 'below'} its 200-day; "
        + (f"check '{decision['kind']}': sell {len(decision['sell'])}, buy {len(decision['buy'])}" if decision["kind"] else "no scheduled check today")
        + ("" if coverage >= POSITIONAL_MIN_COVERAGE else f" (model portfolio waits for {POSITIONAL_MIN_COVERAGE:.0%} coverage)"))
    return {"ranking": ranking, "near_ma": near, "state": state, "decision": decision, "spy_ok": spy_ok, "coverage": coverage,
            "n_fund": len(fv), "n_price": len(pm), "performance": positional.performance(state) if state else None,
            "size": positional.position_size(), "cfg": positional.CFG, "last": last,
            "spy": {"close": round(float(spy_c.iloc[-1]), 2), "sma200": round(float(spy_c.rolling(200).mean().iloc[-1]), 2)}}


# ---------------- Generic 7-day archive for setup types without their own ----------------

def load_setups_archive() -> list[dict]:
    if not SETUPS_ARCHIVE_PATH.exists():
        return []
    try:
        return json.loads(SETUPS_ARCHIVE_PATH.read_text()).get("entries", [])
    except Exception:
        return []


def save_setups_archive(entries: list[dict]) -> None:
    SETUPS_ARCHIVE_PATH.parent.mkdir(parents=True, exist_ok=True)
    SETUPS_ARCHIVE_PATH.write_text(json.dumps({"entries": entries}, indent=1))


def update_setups_archive(entries: list[dict], rows_by_setup: dict[str, list[dict]], today_str: str) -> list[dict]:
    cutoff = (datetime.utcnow() - timedelta(days=ARCHIVE_RETENTION_DAYS)).strftime("%Y-%m-%d")
    entries = [e for e in entries if e.get("date", "") >= cutoff and e.get("date") != today_str]
    level_key = {"support": "level", "resistance": "level", "retest": "breakout_level", "holding": "breakout_level",
                 "reversal": "entry", "mtf_rsi": "entry", "positional": "close", "early_reversal": "close",
                 "fair_value": "close", "golden_cross_50": "close", "base_support": "support", "vcp": "pivot"}
    for setup, rows in rows_by_setup.items():
        for r in rows:
            entries.append({
                "date": today_str, "setup": setup, "ticker": r["ticker"],
                "sector": r.get("sector", "Unknown"), "sector_rank": r.get("sector_rank"),
                "score": r["score"], "close": r.get("close"), "level": r.get(level_key[setup]),
                "stop": r.get("stop"), "target": r.get("target", r.get("tp1")),
                "high_probability": bool(r.get("high_probability")),
                "plan": r.get("plan"), "shown": bool(r.get("shown")),
                **({"value_type": r["value_type"]} if r.get("value_type") else {}),
                **({"cross_date": r["cross_date"]} if r.get("cross_date") else {}),
                **({"pattern": r["pattern"], "stage": r.get("stage")} if r.get("pattern") else {}),
            })
    return entries


def compute_recent_setups(entries: list[dict], setups: list[str], n: int = 10) -> list[dict]:
    """Best day per (setup, ticker) this week, above the setup's quality threshold,
    ranked by best score + recency + repeat appearances."""
    today = datetime.utcnow().date()
    best: dict[tuple, dict] = {}
    for e in entries:
        if e.get("setup") not in setups:
            continue
        key = (e["setup"], e["ticker"])
        agg = best.get(key)
        if agg is None:
            best[key] = {**e, "best_score": e["score"], "best_score_date": e["date"],
                         "latest_date": e["date"], "appearances": 1}
            continue
        agg["appearances"] += 1
        agg["latest_date"] = max(agg["latest_date"], e["date"])
        agg["high_probability"] = agg["high_probability"] or e.get("high_probability", False)
        if e["score"] > agg["best_score"]:
            agg.update({k: e[k] for k in ("close", "level", "stop", "target", "sector_rank")})
            agg["best_score"], agg["best_score_date"] = e["score"], e["date"]
    out = []
    for agg in best.values():
        if agg["best_score"] < SETUP_QUALITY_THRESHOLDS.get(agg["setup"], 70):
            continue
        try:
            days = (today - datetime.strptime(agg["latest_date"], "%Y-%m-%d").date()).days
        except ValueError:
            days = 99
        agg["keep_score"] = round(agg["best_score"] + (15 if days <= 2 else 5 if days <= 5 else 0)
                                  + min(agg["appearances"] * 2, 15), 1)
        out.append(agg)
    return sorted(out, key=lambda a: a["keep_score"], reverse=True)[:n]


def compute_mtf_rsi_score(*, m: dict, rs_percentile: float, sector_rank: int | None,
                          accumulation_days: int) -> float:
    score = min((m["monthly_rsi"] - 60) * 1.5, 15) + min((m["weekly_rsi"] - 60) * 1.5, 15)
    score += {0: 20, 1: 15, 2: 10}.get(m["cross_age"], 5)
    vm = m["cross_vol_mult"]
    score += 15 if vm >= 1.5 else (10 if vm >= 1.2 else 5)
    score += 10 if m["daily_rsi_dip"] <= 40 else (5 if m["daily_rsi_dip"] <= 45 else 0)
    score += rs_percentile / 2 + _sector_points(sector_rank) + min(accumulation_days, 10)
    return round(score, 1)


def volume_dry_up(prices: pd.DataFrame) -> bool:
    """Last 5 sessions' average volume < 80% of the prior 20-session average.
    Quiet volume into a level = sellers (at support) or supply (at resistance)
    drying up — a constructive sign."""
    if len(prices) < 26:
        return False
    recent = float(prices["Volume"].iloc[-5:].mean())
    base = float(prices["Volume"].iloc[-25:-5].mean())
    return base > 0 and recent < 0.8 * base


def compute_support_score(*, sr: dict, rs_percentile: float, sector_rank: int | None,
                          dry_up: bool, sma50: float) -> float:
    s = sr["support"]
    score = _closeness_points(s["distance_pct"]) + min(s["touches"], 5) * 4
    score += rs_percentile / 2 + _sector_points(sector_rank)
    if dry_up:
        score += 10
    if sma50 and abs(s["level"] - sma50) / sma50 * 100 <= 2.0:
        score += 10  # horizontal level + 50 SMA confluence
    return round(score, 1)


def compute_resistance_score(*, sr: dict, rs_percentile: float, sector_rank: int | None,
                             dry_up: bool, momentum_passes: int, accumulation_days: int) -> float:
    r = sr["resistance"]
    score = _closeness_points(r["distance_pct"]) + min(r["touches"], 5) * 4
    score += rs_percentile / 2 + _sector_points(sector_rank)
    score += momentum_passes * 5 + min(accumulation_days, 10)
    if dry_up:
        score += 10  # tightening under resistance (VCP-like)
    return round(score, 1)


def compute_retest_score(*, bo: dict, rs_percentile: float, sector_rank: int | None,
                         momentum_passes: int) -> float:
    score = 25 if bo["status"] == "retest" else 10
    if bo["status"] == "retest" and bo["bounce_today"]:
        score += 10
    score += min(max((bo["breakout_vol_mult"] - 1.5) * 10, 0), 15)
    score += 10 if bo["breakout_age"] <= 5 else (5 if bo["breakout_age"] <= 10 else 0)
    if bo["status"] == "holding" and bo["extension_pct"] > 10:
        score -= 10  # extended — chasing risk
    score += rs_percentile / 2 + momentum_passes * 5 + _sector_points(sector_rank)
    return round(score, 1)


def compute_reversal_score(*, rv: dict, rs_percentile: float, sector_rank: int | None,
                           today_vol_mult: float | None) -> float:
    score = {"Bullish engulfing": 20, "Outside reversal": 20, "Hammer": 15}.get(rv["trigger"], 0)
    pb = rv["pullback_pct"]
    score += 15 if 8 <= pb <= 15 else (8 if 5 <= pb <= 20 else 0)
    if rv["rsi_now"] - rv["rsi_min5"] >= 5:
        score += 10
    if rv["near_sma50"]:
        score += 10
    if today_vol_mult is not None and today_vol_mult >= 1.2:
        score += 10
    score += rs_percentile / 2 + _sector_points(sector_rank)
    return round(score, 1)


# ============================================================================
# Market breadth
# ============================================================================

def _normalize_pct_above_sma(pct: float) -> float:
    """0% -> 0, 100% -> 10. Linear."""
    return max(0.0, min(10.0, pct / 10.0))


def _normalize_high_low_ratio(new_highs: int, new_lows: int) -> float:
    """Ratio-based: 5:1 highs>lows -> 10, 1:1 -> 5, 1:5 -> 0, with small samples pulled
    toward neutral (5 pseudo-counts each side). Before the Dec 2026 audit, 3 highs and
    0 lows on one day scored 10/10 "leadership strong" in a market where only half the
    universe was above its 200 SMA."""
    share = (new_highs + 5) / (new_highs + new_lows + 10)
    # share of 0.5 = 5, share of 0.83 (5:1) = 10, share of 0.17 (1:5) = 0
    return max(0.0, min(10.0, (share - 0.17) / (0.83 - 0.17) * 10))


def _normalize_spy_roc(roc_pct: float) -> float:
    """-5% -> 0, 0 -> 5, +5% -> 10. Linear, clamped."""
    return max(0.0, min(10.0, 5.0 + roc_pct))


def _normalize_vix(vix_level: float) -> float:
    """Inverted: 10 -> 10, 40 -> 0."""
    return max(0.0, min(10.0, (40.0 - vix_level) / 3.0))


def compute_market_breadth(
    eligible_price_cache: dict[str, pd.DataFrame],
    spy: pd.DataFrame,
    vix: pd.DataFrame,
    history: dict,
) -> dict:
    """Weekly (today) + monthly (4-week avg) breadth on a 0-10 scale."""
    # % above 200 / 50 SMA
    above_200_count = 0
    above_50_count = 0
    new_highs = 0
    new_lows = 0
    total = 0

    for ticker, prices in eligible_price_cache.items():
        if prices is None or len(prices) < 200 or _bad_bar(prices.iloc[-1]):
            continue
        total += 1
        close_now = float(prices["Close"].iloc[-1])
        sma_50 = patterns.sma(prices["Close"], 50).iloc[-1]
        sma_200 = patterns.sma(prices["Close"], 200).iloc[-1]
        if pd.notna(sma_50) and close_now > sma_50:
            above_50_count += 1
        if pd.notna(sma_200) and close_now > sma_200:
            above_200_count += 1
        # 52-week high/low made within the last 10 sessions (one day is too noisy a sample)
        if len(prices) >= 252:
            hi_252 = float(prices["High"].iloc[-252:].max())
            lo_252 = float(prices["Low"].iloc[-252:].min())
            if float(prices["High"].iloc[-10:].max()) >= hi_252: new_highs += 1
            if float(prices["Low"].iloc[-10:].min()) <= lo_252: new_lows += 1

    pct_above_200 = (above_200_count / total * 100) if total else 0
    pct_above_50 = (above_50_count / total * 100) if total else 0

    # SPY 14-day rate of change
    spy_roc = 0.0
    if len(spy) > BREADTH_ROC_LOOKBACK_DAYS:
        spy_roc = float(
            (spy["Close"].iloc[-1] / spy["Close"].iloc[-(BREADTH_ROC_LOOKBACK_DAYS + 1)] - 1) * 100
        )

    # VIX current level
    vix_level = float(vix["Close"].iloc[-1]) if len(vix) > 0 else 20.0

    sub_scores = {
        "% eligible above 200 SMA": _normalize_pct_above_sma(pct_above_200),
        "% eligible above 50 SMA": _normalize_pct_above_sma(pct_above_50),
        "New 52W highs vs lows": _normalize_high_low_ratio(new_highs, new_lows),
        "SPY 14-day rate of change": _normalize_spy_roc(spy_roc),
        "VIX (inverted)": _normalize_vix(vix_level),
    }

    weekly_score = round(sum(sub_scores.values()) / len(sub_scores), 1)

    # Monthly = rolling 4-week average of stored weekly scores
    breadth_history = history.setdefault("_breadth", [])
    today_str = datetime.utcnow().strftime("%Y-%m-%d")
    # Replace today's entry if scan re-ran; else append
    breadth_history = [b for b in breadth_history if b["date"] != today_str]
    breadth_history.append({"date": today_str, "score": weekly_score})
    # Keep last 20 (~4 weeks of trading days)
    breadth_history = sorted(breadth_history, key=lambda b: b["date"])[-20:]
    history["_breadth"] = breadth_history
    monthly_score = round(sum(b["score"] for b in breadth_history) / len(breadth_history), 1)

    return {
        "weekly_score": weekly_score,
        "monthly_score": monthly_score,
        "subindicators": [
            {"label": label, "value": value} for label, value in sub_scores.items()
        ],
        "raw": {
            "pct_above_200_sma": round(pct_above_200, 1),
            "pct_above_50_sma": round(pct_above_50, 1),
            "new_52w_highs": new_highs,
            "new_52w_lows": new_lows,
            "spy_14d_roc_pct": round(spy_roc, 2),
            "vix_level": round(vix_level, 2),
            "sample_size": total,
        },
    }


# ============================================================================
# Report history (multi-day streak tracking)
# ============================================================================

def load_history() -> dict:
    if not HISTORY_PATH.exists():
        return {}
    try:
        return json.loads(HISTORY_PATH.read_text())
    except Exception:
        return {}


def save_history(history: dict) -> None:
    HISTORY_PATH.parent.mkdir(parents=True, exist_ok=True)
    HISTORY_PATH.write_text(json.dumps(history, indent=2))


def days_on_report(history: dict, ticker: str) -> int:
    entries = history.get(ticker, [])
    if not entries:
        return 1
    # Count today's appearance + how many trailing consecutive trading days
    # the stock also appeared. Loose definition: count unique dates in trailing window.
    cutoff = (datetime.utcnow() - timedelta(days=10)).strftime("%Y-%m-%d")
    recent = [d for d in entries if d >= cutoff]
    return len(set(recent)) + 1  # +1 for today


def update_history(history: dict, todays_tickers: list[str]) -> None:
    today = datetime.utcnow().strftime("%Y-%m-%d")
    cutoff = (datetime.utcnow() - timedelta(days=HISTORY_RETENTION_DAYS)).strftime("%Y-%m-%d")

    for ticker in todays_tickers:
        entries = history.setdefault(ticker, [])
        if today not in entries:
            entries.append(today)
        # Prune old
        history[ticker] = [d for d in entries if d >= cutoff]
    # Drop empty tickers
    for ticker in list(history.keys()):
        if ticker.startswith("_"):
            continue  # keep meta entries like _breadth
        if not history[ticker]:
            del history[ticker]


# ============================================================================
# Signals archive (rolling 7-day store for the Recent Quality Breakouts section)
# ============================================================================

def load_signals_archive() -> list[dict]:
    if not SIGNALS_ARCHIVE_PATH.exists():
        return []
    try:
        data = json.loads(SIGNALS_ARCHIVE_PATH.read_text())
        return data.get("signals", []) if isinstance(data, dict) else []
    except Exception:
        return []


def save_signals_archive(archive: list[dict]) -> None:
    SIGNALS_ARCHIVE_PATH.parent.mkdir(parents=True, exist_ok=True)
    SIGNALS_ARCHIVE_PATH.write_text(json.dumps({"signals": archive}, indent=2))


def _extract_max_volume_mult(sig: dict) -> float:
    """Max volume_multiple across all patterns triggered on this signal."""
    patterns = sig.get("patterns", {})
    if not isinstance(patterns, dict):
        return 0.0
    mults = [
        p.get("volume_multiple", 0)
        for p in patterns.values()
        if isinstance(p, dict) and p.get("triggered")
    ]
    return float(max(mults)) if mults else 0.0


def update_signals_archive(
    archive: list[dict], todays_signals: list[dict], today_str: str
) -> list[dict]:
    """Prune old entries, drop any prior entry for today (re-runs), add today's."""
    cutoff = (
        datetime.utcnow() - timedelta(days=ARCHIVE_RETENTION_DAYS)
    ).strftime("%Y-%m-%d")
    archive = [
        s for s in archive
        if s.get("date", "") >= cutoff and s.get("date") != today_str
    ]
    for sig in todays_signals:
        archive.append({
            "date": today_str,
            "ticker": sig["ticker"],
            "name": sig.get("name", ""),
            "sector": sig.get("sector", "Unknown"),
            "score": sig["score"],
            "pattern_labels": sig.get("pattern_labels", []),
            "entry": sig["entry"],
            "stop": sig["stop"],
            "tp1": sig["tp1"],
            "tp2": sig["tp2"],
            "piotroski": sig.get("piotroski"),
            "days_on_report": sig.get("days_on_report", 1),
            "volume_multiple": _extract_max_volume_mult(sig),
            "plan": sig.get("plan"), "shown": bool(sig.get("shown")),
        })
    return archive


def compute_recent_high_quality(archive: list[dict], n: int = RECENT_TOP_N) -> list[dict]:
    """Composite-ranked top N unique tickers from the archive.

    Ranking prioritises high-conviction, repeated appearances, and volume:
      keep_score = best_score_achieved
                 + recency_bonus (+15 within 7d / +5 within 21d)
                 + appearance_bonus (+2 per appearance, cap 15)
                 + volume_bonus (+5 if max_vol_mult >= 2.0, +10 if >= 3.0)

    Only tickers whose best score ever met HIGH_QUALITY_THRESHOLD are eligible.
    Each returned entry aggregates the ticker's history: best_score with its
    date, total appearances, latest appearance date, max volume multiple,
    and the peak signal's entry/stop/TP levels.
    """
    if not archive:
        return []

    today = datetime.utcnow().date()

    # Aggregate per ticker
    by_ticker: dict[str, dict] = {}
    for s in archive:
        t = s.get("ticker")
        if not t:
            continue
        score = float(s.get("score", 0))
        vol_mult = float(s.get("volume_multiple", 0))
        date_str = s.get("date", "")

        if t not in by_ticker:
            by_ticker[t] = {
                "ticker": t,
                "name": s.get("name", ""),
                "sector": s.get("sector", "Unknown"),
                "best_score": score,
                "best_score_date": date_str,
                "peak_entry": s.get("entry"),
                "peak_stop": s.get("stop"),
                "peak_tp1": s.get("tp1"),
                "peak_tp2": s.get("tp2"),
                "peak_patterns": s.get("pattern_labels", []),
                "piotroski": s.get("piotroski"),
                "appearances": 1,
                "latest_date": date_str,
                "max_vol_mult": vol_mult,
            }
        else:
            agg = by_ticker[t]
            agg["appearances"] += 1
            if date_str > agg["latest_date"]:
                agg["latest_date"] = date_str
            if vol_mult > agg["max_vol_mult"]:
                agg["max_vol_mult"] = vol_mult
            if score > agg["best_score"]:
                agg["best_score"] = score
                agg["best_score_date"] = date_str
                agg["peak_entry"] = s.get("entry")
                agg["peak_stop"] = s.get("stop")
                agg["peak_tp1"] = s.get("tp1")
                agg["peak_tp2"] = s.get("tp2")
                agg["peak_patterns"] = s.get("pattern_labels", [])
                # Refresh sector/piotroski with the peak signal's values
                if s.get("piotroski") is not None:
                    agg["piotroski"] = s.get("piotroski")

    # Filter: only tickers whose peak score met the quality bar
    eligible = [c for c in by_ticker.values() if c["best_score"] >= HIGH_QUALITY_THRESHOLD]

    # Compute keep_score for ranking
    for c in eligible:
        try:
            latest = datetime.strptime(c["latest_date"], "%Y-%m-%d").date()
            days_since = (today - latest).days
        except (ValueError, TypeError):
            days_since = 999

        # Recency bonus
        if days_since <= 7:
            recency = 15
        elif days_since <= 21:
            recency = 5
        else:
            recency = 0

        # Appearance bonus: 2 per appearance, capped at 15
        appearance_bonus = min(c["appearances"] * 2, 15)

        # Volume bonus
        if c["max_vol_mult"] >= 3.0:
            vol_bonus = 10
        elif c["max_vol_mult"] >= 2.0:
            vol_bonus = 5
        else:
            vol_bonus = 0

        c["keep_score"] = round(c["best_score"] + recency + appearance_bonus + vol_bonus, 1)

    eligible.sort(key=lambda c: c["keep_score"], reverse=True)
    return eligible[:n]


# ============================================================================
# Orchestration
# ============================================================================

def main() -> None:
    log("=== Daily scan starting ===")
    today_str = datetime.utcnow().strftime("%Y-%m-%d")
    generated_at = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")

    # Load inputs
    universe = load_eligible_universe()
    eligible = universe["eligible"]
    mapped = sum(1 for e in eligible if sector_etf_for(e.get("sector", "")))
    if mapped < len(eligible) * 0.5:
        log(f"WARNING: only {mapped}/{len(eligible)} tickers have a mappable sector. "
            f"Sector gates are effectively OFF. Add a Sector column to "
            f"input/manual_universe.csv (see SCREENING.md). The tested strategy and the positional page use "
            f"Yahoo's sector/industry instead, so they are not affected.")
    log(f"Loaded eligible universe: {len(eligible)} tickers "
        f"(refreshed {universe['refreshed_at']})")

    history = load_history()

    # Fetch SPY and VIX for breadth
    log("Fetching SPY, QQQ and VIX...")
    spy = fetch_prices(SPY_SYMBOL)
    time.sleep(YFINANCE_DELAY_SECONDS)
    qqq = fetch_prices(QQQ_SYMBOL)
    time.sleep(YFINANCE_DELAY_SECONDS)
    vix = fetch_prices(VIX_SYMBOL, period="3mo")
    if spy is None or vix is None:
        sys.exit("ERROR: could not fetch SPY or VIX; aborting scan.")

    # Fetch sector SPDR ETFs and compute sector ranks
    sector_ranks: dict[str, int] = {}
    sector_rs: dict[str, float] = {}
    if SECTOR_GATING_ENABLED:
        log(f"Fetching {len(SECTOR_ETFS)} sector ETFs...")
        sector_etf_data = fetch_sector_etfs()
        sector_rs = compute_sector_rs(sector_etf_data, spy)
        sector_ranks = rank_sectors(sector_rs)
        ranked_display = ", ".join(
            f"{etf}#{r} ({sector_rs.get(etf, 0):+.1f}%)"
            for etf, r in sorted(sector_ranks.items(), key=lambda kv: kv[1])
        )
        log(f"Sector ranks (strongest first): {ranked_display}")

    # ---- Pass 1: pre-confluence filters + pattern detection ----
    log(f"Pass 1 — scanning {len(eligible)} eligible tickers...")
    price_cache: dict[str, pd.DataFrame] = {}
    no_data = 0
    no_data_tickers: list[str] = []
    trend_pass = 0
    behavioral_pass = 0
    momentum_pass = 0
    pattern_pass = 0
    raw_candidates: list[dict] = []
    raw_watchlist: list[dict] = []
    raw_supertrend: list[dict] = []
    raw_recovery: list[dict] = []
    ticker_rs: dict[str, float] = {}
    illiquid: set[str] = set()
    liquidity_info: dict[str, dict] = {}

    for i, entry in enumerate(eligible):
        ticker = entry["ticker"]
        prices = fetch_prices(ticker)
        time.sleep(YFINANCE_DELAY_SECONDS)
        if prices is None:
            no_data += 1
            no_data_tickers.append(ticker)
            if (i + 1) % 50 == 0:
                log(f"  {i+1}/{len(eligible)} scanned, {len(raw_candidates)} candidates, {no_data} skipped")
            continue
        price_cache[ticker] = prices

        # Liquidity filter — applies to every section (Pass 1b/1c skip these too)
        liq_ok, liq_ctx = passes_liquidity(prices)
        liquidity_info[ticker] = liquidity_profile(liq_ctx)
        if not liq_ok:
            illiquid.add(ticker)
            continue

        # Trend filter (Layer 4)
        trend_ok, trend_ctx = passes_trend_filter(prices, spy)
        if not trend_ok:
            if (i + 1) % 50 == 0:
                log(f"  {i+1}/{len(eligible)} scanned, {len(raw_candidates)} candidates")
            continue
        trend_pass += 1

        # Behavioral filter (Layer 5)
        beh_ok, beh_ctx = passes_behavioral_filter(prices, ticker)
        if not beh_ok:
            continue
        behavioral_pass += 1

        # Momentum confluence (NEW — Confluence gate 1)
        mom_ok, mom_ctx = passes_momentum_confluence(prices)
        if not mom_ok:
            continue
        momentum_pass += 1

        # Compute RS vs SPY (will be percentile-ranked after loop); do this
        # BEFORE pattern branching so breakouts, watchlist, AND supertrend
        # all share the same percentile ranking pool.
        rs_val = compute_ticker_rs(prices, spy)
        if rs_val is not None:
            ticker_rs[ticker] = rs_val

        # (Supertrend flips are detected in Pass 1c on the broader quality base.)

        # Pattern detection: pattern fired → breakout candidate; else → watchlist
        p_result = patterns.scan_all_patterns(prices)
        pattern_triggered = patterns.any_triggered(p_result)

        if pattern_triggered:
            pattern_pass += 1
            raw_candidates.append({
                "ticker": ticker,
                "entry": entry,
                "trend_ctx": trend_ctx,
                "beh_ctx": beh_ctx,
                "momentum_ctx": mom_ctx,
                "p_result": p_result,
                "rs_raw": rs_val,
            })
        else:
            # Watchlist: no pattern fired, but trend + behavioral + momentum
            # all passed. Record for Pass 2 scoring (RS + sector gates applied).
            acc_days = patterns.accumulation_day_count(prices, ACCUMULATION_LOOKBACK_DAYS)
            range_pos = patterns.range_52w_position(prices)
            setup = compute_watchlist_setup(prices)
            if setup is None:
                # Already extended past 55-day high with no pattern trigger;
                # not a clean watchlist setup, skip.
                if (i + 1) % 50 == 0:
                    log(f"  {i+1}/{len(eligible)} scanned, "
                        f"{len(raw_candidates)} breakouts, {len(raw_watchlist)} watchlist")
                continue
            raw_watchlist.append({
                "ticker": ticker,
                "entry": entry,
                "trend_ctx": trend_ctx,
                "beh_ctx": beh_ctx,
                "momentum_ctx": mom_ctx,
                "rs_raw": rs_val,
                "accumulation_days": acc_days,
                "range_52w_position": range_pos,
                "setup": setup,
            })

        if (i + 1) % 50 == 0:
            log(f"  {i+1}/{len(eligible)} scanned, "
                f"{len(raw_candidates)} breakouts, {len(raw_watchlist)} watchlist")

    log(f"Pass 1 complete: {no_data} skipped, {trend_pass} trend, "
        f"{behavioral_pass} behavioral, {momentum_pass} momentum, "
        f"{pattern_pass} patterns → {len(raw_candidates)} breakouts, "
        f"{len(raw_watchlist)} watchlist, {len(raw_supertrend)} supertrend.")

    # ---- One retry for stocks (and SPY / QQQ) that came back broken or a session behind ----
    expected = expected_last_session()
    retry = [t for t, df in price_cache.items()
             if df.attrs.get("repaired_bars", 0) > 0 or df.index[-1].date() < expected]
    idx_behind = spy.index[-1].date() < expected
    if len(retry) >= RETRY_MIN_TICKERS or idx_behind:
        log(f"Retry: {len(retry)} tickers broken or behind the {expected} session"
            f"{' (SPY too)' if idx_behind else ''}; waiting {RETRY_WAIT_SECONDS}s and downloading them again...")
        time.sleep(RETRY_WAIT_SECONDS)
        fixed = 0
        for t in ([SPY_SYMBOL, QQQ_SYMBOL] if idx_behind else []) + retry:
            again = fetch_prices(t)
            time.sleep(YFINANCE_DELAY_SECONDS)
            if again is None:
                continue
            old = spy if t == SPY_SYMBOL else qqq if t == QQQ_SYMBOL else price_cache.get(t)
            better = old is None or again.index[-1] > old.index[-1] or (
                again.index[-1] == old.index[-1] and again.attrs.get("repaired_bars", 0) < old.attrs.get("repaired_bars", 0))
            if not better:
                continue
            fixed += 1
            if t == SPY_SYMBOL:
                spy = again
            elif t == QQQ_SYMBOL:
                qqq = again
            else:
                price_cache[t] = again
                liq_ok, liq_ctx = passes_liquidity(again)
                liquidity_info[t] = liquidity_profile(liq_ctx)
                (illiquid.discard if liq_ok else illiquid.add)(t)
        log(f"Retry: {fixed} improved.")

    # ---- Data-health check on what was downloaded ----
    health = assess_fetch_health(len(eligible), price_cache, no_data_tickers, spy.index[-1].date(), expected)
    log(f"Data health: {health['level'].upper()} — {health['fetched']}/{health['eligible']} downloaded "
        f"({health['fetch_rate']}%), {len(health['stale'])} stale vs SPY {health['reference_date']}, "
        f"{len(health['repaired'])} broken bars removed, {len(health['volume_filled'])} volume filled, "
        f"expected session {health['expected_date']}{' (REPORT IS A SESSION BEHIND)' if health['behind'] else ''}, "
        f"no data: {', '.join(health['no_data']) or 'none'}")
    if health["level"] == "fail":
        abort_unhealthy(health["fail"])

    # ---- Pass 1b: Recovery scan (independent of trend filter) ----
    # Recovery stocks have been WEAK recently (crossed below 200 EMA, now recovering)
    # so they typically fail the main trend filter (close within 25% of 52W high).
    # We run a dedicated pass that only requires behavioral filter + momentum ≥ 3/4.
    log("Pass 1b — scanning for 20/200 EMA recovery setups (coming out of correction)...")
    recovery_scanned = 0
    recovery_behavioral_pass = 0
    recovery_cross_pass = 0
    recovery_momentum_pass = 0
    eligible_lookup = {e["ticker"]: e for e in eligible}
    cross_whipsaws: dict[str, dict] = {}   # per section: whipsaw re-crosses rejected

    for ticker, prices in price_cache.items():
        entry_info = eligible_lookup.get(ticker)
        if not entry_info or ticker in illiquid:
            continue
        recovery_scanned += 1

        beh_ok, _ = passes_behavioral_filter(prices, ticker)
        if not beh_ok:
            continue
        recovery_behavioral_pass += 1

        recovery_state = patterns.golden_cross_recovery(
            prices,
            short_period=RECOVERY_SHORT_EMA_PERIOD,
            long_period=RECOVERY_LONG_EMA_PERIOD,
            max_distance_pct=RECOVERY_MAX_DISTANCE_PCT,
            crossover_lookback_days=RECOVERY_CROSSOVER_LOOKBACK,
            rising_lookback_days=RECOVERY_RISING_LOOKBACK,
            min_below_bars=CROSS_RULES["recovery"][0],
            min_depth_pct=CROSS_RULES["recovery"][1],
            stats=cross_whipsaws.setdefault("recovery", {}),
        )
        if recovery_state is None:
            continue
        recovery_cross_pass += 1

        _, mom_ctx = passes_momentum_confluence(prices)
        if RECOVERY_STRICT_MOMENTUM:
            if mom_ctx.get("pass_count", 0) < RECOVERY_MOMENTUM_PASSES_MIN:
                continue
        else:
            close_r = float(prices["Close"].iloc[-1])
            rsi_r = float(patterns.rsi(prices["Close"], 14).iloc[-1])
            if not (close_r > recovery_state["short_ema"] and close_r > recovery_state["long_ema"] and rsi_r >= 50):
                continue
        recovery_momentum_pass += 1

        # Compute RS if not already (recovery tickers may not have passed main trend filter)
        rs_val = ticker_rs.get(ticker)
        if rs_val is None:
            rs_val = compute_ticker_rs(prices, spy)
            if rs_val is not None:
                ticker_rs[ticker] = rs_val

        acc_days = patterns.accumulation_day_count(prices, ACCUMULATION_LOOKBACK_DAYS)

        raw_recovery.append({
            "ticker": ticker,
            "entry": entry_info,
            "mom_ctx": mom_ctx,
            "rs_raw": rs_val,
            "recovery_state": recovery_state,
            "accumulation_days": acc_days,
        })

    log(f"Pass 1b complete: {recovery_scanned} scanned → {recovery_behavioral_pass} behavioral → "
        f"{recovery_cross_pass} valid crossovers → {recovery_momentum_pass} momentum-OK "
        f"→ {len(raw_recovery)} recovery candidates.")

    # ---- Pass 1c: full-universe RS + quality-base setups ----
    # (1) Compute raw RS for EVERY fetched ticker so percentiles rank against the
    #     whole universe (previously only trend-filter survivors were ranked,
    #     which made "RS >= 75" mean "top 25% of the strongest 25%").
    # (2) Collect support/resistance, break-retest and reversal candidates from a
    #     "quality base": behavioral filter + close above a rising 200 SMA.
    log("Pass 1c — full-universe RS + support/resistance, break-retest, reversal scan...")
    raw_sr: list[dict] = []
    raw_retest: list[dict] = []
    raw_reversal: list[dict] = []
    raw_mtf_rsi: list[dict] = []
    raw_positional: list[dict] = []
    st_counts = {"fresh": 0, "whipsaw": 0, "old": 0}
    raw_ema2050: list[dict] = []
    ema2050_not_uptrend = 0
    raw_earlyrev: list[dict] = []
    raw_golden: list[dict] = []
    raw_value: list[dict] = []
    raw_bases: list[dict] = []
    raw_vcp: list[dict] = []
    quality_base_pass = 0

    for ticker, prices in price_cache.items():
        entry_info = eligible_lookup.get(ticker)
        if not entry_info or ticker in illiquid:
            continue
        if ticker not in ticker_rs:
            rs_val = compute_ticker_rs(prices, spy)
            if rs_val is not None:
                ticker_rs[ticker] = rs_val

        # Simple 20/50 EMA cross — no quality gates, only the uptrend filter (and liquidity)
        x2050 = patterns.ema_cross_up(prices, 20, 50, EMA2050_MAX_CROSS_AGE, *CROSS_RULES["ema2050"],
                                      stats=cross_whipsaws.setdefault("ema2050", {}))
        # still a valid signal today: price above both EMAs and the 20 EMA rising
        if x2050 and not (x2050["close"] > x2050["fast_ema"] and x2050["close"] > x2050["slow_ema"]
                          and x2050["fast_rising"]):
            x2050 = None
        if x2050:
            up = uptrend_state(prices)
            if up["ok"] or not EMA2050_REQUIRE_UPTREND:
                raw_ema2050.append({"ticker": ticker, "entry_info": entry_info, "x": x2050, "trend": up,
                                    "plan": patterns.plan_ema2050_trade(prices, x2050["cross_idx"])})
            else:
                ema2050_not_uptrend += 1

        if len(prices) < 221:
            continue
        beh_ok, _ = passes_behavioral_filter(prices, ticker)

        # Early reversal (warning or fresh confirmation). Runs before the 200-SMA quality
        # base on purpose: reversal candidates are usually below their short-term averages.
        if beh_ok or not REV_REQUIRE_BEHAVIORAL:
            rv_scan = patterns.early_reversal_scan(
                prices, REV_MIN_CLUES, REV_CONFIRM_BARS, REV_RR, REV_MAX_RISK_ATR, REV_SWING_LEN, REV_BAND_LEN,
                REV_BAND_MULT, 14, 14, REV_RSI_OVERSOLD, REV_WICK_RATIO, REV_VOL_MULT)
            if rv_scan:
                b, w = rv_scan["buy"], rv_scan["warning"]
                fresh_buy = b is not None and b["age"] <= REV_MAX_CONFIRM_AGE and not b["stopped"]
                live_warn = w is not None and not w["too_wide"] and w["bars_left"] > 0
                if fresh_buy or live_warn:
                    raw_earlyrev.append({"ticker": ticker, "entry_info": entry_info, "scan": rv_scan,
                                         "htf": patterns.higher_tf_trend(prices, REV_WAVE_LEN, REV_WAVE_MULT, 14)})

        if not beh_ok:
            continue

        # Bases at support + VCP forming (daily patterns; uptrend context only)
        cb = prices["Close"]
        s200 = cb.rolling(200).mean()
        s50_b, s200_b, s200_prev = float(cb.rolling(50).mean().iloc[-1]), float(s200.iloc[-1]), float(s200.iloc[-21])
        last_b = float(cb.iloc[-1])
        rising200 = s200_b > s200_prev
        if rising200:
            pat = patterns.double_bottom(prices)
            if pat and pat["low2"] < s200_b * BASE_DB_MIN_SMA200:
                pat = None
            if pat is None and last_b > s200_b:
                pat = patterns.consolidation_at_support(prices)
            if pat:
                lv = [x for x in patterns.sr_levels(prices, SR_LOOKBACK_BARS, SR_PIVOT_WING, SR_CLUSTER_PCT)
                      if x["touches"] >= 3 and abs(x["level"] / pat["support"] - 1) * 100 <= BASE_CONFLUENCE_PCT]
                ma = [name for name, val in (("50 SMA", s50_b), ("200 SMA", s200_b))
                      if abs(val / pat["support"] - 1) * 100 <= BASE_CONFLUENCE_PCT]
                raw_bases.append({"ticker": ticker, "entry_info": entry_info, "pat": pat,
                                  "sr_confluence": max((x["touches"] for x in lv), default=0), "ma_confluence": ma,
                                  "above200": last_b > s200_b, "s50_over_200": s50_b > s200_b,
                                  "bounce_today": last_b > float(prices["High"].iloc[-2])})
            if last_b > s50_b > s200_b:
                vp = patterns.vcp_forming(prices)
                hi52 = float(prices["High"].iloc[-252:].max())
                if vp and (1 - vp["pivot"] / hi52) * 100 <= VCP_MAX_FROM_HIGH_PCT:
                    raw_vcp.append({"ticker": ticker, "entry_info": entry_info, "vcp": vp,
                                    "pivot_from_high": round((1 - vp["pivot"] / hi52) * 100, 1)})

        # Fair value & 50/200 golden cross: technical context now, fundamentals after the loop.
        close_v = prices["Close"]
        sma200_v, last_v = float(close_v.rolling(200).mean().iloc[-1]), float(close_v.iloc[-1])
        tech_v = {"pct_above_200": (last_v / sma200_v - 1) * 100, "rsi": float(patterns.rsi(close_v, 14).iloc[-1])}
        trend_v = ((last_v >= sma200_v * VAL_TREND_TOLERANCE or not VAL_REQUIRE_TREND)
                   and tech_v["pct_above_200"] <= VAL_MAX_PCT_ABOVE_200SMA and tech_v["rsi"] <= VAL_MAX_DAILY_RSI)
        x50 = patterns.ema_cross_up(prices, 50, 200, VAL_GC_MAX_AGE, *CROSS_RULES["golden_cross_50"],
                                    stats=cross_whipsaws.setdefault("golden_cross_50", {}))
        gc_ok = bool(x50 and x50["close"] > x50["fast_ema"] and x50["close"] > x50["slow_ema"] and x50["fast_rising"])
        if trend_v or gc_ok:
            raw_value.append({
                "ticker": ticker, "entry_info": entry_info, "tech": {**tech_v, "sma200": sma200_v, "close": last_v},
                "trend_ok": trend_v, "gc": x50 if gc_ok else None,
                "gc_plan": patterns.plan_golden_cross_trade(prices, x50["cross_idx"], x50["slow_at_cross"]) if gc_ok else None,
            })

        # Golden cross (20/200 EMA): fresh, price above both EMAs, 20 EMA rising, RSI > 50.
        # Fundamentals are checked after the loop.
        xgc = patterns.ema_cross_up(prices, 20, 200, GC_MAX_CROSS_AGE, *CROSS_RULES["golden_cross"],
                                    stats=cross_whipsaws.setdefault("golden_cross", {}))
        if xgc:
            rsi_gc = float(patterns.rsi(prices["Close"], 14).iloc[-1])
            if (xgc["close"] > xgc["fast_ema"] and xgc["close"] > xgc["slow_ema"]
                    and xgc["fast_rising"] and rsi_gc > GC_MIN_DAILY_RSI):
                raw_golden.append({"ticker": ticker, "entry_info": entry_info, "x": xgc, "rsi": rsi_gc,
                                   "plan": patterns.plan_golden_cross_trade(prices, xgc["cross_idx"], xgc["slow_at_cross"])})

        m_rsi = patterns.mtf_rsi_bounce(
            prices, MTF_RSI_MONTHLY_MIN, MTF_RSI_WEEKLY_MIN, MTF_RSI_DAILY_LEVEL, MTF_RSI_CROSS_LOOKBACK
        )
        if m_rsi and m_rsi["cross_vol_mult"] >= MTF_RSI_MIN_CROSS_VOL:
            raw_mtf_rsi.append({"ticker": ticker, "entry": entry_info, "m": m_rsi,
                                "acc_days": patterns.accumulation_day_count(prices, ACCUMULATION_LOOKBACK_DAYS)})

        close_s = prices["Close"]
        sma200 = close_s.rolling(200).mean()
        if not (close_s.iloc[-1] > sma200.iloc[-1] and sma200.iloc[-1] > sma200.iloc[-21]):
            continue
        quality_base_pass += 1

        # Positional candidate: record extension metrics; fundamentals checked after the loop
        sma50_now = float(close_s.rolling(50).mean().iloc[-1])
        close_now = float(close_s.iloc[-1])
        weekly_close = close_s.resample("W-FRI").last().dropna()
        raw_positional.append({
            "ticker": ticker, "entry": entry_info,
            "close": close_now, "sma50": sma50_now, "sma200": float(sma200.iloc[-1]),
            "high_252": float(prices["High"].iloc[-252:].max()),
            "tech": {
                "pct_above_200": (close_now / float(sma200.iloc[-1]) - 1) * 100,
                "pct_above_50": (close_now / sma50_now - 1) * 100,
                "rsi": float(patterns.rsi(close_s, 14).iloc[-1]),
                "weekly_rsi": float(patterns.rsi(weekly_close, 14).iloc[-1]) if len(weekly_close) >= 30 else None,
            },
        })

        _, mom_ctx_c = passes_momentum_confluence(prices)

        # Fresh Supertrend long flip: flipped within SUPERTREND_MAX_FLIP_AGE_DAYS sessions,
        # after a real short phase (not a 1-2 bar whipsaw inside an existing uptrend).
        st_c = patterns.supertrend_state(prices, SUPERTREND_ATR_PERIOD, SUPERTREND_MULTIPLIER)
        if st_c and st_c["direction"] == 1:
            if st_c["days_since_flip"] > SUPERTREND_MAX_FLIP_AGE_DAYS:
                st_counts["old"] += 1
            elif st_c["prior_run_bars"] < SUPERTREND_MIN_PRIOR_BARS:
                st_counts["whipsaw"] += 1
            else:
                st_counts["fresh"] += 1
                raw_supertrend.append({
                    "ticker": ticker, "entry": entry_info, "momentum_ctx": mom_ctx_c, "st_state": st_c,
                    "accumulation_days": patterns.accumulation_day_count(prices, ACCUMULATION_LOOKBACK_DAYS),
                })

        base = {
            "ticker": ticker,
            "entry": entry_info,
            "sma50": float(close_s.rolling(50).mean().iloc[-1]),
            "dry_up": volume_dry_up(prices),
            "mom_passes": mom_ctx_c.get("pass_count", 0),
        }

        sr = patterns.nearest_support_resistance(
            prices, SR_LOOKBACK_BARS, SR_PIVOT_WING, SR_CLUSTER_PCT, SR_MIN_TOUCHES
        )
        near_s = sr["support"] is not None and sr["support"]["distance_pct"] <= SR_NEAR_PCT
        near_r = sr["resistance"] is not None and sr["resistance"]["distance_pct"] <= SR_NEAR_PCT
        if near_s or near_r:
            raw_sr.append({**base, "sr": sr,
                           "acc_days": patterns.accumulation_day_count(prices, ACCUMULATION_LOOKBACK_DAYS)})

        bo = patterns.recent_breakout_status(
            prices, max_age=RETEST_MAX_AGE_BARS, level_window=RETEST_LEVEL_WINDOW,
            vol_mult_min=patterns.VOLUME_MULTIPLE_THRESHOLD,
            retest_band_pct=RETEST_BAND_PCT, fail_pct=RETEST_FAIL_PCT,
        )
        if bo:
            raw_retest.append({**base, "bo": bo})

        rv = patterns.reversal_swing_setup(
            prices, REVERSAL_MIN_PULLBACK_PCT, REVERSAL_MAX_PULLBACK_PCT, REVERSAL_RSI_OVERSOLD
        )
        if rv:
            raw_reversal.append({**base, "rv": rv, "vol_mult": patterns.volume_multiple(prices)})

    log(f"Pass 1c complete: RS computed for {len(ticker_rs)} tickers; {quality_base_pass} in quality base "
        f"→ {len(raw_sr)} near S/R, {len(raw_retest)} recent breakouts, {len(raw_reversal)} reversal triggers, "
        f"{len(raw_mtf_rsi)} MTF-RSI bounces; {len(illiquid)} illiquid tickers excluded. Supertrend long: "
        f"{st_counts['fresh']} fresh flips (≤{SUPERTREND_MAX_FLIP_AGE_DAYS}d), {st_counts['whipsaw']} whipsaw re-flips ignored, "
        f"{st_counts['old']} older trends ignored.")

    # ---- Monthly leaders: measure every liquid stock (ranking happens after fundamentals) ----
    leader_metrics = {}
    for t_, px_ in price_cache.items():
        if t_ in illiquid:
            continue
        m_ = leaders.leader_metrics(px_)
        if m_:
            leader_metrics[t_] = m_
    leader_prewarm = [t_ for t_, m_ in sorted(leader_metrics.items(), key=lambda kv: -kv[1]["weighted_mom"])
                      if m_["template"]][:LEADERS_PREWARM]

    # ---- Fundamentals for positional candidates (cached, weekly refresh, capped) ----
    fundamentals = load_fundamentals_cache()
    f_targets = list(dict.fromkeys([c["ticker"] for c in raw_earlyrev] + [c["ticker"] for c in raw_golden]
                                   + [c["ticker"] for c in raw_positional]
                                   + [c["ticker"] for c in raw_value if c["gc"]] + [c["ticker"] for c in raw_value]
                                   + leader_prewarm + sorted(t for t in price_cache if t not in illiquid)))
    f_refreshed, f_failed = refresh_fundamentals(fundamentals, f_targets, today_str)
    save_fundamentals_cache(fundamentals)
    f_available = sum(1 for c in raw_positional
                      if c["ticker"] in fundamentals and not fundamentals[c["ticker"]].get("error"))
    log(f"Fundamentals: refreshed {f_refreshed}, failed {f_failed}; "
        f"{f_available}/{len(raw_positional)} positional candidates have data.")

    # ---- Confluence gates: RS percentile + sector regime ----
    rs_percentiles = compute_rs_percentiles(ticker_rs)

    # ---- Pass 2: apply RS + sector gates, finalize scoring ----
    log("Pass 2 — applying confluence gates and finalizing scores...")
    signals: list[dict] = []
    rs_gated = 0
    sector_gated = 0

    for cand in raw_candidates:
        ticker = cand["ticker"]
        entry = cand["entry"]
        prices = price_cache[ticker]
        rs_pct = rs_percentiles.get(ticker)
        sector_label = entry.get("sector", "Unknown")

        # Confluence gate 2: RS percentile
        if rs_pct is None or rs_pct < RS_PERCENTILE_MIN:
            rs_gated += 1
            continue

        # Confluence gate 3: sector regime
        sector_ok, sector_rank = passes_sector_gate(sector_label, sector_ranks)
        if not sector_ok:
            sector_gated += 1
            continue

        # Score with confluence bonuses
        days_in_cons = patterns.days_since_prior_high(prices)
        streak = days_on_report(history, ticker)
        momentum_pass_count = cand["momentum_ctx"].get("pass_count", 0)
        score, score_breakdown = compute_score(
            cand["p_result"], entry.get("piotroski_f_score"), cand["trend_ctx"],
            days_in_cons, streak,
            rs_percentile=rs_pct, sector_rank=sector_rank,
            momentum_pass_count=momentum_pass_count,
        )
        stops = compute_stop_and_targets(prices, cand["p_result"])

        signals.append({
            "ticker": ticker,
            "name": entry["name"],
            "sector": sector_label,
            "sector_rank": sector_rank,
            "score": score,
            "score_breakdown": score_breakdown,
            "patterns": cand["p_result"],
            "pattern_labels": patterns.pattern_labels(cand["p_result"]),
            "trend_context": cand["trend_ctx"],
            "behavioral": cand["beh_ctx"],
            "momentum_context": cand["momentum_ctx"],
            "rs_percentile": rs_pct,
            "rs_raw": cand["rs_raw"],
            "days_in_consolidation": days_in_cons,
            "days_on_report": streak,
            "piotroski": entry.get("piotroski_f_score"),
            "fake_flags": patterns.todays_breakout_risk(prices, stops.get("breakout_level_used")),
            **stops,
        })

    log(f"Pass 2 (breakouts) complete: {rs_gated} dropped by RS<{RS_PERCENTILE_MIN}, "
        f"{sector_gated} dropped by sector gate → {len(signals)} final breakout signals.")

    # ---- Pass 2b: apply same RS + sector gates to watchlist ----
    log("Pass 2b — scoring watchlist candidates...")
    watchlist: list[dict] = []
    wl_rs_gated = 0
    wl_sector_gated = 0

    for cand in raw_watchlist:
        ticker = cand["ticker"]
        entry = cand["entry"]
        rs_pct = rs_percentiles.get(ticker)
        sector_label = entry.get("sector", "Unknown")

        if rs_pct is None or rs_pct < RS_PERCENTILE_MIN:
            wl_rs_gated += 1
            continue
        sector_ok, sector_rank = passes_sector_gate(sector_label, sector_ranks)
        if not sector_ok:
            wl_sector_gated += 1
            continue

        mom_passes = cand["momentum_ctx"].get("pass_count", 0)
        wl_score, wl_breakdown = compute_watchlist_score(
            rs_percentile=rs_pct,
            momentum_passes=mom_passes,
            sector_rank=sector_rank,
            accumulation_days=cand["accumulation_days"],
            range_52w_position=cand["range_52w_position"],
        )

        watchlist.append({
            "ticker": ticker,
            "name": entry["name"],
            "sector": sector_label,
            "sector_rank": sector_rank,
            "watchlist_score": wl_score,
            "watchlist_breakdown": wl_breakdown,
            "rs_percentile": rs_pct,
            "momentum_passes": mom_passes,
            "accumulation_days": cand["accumulation_days"],
            "range_52w_position": cand["range_52w_position"],
            "piotroski": entry.get("piotroski_f_score"),
            **cand["setup"],  # current, trigger, stop_pending, tp1_pending, tp2_pending, pct_to_trigger
        })

    log(f"Pass 2b (watchlist) complete: {wl_rs_gated} dropped by RS, "
        f"{wl_sector_gated} dropped by sector → {len(watchlist)} watchlist entries.")

    # ---- Pass 2c: Supertrend longs — same RS + sector gates ----
    log("Pass 2c — scoring Supertrend-long candidates...")
    supertrend_list: list[dict] = []
    st_rs_gated = 0
    st_sector_gated = 0

    for cand in raw_supertrend:
        ticker = cand["ticker"]
        entry = cand["entry"]
        rs_pct = rs_percentiles.get(ticker)
        sector_label = entry.get("sector", "Unknown")

        if rs_pct is None or rs_pct < RS_PERCENTILE_MIN:
            st_rs_gated += 1
            continue
        sector_ok, sector_rank = passes_sector_gate(sector_label, sector_ranks)
        if not sector_ok:
            st_sector_gated += 1
            continue

        mom_passes = cand["momentum_ctx"].get("pass_count", 0)
        st_score, st_breakdown = compute_supertrend_score(
            st_state=cand["st_state"],
            rs_percentile=rs_pct,
            momentum_passes=mom_passes,
            sector_rank=sector_rank,
            accumulation_days=cand["accumulation_days"],
        )

        supertrend_list.append({
            "ticker": ticker,
            "name": entry["name"],
            "sector": sector_label,
            "sector_rank": sector_rank,
            "supertrend_score": st_score,
            "supertrend_breakdown": st_breakdown,
            "rs_percentile": rs_pct,
            "momentum_passes": mom_passes,
            "accumulation_days": cand["accumulation_days"],
            "piotroski": entry.get("piotroski_f_score"),
            "close": cand["st_state"]["close"],
            "supertrend_level": cand["st_state"]["level"],
            "stop_distance_pct": cand["st_state"]["stop_distance_pct"],
            "days_since_flip": cand["st_state"]["days_since_flip"],
            "flip_date": cand["st_state"]["flip_date"],
            "prior_run_bars": cand["st_state"]["prior_run_bars"],
        })

    log(f"Pass 2c (supertrend) complete: {st_rs_gated} dropped by RS, "
        f"{st_sector_gated} dropped by sector → {len(supertrend_list)} supertrend longs.")

    # ---- Pass 2d: Recovery — looser RS (60) + sector (top 7) gates ----
    log("Pass 2d — scoring recovery candidates (looser gates than elite)...")
    recovery_list: list[dict] = []
    rec_rs_gated = 0
    rec_sector_gated = 0

    for cand in raw_recovery:
        ticker = cand["ticker"]
        entry = cand["entry"]
        rs_pct = rs_percentiles.get(ticker)
        sector_label = entry.get("sector", "Unknown")

        if rs_pct is None or rs_pct < RECOVERY_RS_MIN:
            rec_rs_gated += 1
            continue

        # Recovery accepts top 7 sectors (vs top 6 for main gates). Ranks are
        # keyed by SPDR ETF, so map the sector label first; unmapped = not gated.
        etf = sector_etf_for(sector_label)
        rank = sector_ranks.get(etf) if etf else None
        if not sector_rank_ok(rank, RECOVERY_SECTOR_RANK_MAX):
            rec_sector_gated += 1
            continue

        mom_passes = cand["mom_ctx"].get("pass_count", 0)
        rec_score, rec_breakdown = compute_recovery_score(
            recovery_state=cand["recovery_state"],
            rs_percentile=rs_pct,
            momentum_passes=mom_passes,
            sector_rank=rank,
            accumulation_days=cand["accumulation_days"],
        )

        recovery_list.append({
            "ticker": ticker,
            "name": entry["name"],
            "sector": sector_label,
            "sector_rank": rank,
            "recovery_score": rec_score,
            "recovery_breakdown": rec_breakdown,
            "rs_percentile": rs_pct,
            "momentum_passes": mom_passes,
            "accumulation_days": cand["accumulation_days"],
            "piotroski": entry.get("piotroski_f_score"),
            "close": cand["recovery_state"]["close"],
            "short_ema": cand["recovery_state"]["short_ema"],
            "long_ema": cand["recovery_state"]["long_ema"],
            "distance_pct": cand["recovery_state"]["distance_pct"],
            "days_since_cross": cand["recovery_state"]["days_since_cross"],
            # not "cross_date": the recovery entry is today's close, so its trade-log
            # signal date must stay today (cross_date would replay from the cross day)
            "recovery_cross_date": cand["recovery_state"]["cross_date"],
            "below_bars": cand["recovery_state"]["below_bars"],
            "below_depth_pct": cand["recovery_state"]["below_depth_pct"],
        })

    log(f"Pass 2d (recovery) complete: {rec_rs_gated} dropped by RS<{RECOVERY_RS_MIN}, "
        f"{rec_sector_gated} dropped by sector → {len(recovery_list)} recovery entries.")

    # ---- Pass 2e: S/R, break-retest, reversal — gates + scoring ----
    log("Pass 2e — scoring support/resistance, break-retest, reversal candidates...")

    def _rank_for(entry_d: dict) -> int | None:
        etf = sector_etf_for(entry_d.get("sector", "Unknown"))
        return sector_ranks.get(etf) if etf else None

    def _common(c: dict, rs_pct: float, rank: int | None) -> dict:
        e = c["entry"]
        return {
            "ticker": c["ticker"], "name": e.get("name", ""), "sector": e.get("sector", "Unknown"),
            "sector_rank": rank, "rs_percentile": rs_pct, "momentum_passes": c["mom_passes"],
            "piotroski": e.get("piotroski_f_score"), "dry_up": c["dry_up"],
        }

    support_list: list[dict] = []
    resistance_list: list[dict] = []
    resistance_not_tight = 0
    for c in raw_sr:
        rs_pct = rs_percentiles.get(c["ticker"])
        rank = _rank_for(c["entry"])
        if rs_pct is None or not sector_rank_ok(rank, SR_SECTOR_RANK_MAX):
            continue
        sr = c["sr"]
        sup, res = sr["support"], sr["resistance"]
        if sup and sup["distance_pct"] <= SR_NEAR_PCT and rs_pct >= SR_SUPPORT_RS_MIN:
            support_list.append({
                **_common(c, rs_pct, rank),
                "score": compute_support_score(sr=sr, rs_percentile=rs_pct, sector_rank=rank,
                                               dry_up=c["dry_up"], sma50=c["sma50"]),
                "close": sr["close"], "level": sup["level"], "touches": sup["touches"],
                "distance_pct": sup["distance_pct"],
                "stop": round(sup["level"] * 0.97, 2),
                "target": res["level"] if res else None,
                "sma50_confluence": abs(sup["level"] - c["sma50"]) / c["sma50"] * 100 <= 2.0,
            })
        px_r = price_cache.get(c["ticker"])
        tight = False
        if px_r is not None and len(px_r) > 40:
            rng10 = (float(px_r["High"].iloc[-10:].max()) / float(px_r["Low"].iloc[-10:].min()) - 1) * 100
            atr_r = patterns.atr(px_r, 14)
            tight = rng10 <= RESISTANCE_MAX_RANGE_10D or float(atr_r.iloc[-1]) <= RESISTANCE_ATR_CONTRACTION * float(atr_r.iloc[-21])
        if res and res["distance_pct"] <= SR_NEAR_PCT and rs_pct >= SR_RESISTANCE_RS_MIN and not tight:
            resistance_not_tight += 1
        if res and res["distance_pct"] <= SR_NEAR_PCT and rs_pct >= SR_RESISTANCE_RS_MIN and tight:
            resistance_list.append({
                **_common(c, rs_pct, rank),
                "score": compute_resistance_score(sr=sr, rs_percentile=rs_pct, sector_rank=rank,
                                                  dry_up=c["dry_up"], momentum_passes=c["mom_passes"],
                                                  accumulation_days=c["acc_days"]),
                "close": sr["close"], "level": res["level"], "touches": res["touches"],
                "distance_pct": res["distance_pct"], "accumulation_days": c["acc_days"],
                "support_below": sup["level"] if sup else None,
            })

    retest_list: list[dict] = []
    holding_list: list[dict] = []
    fake_list: list[dict] = []
    for c in raw_retest:
        rs_pct = rs_percentiles.get(c["ticker"])
        rank = _rank_for(c["entry"])
        bo = c["bo"]
        if rs_pct is None:
            continue

        # Fake / failed breakouts: shown as an "avoid" list, lighter gates
        if bo["status"] in ("failed", "failing"):
            if rs_pct >= FAKE_RS_MIN:
                fake_list.append({**_common(c, rs_pct, rank), **bo,
                                  "score": 100 - bo["breakout_age"]})  # most recent first
            continue

        if rs_pct < RETEST_RS_MIN or not sector_rank_ok(rank, RETEST_SECTOR_RANK_MAX):
            continue
        score = compute_retest_score(bo=bo, rs_percentile=rs_pct, sector_rank=rank,
                                     momentum_passes=c["mom_passes"])
        score -= FAKE_FLAG_PENALTY * len(bo["fake_flags"])
        row = {**_common(c, rs_pct, rank), **bo}

        # High probability: old resistance (≥ 2 touches) retested as support,
        # bounce today, and zero fake-breakout flags.
        row["high_probability"] = (
            bo["status"] == "retest"
            and bo["bounce_today"]
            and bo["resistance_touches"] >= HP_MIN_RESISTANCE_TOUCHES
            and not bo["fake_flags"]
        )
        if row["high_probability"]:
            score += HP_SCORE_BONUS
        row["score"] = round(score, 1)

        if bo["status"] == "retest":
            row["stop"] = round(min(bo["recent_low"], bo["breakout_level"]) * 0.98, 2)
            risk = bo["close"] - row["stop"]
            row["tp1"] = round(bo["close"] + 2 * risk, 2) if risk > 0 else None
            retest_list.append(row)
        else:
            holding_list.append(row)

    # Cross-mark Near Support rows whose support IS a just-broken old resistance
    hp_levels = {r["ticker"]: r["breakout_level"] for r in retest_list if r["high_probability"]}
    for r in support_list:
        lvl = hp_levels.get(r["ticker"])
        r["high_probability"] = lvl is not None and abs(r["level"] - lvl) / lvl * 100 <= 2.0
        if r["high_probability"]:
            r["score"] = round(r["score"] + HP_SCORE_BONUS, 1)

    mtf_rsi_list: list[dict] = []
    for c in raw_mtf_rsi:
        rs_pct = rs_percentiles.get(c["ticker"])
        rank = _rank_for(c["entry"])
        if rs_pct is None or rs_pct < MTF_RSI_RS_MIN or not sector_rank_ok(rank, MTF_RSI_SECTOR_RANK_MAX):
            continue
        e = c["entry"]
        mtf_rsi_list.append({
            "ticker": c["ticker"], "name": e.get("name", ""), "sector": e.get("sector", "Unknown"),
            "sector_rank": rank, "rs_percentile": rs_pct, "accumulation_days": c["acc_days"],
            "piotroski": e.get("piotroski_f_score"), **c["m"],
            "score": compute_mtf_rsi_score(m=c["m"], rs_percentile=rs_pct, sector_rank=rank,
                                           accumulation_days=c["acc_days"]),
        })

    reversal_list: list[dict] = []
    for c in raw_reversal:
        rs_pct = rs_percentiles.get(c["ticker"])
        rank = _rank_for(c["entry"])
        if rs_pct is None or rs_pct < REVERSAL_RS_MIN or not sector_rank_ok(rank, REVERSAL_SECTOR_RANK_MAX):
            continue
        rv = c["rv"]
        reversal_list.append({
            **_common(c, rs_pct, rank), **rv,
            "today_vol_mult": round(c["vol_mult"], 2) if c["vol_mult"] is not None else None,
            "score": compute_reversal_score(rv=rv, rs_percentile=rs_pct, sector_rank=rank,
                                            today_vol_mult=c["vol_mult"]),
        })

    def _curate(rows: list[dict], min_score: float, cap: int) -> tuple[int, list[dict]]:
        q = sorted((r for r in rows if r["score"] >= min_score), key=lambda r: r["score"], reverse=True)
        return len(q), q[:cap]

    support_qualified, support_shown = _curate(support_list, SR_MIN_SHOW_SCORE, MAX_SUPPORT_SHOWN)
    resistance_qualified, resistance_shown = _curate(resistance_list, SR_MIN_SHOW_SCORE, MAX_RESISTANCE_SHOWN)
    retest_qualified, retest_shown = _curate(retest_list, RETEST_MIN_SHOW_SCORE, MAX_RETEST_SHOWN)
    holding_qualified, holding_shown = _curate(holding_list, RETEST_MIN_SHOW_SCORE, MAX_HOLDING_SHOWN)
    reversal_qualified, reversal_shown = _curate(reversal_list, REVERSAL_MIN_SHOW_SCORE, MAX_REVERSAL_SHOWN)
    fake_qualified, fake_shown = _curate(fake_list, 0, MAX_FAKE_SHOWN)
    mtf_rsi_qualified, mtf_rsi_shown = _curate(mtf_rsi_list, MTF_RSI_MIN_SHOW_SCORE, MAX_MTF_RSI_SHOWN)
    high_prob_shown = [r for r in retest_shown if r["high_probability"]]

    log(f"Pass 2e complete: support {len(support_list)}→{len(support_shown)}, "
        f"resistance {len(resistance_list)}→{len(resistance_shown)}, "
        f"retest {len(retest_list)}→{len(retest_shown)}, holding {len(holding_list)}→{len(holding_shown)}, "
        f"reversal {len(reversal_list)}→{len(reversal_shown)}, fake {len(fake_list)}→{len(fake_shown)}, "
        f"MTF-RSI {len(mtf_rsi_list)}→{len(mtf_rsi_shown)}, high-probability retests {len(high_prob_shown)} "
        f"(gated → shown).")

    # ---- Pass 2f: Positional — quality at a fair price, not overextended ----
    positional_list: list[dict] = []
    pos_no_data = 0
    for c in raw_positional:
        f = fundamentals.get(c["ticker"])
        if not f or f.get("error"):
            pos_no_data += 1
            continue
        rs_pct = rs_percentiles.get(c["ticker"])
        rank = _rank_for(c["entry"])
        if rs_pct is None or rs_pct < POS_RS_MIN or not sector_rank_ok(rank, POS_SECTOR_RANK_MAX):
            continue
        ev = evaluate_positional(f, c["tech"])
        if ev is None:
            continue
        e = c["entry"]
        score = ev["quality_pts"] + ev["valuation_pts"] + ev["extension_pts"] + rs_pct / 5 + _sector_points(rank)
        target = c["high_252"] if c["high_252"] > c["close"] * 1.05 else c["close"] * 1.20
        positional_list.append({
            "ticker": c["ticker"], "name": e.get("name", ""), "sector": e.get("sector", "Unknown"),
            "sector_rank": rank, "rs_percentile": rs_pct, "piotroski": e.get("piotroski_f_score"),
            "score": round(score, 1), **ev, **f,
            "close": round(c["close"], 2), "sma50": round(c["sma50"], 2), "sma200": round(c["sma200"], 2),
            "pct_above_200": round(c["tech"]["pct_above_200"], 1), "pct_above_50": round(c["tech"]["pct_above_50"], 1),
            "rsi": round(c["tech"]["rsi"], 1),
            "weekly_rsi": round(c["tech"]["weekly_rsi"], 1) if c["tech"]["weekly_rsi"] is not None else None,
            "stop": round(c["sma200"] * 0.97, 2), "target": round(target, 2),
        })
    positional_qualified, positional_shown = _curate(positional_list, POS_MIN_SHOW_SCORE, MAX_POSITIONAL_SHOWN)
    log(f"Pass 2f (positional) complete: {len(raw_positional)} candidates, {pos_no_data} without fundamentals "
        f"→ {len(positional_list)} pass quality/valuation/extension → {len(positional_shown)} shown.")

    # ---- Pass 2g: golden cross (positional) and simple 20/50 EMA cross ----
    golden_list: list[dict] = []
    gc_no_data = 0
    for c in raw_golden:
        f = fundamentals.get(c["ticker"])
        if not f or f.get("error"):
            gc_no_data += 1
            continue
        rs_pct = rs_percentiles.get(c["ticker"])
        if rs_pct is None or rs_pct < GC_RS_MIN:
            continue
        fq = fundamental_quality_value(f)
        if fq is None:
            continue
        x, plan, e = c["x"], c["plan"], c["entry_info"]
        rank = _rank_for(e)
        fresh = 20 if x["cross_age"] <= 3 else 12 if x["cross_age"] <= 6 else 6
        golden_list.append({
            "ticker": c["ticker"], "name": e.get("name", ""), "sector": e.get("sector", "Unknown"),
            "sector_rank": rank, "rs_percentile": rs_pct,
            "score": round(fq["quality_pts"] + fq["valuation_pts"] + fresh + rs_pct / 5 + _sector_points(rank), 1),
            **fq, **f, **plan,
            "cross_date": x["cross_date"], "cross_age": x["cross_age"], "gap_pct": x["gap_pct"],
            "ema20": x["fast_ema"], "ema200": x["slow_ema"], "close": x["close"], "rsi": round(c["rsi"], 1),
            "below_bars": x["below_bars"], "below_depth_pct": x["below_depth_pct"],
            "from_entry_pct": round((x["close"] / plan["entry"] - 1) * 100, 2),
        })
    golden_qualified, golden_shown = _curate(golden_list, GC_MIN_SHOW_SCORE, MAX_GOLDEN_CROSS_SHOWN)

    ema2050_list: list[dict] = []
    for c in raw_ema2050:
        x, plan, e = c["x"], c["plan"], c["entry_info"]
        ema2050_list.append({
            "ticker": c["ticker"], "name": e.get("name", ""), "sector": e.get("sector", "Unknown"),
            "sector_rank": _rank_for(e), "rs_percentile": rs_percentiles.get(c["ticker"]),
            "score": round(100 - 15 * x["cross_age"] - min(abs(x["gap_pct"]), 10), 1),  # freshest first
            **plan, "cross_date": x["cross_date"], "cross_age": x["cross_age"], "gap_pct": x["gap_pct"],
            "ema20": x["fast_ema"], "ema50": x["slow_ema"], "close": x["close"],
            "below_bars": x["below_bars"], "below_depth_pct": x["below_depth_pct"],
            "from_entry_pct": round((x["close"] / plan["entry"] - 1) * 100, 2),
            "pct_above_200": c["trend"].get("pct_above_200"), "sma200": c["trend"].get("sma200"),
            "uptrend": c["trend"].get("ok"),
        })
    ema2050_list.sort(key=lambda r: r["score"], reverse=True)
    ema2050_shown = ema2050_list[:MAX_EMA2050_SHOWN]
    log(f"Pass 2g complete: golden cross {len(raw_golden)} raw, {gc_no_data} without fundamentals → "
        f"{len(golden_list)} pass → {len(golden_shown)} shown; 20/50 EMA cross {len(ema2050_list) + ema2050_not_uptrend} "
        f"→ {ema2050_not_uptrend} not in an uptrend → {len(ema2050_list)} "
        f"(showing {len(ema2050_shown)}).")

    # ---- Pass 2h: early reversals on financially solid names ----
    earlyrev_list: list[dict] = []
    rev_stats = {"raw": len(raw_earlyrev), "no_fund": 0, "not_solid": 0, "htf": 0}
    for c in raw_earlyrev:
        f = fundamentals.get(c["ticker"])
        if not f or f.get("error"):
            rev_stats["no_fund"] += 1
            continue
        fq = financially_solid(f)
        if fq is None:
            rev_stats["not_solid"] += 1
            continue
        htf = c["htf"]
        if sum(1 for x in (htf.get("weekly"), htf.get("monthly")) if x == 1) < REV_MIN_HTF_AGREE:
            rev_stats["htf"] += 1
            continue
        e, sc = c["entry_info"], c["scan"]
        b, w = sc["buy"], sc["warning"]
        confirmed = b is not None and b["age"] <= REV_MAX_CONFIRM_AGE and not b["stopped"]
        sig = b if confirmed else w
        row = {
            "ticker": c["ticker"], "name": e.get("name", ""), "sector": e.get("sector", "Unknown"),
            "sector_rank": _rank_for(e), "rs_percentile": rs_percentiles.get(c["ticker"]),
            "status": "confirmed" if confirmed else "warning", "clues": sig["clues"], "clue_count": sig["clue_count"],
            "warning_date": sig["warning_date"], "htf_weekly": htf.get("weekly"), "htf_monthly": htf.get("monthly"),
            "roe": fq["roe"], "profit_margin": fq["profit_margin"], "debt_to_equity": fq["debt_to_equity"],
            "close": sc["close"], "risk_atr": sig["risk_atr"], "stop": sig["stop"], "tp1": sig["tp1"], "tp2": sig["tp2"],
            "score": compute_early_reversal_score(sig={**sig, "age": sig.get("age", 0)}, confirmed=confirmed,
                                                  htf=htf, quality_pts=fq["quality_pts"]),
        }
        if confirmed:
            row.update({"entry": b["entry"], "confirm_date": b["confirm_date"], "confirm_age": b["age"]})
        else:
            row.update({"trigger": w["trigger"], "fail": w["fail"], "bars_left": w["bars_left"],
                        "bars_since": w["bars_since"]})
        earlyrev_list.append(row)
    earlyrev_qualified, earlyrev_shown = _curate(earlyrev_list, REV_MIN_SHOW_SCORE, MAX_EARLYREV_SHOWN)
    log(f"Pass 2h (early reversals) complete: {rev_stats['raw']} signals → {rev_stats['no_fund']} without fundamentals, "
        f"{rev_stats['not_solid']} not financially solid, {rev_stats['htf']} higher timeframes down → "
        f"{len(earlyrev_list)} pass ({sum(r['status'] == 'confirmed' for r in earlyrev_list)} confirmed BUYs, "
        f"{sum(r['status'] == 'warning' for r in earlyrev_list)} warnings) → {len(earlyrev_shown)} shown.")

    # ---- Pass 2i: fair value vs own history (forward P/E-led) + 50/200 golden cross ----
    value_list: list[dict] = []
    val_stats = {"raw": len(raw_value), "raw_gc": sum(1 for c in raw_value if c["gc"]),
                 "no_fund": 0, "not_strong": 0, "not_fair": 0}
    for c in raw_value:
        f = fundamentals.get(c["ticker"])
        if not f or f.get("error"):
            val_stats["no_fund"] += 1
            continue
        prices = price_cache[c["ticker"]]
        ev = evaluate_value(f, prices, c["tech"])
        if ev is None:
            val_stats["not_strong"] += 1
            continue
        is_fair = ev["fair"] and c["trend_ok"]
        ratio = ev["pe_ratio_vs_hist"]
        is_gc = c["gc"] is not None and (ratio is None or ratio <= VAL_GC_MAX_RATIO)
        if not (is_fair or is_gc):
            val_stats["not_fair"] += 1
            continue
        e = c["entry_info"]
        rank = _rank_for(e)
        vtype = "Both" if (is_fair and is_gc) else "Fair value" if is_fair else "Golden cross 50/200"
        score = ev["value_score"]
        row = {
            "ticker": c["ticker"], "name": e.get("name", ""), "sector": e.get("sector", "Unknown"),
            "sector_rank": rank, "rs_percentile": rs_percentiles.get(c["ticker"]),
            "value_type": vtype, "strategy": "golden_cross_50" if is_gc else "fair_value",
            **ev, "forward_pe": f.get("forward_pe"), "trailing_pe": f.get("trailing_pe"), "peg": f.get("peg"),
            "roe": f.get("roe"), "profit_margin": f.get("profit_margin"), "debt_to_equity": f.get("debt_to_equity"),
            "revenue_growth": f.get("revenue_growth"), "market_cap": f.get("market_cap"),
            "close": round(c["tech"]["close"], 2), "sma200": round(c["tech"]["sma200"], 2),
            "pct_above_200": round(c["tech"]["pct_above_200"], 1), "rsi": round(c["tech"]["rsi"], 1),
        }
        if is_gc:
            x, gp = c["gc"], c["gc_plan"]
            score += 20 if x["cross_age"] <= 3 else 12 if x["cross_age"] <= 6 else 6
            score += 10 if is_fair else 0
            row.update({**gp, "cross_date": x["cross_date"], "cross_age": x["cross_age"], "gap_pct": x["gap_pct"],
                        "below_bars": x["below_bars"], "below_depth_pct": x["below_depth_pct"],
                        "ema50": x["fast_ema"], "ema200": x["slow_ema"],
                        "from_entry_pct": round((x["close"] / gp["entry"] - 1) * 100, 2)})
        row["score"] = round(score, 1)
        value_list.append(row)
    value_qualified, value_shown = _curate(value_list, VAL_MIN_SHOW_SCORE, MAX_VALUE_SHOWN)
    fair_value_list = [r for r in value_list if r["strategy"] == "fair_value"]
    gc50_list = [r for r in value_list if r["strategy"] == "golden_cross_50"]
    log(f"Pass 2i (fair value & 50/200 golden cross) complete: {val_stats['raw']} candidates "
        f"({val_stats['raw_gc']} fresh 50/200 crosses) → {val_stats['no_fund']} without fundamentals, "
        f"{val_stats['not_strong']} not fundamentally strong, {val_stats['not_fair']} not fairly valued → "
        f"{len(value_list)} pass ({sum(r['value_type'] == 'Fair value' for r in value_list)} fair value, "
        f"{sum(r['value_type'] == 'Golden cross 50/200' for r in value_list)} golden cross, "
        f"{sum(r['value_type'] == 'Both' for r in value_list)} both) → {len(value_shown)} shown.")

    # ---- Pass 2j: bases at support (consolidation / double bottom) and VCP forming ----
    def score_base(c: dict, rs: float) -> float:
        p_ = c["pat"]
        sc = rs * 0.20 + (10 if c["above200"] else 4) + (5 if c["s50_over_200"] else 0)
        sc += 10 if c["sr_confluence"] >= 3 else 0
        sc += 8 if c["ma_confluence"] else 0
        if p_["pattern"] == "Double bottom":
            d = abs(p_["lows_diff_pct"])
            sc += 15 if d <= 1 else 10 if d <= 2 else 5
            sc += 5 if p_["undercut"] else 0
            vr = p_.get("vol_ratio_lows")
            sc += 8 if (vr is not None and vr <= 0.8) else 4 if (vr is not None and vr <= 1.0) else 0
            sc += 10 if p_["peak_pct"] >= 15 else 6 if p_["peak_pct"] >= 10 else 3
        else:
            sc += 15 if p_["range_pct"] <= 6 else 10 if p_["range_pct"] <= 9 else 5
            sc += 12 if p_["floor_touches"] >= 3 else 7
            dr = p_["dry_up_ratio"]
            sc += 10 if dr <= 0.7 else 5 if dr <= 0.85 else 2
            sc += 5 if p_["base_len"] >= 25 else 0
        stage = p_["stage"]
        sc += 10 if stage == "Confirmed" else 4 if stage == "Neckline buy-stop" else (8 if c["bounce_today"] else 0)
        return round(sc, 1)

    bases_list: list[dict] = []
    base_stats = {"raw": len(raw_bases), "db": sum(c["pat"]["pattern"] == "Double bottom" for c in raw_bases), "gated": 0}
    for c in raw_bases:
        rs = rs_percentiles.get(c["ticker"])
        rank = _rank_for(c["entry_info"])
        if rs is None or rs < BASE_RS_MIN or not sector_rank_ok(rank, SR_SECTOR_RANK_MAX):
            base_stats["gated"] += 1
            continue
        e = c["entry_info"]
        notes = ([f'{c["sr_confluence"]}-touch level'] if c["sr_confluence"] >= 3 else []) + [f"at {m}" for m in c["ma_confluence"]]
        bases_list.append({
            "ticker": c["ticker"], "name": e.get("name", ""), "sector": e.get("sector", "Unknown"), "sector_rank": rank,
            "rs_percentile": rs, **c["pat"], "support_notes": notes, "bounce_today": c["bounce_today"],
            "score": score_base(c, rs),
        })
    bases_qualified, bases_shown = _curate(bases_list, BASE_MIN_SHOW_SCORE, MAX_BASES_SHOWN)

    vcp_list: list[dict] = []
    vcp_gated = 0
    for c in raw_vcp:
        rs = rs_percentiles.get(c["ticker"])
        rank = _rank_for(c["entry_info"])
        if rs is None or rs < VCP_RS_MIN or not sector_rank_ok(rank, SR_SECTOR_RANK_MAX):
            vcp_gated += 1
            continue
        v_ = c["vcp"]
        last = v_["contractions"][-1]
        sc = (rs * 0.25 + (15 if v_["n_contractions"] >= 3 else 8)
              + (15 if last <= 5 else 10 if last <= 8 else 5)
              + (15 if v_["dry_up_ratio"] <= 0.6 else 8 if v_["dry_up_ratio"] <= 0.8 else 3)
              + (10 if v_["dist_to_pivot_pct"] <= 2 else 5 if v_["dist_to_pivot_pct"] <= 4 else 2)
              + (10 if c["pivot_from_high"] <= 5 else 5 if c["pivot_from_high"] <= 15 else 0)
              + (10 if v_["base_len"] >= 30 else 5))
        e = c["entry_info"]
        vcp_list.append({"ticker": c["ticker"], "name": e.get("name", ""), "sector": e.get("sector", "Unknown"),
                         "sector_rank": rank, "rs_percentile": rs, **v_, "pivot_from_high": c["pivot_from_high"],
                         "score": round(sc, 1)})
    vcp_qualified, vcp_shown = _curate(vcp_list, VCP_MIN_SHOW_SCORE, MAX_VCP_SHOWN)
    log(f"Pass 2j complete: bases at support {base_stats['raw']} ({base_stats['db']} double bottoms) → "
        f"{base_stats['gated']} gated by RS/sector → {len(bases_list)} → {len(bases_shown)} shown; "
        f"VCP forming {len(raw_vcp)} → {vcp_gated} gated → {len(vcp_list)} → {len(vcp_shown)} shown.")


    # Update history with today's signals (all four pipelines) BEFORE breadth
    update_history(history, [s["ticker"] for s in signals])
    update_history(history, [w["ticker"] for w in watchlist])
    update_history(history, [s["ticker"] for s in supertrend_list])
    update_history(history, [r["ticker"] for r in recovery_list])

    # Compute market breadth
    log("Computing market breadth...")
    breadth = compute_market_breadth(price_cache, spy, vix, history)
    breadth_problems = assess_breadth_plausibility(breadth)
    if breadth_problems:
        abort_unhealthy(breadth_problems)

    # Persist history (now includes breadth entry)
    save_history(history)

    # ---- Monthly leaders: rank, then select (on schedule) or check exits ----
    leader_ranked, leader_stats = leaders.rank_leaders(leader_metrics, spy, fundamentals,
                                                       LEADERS_MIN_RS, LEADERS_MAX_DRAWDOWN)
    monthly = run_monthly_leaders(leader_ranked, leader_stats, price_cache, eligible_lookup, liquidity_info,
                                  report.verdict_from_score(breadth["weekly_score"]), spy, today_str)
    leader_rows = [r for r in monthly["rows"] if not r.get("removed_on") and r.get("entry_mode")]
    # Only real triggers reach the Action Plan and trade log (breakout / pullback to the 20 EMA /
    # reclaim buy-stop). "Extended: wait for pullback" limit orders stay in the leaders panel.
    leader_today = [r for r in leader_rows if r["entry_mode"] in ("market", "stop_above_high")]
    leader_tickers = {r["ticker"] for r in monthly["rows"] if not r.get("removed_on")}
    log(f"Monthly leaders: {leader_stats['measured']} measured → {leader_stats['template']} trend template → "
        f"{leader_stats['beats_spy']} beat SPY → {leader_stats['rs']} RS ≥ {LEADERS_MIN_RS} → {leader_stats['base_ok']} "
        f"base intact → {leader_stats['fund_ok']} fundamentals OK. List {monthly['month']}: "
        f"{len(leader_tickers)} active of {monthly['size']}, {len(leader_today)} with an entry trigger today.")

    # Market regime adjustment: raise minimum shown score when breadth is Adverse
    adaptive_min_score = SCORING["min_show_score"]
    if breadth["weekly_score"] < BREADTH_ADVERSE_THRESHOLD:
        adaptive_min_score = SCORING["min_show_score_adverse"]
        log(f"Market regime: Adverse (weekly breadth {breadth['weekly_score']:.1f}). "
            f"Raising min show score {SCORING['min_show_score']} -> {adaptive_min_score}.")
        for s_ in signals:  # breakouts in a weak tape fail more often
            s_["fake_flags"] = s_.get("fake_flags", []) + ["Adverse market regime"]

    # ---- Elite display filter: curate "today" sections to a small set ----
    # Archives retain everything above base gates; only displayed set is strict.

    def is_elite_breakout(s: dict) -> bool:
        rs_pct = s.get("rs_percentile") or 0
        mom_passes = s.get("momentum_context", {}).get("pass_count", 0)
        sector_rank = s.get("sector_rank")
        return (
            s["score"] >= adaptive_min_score
            and rs_pct >= ELITE_RS_PERCENTILE_MIN
            and mom_passes >= ELITE_MOMENTUM_PASSES_MIN
            and sector_rank_ok(sector_rank, ELITE_SECTOR_RANK_MAX)
        )

    def is_elite_watchlist(w: dict) -> bool:
        rs_pct = w.get("rs_percentile") or 0
        mom_passes = w.get("momentum_passes", 0)
        sector_rank = w.get("sector_rank")
        acc_days = w.get("accumulation_days", 0)
        return (
            w["watchlist_score"] >= WATCHLIST_MIN_SHOW_SCORE
            and rs_pct >= ELITE_RS_PERCENTILE_MIN
            and mom_passes >= ELITE_MOMENTUM_PASSES_MIN
            and sector_rank_ok(sector_rank, ELITE_SECTOR_RANK_MAX)
            and acc_days >= ELITE_WATCHLIST_MIN_ACC_DAYS
        )

    elite_breakouts = [s for s in signals if is_elite_breakout(s)]
    elite_breakouts.sort(key=lambda s: s["score"], reverse=True)
    shown = elite_breakouts[:MAX_BREAKOUTS_SHOWN]

    elite_watchlist = [w for w in watchlist if is_elite_watchlist(w)]
    elite_watchlist.sort(key=lambda w: w["watchlist_score"], reverse=True)
    watchlist_shown = elite_watchlist[:MAX_WATCHLIST_SHOWN]

    def is_elite_supertrend(s: dict) -> bool:
        rs_pct = s.get("rs_percentile") or 0
        mom_passes = s.get("momentum_passes", 0)
        sector_rank = s.get("sector_rank")
        flip_age = s.get("days_since_flip", 999)
        return (
            s["supertrend_score"] >= SUPERTREND_MIN_SHOW_SCORE
            and rs_pct >= SUPERTREND_ELITE_RS_MIN
            and mom_passes >= SUPERTREND_ELITE_MOMENTUM_MIN
            and sector_rank_ok(sector_rank, ELITE_SECTOR_RANK_MAX)
            and flip_age <= SUPERTREND_MAX_FLIP_AGE_DAYS   # fresh flips only
        )

    elite_supertrend = [s for s in supertrend_list if is_elite_supertrend(s)]
    elite_supertrend.sort(key=lambda s: s["supertrend_score"], reverse=True)
    supertrend_shown = elite_supertrend[:MAX_SUPERTREND_SHOWN]

    # Recovery has its OWN display criteria — looser than elite, because
    # recovery stocks have had recent weakness and won't yet have RS≥85 etc.
    qualified_recovery = [r for r in recovery_list if r["recovery_score"] >= RECOVERY_MIN_SHOW_SCORE]
    qualified_recovery.sort(key=lambda r: r["recovery_score"], reverse=True)
    recovery_shown = qualified_recovery[:MAX_RECOVERY_SHOWN]

    log(f"Elite filter: {len(elite_breakouts)} breakouts qualified → top {len(shown)} shown; "
        f"{len(elite_watchlist)} watchlist qualified → top {len(watchlist_shown)} shown; "
        f"{len(elite_supertrend)} supertrend qualified → top {len(supertrend_shown)} shown; "
        f"{len(qualified_recovery)} recovery qualified → top {len(recovery_shown)} shown.")

    # ---- Trade plans + trade log for every section's displayed recommendations ----
    today_lists = {
        "breakout": shown, "watchlist": watchlist_shown, "resistance": resistance_shown,
        "retest": retest_shown, "holding": holding_shown, "supertrend": supertrend_shown,
        "support": support_shown, "reversal": reversal_shown, "mtf_rsi": mtf_rsi_shown,
        "recovery": recovery_shown, "positional": positional_shown,
        "golden_cross": golden_shown, "ema2050": ema2050_shown, "early_reversal": earlyrev_shown,
        "fair_value": [r for r in value_shown if r["strategy"] == "fair_value"],
        "golden_cross_50": [r for r in value_shown if r["strategy"] == "golden_cross_50"],
        "leader": leader_today, "base_support": bases_shown, "vcp": vcp_shown,
    }
    # Random-entry baseline: BASELINE_PER_DAY liquid stocks picked at random (seeded by the
    # date, so a rerun picks the same ones), "bought" with a plain 2-ATR stop and the same
    # order and exit rules. Any section worth trading must beat it over time.
    rnd = random.Random(today_str)
    pool = sorted(t for t in price_cache if t not in illiquid)
    today_lists["baseline"] = [{"ticker": t, "sector": (eligible_lookup.get(t) or {}).get("sector", "Unknown"),
                                "close": round(float(price_cache[t]["Close"].iloc[-1]), 2), "score": 0}
                               for t in rnd.sample(pool, min(BASELINE_PER_DAY, len(pool)))]
    for k in SWING_DISABLED:
        today_lists.pop(k, None)

    # Plan every gated signal (not only displayed ones) so the weekly quality lists
    # carry real entry / SL / TP levels and can be checked for validity later.
    all_lists = {
        "breakout": signals, "watchlist": watchlist, "resistance": resistance_list,
        "retest": retest_list, "holding": holding_list, "supertrend": supertrend_list,
        "support": support_list, "reversal": reversal_list, "mtf_rsi": mtf_rsi_list,
        "recovery": recovery_list, "positional": positional_list,
        "golden_cross": golden_list, "ema2050": ema2050_list, "early_reversal": earlyrev_list,
        "fair_value": fair_value_list, "golden_cross_50": gc50_list, "leader": leader_rows,
        "base_support": bases_list, "vcp": vcp_list,
    }
    for k in SWING_DISABLED:
        all_lists.pop(k, None)
    all_lists["baseline"] = today_lists.get("baseline", [])
    for strategy, rows in all_lists.items():
        for r in rows:
            prices = price_cache.get(r["ticker"])
            plan = plan_trade(strategy, r, prices) if prices is not None else None
            if plan:
                r["plan"] = plan

    # ---- Independent self-check (verify.py) ----
    # Every planned signal is re-tested with separate plain implementations. Anything that
    # fails (whipsaw cross, cross not on the stated date, stop too wide, levels out of
    # order, price already under the stop...) is removed before it reaches the report,
    # the trade log, the weekly lists or the Action Plan, and listed in Diagnostics.
    vcfg = verify_config()
    rejected: dict[int, dict] = {}
    checked = 0
    for strategy, rows in list(today_lists.items()) + list(all_lists.items()):
        for r in rows:
            if id(r) in rejected or r.get("_verified") == strategy:
                continue
            r["_verified"] = strategy
            checked += 1
            prices = price_cache.get(r["ticker"])
            why = "no price data" if prices is None else verify.verify_signal(strategy, r, prices, vcfg)
            if why:
                rejected[id(r)] = {"section": strategy, "ticker": r["ticker"], "reason": why,
                                   "shown": any(r is x for x in today_lists.get(strategy, []))}
    for d in (today_lists, all_lists):
        for rows in d.values():
            rows[:] = [r for r in rows if id(r) not in rejected]
    value_shown[:] = [r for r in value_shown if id(r) not in rejected]
    bases_shown[:] = [r for r in bases_shown if id(r) not in rejected]
    vcp_shown[:] = [r for r in vcp_shown if id(r) not in rejected]
    for d in (today_lists, all_lists):
        for rows in d.values():
            for r in rows:
                r.pop("_verified", None)
    self_check = {"checked": checked, "removed": sorted(rejected.values(), key=lambda x: (not x["shown"], x["section"], x["ticker"])),
                  "whipsaw_crosses": {k: v.get("whipsaw", 0) for k, v in cross_whipsaws.items()}}
    log(f"Self-check: {checked} signals re-verified, {len(rejected)} removed "
        f"({sum(x['shown'] for x in rejected.values())} would have been shown today). "
        f"Whipsaw crosses rejected at detection: {self_check['whipsaw_crosses']}.")
    for x in self_check["removed"][:40]:
        log(f"  removed {x['section']}/{x['ticker']}: {x['reason']}")
    for r in monthly["rows"]:
        why = next((x["reason"] for x in self_check["removed"] if x["section"] == "leader" and x["ticker"] == r["ticker"]), None)
        if why:
            r["plan"], r["no_plan_reason"] = None, why

    new_signals = []
    for strategy, rows in today_lists.items():
        for r in rows:
            r["shown"] = True
            prices = price_cache.get(r["ticker"])
            if prices is None or not r.get("plan"):
                continue
            sig_date = r.get("cross_date") or prices.index[-1].strftime("%Y-%m-%d")
            new_signals.append((strategy, r, sig_date, r["plan"]))
    trade_log = update_trade_log(load_trade_log(), new_signals, price_cache, today_str)
    save_trade_log(trade_log)

    # A crossover whose trade already hit its stop is no longer valid today
    stopped = {(r["strategy"], r["ticker"], r["signal_date"]) for r in trade_log if r.get("status") == "Stopped"}
    golden_shown = [r for r in golden_shown if ("golden_cross", r["ticker"], r["cross_date"]) not in stopped]
    ema2050_shown = [r for r in ema2050_shown if ("ema2050", r["ticker"], r["cross_date"]) not in stopped]
    value_shown = [r for r in value_shown
                   if r["strategy"] != "golden_cross_50" or ("golden_cross_50", r["ticker"], r["cross_date"]) not in stopped]
    today_lists["golden_cross"] = golden_shown
    today_lists["golden_cross_50"] = [r for r in value_shown if r["strategy"] == "golden_cross_50"]

    # Latest trade per (strategy, ticker): active one if any, else most recent
    latest_trade: dict[tuple, dict] = {}
    for r in sorted(trade_log, key=lambda x: x["signal_date"]):
        key = (r["strategy"], r["ticker"])
        prev = latest_trade.get(key)
        if prev is None or r.get("status") in ACTIVE_STATUSES or prev.get("status") not in ACTIVE_STATUSES:
            latest_trade[key] = r
    for strategy, rows in today_lists.items():
        for r in rows:
            r["trade"] = latest_trade.get((strategy, r["ticker"]))

    trade_scoreboards = {cid: trade_scoreboard(trade_log, strats) for cid, strats in CATEGORY_STRATEGIES.items()}
    strategy_scoreboards = {st: trade_scoreboard(trade_log, [st]) for strats in CATEGORY_STRATEGIES.values() for st in strats}
    trade_logs = {cid: sorted([r for r in trade_log if r["strategy"] in strats],
                              key=lambda r: (r["signal_date"], r["ticker"]), reverse=True)
                  for cid, strats in CATEGORY_STRATEGIES.items()}
    sb_all = trade_scoreboard(trade_log, [st for v in CATEGORY_STRATEGIES.values() for st in v])
    log(f"Trade log: {len(trade_log)} trades over {CROSSOVER_LOG_RETENTION_DAYS}d; {len(new_signals)} candidates today; "
        f"overall {sb_all}")

    # Sector breakdown across all signals (not just shown)
    sector_counts: dict = {}
    for s in signals:
        sector_counts[s["sector"]] = sector_counts.get(s["sector"], 0) + 1

    funnel = {
        "eligible": len(eligible),
        "no_data": no_data,
        "trend_pass": trend_pass,
        "behavioral_pass": behavioral_pass,
        "momentum_pass": momentum_pass,
        "pattern_pass": pattern_pass,
        "rs_gated": rs_gated,
        "sector_gated": sector_gated,
        "signals": len(signals),
        "elite_breakouts": len(elite_breakouts),
        "shown": len(shown),
        "watchlist_raw": len(raw_watchlist),
        "watchlist_signals": len(watchlist),
        "elite_watchlist": len(elite_watchlist),
        "watchlist_shown": len(watchlist_shown),
        "supertrend_raw": len(raw_supertrend),
        "supertrend_signals": len(supertrend_list),
        "elite_supertrend": len(elite_supertrend),
        "supertrend_shown": len(supertrend_shown),
        "recovery_raw": len(raw_recovery),
        "recovery_signals": len(recovery_list),
        "qualified_recovery": len(qualified_recovery),
        "recovery_shown": len(recovery_shown),
        "max_breakouts_cap": MAX_BREAKOUTS_SHOWN,
        "max_watchlist_cap": MAX_WATCHLIST_SHOWN,
        "max_supertrend_cap": MAX_SUPERTREND_SHOWN,
        "max_recovery_cap": MAX_RECOVERY_SHOWN,
        "quality_base_pass": quality_base_pass,
        "sr_raw": len(raw_sr), "retest_raw": len(raw_retest), "reversal_raw": len(raw_reversal),
        "support_signals": len(support_list), "support_qualified": support_qualified, "support_shown": len(support_shown),
        "resistance_signals": len(resistance_list), "resistance_qualified": resistance_qualified, "resistance_shown": len(resistance_shown),
        "retest_signals": len(retest_list), "retest_qualified": retest_qualified, "retest_shown": len(retest_shown),
        "holding_signals": len(holding_list), "holding_qualified": holding_qualified, "holding_shown": len(holding_shown),
        "reversal_signals": len(reversal_list), "reversal_qualified": reversal_qualified, "reversal_shown": len(reversal_shown),
        "max_support_cap": MAX_SUPPORT_SHOWN, "max_resistance_cap": MAX_RESISTANCE_SHOWN,
        "max_retest_cap": MAX_RETEST_SHOWN, "max_holding_cap": MAX_HOLDING_SHOWN,
        "max_reversal_cap": MAX_REVERSAL_SHOWN,
        "illiquid": len(illiquid),
        "min_price": MIN_PRICE, "min_avg_volume": MIN_AVG_VOLUME, "min_avg_dollar_volume": MIN_AVG_DOLLAR_VOLUME,
        "fake_signals": len(fake_list), "fake_shown": len(fake_shown), "max_fake_cap": MAX_FAKE_SHOWN,
        "high_prob_shown": len(high_prob_shown),
        "mtf_rsi_raw": len(raw_mtf_rsi), "mtf_rsi_signals": len(mtf_rsi_list),
        "mtf_rsi_qualified": mtf_rsi_qualified, "mtf_rsi_shown": len(mtf_rsi_shown),
        "max_mtf_rsi_cap": MAX_MTF_RSI_SHOWN,
        "positional_raw": len(raw_positional), "positional_no_data": pos_no_data,
        "positional_signals": len(positional_list), "positional_qualified": positional_qualified,
        "positional_shown": len(positional_shown), "max_positional_cap": MAX_POSITIONAL_SHOWN,
        "golden_raw": len(raw_golden), "golden_no_data": gc_no_data, "golden_signals": len(golden_list),
        "golden_shown": len(golden_shown), "max_golden_cap": MAX_GOLDEN_CROSS_SHOWN,
        "ema2050_signals": len(ema2050_list), "ema2050_shown": len(ema2050_shown),
        "ema2050_raw": len(ema2050_list) + ema2050_not_uptrend, "ema2050_not_uptrend": ema2050_not_uptrend,
        "ema2050_max_age": EMA2050_MAX_CROSS_AGE, "gc_max_age": GC_MAX_CROSS_AGE,
        "crossover_log_days": CROSSOVER_LOG_RETENTION_DAYS,
        "earlyrev_raw": rev_stats["raw"], "earlyrev_no_fund": rev_stats["no_fund"],
        "earlyrev_not_solid": rev_stats["not_solid"], "earlyrev_htf": rev_stats["htf"],
        "earlyrev_signals": len(earlyrev_list), "earlyrev_shown": len(earlyrev_shown),
        "max_earlyrev_cap": MAX_EARLYREV_SHOWN, "rev_confirm_bars": REV_CONFIRM_BARS,
        "value_raw": val_stats["raw"], "value_raw_gc": val_stats["raw_gc"], "value_no_fund": val_stats["no_fund"],
        "value_not_strong": val_stats["not_strong"], "value_not_fair": val_stats["not_fair"],
        "value_signals": len(value_list), "value_qualified": value_qualified, "value_shown": len(value_shown),
        "max_value_cap": MAX_VALUE_SHOWN, "val_gc_max_age": VAL_GC_MAX_AGE,
        "resistance_not_tight": resistance_not_tight,
        "bases_raw": base_stats["raw"], "bases_db": base_stats["db"], "bases_gated": base_stats["gated"],
        "bases_signals": len(bases_list), "bases_shown": len(bases_shown), "max_bases_cap": MAX_BASES_SHOWN,
        "vcp_raw": len(raw_vcp), "vcp_gated": vcp_gated, "vcp_signals": len(vcp_list), "vcp_shown": len(vcp_shown),
        "max_vcp_cap": MAX_VCP_SHOWN,
        "supertrend_max_flip_age_days": SUPERTREND_MAX_FLIP_AGE_DAYS,
        "supertrend_whipsaw": st_counts["whipsaw"], "supertrend_old": st_counts["old"],
        "min_show_score_used": adaptive_min_score,
    }

    # Render report
    log(f"Rendering report ({len(shown)} breakouts, {len(watchlist_shown)} watchlist shown)...")

    # Update rolling BREAKOUT archive and compute Recent Quality Breakouts
    log("Updating signals archive...")
    archive = load_signals_archive()
    archive = update_signals_archive(archive, signals, today_str)
    save_signals_archive(archive)
    recent_quality = compute_recent_high_quality(archive, n=RECENT_TOP_N)
    log(f"Breakout archive: {len(archive)} signals in last {ARCHIVE_RETENTION_DAYS} days; "
        f"{len(recent_quality)} recent-quality tickers (score ≥ {HIGH_QUALITY_THRESHOLD}).")

    # Update rolling WATCHLIST archive and compute Recent Quality Watchlist
    log("Updating watchlist archive...")
    wl_archive = load_watchlist_archive()
    wl_archive = update_watchlist_archive(wl_archive, watchlist, today_str)
    save_watchlist_archive(wl_archive)
    recent_quality_watchlist = compute_recent_quality_watchlist(wl_archive, n=WATCHLIST_RECENT_TOP_N)
    log(f"Watchlist archive: {len(wl_archive)} entries in last {ARCHIVE_RETENTION_DAYS} days; "
        f"{len(recent_quality_watchlist)} recent-quality watchlist tickers "
        f"(score ≥ {WATCHLIST_QUALITY_THRESHOLD}).")

    # Update rolling SUPERTREND archive and compute Recent Quality Supertrend
    log("Updating supertrend archive...")
    st_archive = load_supertrend_archive()
    st_archive = update_supertrend_archive(st_archive, supertrend_list, today_str)
    save_supertrend_archive(st_archive)
    recent_quality_supertrend = compute_recent_quality_supertrend(st_archive, n=SUPERTREND_RECENT_TOP_N)
    log(f"Supertrend archive: {len(st_archive)} entries in last {ARCHIVE_RETENTION_DAYS} days; "
        f"{len(recent_quality_supertrend)} recent-quality supertrend tickers "
        f"(score ≥ {SUPERTREND_QUALITY_THRESHOLD}).")

    # Update rolling RECOVERY archive and compute Recent Quality Recovery
    log("Updating recovery archive...")
    rec_archive = load_recovery_archive()
    rec_archive = update_recovery_archive(rec_archive, recovery_list, today_str)
    save_recovery_archive(rec_archive)
    recent_quality_recovery = compute_recent_quality_recovery(rec_archive, n=RECOVERY_RECENT_TOP_N)
    log(f"Recovery archive: {len(rec_archive)} entries in last {ARCHIVE_RETENTION_DAYS} days; "
        f"{len(recent_quality_recovery)} recent-quality recovery tickers "
        f"(score ≥ {RECOVERY_QUALITY_THRESHOLD}).")

    # Rolling 7-day quality lists for setup types without their own archive
    setups_archive = update_setups_archive(load_setups_archive(), {
        "support": support_list, "resistance": resistance_list, "retest": retest_list, "holding": holding_list,
        "reversal": reversal_list, "mtf_rsi": mtf_rsi_list, "positional": positional_list,
        "early_reversal": earlyrev_list, "fair_value": fair_value_list, "golden_cross_50": gc50_list,
        "base_support": bases_list, "vcp": vcp_list,
    }, today_str)
    save_setups_archive(setups_archive)
    recent_resistance = compute_recent_setups(setups_archive, ["resistance"])
    recent_retest = compute_recent_setups(setups_archive, ["retest", "holding"])
    recent_pullback = compute_recent_setups(setups_archive, ["support", "reversal", "mtf_rsi"])
    recent_positional = compute_recent_setups(setups_archive, ["positional"])

    # ---- Quality lists: re-rank fairly, attach plans, replay to today, drop dead names ----
    P = QUALITY_POOL_N
    recent_quality, qm_bo = finalize_quality_list(
        compute_recent_high_quality(archive, n=P), archive, lambda e: "breakout", price_cache, RECENT_TOP_N)
    recent_quality_watchlist, qm_wl = finalize_quality_list(
        compute_recent_quality_watchlist(wl_archive, n=P), wl_archive, lambda e: "watchlist", price_cache, WATCHLIST_RECENT_TOP_N)
    recent_quality_supertrend, qm_st = finalize_quality_list(
        compute_recent_quality_supertrend(st_archive, n=P), st_archive, lambda e: "supertrend", price_cache, SUPERTREND_RECENT_TOP_N,
        still_valid=supertrend_still_valid)
    recent_quality_recovery, qm_rec = finalize_quality_list(
        compute_recent_quality_recovery(rec_archive, n=P), rec_archive, lambda e: "recovery", price_cache, RECOVERY_RECENT_TOP_N)
    by_setup = lambda e: e["setup"]
    recent_resistance, qm_res = finalize_quality_list(compute_recent_setups(setups_archive, ["resistance"], n=P), setups_archive, by_setup, price_cache, 10)
    recent_retest, qm_ret = finalize_quality_list(compute_recent_setups(setups_archive, ["retest", "holding"], n=P), setups_archive, by_setup, price_cache, 10)
    recent_pullback, qm_pb = finalize_quality_list(compute_recent_setups(setups_archive, ["support", "reversal", "mtf_rsi"], n=P), setups_archive, by_setup, price_cache, 10)
    recent_positional, qm_pos = finalize_quality_list(compute_recent_setups(setups_archive, ["positional"], n=P), setups_archive, by_setup, price_cache, 10)
    recent_earlyrev, qm_rev = finalize_quality_list(compute_recent_setups(setups_archive, ["early_reversal"], n=P), setups_archive, by_setup, price_cache, 10)
    recent_value, qm_val = finalize_quality_list(compute_recent_setups(setups_archive, ["fair_value", "golden_cross_50"], n=P), setups_archive, by_setup, price_cache, 10)
    recent_bases, qm_bases = finalize_quality_list(compute_recent_setups(setups_archive, ["base_support"], n=P), setups_archive, by_setup, price_cache, 10)
    recent_vcp, qm_vcp = finalize_quality_list(compute_recent_setups(setups_archive, ["vcp"], n=P), setups_archive, by_setup, price_cache, 8)
    def _qsum(*ms):
        return {k: sum(m[k] for m in ms) for k in ("listed", "actionable", "dropped", "no_plan")}
    quality_meta = {"breakout": _qsum(qm_bo), "watch": _qsum(qm_wl, qm_res, qm_vcp), "bases": _qsum(qm_bases), "retest": _qsum(qm_ret), "trend": _qsum(qm_st),
                    "pullback": _qsum(qm_pb), "recovery": _qsum(qm_rec), "positional": _qsum(qm_pos),
                    "earlyrev": _qsum(qm_rev), "value": _qsum(qm_val)}
    # Swing weekly lists only: disabled sections and the positional area never feed the Action Plan
    history_lists = [recent_quality, recent_quality_watchlist, recent_resistance, recent_retest,
                     recent_earlyrev, recent_bases, recent_vcp]
    qtot = _qsum(*quality_meta.values())
    log(f"Quality lists: {qtot['listed']} names listed, {qtot['actionable']} actionable now, "
        f"{qtot['dropped']} removed (stopped/expired), {qtot['no_plan']} without a plan (older entries).")

    # Attach today's liquidity levels to every row the report will show
    for rows in (shown, watchlist_shown, supertrend_shown, recovery_shown, support_shown,
                 resistance_shown, retest_shown, holding_shown, reversal_shown, fake_shown,
                 high_prob_shown, mtf_rsi_shown, positional_shown, recent_quality,
                 recent_quality_watchlist, recent_quality_supertrend, recent_quality_recovery,
                 recent_resistance, recent_retest, recent_pullback, recent_positional,
                 golden_shown, ema2050_shown, earlyrev_shown, recent_earlyrev, value_shown, recent_value,
                 bases_shown, recent_bases, vcp_shown, recent_vcp,
                 *trade_logs.values()):
        for r in rows:
            r["liquidity"] = liquidity_info.get(r["ticker"])

    # ---- Strategy v3: market switch + tested momentum swing strategy → Action Plan ----
    log("Fetching market and sector / industry ETFs...")
    etfs = fetch_market_etfs()
    strat = run_strategy(price_cache, spy, qqq, illiquid, today_str, etfs=etfs, eligible_lookup=eligible_lookup,
                         fundamentals=fundamentals)
    eps_snaps = update_eps_snapshots(fundamentals, today_str)
    td = strat["today"]
    for rows in (td["universe"], td["breakouts"]):
        for r in rows:
            r["liquidity"] = liquidity_info.get(r["ticker"])
    strat["view"] = build_swing_view(strat, fundamentals)
    finish_strategy_log(strat, today_str)
    action_plan = build_strategy_plan(strat, price_cache, liquidity_info, eligible_lookup, fundamentals, today_str)
    market_data = build_market_data(price_cache)
    elig = [c for c in action_plan["candidates"] if c["eligible"]]
    log(f"Action plan: market switch {action_plan['regime']} → max {action_plan['regime_cap']} positions; "
        f"{len(action_plan['candidates'])} ranked ({len(elig)} eligible). Top: "
        + ", ".join(f"{c['ticker']}({c['strategy']},{c['conviction']:.0f})" for c in elig[:5]))

    # ---- Positional strategy: ranking + forward-tracked model portfolio (own page) ----
    pos = run_positional(price_cache, illiquid, fundamentals, spy, today_str, eps_snaps=eps_snaps)
    pos["market"] = strat.get("market")

    # ---- Accumulation zones: reclaims of a rising 200-day SMA / 50-day EMA (own page) ----
    acc = run_accumulation(price_cache, illiquid, spy, strat, pos, fundamentals)

    html = report.render(
        date_str=today_str,
        generated_at_utc=generated_at,
        breadth=breadth,
        candidates=shown,
        watchlist=watchlist_shown,
        supertrend=[] if "supertrend" in SWING_DISABLED else supertrend_shown,
        recovery=[] if "recovery" in SWING_DISABLED else recovery_shown,
        support=[] if "support" in SWING_DISABLED else support_shown,
        resistance=resistance_shown,
        retest=retest_shown,
        holding=holding_shown,
        reversal=[] if "reversal" in SWING_DISABLED else reversal_shown,
        fake=fake_shown,
        high_prob=high_prob_shown,
        mtf_rsi=[] if "mtf_rsi" in SWING_DISABLED else mtf_rsi_shown,
        positional=positional_shown,
        recent_resistance=recent_resistance,
        recent_retest=recent_retest,
        recent_pullback=[] if {"support", "reversal", "mtf_rsi"} <= SWING_DISABLED else recent_pullback,
        recent_positional=recent_positional,
        data_health=health,
        golden_cross=golden_shown,
        ema2050=[] if "ema2050" in SWING_DISABLED else ema2050_shown,
        early_reversal=earlyrev_shown,
        recent_earlyrev=recent_earlyrev,
        self_check=self_check,
        monthly_leaders=monthly,
        value=value_shown,
        recent_value=recent_value,
        bases=bases_shown,
        recent_bases=recent_bases,
        vcp=vcp_shown,
        recent_vcp=recent_vcp,
        trade_logs=trade_logs,
        action_plan=action_plan,
        quality_meta=quality_meta,
        market_data=market_data,
        trade_scoreboards=trade_scoreboards,
        strategy_scoreboards=strategy_scoreboards,
        recent_quality=recent_quality,
        recent_quality_watchlist=recent_quality_watchlist,
        recent_quality_supertrend=[] if "supertrend" in SWING_DISABLED else recent_quality_supertrend,
        recent_quality_recovery=[] if "recovery" in SWING_DISABLED else recent_quality_recovery,
        hidden_blocks=[cid for cid, sts in CATEGORY_STRATEGIES.items() if sts and set(sts) <= SWING_DISABLED],
        strategy=strat,
        positional_blocks=["positional", "value"],
        trade_rules={"weekly_sessions": WEEKLY_ORDER_SESSIONS, "min_risk": MIN_RISK_PCT, "stop_limit": STOP_LIMIT_PCT,
                     "time_stop": TIME_STOP_SESSIONS, "earnings_days": EARNINGS_LOOKAHEAD_DAYS,
                     "max_counter": MAX_COUNTER_TREND, "track_min": TRACK_MIN_CLOSED},
        sector_counts=sector_counts,
        funnel=funnel,
        eligible_refreshed_at=universe["refreshed_at"][:10],
    )
    report_path = report.write_report(html, REPORTS_DIR, today_str)
    log(f"Wrote {report_path}")

    # Positional page: root copy (next to index.html) and one inside reports/ so the
    # link works from both the landing page and the dated report.
    for path, back in ((POSITIONAL_PAGE, "index.html"), (REPORTS_DIR / "positional.html", f"{today_str}.html")):
        page = report_positional.render(
            date_str=today_str, generated_at_utc=generated_at, pos=pos,
            backtest=(strat["backtest"] or {}).get("positional"), back_href=back,
            ma_health=(strat["backtest"] or {}).get("ma_health"),
            reference={"positional": positional_shown, "golden_cross": golden_shown, "value": value_shown,
                       "recent_positional": recent_positional, "recent_value": recent_value},
            market_data=market_data)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(page, encoding="utf-8")
    log(f"Wrote {POSITIONAL_PAGE} and {REPORTS_DIR / 'positional.html'}")
    for path, back in ((ACCUMULATION_PAGE, "index.html"), (REPORTS_DIR / "accumulation.html", f"{today_str}.html")):
        page = report_accumulation.render(date_str=today_str, generated_at_utc=generated_at, acc=acc,
                                          backtest=(strat["backtest"] or {}).get("accumulation"), back_href=back)
        path.write_text(page, encoding="utf-8")
    log(f"Wrote {ACCUMULATION_PAGE} and {REPORTS_DIR / 'accumulation.html'}")

    # Regenerate root index.html so GitHub Pages has a landing page
    log("Updating index.html for site landing...")
    latest_meta = {
        "date": today_str,
        "weekly_breadth": breadth["weekly_score"],
        "monthly_breadth": breadth["monthly_score"],
        "signals": len(signals),
        "shown": len(shown),
        "top_ticker": shown[0]["ticker"] if shown else None,
        "top_score": shown[0]["score"] if shown else None,
        "eligible": len(eligible),
    }
    index_html = report.render_index(REPORTS_DIR, latest_meta)
    index_path = report.write_index(index_html)
    log(f"=== Done. Wrote {report_path} and {index_path} ===")


if __name__ == "__main__":
    main()
