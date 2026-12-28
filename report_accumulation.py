"""accumulation.html: stocks reclaiming a rising 200-day SMA or 50-day EMA. Pure HTML."""
from __future__ import annotations

from html import escape

import accumulation as acc
import report
from report import _n, _sgn

PARTS = [  # name (as in accumulation.score), max points, colour
    ("Long-term uptrend", 20, "#1F3A5F"),
    ("Consolidation", 15, "#2E6B5E"),
    ("Higher lows", 10, "#52A36B"),
    ("Shakeout", 10, "#3D7EA6"),
    ("Reclaim power", 10, "#16A085"),
    ("Accumulation", 10, "#C8961E"),
    ("Stronger than SPY", 10, "#D35400"),
    ("Room to target", 10, "#7A3E9D"),
    ("Not extended", 5, "#6B7280"),
]
LABEL_STYLE = {"UPTREND PULLBACK": ("#1E6B3A", "#E6F4EA"), "WEAKENING": ("#8A6200", "#FFF6E0"),
               "DOWNTREND BOUNCE": ("#A93226", "#FDECEA")}
PX = 2.8

CSS_ACC = """
.acc-box { border: 2px solid #1F3A5F; border-radius: 12px; margin: 0 0 20px; overflow: hidden; background: var(--surface); }
.acc-box .hd { background: #1F3A5F; color: #fff; padding: 10px 16px; font-weight: 700; font-size: 16px; }
.acc-box .bd { padding: 12px 16px; font-size: 13px; line-height: 1.55; overflow-x: auto; }
table.acc td { vertical-align: top; }
.solid-yes { color: #17663A; font-weight: 700; } .solid-no { color: #A93226; }
.tl { display: inline-block; font-size: 10.5px; font-weight: 800; padding: 1px 6px; border-radius: 4px; border: 1px solid; margin-top: 3px; }
"""


def _bar(parts: dict) -> str:
    segs = []
    for name, mx, col in PARTS:
        v = float(parts.get(name, 0) or 0)
        segs.append(f'<span title="{name}: {v:.0f} of {mx}" style="display:inline-block;position:relative;height:9px;width:{mx * PX:.0f}px;'
                    f'background:#E5E7EB;margin-right:2px;border-radius:2px;vertical-align:middle"><span style="position:absolute;left:0;top:0;'
                    f'bottom:0;width:{v * PX:.0f}px;background:{col};border-radius:2px"></span></span>')
    return '<div style="white-space:nowrap;margin-top:3px">' + "".join(segs) + "</div>"


def _legend() -> str:
    items = "".join(f'<span style="display:inline-flex;align-items:center;margin:2px 12px 2px 0;white-space:nowrap">'
                    f'<span style="display:inline-block;width:{mx * PX:.0f}px;height:9px;background:{col};border-radius:2px;margin-right:5px"></span>'
                    f'{name} <span class="dim">&nbsp;({mx})</span></span>' for name, mx, col in PARTS)
    labs = " ".join(f'<span class="tl" style="color:{c};background:{bg};border-color:{c}">{escape(n)}</span>'
                    for n, (c, bg) in LABEL_STYLE.items())
    return (f'<div style="font-size:12px;margin:4px 0 10px"><b>Score bar:</b> nine slots, one per part of the technical-quality score, '
            f'left to right; each slot\'s width is the part\'s maximum, the colour fill is what the stock earned (grey = missing). '
            f'Full bar = 100.<div style="margin-top:4px">{items}</div>'
            f'<div style="margin-top:6px"><b>Trend label and penalty:</b> {labs} &nbsp;Score = quality − downtrend penalty (up to −30): '
            f'50-day below the 200-day −10, lower highs over 6 months −10, most of the last 60 closes under the 200-day −5, and for '
            f'the 50-EMA setup a falling 50-day −5 (a falling 50-day is normal when a stock corrects to its 200-day). '
            f'0 = uptrend pullback, 1-14 = weakening, 15+ = downtrend bounce (listed separately, not ranked).</div>'
            f'<div style="margin-top:6px"><b>Mini chart</b> under each ticker: the last 6 months. '
            f'<span style="color:#111827;font-weight:700">━ price</span> · <span style="color:#C0392B;font-weight:700">━ 200-day SMA</span> · '
            f'<span style="color:#2E86C1;font-weight:700">━ 50-day EMA</span>. A real accumulation setup shows price well above a rising red line, '
            f'one dip to or under it, and a turn back up, not months of price weaving around the line.</div></div>')


def _chart(ch, w: int = 170, h: int = 54) -> str:
    """6-month mini chart: close (dark), 200-day SMA (red), 50-day EMA (blue)."""
    if not ch or not ch.get("close"):
        return ""
    series = [ch["close"], ch.get("sma200") or [], ch.get("ema50") or []]
    vals = [v for s_ in series for v in s_ if v is not None]
    lo, hi = min(vals), max(vals)
    span = (hi - lo) or 1.0
    n = len(ch["close"])

    def line(s_, col, wd):
        pts = " ".join(f"{i * (w - 2) / max(n - 1, 1) + 1:.1f},{h - 2 - (v - lo) / span * (h - 4):.1f}"
                       for i, v in enumerate(s_) if v is not None)
        return f'<polyline fill="none" stroke="{col}" stroke-width="{wd}" points="{pts}"/>' if pts else ""
    return (f'<svg width="{w}" height="{h}" viewBox="0 0 {w} {h}" style="display:block;margin-top:4px;background:#FAFAFA;'
            f'border:1px solid #E5E7EB;border-radius:3px">{line(series[1], "#C0392B", 1.4)}{line(series[2], "#2E86C1", 1.2)}'
            f'{line(series[0], "#111827", 1.3)}</svg>')


def _label(r: dict) -> str:
    c, bg = LABEL_STYLE.get(r.get("trend_label"), ("#555", "#eee"))
    pen = r.get("penalty") or 0
    why = "; ".join(r.get("penalty_why") or []) or "no downtrend signs"
    return (f'<div style="text-align:left"><span class="tl" style="color:{c};background:{bg};border-color:{c}" title="{escape(why)}">'
            f'{escape(r.get("trend_label") or "")}</span> <span class="dim" style="font-size:10.5px">quality {r.get("quality", r["score"]):.0f}'
            f'{f" − {pen:.0f}" if pen else ""}</span>'
            + (f'<div class="neg" style="font-size:10.5px;white-space:normal;max-width:230px">{escape(why)}</div>' if pen else "") + "</div>")


def _rows(rows: list[dict], k: str, reclaim: bool) -> str:
    out = []
    lab = acc.SETUPS[k]["label"]
    for i, r in enumerate(rows, 1):
        pl = r.get("plan")
        if reclaim and pl:
            order = (f'<b>Buy-stop {pl["entry"]:.2f}</b> (valid {pl["expiry_sessions"]} sessions)<br>stop {pl["stop"]:.2f} '
                     f'(−{pl["risk_pct"]:.1f}%{", capped" if pl["stop_capped"] else ""})<br>first target {pl["target"]:.2f} '
                     f'({escape(pl.get("target_basis", "prior high"))}, {_n(pl["r_to_target"], "{:.1f}R")})<br><span class="dim">≈ ${pl["size_usd"]:.0f}: '
                     f'{pl["shares"]} share{"" if pl["shares"] == 1 else "s"} (stop costs ≤ $50)</span>')
        else:
            order = (f'<span class="dim">Alert at {r["ma"]:.2f} ({lab}). Act on a close back above it with the {lab} still rising.</span>')
        solid = ('<span class="solid-yes">✓ solid</span>' if r.get("solid") else
                 f'<span class="solid-no">✗ {escape((r.get("solid_why") or ["not solid"])[0])}</span>')
        out.append(
            f'<tr><td class="num mono">{i}</td><td class="tk"><b>{escape(r["ticker"])}</b><br><span class="dim" style="font-size:11px">'
            f'{escape(r.get("industry") or r.get("sector") or "")}</span>{_chart(r.get("chart"))}</td>'
            f'<td class="num mono"><b>{r["score"]:.0f}</b>{_bar(r["parts"])}{_label(r)}</td>'
            f'<td class="num mono">{r["close"]:.2f}<br><span class="dim">{r["dist_pct"]:+.1f}% vs {r["ma"]:.2f}</span></td>'
            f'<td class="num mono">−{r["correction"]:.0f}%<br><span class="dim">from {r["prior_high"]:.2f}</span></td>'
            f'<td class="num mono">{_n(r.get("rs_pct"), "{:.0f}")}</td>'
            f'<td style="font-size:11px">{solid}<br><span class="dim">Q {_n(r.get("q"), "{:.0f}")} · V {_n(r.get("v"), "{:.0f}")} · '
            f'M {_n(r.get("m"), "{:.0f}")}</span></td>'
            f'<td style="font-size:11px;line-height:1.45">{"<br>".join(escape(x) for x in r["reasons"])}</td>'
            f'<td style="font-size:12px;min-width:200px">{order}</td></tr>')
    return "".join(out)


def _table(rows: list[dict], k: str, reclaim: bool, empty: str) -> str:
    if not rows:
        return f'<div class="empty">{empty}</div>'
    bounce = [r for r in rows if r.get("trend_label") == "DOWNTREND BOUNCE"]
    rest = [r for r in rows if r.get("trend_label") != "DOWNTREND BOUNCE"]
    solid = sorted([r for r in rest if r.get("solid")], key=lambda r: -r["score"])
    other = sorted([r for r in rest if not r.get("solid")], key=lambda r: -r["score"])
    head = ('<table class="ap-table acc"><thead><tr><th class="num">#</th><th>Ticker</th><th class="num">Score</th><th class="num">Close</th>'
            '<th class="num">Pullback</th><th class="num">RS</th><th>Quality</th><th>Price action</th>'
            f'<th>{"Order" if reclaim else "What to do"}</th></tr></thead><tbody>')
    html = (head + _rows(solid, k, reclaim) + "</tbody></table>") if solid else \
        '<div class="empty">None of today\'s matches is financially solid (see the list below).</div>'
    if other:
        html += (f'<details style="margin-top:6px"><summary class="dim" style="cursor:pointer;font-size:12px">{len(other)} more that match the '
                 f'chart pattern but are not financially solid or have no fundamentals yet (accumulate quality only)</summary>'
                 + head + _rows(other, k, reclaim) + "</tbody></table></details>")
    if bounce:
        html += (f'<details style="margin-top:6px"><summary class="neg" style="cursor:pointer;font-size:12px">{len(bounce)} downtrend bounces '
                 f'(penalty 15+): back above the average, but the trend structure is breaking. Avoid for accumulation.</summary>'
                 + head + _rows(sorted(bounce, key=lambda r: -r["score"]), k, reclaim) + "</tbody></table></details>")
    return html


def _evidence(bt: dict | None) -> str:
    if not bt or bt.get("error"):
        return f'<div class="empty">Backtest not available yet: {escape(str((bt or {}).get("error", "runs with the weekly backtest")))}</div>'
    S = bt["setups"]

    def row(key, hl=False):
        m = S.get(key) or {}
        rnd = m.get("random") or {}
        return (f'<tr class="{"hl" if hl else ""}"><td>{escape(m.get("name", key))}</td><td>{m.get("trades", 0)}</td>'
                f'<td>{_n(m.get("win_rate"), "{:.0f}%")}</td><td>{_sgn(m.get("avg_r"), "{:+.2f}")}</td><td>{_n(m.get("pf"))}</td>'
                f'<td>{_n(m.get("t_stat"), "{:.1f}")}</td><td>{_n(m.get("hit_target"), "{:.0f}%")}</td><td>{_n(m.get("avg_hold"), "{:.0f}")}</td>'
                f'<td>{_sgn(m.get("avg_ret"), "{:+.1f}", "%")}</td><td>{_sgn(m.get("avg_vs_spy"), "{:+.1f}", "%")}</td>'
                f'<td>{_sgn(rnd.get("avg_r"), "{:+.2f}") if rnd else ""}</td></tr>')
    tbl = ('<table class="ev"><thead><tr><th>Setup (with the same exits)</th><th>Trades</th><th>Win</th><th>Avg R</th><th>PF</th><th>t</th>'
           '<th>Hit prior high</th><th>Hold</th><th>Avg return</th><th>vs SPY</th><th>Random, same risk</th></tr></thead><tbody>'
           + row("sma200:main", True) + row("ema50:main", True) + row("ema50:sma50") + row("sma200:falling200") + "</tbody></table>")
    cards = []
    for key in ("sma200:main", "ema50:main"):
        m = S.get(key) or {}
        v = m.get("verdict")
        if not v:
            continue
        checks = "".join(f'<li>{"✓" if c["ok"] else "✗"} {escape(c["text"])}</li>' for c in v["checks"])
        sp = m.get("score_split") or {}
        split = (f'<div class="caveat">Does the score rank well? Top half by score: {_sgn((sp.get("top_half") or {}).get("avg_r"), "{:+.2f}", "R")} '
                 f'over {(sp.get("top_half") or {}).get("trades", 0)} trades; bottom half: {_sgn((sp.get("bottom_half") or {}).get("avg_r"), "{:+.2f}", "R")} '
                 f'over {(sp.get("bottom_half") or {}).get("trades", 0)} (median score {sp.get("median_score")}).</div>') if sp else ""
        bl = m.get("by_label") or []
        lab_rows = "".join(f'<tr><td>{escape(x["label"])}</td><td>{x.get("trades", 0)}</td><td>{_n(x.get("win_rate"), "{:.0f}%")}</td>'
                           f'<td>{_sgn(x.get("avg_r"), "{:+.2f}")}</td><td>{_sgn(x.get("avg_vs_spy"), "{:+.1f}", "%")}</td></tr>' for x in bl)
        lab_tbl = (f'<table class="ev" style="margin-top:6px"><thead><tr><th>Trend label at entry</th><th>Trades</th><th>Win</th><th>Avg R</th>'
                   f'<th>vs SPY</th></tr></thead><tbody>{lab_rows}</tbody></table>') if lab_rows else ""
        cards.append(f'<div class="ev-card"><h4>{escape(m["name"])} {report._verdict_chip(v)}</h4><ul class="checklist">{checks}</ul>{split}{lab_tbl}</div>')
    better = bt.get("better")
    bline = (f'<p style="font-size:13px"><b>On your stocks so far, the better accumulation average is the {escape(better["label"])}</b> '
             f'(higher average R per trade with the same exits). Treat it as a guide, not a law: check the trade counts and whether its '
             f'verdict passed.</p>') if better else ""
    return (bline + tbl + f'<div class="ev-grid" style="margin-top:10px">{"".join(cards)}</div>'
            + f'<p class="caveat">Every reclaim in the price history of your {bt.get("tickers")} stocks, point-in-time, entered with the buy-stop, exited at the stop '
              f'under the dip, the recent high, or after {bt.get("horizon")} sessions; 0.1% cost per side. "Random, same risk" = random '
              f'entries in stocks above a rising 200-day with the same stop and target distances. The 50-day SMA and falling-200-day rows '
              f'answer "is the EMA better than the SMA" and "does the rising rule matter". Survivorship bias: the list is today\'s stocks.</p>')


def render(*, date_str: str, generated_at_utc: str, acc: dict, backtest: dict | None, back_href: str) -> str:
    v = (acc or {}).get("view") or {}
    s2, s5 = v.get("sma200", {}), v.get("ema50", {})
    vd = {k: ((backtest or {}).get("setups", {}).get(f"{k}:main") or {}).get("verdict") for k in ("sma200", "ema50")}
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>Accumulation Zones — {escape(date_str)}</title>
<style>{report.CSS}{report.CSS_V3}{report.CSS_V5}{CSS_ACC}</style>
</head>
<body>
<div class="container">
  <header class="masthead">
    <div class="masthead-top">
      <div>
        <h1 class="title">Accumulation Zones</h1>
        <div class="title-sub">Stocks in a rising trend that corrected below their 200-day SMA or 50-day EMA and started to rise back above it.
        <a href="{escape(back_href)}">← Swing page</a> · <a href="positional.html">Positional page →</a></div>
      </div>
      <div class="date-block"><div class="date-primary">{escape(date_str)}</div><div class="date-secondary">Generated {escape(generated_at_utc)}</div></div>
    </div>
  </header>

  {report._render_market((acc or {}).get("market"), link=False)}

  <div class="acc-box"><div class="hd">Which moving average is better for accumulation?</div><div class="bd">
  <p><b>The 200-day SMA</b> is the long-term trend that institutions watch. A stock in an established uptrend that corrects below a <i>rising</i> 200-day and climbs back
  above it is often being bought by long-term holders: a classic accumulation point for positions held for months. The trade-off: the dip is
  usually deep, so the stop under it is wide (up to 15%), and the strongest leaders rarely come back to it at all.</p>
  <p><b>The 50-day EMA</b> is the intermediate trend. In a stock whose 200-day is still rising, a dip under the 50-EMA and a reclaim is a
  shorter, tighter setup (stop up to 10%) that suits adding to a position or a swing. It turns faster than the 50-day SMA, so it signals
  earlier but also gives more false starts.</p>
  <p><b>Rule of thumb:</b> use the 200-day for quality companies after a real correction, the 50-EMA for stronger stocks that only
  pause. Never buy a reclaim of a <i>falling</i> average: that is a downtrend bouncing. The table below tests both on your own stocks.</p>
  {_evidence(backtest)}
  </div></div>

  {_legend()}

  <details class="panel" id="p-200" open style="--pc:#1F3A5F"><summary><span class="p-title">1 · Reclaimed a rising 200-day SMA</span>
  <span class="p-desc">{len(s2.get("reclaim", []))} stocks: corrected below the 200-day, now back above it (within the last week) and turning up.</span></summary>
  <div class="panel-body"><h3 class="subsection">Ranked by score {report._verdict_chip(vd["sma200"])}</h3>
  {_table(s2.get("reclaim", []), "sma200", True, "No stock reclaimed a rising 200-day SMA this week.")}</div></details>

  <details class="panel" id="p-50" open style="--pc:#2E6B5E"><summary><span class="p-title">2 · Reclaimed the 50-day EMA (rising 200-day)</span>
  <span class="p-desc">{len(s5.get("reclaim", []))} stocks: above a rising 200-day, dipped under the 50-EMA, now back above it and turning up.</span></summary>
  <div class="panel-body"><h3 class="subsection">Ranked by score {report._verdict_chip(vd["ema50"])}</h3>
  {_table(s5.get("reclaim", []), "ema50", True, "No stock reclaimed its 50-day EMA this week.")}</div></details>

  <details class="panel" id="p-approach" style="--pc:#7A3E9D"><summary><span class="p-title">3 · Approaching from below (set alerts)</span>
  <span class="p-desc">Still under the average (within 4%), trend intact, turning up: {len(s2.get("approaching", []))} at the 200-day,
  {len(s5.get("approaching", []))} at the 50-EMA.</span></summary>
  <div class="panel-body">
  <h3 class="subsection">Under a rising 200-day SMA</h3>{_table(s2.get("approaching", [])[:20], "sma200", False, "None right now.")}
  <h3 class="subsection">Under the 50-day EMA (rising 200-day)</h3>{_table(s5.get("approaching", [])[:20], "ema50", False, "None right now.")}
  </div></details>

  <details class="panel" style="--pc:#555"><summary><span class="p-title">The rules</span><span class="p-desc">What has to be true for a stock to appear here.</span></summary>
  <div class="panel-body" style="font-size:13px;line-height:1.55">
  <p><b>Trend still up.</b> 200-day: the 200-day SMA itself rising over 20 sessions. 50-EMA: close above a rising 200-day, the 50-EMA above the
  200-day and not falling more than 1% in 20 sessions.</p>
  <p><b>An established uptrend before the dip.</b> In the 120 sessions up to the recent high (where the correction started) at least 75% of
  closes were above the 200-day (50-EMA: 55% of 60), and in the run-up into that high the stock was at least 10% above it (50-EMA: 4%). At most 3
  crossings of the 200-day in 6 months (the 50-EMA is crossed more often by nature: at most 10), and the 200-day must have risen at least 2% over 60 sessions. This keeps out stocks that
  ran up long ago and have been hovering around the line for months.</p>
  <p><b>A real correction below the average.</b> At least 2 closes below it in the last 15 sessions, after a pullback of at least 8% from the
  recent high (the last ~4½ months). <b>Not broken:</b> no low more than 12% (200-day) / 8% (50-EMA) under the average, and for the 200-day no more than 30 of the
  last 40 closes below it.</p>
  <p><b>Reclaimed and turning up.</b> Back above the average within the last 5 sessions (one week, so your weekend review sees
  every reclaim of the week), at most 6% / 5% above it (no chasing), close above a rising
  10-day EMA. Liquid: price ≥ $10 and ≥ $50M traded a day.</p>
  <p><b>Order.</b> Buy-stop just above the latest high, valid 5 sessions; stop under the low of the dip (capped at 15% / 10%); first target the
  recent high it corrected from; size so the stop costs ≤ $50. Financially solid stocks (cap ≥ $1B, positive FCF, margin and EPS, debt/equity
  ≤ 200%) are ranked first; the rest are listed separately because accumulation only makes sense in companies worth owning.</p>
  <p><b>Technical-quality score (ranking):</b> long-term uptrend (20: the 200-day rising most of the last 6 months, its 3-month slope, most of
  the past year above it), consolidation at the average (15: tight 10-day range, contracting daily range, time within 3% of the average), higher
  lows (10: lifting off the dip; this correction low above the previous one), a brief and shallow shakeout (10), reclaim power (10: volume and
  a close near the high), accumulation (10: up-day vs down-day volume), stronger than SPY (10), room to the target (10), not extended (5).</p>
  <p><b>Downtrend penalty:</b> up to −30 for a 50-day below the 200-day, lower highs over 6 months, most of the last 60 closes under the
  200-day, and (50-EMA setup only) a falling 50-day. 15+ marks a <b>downtrend bounce</b>: shown separately and never ranked with the real pullbacks.</p>
  </div></details>

  <footer><div>Not investment advice. For personal research use.</div></footer>
</div>
</body>
</html>
"""
