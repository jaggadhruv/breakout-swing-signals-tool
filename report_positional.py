"""positional.html: the positional strategy page (3-12 month holds). Pure HTML."""
from __future__ import annotations

import math
from html import escape

import report
from report import _n, _sgn

CSS_POS = """
.pos-box { border: 2px solid #1F3A5F; border-radius: 12px; margin: 0 0 20px; overflow: hidden; background: var(--surface); }
.pos-box .hd { background: #1F3A5F; color: #fff; padding: 10px 16px; font-weight: 700; font-size: 16px; }
.pos-box .bd { padding: 12px 16px; overflow-x: auto; }
.todo li { margin: 4px 0; font-size: 13px; }
.todo .sell { color: #A93226; font-weight: 700; } .todo .buy { color: #17663A; font-weight: 700; } .todo .wait { color: #8A6200; font-weight: 700; }
table.rk td.prob { font-size: 11px; color: var(--muted); max-width: 260px; }
.kpis { display: flex; flex-wrap: wrap; gap: 10px 26px; margin: 4px 0 10px; }
.kpis div { font-size: 12px; color: var(--muted); } .kpis b { display: block; font-size: 18px; color: var(--ink); }
"""


def _pc(x, d=1):
    return "—" if x is None else f"{x * 100:.{d}f}%"


def _shares(dollars: float, px: float) -> str:
    if not px:
        return "—"
    n = math.floor(dollars / px)
    return f"{n}" if n >= 1 else f"{dollars / px:.2f} (fractional)"


def _next_check(today: str, months: tuple) -> str:
    y, m = int(today[:4]), int(today[5:7])
    m2, y2 = (m % 12) + 1, y + (1 if m == 12 else 0)
    kind = "quarterly re-rank" if m2 in months else "monthly check"
    return f"first scan of {y2}-{m2:02d} ({kind})"


def _todo(pos: dict, today: str) -> str:
    d, cfg, size, last = pos["decision"], pos["cfg"], pos["size"], pos["last"]
    by = {r["ticker"]: r for r in pos["ranking"]}
    items = []
    if pos["coverage"] < 0.8:
        items.append(f'<li>Collecting fundamentals: {pos["n_fund"]} of {pos["n_price"]} stocks so far ({pos["coverage"]:.0%}). '
                     f'The model portfolio starts once 80% are in (usually within 2-3 daily runs). The ranking below is provisional.</li>')
    if d.get("kind"):
        items.append(f'<li>Today was the <b>{"quarterly re-rank" if d["kind"] == "quarterly" else "monthly check"}</b>. '
                     f'Place these orders for the next session:</li>')
        for t, why in d["sell"]:
            items.append(f'<li><span class="sell">SELL {escape(t)}</span>: {escape(why)}.</li>')
        for t in d["buy"]:
            px = (last.get(t) or {}).get("close")
            items.append(f'<li><span class="buy">BUY {escape(t)}</span> ≈ ${size:.0f}: {_shares(size, px)} shares near {px:.2f}; '
                         f'then a good-till-cancelled stop at {px * (1 - cfg["stop_pct"] / 100):.2f} (−{cfg["stop_pct"]:.0f}%).</li>')
        for t in d["wait"]:
            r = by.get(t) or {}
            zone = r.get("sma50", 0) * (1 + cfg["zone_above_sma50"] / 100)
            items.append(f'<li><span class="wait">ON DECK {escape(t)}</span>: ranks high but is extended ({r.get("close", 0):.2f}); '
                         f'buy only if it pulls back to ≤ {zone:.2f} (8% above its 50-day average) before the next check.</li>')
        if not d["sell"] and not d["buy"]:
            held = (pos.get("state") or {}).get("holdings") or []
            items.append("<li>No changes: hold everything.</li>" if held else "<li>Nothing to buy today; the model stays in cash.</li>")
        if not pos["spy_ok"]:
            items.append('<li><b>SPY is below its 200-day average: no new buys</b>; existing holdings keep their stops and trend exits.</li>')
    else:
        items.append("<li>No scheduled check today: nothing to do. Your −15% stops rest with the broker.</li>")
    items.append(f"<li>Next scheduled check: {_next_check(today, cfg['rebalance_months'])}. Quarterly re-ranks are in "
                 f"{', '.join(['Jan', 'Apr', 'Jul', 'Oct'])}; the monthly check only sells trend breaks and refills empty slots.</li>")
    return '<ul class="todo">' + "".join(items) + "</ul>"


def _portfolio(pos: dict) -> str:
    st = pos.get("state")
    if not st:
        return '<div class="empty">The model portfolio has not started yet.</div>'
    perf = pos.get("performance") or {}
    last = pos["last"]
    rows = []
    for h in sorted(st["holdings"], key=lambda x: x["entry_date"]):
        m = last.get(h["ticker"]) or {}
        px = m.get("close", h.get("last_px"))
        ret = px / h["entry_px"] - 1 if px else None
        trend = m.get("sma200")
        rows.append(f'<tr><td class="tk"><b>{escape(h["ticker"])}</b></td><td class="mono">{escape(h["entry_date"])}</td>'
                    f'<td class="num mono">{h["entry_px"]:.2f}</td><td class="num mono">{_n(px)}</td>'
                    f'<td class="num mono">{_sgn(None if ret is None else ret * 100, "{:+.1f}", "%")}</td>'
                    f'<td class="num mono">{h["stop"]:.2f}</td><td class="num mono">{_n(trend)}</td>'
                    f'<td class="num mono">{h["shares"]:.2f}</td><td class="num mono">${h["shares"] * (px or 0):.0f}</td></tr>')
    tbl = ('<table class="ap-table"><thead><tr><th>Ticker</th><th>Since</th><th class="num">Entry</th><th class="num">Last</th>'
           '<th class="num">Return</th><th class="num">Stop (−15%)</th><th class="num">200-day (trend exit)</th><th class="num">Shares (model)</th>'
           '<th class="num">Value</th></tr></thead><tbody>' + "".join(rows) + '</tbody></table>') if rows else \
        '<div class="empty">No holdings (all cash).</div>'
    value = st["cash"] + sum(h["shares"] * ((last.get(h["ticker"]) or {}).get("close", h.get("last_px", 0))) for h in st["holdings"])
    kp = (f'<div class="kpis"><div><b>${value:,.0f}</b>model value (started ${st["capital"]:,.0f} on {escape(st["started"])})</div>'
          f'<div><b>{_sgn(perf.get("ret"), "{:+.1f}", "%")}</b>model return</div>'
          f'<div><b>{_sgn(perf.get("spy"), "{:+.1f}", "%")}</b>SPY over the same days</div>'
          f'<div><b>{_n(perf.get("max_dd"), "{:.1f}%")}</b>max drawdown</div>'
          f'<div><b>{len(st["holdings"])} / {pos["cfg"]["n_hold"]}</b>positions · cash ${st["cash"]:,.0f}</div></div>')
    ev = "".join(f'<li class="mono" style="font-size:12px">{escape(d)} · {escape(e)}</li>' for d, e in (st.get("events") or [])[:12])
    closed = st.get("closed") or []
    cl = ""
    if closed:
        wins = sum(1 for c in closed if c["return_pct"] > 0)
        cl = (f'<div class="caveat">Closed positions: {len(closed)}, {wins} winners, average '
              f'{sum(c["return_pct"] for c in closed) / len(closed):+.1f}% per position.</div>')
    return kp + tbl + cl + (f'<h3 class="subsection">Recent model trades</h3><ul class="checklist">{ev}</ul>' if ev else "") + \
        '<div class="caveat">The model trades at the scan close and holds fractional shares so its record is exact; you trade at the next ' \
        'session in whole shares, so your numbers will differ slightly. Your own positions are never stored here.</div>'


def _ranking(pos: dict) -> str:
    rows = []
    held = {h["ticker"] for h in (pos.get("state") or {}).get("holdings", [])}
    for r in pos["ranking"][:30]:
        lbl = ('<span class="lbl held">Held</span>' if r["ticker"] in held else
               '<span class="lbl take">Eligible</span>' if r["eligible"] else '<span class="lbl bench">No</span>')
        rows.append(
            f'<tr><td class="num mono">{r["rank"]}</td><td class="tk"><b>{escape(r["ticker"])}</b></td>'
            f'<td class="dim" style="font-size:11px">{escape(r["sector"])}</td><td class="num mono"><b>{_n(r["composite"], "{:.0f}")}</b></td>'
            f'<td class="num mono">{_n(r["q"], "{:.0f}")}</td><td class="num mono">{_n(r["v"], "{:.0f}")}</td><td class="num mono">{_n(r["m"], "{:.0f}")}</td>'
            f'<td class="num mono">{_pc(r["roe"], 0)}</td><td class="num mono">{_pc(r["operating_margin"], 0)}</td>'
            f'<td class="num mono">{_pc(r["fcf_yield"], 1)}</td><td class="num mono">{_n(r["forward_pe"], "{:.1f}")}</td>'
            f'<td class="num mono">{_n(r["debt_to_equity"], "{:.0f}")}</td><td class="num mono">{_pc(r["ret_12_1"], 0)}</td>'
            f'<td>{"✓" if r["in_zone"] else "extended"}</td><td>{lbl}</td>'
            f'<td class="prob">{escape("; ".join(r["problems"][:2]))}</td></tr>')
    if not rows:
        return '<div class="empty">No stock has both price history and fundamentals yet.</div>'
    return ('<table class="ap-table rk"><thead><tr><th class="num">#</th><th>Ticker</th><th>Sector</th><th class="num">Score</th>'
            '<th class="num">Quality</th><th class="num">Value</th><th class="num">Momentum</th><th class="num">ROE</th>'
            '<th class="num">Op. margin</th><th class="num">FCF yield</th><th class="num">Fwd P/E</th><th class="num">Debt/Eq %</th>'
            '<th class="num">12-1m</th><th>Buy zone</th><th></th><th>Why not</th></tr></thead><tbody>' + "".join(rows) + '</tbody></table>')


def _evidence(bt: dict | None) -> str:
    if not bt or bt.get("error"):
        return f'<div class="empty">Backtest not available: {escape(str((bt or {}).get("error", "not run yet")))}</div>'

    def row(label, m, hl=False):
        return (f'<tr class="{"hl" if hl else ""}"><td>{label}</td><td>{_sgn(m.get("return_pct"), "{:+.0f}", "%")}</td>'
                f'<td>{_sgn(m.get("cagr_pct"), "{:+.1f}", "%")}</td><td>{_n(m.get("max_dd_pct"), "{:.0f}%")}</td>'
                f'<td>{_n(m.get("sharpe"))}</td><td>{_sgn(m.get("oos_return_pct"), "{:+.0f}", "%")}</td>'
                f'<td>{_n(m.get("trades_per_year"), "{:.0f}")}</td><td>{_n(m.get("win_rate"), "{:.0f}%")}</td>'
                f'<td>{_sgn(m.get("avg_trade_pct"), "{:+.1f}", "%")}</td></tr>')
    v = bt.get("verdict") or {}
    yes = lambda b: '<span class="pos">yes</span>' if b else '<span class="neg">no</span>'
    return (f'<div class="caveat" style="margin-bottom:6px">{escape(bt["start"])} → {escape(bt["end"])}, {bt["tickers"]} of your stocks, '
            f'monthly checks executed at the next open, 0.1% cost per side.</div>'
            '<table class="ev"><thead><tr><th>Version</th><th>Return</th><th>CAGR</th><th>Max DD</th><th>Sharpe</th>'
            '<th>Last 12m</th><th>Trades/yr</th><th>Win</th><th>Avg position</th></tr></thead><tbody>'
            + row("Strategy rules (price part)", bt["rules"], True) + row("Same ranking, no trend / market / stop rules", bt["no_filters"])
            + row("SPY buy &amp; hold", bt["spy"]) + row("Your universe, equal weight", bt["ew"]) + '</tbody></table>'
            f'<ul class="checklist"><li>Beats SPY: {yes(v.get("beats_spy"))}</li><li>Beats your equal-weight universe (the fairer yardstick): '
            f'{yes(v.get("beats_ew"))}</li><li>Shallower worst drawdown than SPY: {yes(v.get("shallower_dd_than_spy"))}</li></ul>'
            '<p class="caveat">What this can and cannot show. The backtest replays the <b>price part</b> of the rules (12-1 and 6-1 month '
            'momentum, low volatility standing in for quality, the 200-day trend rules, the −15% stop, quarterly re-ranks with the top-25 '
            'hysteresis, the buy zone). Point-in-time fundamentals are not available for free, so the quality and value filters are '
            'not in the test; their support comes from decades of published research (below), and the live model portfolio above is '
            'their real test from today. The universe is today\'s list (survivorship bias flatters everything, the equal-weight universe '
            'included), and prices are not dividend-adjusted.</p>')


HEALTH_PARTS = [  # key, label, max points, colour (same order as the bar)
    ("slope", "Average rising", 15, "#1F3A5F"),
    ("structure", "50 > 100 > 200 structure", 10, "#2E6B5E"),
    ("holding", "Holding (few closes below)", 15, "#52A36B"),
    ("approach", "Calm approach (no slide)", 10, "#3D7EA6"),
    ("contraction", "Range contracting", 15, "#7A3E9D"),
    ("volume", "Up-day volume > down-day", 15, "#C8961E"),
    ("rel_strength", "Stronger than SPY", 10, "#D35400"),
    ("support", "Average held before", 10, "#6B7280"),
]
PX = 2.8   # pixels per point


def _health_bar(parts: dict) -> str:
    segs = []
    for k, label, mx, col in HEALTH_PARTS:
        v = float(parts.get(k, 0) or 0)
        segs.append(f'<span title="{label}: {v:.0f} of {mx}" style="display:inline-block;position:relative;height:9px;width:{mx * PX:.0f}px;'
                    f'background:#E5E7EB;margin-right:2px;border-radius:2px;vertical-align:middle">'
                    f'<span style="position:absolute;left:0;top:0;bottom:0;width:{v * PX:.0f}px;background:{col};border-radius:2px"></span></span>')
    return '<div style="white-space:nowrap;margin-top:3px">' + "".join(segs) + "</div>"


def _health_legend() -> str:
    items = "".join(f'<span style="display:inline-flex;align-items:center;margin:2px 12px 2px 0;white-space:nowrap">'
                    f'<span style="display:inline-block;width:{mx * PX:.0f}px;height:9px;background:{col};border-radius:2px;margin-right:5px"></span>'
                    f'{label} <span class="dim">&nbsp;({mx})</span></span>' for _, label, mx, col in HEALTH_PARTS)
    return (f'<div style="font-size:12px;margin:4px 0 10px"><b>How to read the bar under each verdict:</b> eight slots, one per part of the '
            f'health score, left to right. Each slot\'s width is that part\'s maximum points; the coloured fill shows how many it earned '
            f'(grey = points missing). A fully coloured bar = 100.<div style="margin-top:4px">{items}</div></div>')


def _near_ma(pos: dict) -> str:
    rows = pos.get("near_ma") or []
    if not rows:
        return '<div class="empty">No quality stock is near its 50, 100 or 200-day average today.</div>'
    held = {h["ticker"] for h in (pos.get("state") or {}).get("holdings", [])}
    held_lbl = ' <span class="lbl held">Held</span>'
    out = []
    for r in rows:
        col = {"HOLDING": "#1E8449", "TESTING": "#C8961E", "WEAK": "#C0392B"}[r["label"]]
        act = {"HOLDING": f'Buy in the zone (≤ {r["ma_level"] * 1.02:.2f}); stop {r["stop"]:.2f} (−{r["risk_pct"]:.1f}%), ≈ ${r["size_usd"]:.0f}',
               "TESTING": f'Wait for a close back above the {r["ma"]}-day with a higher high; then stop {r["stop"]:.2f}',
               "WEAK": "Avoid for now: price action says it may break the average"}[r["label"]]
        bar = _health_bar(r["parts"])
        est = r.get("est_change")
        est_txt = ("" if est is None else f'<br><span class="{"neg" if est <= -3 else "dim"}">EPS estimate {est:+.1f}% since {escape(r.get("est_since") or "")}</span>')
        out.append(
            f'<tr><td class="tk"><b>{escape(r["ticker"])}</b>{held_lbl if r["ticker"] in held else ""}'
            f'<br><span class="dim" style="font-size:11px">{escape(r.get("sector") or "")}</span></td>'
            f'<td class="num mono"><b>{r["ma"]}-day</b><br>{r["ma_level"]:.2f}</td><td class="num mono">{r["close"]:.2f}<br>'
            f'<span class="dim">{r["dist_pct"]:+.1f}%</span></td>'
            f'<td class="num mono"><b style="color:{col}">{r["health"]}</b></td>'
            f'<td><b style="color:{col}">{r["label"]}</b><br><span class="dim" style="font-size:11px">{escape(r["label_text"])}</span><br>{bar}</td>'
            f'<td style="font-size:11px;line-height:1.45">{"<br>".join(escape(x) for x in r["reasons"])}{est_txt}</td>'
            f'<td class="num mono">{_n(r["q"], "{:.0f}")} / {_n(r["v"], "{:.0f}")} / {_n(r["m"], "{:.0f}")}<br><span class="dim">rank {r.get("rank")}</span></td>'
            f'<td style="font-size:12px;min-width:190px">{act}</td></tr>')
    head = ('<table class="ap-table"><thead><tr><th>Ticker</th><th class="num">Average</th><th class="num">Close</th><th class="num">Health</th>'
            '<th>Verdict</th><th>Price action</th><th class="num">Q / V / M</th><th>What to do</th></tr></thead><tbody>')
    by = {"HOLDING": [], "TESTING": [], "WEAK": []}
    for r, html in zip(rows, out):
        by[r["label"]].append(html)
    main = (head + "".join(by["HOLDING"][:15]) + "</tbody></table>") if by["HOLDING"] else \
        '<div class="empty">No quality stock is holding its average cleanly today.</div>'
    if len(by["HOLDING"]) > 15:
        main += (f'<details style="margin-top:6px"><summary class="dim" style="cursor:pointer;font-size:12px">{len(by["HOLDING"]) - 15} more HOLDING</summary>'
                 + head + "".join(by["HOLDING"][15:]) + "</tbody></table></details>")
    for lab, txt in (("TESTING", "testing their average: wait for a bounce close"), ("WEAK", "weak at their average: avoid for now")):
        if by[lab]:
            main += (f'<details style="margin-top:6px"><summary class="dim" style="cursor:pointer;font-size:12px">{len(by[lab])} quality stocks '
                     f'{txt}</summary>' + head + "".join(by[lab]) + "</tbody></table></details>")
    return main


def _health_evidence(mh: dict | None) -> str:
    if not mh or mh.get("error"):
        return f'<div class="empty">Health-score test not available: {escape(str((mh or {}).get("error", "not run yet")))}</div>'
    def row(name, x, hl=False):
        return (f'<tr class="{"hl" if hl else ""}"><td>{name}</td><td>{x.get("n", 0)}</td><td>{_sgn(x.get("avg_fwd"), "{:+.1f}", "%")}</td>'
                f'<td>{_sgn(x.get("median_fwd"), "{:+.1f}", "%")}</td><td>{_n(x.get("pct_up"), "{:.0f}%")}</td>'
                f'<td>{_n(x.get("pct_broke"), "{:.0f}%")}</td><td>{_sgn(x.get("vs_spy"), "{:+.1f}", "%")}</td></tr>')
    rows = "".join(row(f'{escape(l["level"])} <span class="dim">({escape(l["text"])})</span>', l, l["level"] == "HOLDING") for l in mh["levels"])
    rows += row("All stocks near an average", mh["all"])
    rows += "".join(row(f"&nbsp;&nbsp;at the {k}-day", v) for k, v in (mh.get("by_ma") or {}).items())
    ok = mh.get("useful")
    return (f'<table class="ev"><thead><tr><th>Health level when near the average</th><th>Cases</th><th>Avg next 3m</th><th>Median</th>'
            f'<th>Up</th><th>Fell 10%+</th><th>vs SPY</th></tr></thead><tbody>{rows}</tbody></table>'
            f'<p class="caveat"><b>{"The score separates holders from breakers on your stocks" if ok else "Not proven yet: the score does not clearly separate holders from breakers on this data"}.</b> '
            f'Every 10 sessions over the price history, each liquid stock within −3% / +5% of its 50, 100 or 200-day was scored from price action only '
            f'(the quality filter is not point-in-time) and followed for {mh.get("horizon", 63)} sessions. "Fell 10%+" = a close at least 10% under the '
            f'entry price at some point (the pain a holder feels). "Works" requires HOLDING to beat WEAK by ≥ 1 point of return and ≥ 3 points '
            f'fewer 10% falls. Cases overlap in time, so small differences are noise.</p>')


def render(*, date_str: str, generated_at_utc: str, pos: dict, backtest: dict | None, back_href: str,
           reference: dict, market_data: dict | None = None, ma_health: dict | None = None) -> str:
    cfg = pos["cfg"]
    spy = pos["spy"]
    gate = ("sw on", "New buys allowed: SPY is above its 200-day average.") if pos["spy_ok"] else \
           ("sw off", "No new buys: SPY is below its 200-day average. Holdings keep their stops and trend exits.")
    ref = reference or {}
    ref_html = (report._sub("Quality at a fair price (older screen)") + report._render_positional_table(ref.get("positional") or [])
                + report._sub("Golden cross 20/200 with quality") + report._render_golden_table(ref.get("golden_cross") or [])
                + report._sub("Fair value vs own history &amp; golden cross 50/200") + report._render_value_table(ref.get("value") or []))
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>Positional Strategy — {escape(date_str)}</title>
<style>{report.CSS}{report.CSS_V3}{report.CSS_V5}{CSS_POS}</style>
</head>
<body>
<div class="container">
  <header class="masthead">
    <div class="masthead-top">
      <div>
        <h1 class="title">Positional Strategy</h1>
        <div class="title-sub">Financially solid companies at a reasonable price, in an uptrend, held 3-12 months.
        <a href="{escape(back_href)}">← Swing page</a> · <a href="accumulation.html">Accumulation zones (200-day / 50-EMA) →</a></div>
      </div>
      <div class="date-block">
        <div class="date-primary">{escape(date_str)}</div>
        <div class="date-secondary">Generated {escape(generated_at_utc)}</div>
      </div>
    </div>
  </header>

  {report._render_market(pos.get("market"), link=False)}
  <section class="{gate[0]}"><div><div class="state">{"BUYING ALLOWED" if pos["spy_ok"] else "NO NEW BUYS"}</div>
  <div class="what">{gate[1]}</div></div><div class="checks">SPY {spy["close"]:.2f} · 200-day {spy["sma200"]:.2f}</div></section>

  <div class="pos-box"><div class="hd">What to do</div><div class="bd">{_todo(pos, date_str)}</div></div>

  <div class="pos-box"><div class="hd">Model portfolio (forward-tracked from its first day)</div><div class="bd">{_portfolio(pos)}</div></div>

  <details class="panel" id="near-ma" open style="--pc:#2E6B5E"><summary><span class="p-title">Quality stocks at their 50 / 100 / 200-day</span>
  <span class="p-desc">Financially solid, quality score ≥ 50, price within −3% / +5% of an average. Health 0-100 from price action:
  is it consolidating on the average or about to break it?</span></summary>
  <div class="panel-body">
  <p class="dim" style="font-size:12px;margin:2px 0 8px"><b>Health score</b>: the average rising (15) · orderly structure 50 &gt; 100 &gt; 200
  (10) · holding: few closes below it, no deep undercut (15) · calm approach: drifted in, not slid more than 6% in 10 sessions (10) · range
  contracting (15) · up-day volume beating down-day volume (15) · stronger than SPY over 20 sessions (10) · the same average held before
  in the past year (10). <b>≥ 70 HOLDING</b>, 50-69 TESTING, &lt; 50 WEAK.
  Stop: 1.5 ATR under the average (5-12%); size so the stop costs ≤ $50.</p>
  {_health_legend()}
  {_near_ma(pos)}
  <h3 class="subsection">Does the health score work? (backtest on your stocks)</h3>{_health_evidence(ma_health)}
  </div></details>

  <details class="panel" open style="--pc:#1F3A5F"><summary><span class="p-title">Ranking</span><span class="p-desc">Top 30 of
  {len(pos["ranking"])} stocks with price history and fundamentals ({pos["n_fund"]} of {pos["n_price"]} liquid names have fundamentals).
  Scores are percentiles in your universe (value within the sector where it has ≥ 5 names).</span></summary>
  <div class="panel-body">{_ranking(pos)}</div></details>

  <details class="panel" id="pos-evidence" open style="--pc:#1F3A5F"><summary><span class="p-title">Evidence</span>
  <span class="p-desc">Backtest of the price part of the rules on your universe, against SPY and the equal-weight universe.</span></summary>
  <div class="panel-body">{_evidence(backtest)}</div></details>

  <details class="panel" style="--pc:#1F3A5F"><summary><span class="p-title">The rules</span><span class="p-desc">What the strategy does and
  why.</span></summary><div class="panel-body" style="font-size:13px;line-height:1.55">
  <p><b>1 · Financially solid (hard gate).</b> Market cap ≥ $2B, positive free cash flow, positive operating margin, positive trailing EPS,
  debt/equity ≤ {cfg["max_de"]:.0f}% (not applied to banks, insurers and REITs). Missing data fails the gate.</p>
  <p><b>2 · Quality score</b> (percentile): ROE, ROA, gross margin, operating margin, free-cash-flow margin and low leverage. Must be ≥ {cfg["q_min"]:.0f}.
  Profitable companies earn more per unit of risk (Novy-Marx 2013, gross profitability; Asness, Frazzini &amp; Pedersen, quality minus junk).</p>
  <p><b>3 · Value score</b>: free-cash-flow yield, forward earnings yield, EBITDA / enterprise value and today's P/E against the stock's own
  history, ranked within its sector. Must be ≥ {cfg["v_min"]:.0f} (not in the most expensive quarter). Value and momentum are negatively
  correlated, so the mix is steadier than either (Asness, Moskowitz &amp; Pedersen 2013).</p>
  <p><b>4 · Momentum score</b>: 12-1 and 6-1 month returns (skipping the last month). Must be ≥ {cfg["m_min"]:.0f}. Stops you buying cheap stocks
  that keep falling (Jegadeesh &amp; Titman 1993).</p>
  <p><b>5 · Trend and market filters.</b> Buy only above the 200-day average and only while SPY is above its own; sell a holding that closes
  below its 200-day at a monthly check (Faber 2007). Every position has a resting −{cfg["stop_pct"]:.0f}% stop (Han, Zhou &amp; Zhu 2016: stops
  cut momentum crashes).</p>
  <p><b>6 · Buying at the right price.</b> New buys only inside the buy zone: no more than {cfg["zone_above_sma50"]:.0f}% above the 50-day average.
  Extended names go "on deck" until they pull back.</p>
  <p><b>7 · Schedule.</b> {cfg["n_hold"]} equal positions of ${pos["size"]:.0f} (the −15% stop then costs ≤ $50). Full re-rank in Jan, Apr, Jul,
  Oct: sell what no longer passes or fell out of the top {cfg["keep_rank"]} (hysteresis keeps turnover and taxes low), buy the best
  eligible names in the buy zone. Monthly check in between: trend exits and refills only. Nothing else; no daily watching.</p>
  </div></details>

  <details class="research" id="reference"><summary>Reference screens (older, not used by the strategy) <span class="s">· moved here from the
  swing page</span></summary>{ref_html}</details>

  <footer><div>Not investment advice. For personal research use.</div></footer>
</div>
</body>
</html>
"""
