"""
report.py

HTML report generation for daily_scan.py.

Design intent: a trader's terminal read, not a marketing page.
  - High data density, single-column layout, wide-desktop first
  - Restrained palette; color used only for signal (verdict, deltas)
  - System sans for text, monospace for numeric columns (decimal alignment)
  - No cards, no shadows, no gradient chrome — ruled lines and whitespace only
  - Self-contained HTML file, embedded CSS, no external dependencies
"""

from __future__ import annotations

from datetime import datetime
from html import escape
from pathlib import Path


VERDICT_LABELS = [
    (7.0, "Favorable"),
    (4.0, "Neutral"),
    (0.0, "Adverse"),
]


def verdict_from_score(score: float) -> str:
    for threshold, label in VERDICT_LABELS:
        if score >= threshold:
            return label
    return "Adverse"


def verdict_color(label: str) -> str:
    return {
        "Favorable": "var(--sig-pos)",
        "Neutral":   "var(--muted)",
        "Adverse":   "var(--sig-neg)",
    }.get(label, "var(--muted)")


# ============================================================================
# CSS — inlined, minimal, deliberate
# ============================================================================

CSS = """
:root {
  --bg:       #FAFAF8;
  --surface:  #FFFFFF;
  --ink:      #1A1A1F;
  --muted:    #6B6B75;
  --rule:     #E4E2DE;
  --rule-strong: #C8C5BF;
  --accent:   #2A4A6B;
  --sig-pos:  #2E7D5B;
  --sig-neg:  #B8402E;
  --sig-warn: #A8862B;
}
* { box-sizing: border-box; }
html, body {
  margin: 0; padding: 0;
  background: var(--bg); color: var(--ink);
  font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, "Helvetica Neue", Arial, sans-serif;
  font-size: 14px; line-height: 1.5;
  -webkit-font-smoothing: antialiased;
}
.container { max-width: 1400px; margin: 0 auto; padding: 32px 24px 48px; }
.mono { font-family: "SF Mono", "JetBrains Mono", Menlo, Consolas, monospace; font-variant-numeric: tabular-nums; }
.num { text-align: right; }
.dim { color: var(--muted); }
.upper { letter-spacing: 0.04em; }

/* Header */
header.masthead {
  border-bottom: 2px solid var(--rule-strong);
  padding-bottom: 20px; margin-bottom: 28px;
}
.masthead-top {
  display: flex; justify-content: space-between; align-items: baseline;
  margin-bottom: 20px;
}
h1.title { font-size: 22px; font-weight: 600; margin: 0; letter-spacing: -0.01em; }
.title-sub { font-size: 13px; color: var(--muted); margin-top: 2px; }
.date-block { text-align: right; }
.date-primary { font-size: 15px; font-weight: 500; }
.date-secondary { font-size: 12px; color: var(--muted); margin-top: 2px; }

/* Breadth panel */
.breadth {
  display: grid; grid-template-columns: 1fr 1fr 2fr;
  gap: 32px; align-items: end;
  padding: 16px 20px;
  background: var(--surface);
  border: 1px solid var(--rule);
}
.breadth-metric .label { font-size: 11px; color: var(--muted); text-transform: uppercase; letter-spacing: 0.06em; }
.breadth-metric .value { font-size: 30px; font-weight: 500; margin-top: 4px; }
.breadth-metric .value .max { font-size: 15px; color: var(--muted); font-weight: 400; }
.breadth-verdict {
  text-align: right;
}
.verdict-tag {
  display: inline-block; padding: 4px 10px;
  font-size: 12px; font-weight: 600; letter-spacing: 0.04em; text-transform: uppercase;
  color: var(--surface);
}
.subindicators {
  margin-top: 12px; padding-top: 12px;
  border-top: 1px solid var(--rule);
  display: grid; grid-template-columns: repeat(5, 1fr); gap: 16px;
  font-size: 12px;
}
/* Liquidity sub-line under each ticker */
.liq { display: block; font-size: 10px; font-weight: 400; color: var(--muted); margin-top: 2px; white-space: nowrap; }
.liq b { font-weight: 600; }
.liq.t-vh b { color: var(--sig-pos); }
.liq.t-h b  { color: #3E7CB1; }
.liq.t-a b  { color: var(--sig-warn); }

/* Multi-section (confluence) highlighting — background on every row of that ticker */
.cf { display: inline-block; margin-left: 6px; padding: 0 5px; border-radius: 3px; font-size: 10px;
      font-weight: 700; color: #fff; vertical-align: 1px; }
.cf.cf2 { background: #7A3DB8; }
.cf.cf3 { background: #C2185B; }
tr.hp td { background: rgba(200, 150, 30, 0.13); }
tr:has(.cf2) > td { background: #EFE3FF; }
tr:has(.cf3) > td { background: #FFDCEB; }
.ldot { display: inline-block; width: 8px; height: 8px; border-radius: 50%; margin-right: 6px; background: var(--rule-strong); }
.ldot.t-vh { background: var(--sig-pos); } .ldot.t-h { background: #3E7CB1; } .ldot.t-a { background: var(--sig-warn); }

/* Category blocks: guide | today | this week */
.cat { border-radius: 10px; margin: 0 0 22px; border: 1px solid color-mix(in srgb, var(--pc) 35%, transparent);
       background: color-mix(in srgb, var(--pc) 6%, var(--surface)); overflow: hidden; }
.cat-head { background: var(--pc); color: #fff; padding: 10px 16px; display: flex; align-items: baseline; gap: 14px; flex-wrap: wrap; }
.cat-head .c-title { font-size: 16px; font-weight: 700; }
.cat-head .c-counts { font-size: 12px; opacity: 0.92; font-family: "SF Mono", Menlo, Consolas, monospace; }
.cat-grid { display: grid; grid-template-columns: 260px 1fr 1fr; gap: 14px; padding: 14px 16px; }
@media (max-width: 1100px) { .cat-grid { grid-template-columns: 1fr; } }
.cat-guide { font-size: 12px; line-height: 1.5; background: color-mix(in srgb, var(--pc) 12%, var(--surface));
             border-radius: 8px; padding: 10px 12px; }
.cat-guide h4 { margin: 0 0 4px; font-size: 11px; text-transform: uppercase; letter-spacing: 0.06em; color: var(--pc); }
.cat-guide p { margin: 0 0 10px; }
.cat-col { border-radius: 8px; padding: 8px 10px; min-width: 0; overflow-x: auto; }
table.mini td.tp { line-height: 1.15; font-size: 11px; }
.cat-col.today { background: var(--surface); border: 2px solid var(--pc); }
.cat-col.week { background: color-mix(in srgb, var(--pc) 10%, var(--surface)); border: 1px dashed var(--pc); }
.cat-col h4 { margin: 0 0 6px; font-size: 12px; color: var(--pc); display: flex; justify-content: space-between; }
.cat-col h4 .n { font-weight: 400; color: var(--muted); }
table.mini { width: 100%; border-collapse: collapse; font-size: 12px; }
table.mini th { text-align: left; font-size: 10px; text-transform: uppercase; letter-spacing: 0.04em; color: var(--muted);
                border-bottom: 1px solid var(--rule); padding: 3px 4px; font-weight: 600; }
table.mini td { padding: 4px; border-bottom: 1px solid var(--rule); white-space: nowrap; }
table.mini th.num, table.mini td.num { text-align: right; }
table.mini td.tk { font-weight: 700; }
.setup { display: inline-block; font-size: 10px; padding: 0 5px; border-radius: 3px;
         background: color-mix(in srgb, var(--pc) 16%, transparent); color: var(--ink); }
.more { font-size: 11px; color: var(--muted); margin-top: 4px; }
.avoid { font-size: 11px; margin-top: 8px; color: var(--sig-neg); }
details.detail { border-top: 1px solid color-mix(in srgb, var(--pc) 30%, transparent); padding: 8px 16px 12px; }
details.detail > summary { cursor: pointer; font-size: 12px; font-weight: 600; color: var(--pc); }
details.detail .detail-body { overflow-x: auto; }
.legend { display: flex; flex-wrap: wrap; gap: 8px 18px; font-size: 11px; color: var(--muted); margin: -10px 0 22px; align-items: center; }
.legend .sw { display: inline-block; width: 14px; height: 14px; border-radius: 3px; vertical-align: -3px; margin-right: 5px; border: 1px solid var(--rule); }

/* Monthly leaders */
.ml-sched { display: grid; grid-template-columns: repeat(auto-fit, minmax(150px, 1fr)); gap: 8px; padding: 12px 16px 0; }
.ml-sched div { background: var(--surface); border: 1px solid color-mix(in srgb, var(--pc) 30%, transparent); border-radius: 8px;
                padding: 6px 10px; font-size: 11px; color: var(--muted); }
.ml-sched b { display: block; font-size: 15px; color: var(--ink); font-family: "SF Mono", Menlo, Consolas, monospace; }
.ml-wrap { padding: 12px 16px; overflow-x: auto; }
table.ml { width: 100%; border-collapse: collapse; font-size: 12px; background: var(--surface); border-radius: 8px; }
table.ml th { text-align: left; font-size: 10px; text-transform: uppercase; letter-spacing: 0.04em; color: var(--muted);
              border-bottom: 1px solid var(--rule); padding: 6px 6px; font-weight: 600; white-space: nowrap; }
table.ml td { padding: 6px; border-bottom: 1px solid var(--rule); white-space: nowrap; vertical-align: top; }
table.ml th.num, table.ml td.num { text-align: right; font-family: "SF Mono", Menlo, Consolas, monospace; }
table.ml tr.out td { color: var(--muted); background: color-mix(in srgb, var(--sig-neg) 5%, transparent); }
table.ml tr.out td.tk { text-decoration: line-through; }
.mls { display: inline-block; padding: 1px 6px; border-radius: 3px; font-size: 11px; font-weight: 600; }
.mls.go { background: #DDF2E4; color: #1D6B3A; } .mls.wait { background: #FFF1D6; color: #7A5200; }
.mls.watch { background: #EEE; color: #555; } .mls.out { background: #FBE2E0; color: #9B2C22; }
.mlk { font-size: 10px; padding: 0 5px; border-radius: 3px; border: 1px solid var(--rule); color: var(--muted); margin-left: 4px; }

/* Action Plan */
.ap { border: 2px solid #1F3A5F; border-radius: 12px; background: var(--surface); margin: 0 0 26px; overflow: hidden; }
.ap-head { background: #1F3A5F; color: #fff; padding: 12px 18px; display: flex; flex-wrap: wrap; gap: 8px 22px; align-items: baseline; }
.ap-head .t { font-size: 18px; font-weight: 700; }
.ap-head .s { font-size: 12px; opacity: 0.92; }
.ap-body { padding: 14px 18px 16px; overflow-x: auto; }
.ap-steps { display: grid; grid-template-columns: repeat(3, 1fr); gap: 10px; margin: 0 0 14px; }
@media (max-width: 900px) { .ap-steps { grid-template-columns: 1fr; } }
.ap-steps div { font-size: 12px; line-height: 1.45; background: #EEF3F9; border-radius: 8px; padding: 8px 10px; }
.ap-steps b { color: #1F3A5F; }
.ap-slots { font-size: 13px; font-weight: 600; padding: 8px 12px; border-radius: 8px; background: #E8F4EC; color: #17663A; margin: 0 0 10px; }
.ap-slots.full { background: #FDECEA; color: #A93226; }
.ap h3 { font-size: 13px; margin: 16px 0 6px; color: #1F3A5F; }
table.ap-table { width: 100%; border-collapse: collapse; font-size: 12px; }
table.ap-table th { text-align: left; font-size: 10px; text-transform: uppercase; letter-spacing: 0.04em; color: var(--muted);
                    border-bottom: 2px solid var(--rule); padding: 5px 6px; }
table.ap-table td { padding: 6px; border-bottom: 1px solid var(--rule); vertical-align: top; }
table.ap-table th.num, table.ap-table td.num { text-align: right; white-space: nowrap; }
.ap-row.ap-take > td { background: #E8F6EE; }
.ap-row.ap-take > td:first-child { box-shadow: inset 4px 0 0 #2E9E5B; }
.ap-row.ap-bench > td { color: var(--muted); }
.ap-row.ap-held > td { background: #F1F1F4; color: var(--muted); }
.ap-row.ap-held button[data-take] { display: none; }
a.ap-link { text-decoration: none; color: var(--ink); }
a.ap-link:hover { text-decoration: underline; }
.lbl { display: inline-block; font-size: 10px; font-weight: 800; padding: 2px 7px; border-radius: 4px; color: #fff; }
.lbl.take { background: #2E9E5B; } .lbl.bench { background: #9AA0AA; } .lbl.held { background: #5C7A99; }
.ap-notes { font-size: 11px; color: var(--muted); max-width: 300px; }
.ap-notes .warn { color: #A93226; font-weight: 600; }
button.ap-btn { font: inherit; font-size: 11px; padding: 3px 8px; border-radius: 5px; border: 1px solid #1F3A5F;
                background: #fff; color: #1F3A5F; cursor: pointer; white-space: nowrap; }
button.ap-btn:hover { background: #1F3A5F; color: #fff; }
button.ap-btn.danger { border-color: #A93226; color: #A93226; }
.act { font-size: 11px; font-weight: 600; padding: 3px 7px; border-radius: 4px; display: inline-block; }
.act.exit { background: #FDECEA; color: #A93226; } .act.tp { background: #E8F6EE; color: #17663A; }
.act.trail { background: #FFF4D6; color: #8A6100; } .act.hold { background: #EEF1F5; color: #4A5A6A; }
.act.nodata { background: #F1F1F4; color: var(--muted); }
.pos-form { display: flex; flex-wrap: wrap; gap: 6px; align-items: end; margin-top: 8px; font-size: 11px; }
.pos-form label { display: flex; flex-direction: column; gap: 2px; color: var(--muted); }
.pos-form input { width: 86px; font: inherit; font-size: 12px; padding: 3px 5px; border: 1px solid var(--rule); border-radius: 4px; }
.pos-form input[name=t] { width: 70px; text-transform: uppercase; }
textarea.pos-io { width: 100%; height: 70px; font-family: monospace; font-size: 11px; margin-top: 6px; }
details.research { margin: 0 0 18px; border: 2px dashed var(--rule-strong); border-radius: 12px; padding: 0 14px; }
details.research > summary { cursor: pointer; padding: 12px 0; font-size: 15px; font-weight: 700; color: var(--ink); }
details.research > summary .s { font-size: 12px; font-weight: 400; color: var(--muted); }

/* Data-health line and warning banner */
.health { font-size: 11px; margin: 0 0 14px; color: var(--muted); }
.health .ok { color: var(--sig-pos); font-weight: 700; }
.health-banner { background: #FFF4D6; border: 1px solid #E0A800; border-left: 6px solid #E0A800; border-radius: 8px;
                 padding: 10px 14px; margin: 0 0 18px; font-size: 13px; color: #5C4400; }
.health-banner b { color: #8A6100; }
.health-banner ul { margin: 6px 0 0 18px; padding: 0; }

/* Signal-log status chips and scoreboard */
.st { display: inline-block; padding: 0 6px; border-radius: 3px; font-size: 10px; font-weight: 700; color: #fff; }
.st-open { background: #5C7A99; } .st-tp1 { background: #2E9E5B; } .st-tp2 { background: #17663A; } .st-stop { background: #C0392B; }
.st-pend { background: #9A8C5A; } .st-exp { background: #A0A0A8; }
.st-buy { background: #1E8E5A; } .st-ext { background: #C98A1B; }
.qmeta { font-size: 11px; margin: 0 0 6px; color: var(--muted); }
.qmeta b { color: var(--pc); }
.st { margin-left: 6px; vertical-align: 1px; }
.plan { display: block; font-size: 10px; font-weight: 400; color: var(--ink); margin-top: 2px; white-space: nowrap; }
.plan .k { color: var(--muted); }
.scoreboard { font-size: 11px; margin: 0 0 8px; padding: 6px 8px; border-radius: 6px;
              background: color-mix(in srgb, var(--pc) 14%, var(--surface)); line-height: 1.6; }
.scoreboard b { color: var(--pc); }
.pos-ret { color: var(--sig-pos); } .neg-ret { color: var(--sig-neg); }

/* At-a-glance dashboard */
.glance { display: grid; grid-template-columns: repeat(auto-fill, minmax(170px, 1fr)); gap: 10px; margin: 6px 0 22px; }
.glance a { display: block; text-decoration: none; color: inherit; background: var(--surface);
            border: 1px solid var(--rule); border-top: 4px solid var(--pc); border-radius: 6px; padding: 10px 12px; }
.glance a:hover { border-color: var(--pc); }
.glance .g-title { font-size: 12px; font-weight: 600; }
.glance .g-count { font-size: 24px; font-weight: 700; color: var(--pc); line-height: 1.1; margin-top: 4px; }
.glance .g-count.zero { color: var(--rule-strong); }
.glance .g-sub { font-size: 11px; color: var(--muted); }
.glance .g-top { font-size: 11px; margin-top: 6px; font-weight: 600; color: var(--ink); white-space: nowrap;
                 overflow: hidden; text-overflow: ellipsis; }
.glance a { background: color-mix(in srgb, var(--pc) 8%, var(--surface)); }

/* Strategy panels */
details.panel { background: var(--surface); border: 1px solid var(--rule); border-left: 5px solid var(--pc);
                border-radius: 6px; margin: 0 0 16px; }
details.panel > summary { cursor: pointer; list-style: none; padding: 12px 16px; display: flex; align-items: baseline;
                          gap: 12px; flex-wrap: wrap; background: color-mix(in srgb, var(--pc) 7%, transparent); }
details.panel > summary::-webkit-details-marker { display: none; }
details.panel > summary::before { content: "▸"; color: var(--pc); font-size: 12px; }
details.panel[open] > summary::before { content: "▾"; }
details.panel .p-title { font-size: 15px; font-weight: 700; color: var(--pc); }
details.panel .p-desc { font-size: 12px; color: var(--muted); flex: 1; min-width: 240px; }
details.panel .p-counts { font-size: 12px; font-family: "SF Mono", Menlo, Consolas, monospace; }
details.panel .p-counts b { color: var(--pc); }
details.panel .panel-body { padding: 4px 16px 16px; overflow-x: auto; }
details.panel h3.subsection:first-child { margin-top: 10px; }
details.history { margin-top: 14px; border-top: 1px dashed var(--rule); padding-top: 8px; }
details.history > summary { cursor: pointer; font-size: 12px; font-weight: 600; color: var(--pc); }
details.history[open] > summary { margin-bottom: 6px; }

h3.subsection {
  font-size: 12px; font-weight: 600; margin: 18px 0 8px;
  color: var(--ink); letter-spacing: 0.02em;
}
h3.subsection .count { font-weight: 400; color: var(--muted); }
.tag { display: inline-block; padding: 1px 6px; border-radius: 3px; font-size: 11px;
       border: 1px solid var(--rule); color: var(--muted); }
.tag.pos { color: var(--sig-pos); border-color: var(--sig-pos); }
.tag.neg { color: var(--sig-neg); border-color: var(--sig-neg); }
.tag.warn { color: var(--sig-warn); border-color: var(--sig-warn); }
.tag.hp { background: #C8961E; color: #fff; border-color: #C8961E; font-weight: 600; }
.nw { white-space: nowrap; }
.vt { display: inline-block; padding: 1px 6px; border-radius: 3px; font-size: 11px; font-weight: 600; white-space: nowrap; }
.vt-fair { background: #F6E3EA; color: #7A2843; border: 1px solid #C98AA0; }
.vt-gc { background: #E6EEF9; color: #1F4E8C; border: 1px solid #8FB0DA; }
.vt-both { background: #A33A5A; color: #fff; border: 1px solid #A33A5A; }
tr.hp td:first-child { box-shadow: inset 3px 0 0 #C8961E; }
.flags { display: block; font-size: 10px; color: var(--muted); margin-top: 2px; line-height: 1.3; }
.subindicator {
  padding: 10px 12px;
  background: var(--panel);
  border-radius: 4px;
  border-left: 3px solid var(--rule);
}
.subindicator.sub-strong { border-left-color: var(--sig-pos); }
.subindicator.sub-mid    { border-left-color: var(--sig-warn); }
.subindicator.sub-weak   { border-left-color: var(--sig-neg); }
.subindicator .name { color: var(--muted); font-size: 11px; }
.subindicator .val { margin-top: 4px; font-weight: 600; font-size: 15px; }
.subindicator .val.sub-strong { color: var(--sig-pos); }
.subindicator .val.sub-mid    { color: var(--sig-warn); }
.subindicator .val.sub-weak   { color: var(--sig-neg); }
.subindicator .interp {
  margin-top: 4px; font-size: 11px; color: var(--muted);
  font-style: italic; line-height: 1.35;
}
@media (max-width: 900px) {
  .subindicators { grid-template-columns: repeat(2, 1fr); }
}

/* Section headings */
h2.section {
  font-size: 12px; font-weight: 600; letter-spacing: 0.08em; text-transform: uppercase;
  color: var(--muted);
  margin: 32px 0 10px 0;
  padding-bottom: 6px;
  border-bottom: 1px solid var(--rule);
}

/* Table */
table.candidates {
  width: 100%; border-collapse: collapse; font-size: 13px;
}
table.candidates thead th {
  text-align: left; font-weight: 600; padding: 8px 10px;
  border-bottom: 1.5px solid var(--rule-strong);
  color: var(--muted); font-size: 11px; text-transform: uppercase; letter-spacing: 0.05em;
}
table.candidates thead th.num { text-align: right; }
table.candidates tbody td { padding: 10px; border-bottom: 1px solid var(--rule); }
table.candidates tbody tr:hover { background: rgba(42, 74, 107, 0.04); }
.ticker { font-weight: 600; }
.score { font-weight: 600; }
.score-hi { color: var(--sig-pos); }
.score-mid { color: var(--ink); }
.score-lo { color: var(--muted); }
.patterns { color: var(--muted); font-size: 12px; }
.pattern-tag {
  display: inline-block; margin-right: 4px; padding: 1px 6px;
  border: 1px solid var(--rule-strong); border-radius: 2px;
  font-size: 11px; color: var(--ink); background: var(--surface);
}
.piotroski-hi { color: var(--sig-pos); font-weight: 600; }
.piotroski-mid { color: var(--ink); }
.piotroski-lo { color: var(--sig-neg); }
.streak { color: var(--accent); font-weight: 600; }

/* Two-column secondary */
.secondary { display: grid; grid-template-columns: 1fr 1fr; gap: 32px; margin-top: 24px; }
.sector-list, .funnel-list { list-style: none; padding: 0; margin: 0; }
.sector-list li, .funnel-list li {
  display: flex; justify-content: space-between;
  padding: 8px 0; border-bottom: 1px solid var(--rule);
  font-size: 13px;
}
.sector-list li:last-child, .funnel-list li:last-child { border-bottom: none; }
.funnel-list .step-name { color: var(--muted); }
.funnel-list .step-count { font-weight: 500; }

/* Empty state */
.empty {
  padding: 32px 20px; text-align: center; color: var(--muted);
  background: var(--surface); border: 1px solid var(--rule);
}

/* Methodology */
.methodology { margin-top: 32px; }
details.method-block {
  margin: 6px 0;
  border: 1px solid var(--rule);
  background: var(--surface);
}
details.method-block > summary {
  cursor: pointer;
  padding: 10px 14px;
  font-size: 13px;
  font-weight: 500;
  color: var(--ink);
  list-style: none;
  position: relative;
}
details.method-block > summary::-webkit-details-marker { display: none; }
details.method-block > summary::before {
  content: "▸";
  display: inline-block;
  width: 14px;
  color: var(--muted);
  font-size: 10px;
  transition: transform 0.15s;
}
details.method-block[open] > summary::before { transform: rotate(90deg); }
details.method-block > summary:hover { color: var(--accent); }
.method-body {
  padding: 4px 14px 14px 28px;
  font-size: 12px;
  line-height: 1.6;
  color: var(--muted);
  border-top: 1px solid var(--rule);
}
.method-body p { margin: 8px 0; }
.method-body strong { color: var(--ink); font-weight: 600; }
.method-body ul { margin: 6px 0; padding-left: 18px; }
.method-body li { margin: 4px 0; }
.method-table {
  width: 100%; border-collapse: collapse;
  margin: 8px 0 12px 0; font-size: 12px;
}
.method-table th, .method-table td {
  padding: 5px 8px; text-align: left;
  border-bottom: 1px solid var(--rule);
}
.method-table th {
  font-weight: 600; color: var(--ink);
  border-bottom: 1.5px solid var(--rule-strong);
  text-transform: uppercase; font-size: 11px; letter-spacing: 0.04em;
}
.method-table td.num { color: var(--ink); }

/* Footer */
footer {
  margin-top: 48px; padding-top: 16px;
  border-top: 1px solid var(--rule);
  font-size: 11px; color: var(--muted);
  display: flex; justify-content: space-between;
}
"""


# ============================================================================
# HTML fragments
# ============================================================================

def _fmt(value, spec: str = "") -> str:
    if value is None or (isinstance(value, float) and (value != value)):
        return "—"
    if spec:
        try:
            return format(value, spec)
        except (ValueError, TypeError):
            return str(value)
    return str(value)


def _score_class(score: float) -> str:
    if score >= 70: return "score score-hi"
    if score >= 40: return "score score-mid"
    return "score score-lo"


def _piotroski_class(p) -> str:
    if p is None: return "dim"
    if p >= 7: return "piotroski-hi"
    if p >= 4: return "piotroski-mid"
    return "piotroski-lo"


def _sub_score_tier(value: float | None) -> str:
    """Return CSS tier class based on 0-10 sub-indicator score.
    Strong (≥7) = green, Mid (4-7) = amber, Weak (<4) = red."""
    if value is None:
        return "sub-mid"
    if value >= 7.0:
        return "sub-strong"
    if value >= 4.0:
        return "sub-mid"
    return "sub-weak"


# One-line, score-tier-aware interpretation for each breadth sub-indicator.
# Keyed on the exact label used in daily_scan.compute_market_breadth so the
# lookup is reliable; falls back to a generic message if the label is unknown.
_SUB_INTERPRETATIONS: dict[str, dict[str, str]] = {
    "% eligible above 200 SMA": {
        "sub-strong": "Broad uptrend — most stocks healthy above long-term trend.",
        "sub-mid":    "Mixed — about half the universe above long-term trend.",
        "sub-weak":   "Broad weakness — most stocks below long-term trend; corrective regime.",
    },
    "% eligible above 50 SMA": {
        "sub-strong": "Short-term momentum is broad — most stocks above 50-day.",
        "sub-mid":    "Mixed short-term participation.",
        "sub-weak":   "Broad short-term pullback — most stocks below 50-day.",
    },
    "New 52W highs vs lows": {
        "sub-strong": "Leadership strong: new 52-week highs (last 10 sessions) clearly outnumber new lows.",
        "sub-mid":    "Balanced highs and lows — no clear leadership tape.",
        "sub-weak":   "Weak tape — more new lows than highs; distribution.",
    },
    "SPY 14-day rate of change": {
        "sub-strong": "SPY posting solid 2-week gains — trend intact.",
        "sub-mid":    "SPY grinding sideways or small gain — no strong direction.",
        "sub-weak":   "SPY in recent decline — momentum has rolled over.",
    },
    "VIX (inverted)": {
        "sub-strong": "Low volatility — market calm (sometimes complacent).",
        "sub-mid":    "Normal volatility — some caution, nothing extreme.",
        "sub-weak":   "Elevated volatility — market stressed; wider stops, size down.",
    },
}


def _sub_interpretation(label: str, value: float | None) -> str:
    tier = _sub_score_tier(value)
    bucket = _SUB_INTERPRETATIONS.get(label)
    if not bucket:
        return ""
    return bucket.get(tier, "")


def _render_breadth_panel(breadth: dict) -> str:
    weekly = breadth["weekly_score"]
    monthly = breadth["monthly_score"]
    verdict = verdict_from_score(weekly)
    verdict_bg = verdict_color(verdict)

    sub_cells = []
    for sub in breadth["subindicators"]:
        tier = _sub_score_tier(sub["value"])
        interp = _sub_interpretation(sub["label"], sub["value"])
        sub_cells.append(
            f'<div class="subindicator {tier}">'
            f'<div class="name">{escape(sub["label"])}</div>'
            f'<div class="val mono {tier}">{_fmt(sub["value"], ".1f")}'
            f'<span class="dim" style="font-weight:400;font-size:11px;"> / 10</span></div>'
            f'<div class="interp">{escape(interp)}</div>'
            f'</div>'
        )
    subs_html = "".join(sub_cells)

    return f"""
<section class="breadth">
  <div class="breadth-metric">
    <div class="label">This Week</div>
    <div class="value mono">{_fmt(weekly, ".1f")}<span class="max"> / 10</span></div>
  </div>
  <div class="breadth-metric">
    <div class="label">This Month</div>
    <div class="value mono">{_fmt(monthly, ".1f")}<span class="max"> / 10</span></div>
  </div>
  <div class="breadth-verdict">
    <div class="label">Environment</div>
    <div style="margin-top:8px;">
      <span class="verdict-tag" style="background:{verdict_bg}">{escape(verdict)}</span>
    </div>
  </div>
</section>
<section class="breadth" style="border-top:none; padding-top:0; padding-bottom:16px;">
  <div style="grid-column: 1 / -1;">
    <div class="subindicators">
      {subs_html}
    </div>
  </div>
</section>
"""


def _rs_class(rs: float | None) -> str:
    if rs is None: return "dim"
    if rs >= 90: return "piotroski-hi"       # reuse green
    if rs >= 75: return "mono"
    return "dim"


def _render_sector_cell(sector: str, rank: int | None) -> str:
    if not sector:
        return '<span class="dim">—</span>'
    label = escape(sector)
    if rank is None:
        return f'<span class="dim">{label}</span>'
    rank_class = "streak" if rank <= 3 else ("mono" if rank <= 6 else "dim")
    return f'<span class="dim">{label}</span> <span class="{rank_class} mono">#{rank}</span>'


def _render_candidates_table(candidates: list[dict]) -> str:
    if not candidates:
        return '<div class="empty">No breakout signals passing all confluence gates today.</div>'

    rows = []
    for c in candidates:
        pattern_tags = "".join(
            f'<span class="pattern-tag">{escape(p)}</span>' for p in c["pattern_labels"]
        )
        streak_html = (
            f'<span class="streak">×{c["days_on_report"]}</span>'
            if c["days_on_report"] > 1
            else str(c["days_on_report"])
        )
        rr = (c["tp1"] - c["entry"]) / (c["entry"] - c["stop"]) if c["entry"] > c["stop"] else 0
        rs_val = c.get("rs_percentile")
        rs_display = f'P{rs_val:.0f}' if rs_val is not None else '—'
        sector_cell = _render_sector_cell(c.get("sector", ""), c.get("sector_rank"))

        rows.append(f"""
<tr>
  <td class="ticker">{_tk(c)}</td>
  <td class="{_score_class(c["score"])} num mono">{_fmt(c["score"], ".0f")}</td>
  <td class="patterns">{pattern_tags}</td>
  <td class="num mono">{_fmt(c["entry"], ".2f")}</td>
  <td class="num mono">{_fmt(c["stop"], ".2f")}</td>
  <td class="num mono">{_fmt(c["tp1"], ".2f")}</td>
  <td class="num mono">{_fmt(c["tp2"], ".2f")}</td>
  <td class="num mono">{_fmt(rr, ".1f")}R</td>
  <td>{_risk_badge(c.get("fake_flags"))}</td>
  <td class="num mono {_rs_class(rs_val)}">{rs_display}</td>
  <td class="num mono {_piotroski_class(c["piotroski"])}">{_fmt(c["piotroski"])}</td>
  <td class="num mono">{streak_html}</td>
  <td>{sector_cell}</td>
</tr>""")

    return f"""
<table class="candidates">
  <thead>
    <tr>
      <th>Ticker</th>
      <th class="num">Score</th>
      <th>Patterns</th>
      <th class="num">Entry</th>
      <th class="num">Stop</th>
      <th class="num">TP1</th>
      <th class="num">TP2</th>
      <th class="num">R:R</th>
      <th>Fakeout risk</th>
      <th class="num">RS</th>
      <th class="num">Piotroski</th>
      <th class="num">Streak</th>
      <th>Sector</th>
    </tr>
  </thead>
  <tbody>{"".join(rows)}</tbody>
</table>
"""


def _render_recent_quality_table(candidates: list[dict], today_str: str) -> str:
    """Render Recent Quality Breakouts. Each row is one ticker aggregated
    across the archive: peak score, pick date (when the peak fired), total
    appearance count. Entry/stop/TP levels are from the peak signal."""
    if not candidates:
        return ('<div class="empty">No quality breakouts recorded yet. '
                'This section fills in as the tool accumulates history.</div>')

    rows = []
    for c in candidates:
        pattern_tags = "".join(
            f'<span class="pattern-tag">{escape(p)}</span>'
            for p in c.get("peak_patterns", [])
        )
        entry = c.get("peak_entry")
        stop = c.get("peak_stop")
        tp1 = c.get("peak_tp1")
        tp2 = c.get("peak_tp2")
        rr = (
            (tp1 - entry) / (entry - stop)
            if entry and stop and entry > stop else 0
        )

        pick_date = c.get("best_score_date", "")
        date_cell = (
            f'<span class="streak">{escape(pick_date)}</span>'
            if pick_date == today_str
            else f'<span class="dim">{escape(pick_date)}</span>'
        )

        # Seen counter — accent if repeated
        seen = int(c.get("appearances", 1))
        seen_html = (
            f'<span class="streak">×{seen}</span>' if seen >= 3
            else (f'<span class="mono">×{seen}</span>' if seen >= 2
                  else f'<span class="dim mono">×{seen}</span>')
        )

        # Small volume indicator
        vol_mult = float(c.get("max_vol_mult", 0))
        vol_marker = ""
        if vol_mult >= 3.0:
            vol_marker = ' <span class="streak" title="Very high volume">▲▲</span>'
        elif vol_mult >= 2.0:
            vol_marker = ' <span class="dim" title="High volume">▲</span>'

        rows.append(f"""
<tr>
  <td class="mono">{date_cell}</td>
  <td class="ticker">{_tk(c)}</td>
  <td class="num mono">{seen_html}</td>
  <td class="{_score_class(c["best_score"])} num mono">{_fmt(c["best_score"], ".0f")}{vol_marker}</td>
  <td class="patterns">{pattern_tags}</td>
  <td class="num mono">{_fmt(entry, ".2f")}</td>
  <td class="num mono">{_fmt(stop, ".2f")}</td>
  <td class="num mono">{_fmt(tp1, ".2f")}</td>
  <td class="num mono">{_fmt(tp2, ".2f")}</td>
  <td class="num mono">{_fmt(rr, ".1f")}R</td>
  <td class="num mono {_piotroski_class(c.get("piotroski"))}">{_fmt(c.get("piotroski"))}</td>
  <td class="dim">{escape(c.get("sector", ""))}</td>
</tr>""")

    return f"""
<table class="candidates">
  <thead>
    <tr>
      <th>Pick Date</th>
      <th>Ticker</th>
      <th class="num">Seen</th>
      <th class="num">Best Score</th>
      <th>Patterns</th>
      <th class="num">Entry*</th>
      <th class="num">Stop*</th>
      <th class="num">TP1*</th>
      <th class="num">TP2*</th>
      <th class="num">R:R</th>
      <th class="num">Piotroski</th>
      <th>Sector</th>
    </tr>
  </thead>
  <tbody>{"".join(rows)}</tbody>
</table>
<p class="dim" style="font-size:11px;margin-top:6px;">
  * Entry / Stop / TP levels are from the pick date shown (the ticker's peak-scoring signal). Check current price before acting.
  Volume markers: <span class="dim">▲</span> = ≥ 2× avg, <span class="streak">▲▲</span> = ≥ 3× avg.
</p>
"""


def _render_watchlist_table(candidates: list[dict]) -> str:
    """Today's swing-ready watchlist — passed all quality gates, no pattern fired yet.
    Shows pending trigger / stop / TP levels so you can set alerts."""
    if not candidates:
        return ('<div class="empty">No swing-ready watchlist entries today. '
                'All quality-passing tickers either triggered a breakout or are too extended to stalk.</div>')

    rows = []
    for c in candidates:
        rs_val = c.get("rs_percentile")
        rs_display = f'P{rs_val:.0f}' if rs_val is not None else '—'
        sector_cell = _render_sector_cell(c.get("sector", ""), c.get("sector_rank"))
        mom_passes = c.get("momentum_passes", 0)
        mom_display = f'{mom_passes}/4'

        acc_days = c.get("accumulation_days", 0)
        acc_class = "piotroski-hi" if acc_days >= 7 else ("piotroski-mid" if acc_days >= 4 else "dim")

        pct_to = c.get("pct_to_trigger")
        pct_display = f'{pct_to:+.1f}%' if pct_to is not None else '—'
        # Color: close to trigger (<3%) is interesting
        pct_class = "streak" if pct_to is not None and pct_to <= 3 else "mono"

        range_pos = c.get("range_52w_position")
        range_display = f'{range_pos*100:.0f}%' if range_pos is not None else '—'

        rows.append(f"""
<tr>
  <td class="ticker">{_tk(c)}</td>
  <td class="{_score_class(c["watchlist_score"])} num mono">{_fmt(c["watchlist_score"], ".0f")}</td>
  <td class="num mono {_rs_class(rs_val)}">{rs_display}</td>
  <td class="num mono">{mom_display}</td>
  <td class="num mono {acc_class}">{acc_days}</td>
  <td class="num mono">{range_display}</td>
  <td class="num mono">{_fmt(c.get("current"), ".2f")}</td>
  <td class="num mono">{_fmt(c.get("trigger"), ".2f")}</td>
  <td class="num {pct_class}">{pct_display}</td>
  <td class="num mono">{_fmt(c.get("stop_pending"), ".2f")}</td>
  <td class="num mono">{_fmt(c.get("tp1_pending"), ".2f")}</td>
  <td class="num mono {_piotroski_class(c.get("piotroski"))}">{_fmt(c.get("piotroski"))}</td>
  <td>{sector_cell}</td>
</tr>""")

    return f"""
<table class="candidates">
  <thead>
    <tr>
      <th>Ticker</th>
      <th class="num">Score</th>
      <th class="num">RS</th>
      <th class="num">Mom</th>
      <th class="num">AccDays</th>
      <th class="num">52W%</th>
      <th class="num">Current</th>
      <th class="num">Trigger</th>
      <th class="num">% to Go</th>
      <th class="num">Stop†</th>
      <th class="num">TP1†</th>
      <th class="num">Piotroski</th>
      <th>Sector</th>
    </tr>
  </thead>
  <tbody>{"".join(rows)}</tbody>
</table>
<p class="dim" style="font-size:11px;margin-top:6px;">
  † Stop / TP are pending — they only become active once price breaks the Trigger level. Set an alert at the Trigger.
  Mom = momentum confluence passes (RSI 50-75, ADX ≥ 20, Weekly MACD +, 52W pos ≥ 60%). AccDays = IBD-style accumulation days in last 25 sessions (close in upper 25% of day's range with above-average volume).
</p>
"""


def _render_recent_quality_watchlist_table(candidates: list[dict], today_str: str) -> str:
    """Historical quality watchlist — aggregated across the 7-day rolling archive,
    deduped per ticker (peak score wins), composite-ranked for stickiness."""
    if not candidates:
        return ('<div class="empty">No high-quality watchlist entries recorded yet. '
                'This section fills in as the tool accumulates history.</div>')

    rows = []
    for c in candidates:
        pick_date = c.get("best_score_date", "")
        date_cell = (
            f'<span class="streak">{escape(pick_date)}</span>'
            if pick_date == today_str
            else f'<span class="dim">{escape(pick_date)}</span>'
        )
        seen = int(c.get("appearances", 1))
        seen_html = (
            f'<span class="streak">×{seen}</span>' if seen >= 3
            else (f'<span class="mono">×{seen}</span>' if seen >= 2
                  else f'<span class="dim mono">×{seen}</span>')
        )
        rs_val = c.get("peak_rs_percentile")
        rs_display = f'P{rs_val:.0f}' if rs_val is not None else '—'
        sector_cell = _render_sector_cell(c.get("sector", ""), c.get("sector_rank"))
        mom_passes = c.get("peak_momentum_passes", 0)
        acc_days = c.get("peak_accumulation_days", 0)

        rows.append(f"""
<tr>
  <td class="mono">{date_cell}</td>
  <td class="ticker">{_tk(c)}</td>
  <td class="num mono">{seen_html}</td>
  <td class="{_score_class(c["best_score"])} num mono">{_fmt(c["best_score"], ".0f")}</td>
  <td class="num mono {_rs_class(rs_val)}">{rs_display}</td>
  <td class="num mono">{mom_passes}/4</td>
  <td class="num mono">{acc_days}</td>
  <td class="num mono">{_fmt(c.get("peak_current"), ".2f")}</td>
  <td class="num mono">{_fmt(c.get("peak_trigger"), ".2f")}</td>
  <td class="num mono">{_fmt(c.get("peak_stop_pending"), ".2f")}</td>
  <td class="num mono">{_fmt(c.get("peak_tp1_pending"), ".2f")}</td>
  <td class="num mono {_piotroski_class(c.get("piotroski"))}">{_fmt(c.get("piotroski"))}</td>
  <td>{sector_cell}</td>
</tr>""")

    return f"""
<table class="candidates">
  <thead>
    <tr>
      <th>Pick Date</th>
      <th>Ticker</th>
      <th class="num">Seen</th>
      <th class="num">Best Score</th>
      <th class="num">RS</th>
      <th class="num">Mom</th>
      <th class="num">AccDays</th>
      <th class="num">Current*</th>
      <th class="num">Trigger*</th>
      <th class="num">Stop*†</th>
      <th class="num">TP1*†</th>
      <th class="num">Piotroski</th>
      <th>Sector</th>
    </tr>
  </thead>
  <tbody>{"".join(rows)}</tbody>
</table>
<p class="dim" style="font-size:11px;margin-top:6px;">
  * Levels from the pick date (ticker's peak-scoring day). Check current price before setting alerts.
  † Pending levels — active only if price breaks the Trigger.
</p>
"""


def _render_supertrend_table(candidates: list[dict]) -> str:
    """Today's Supertrend-long candidates. Each row is a trend-following entry
    opportunity with a built-in trailing stop (the Supertrend line)."""
    if not candidates:
        return ('<div class="empty">No Supertrend-long candidates passed the elite filter today. '
                'Check Recent Quality Supertrend for recent high-quality flips.</div>')

    rows = []
    for c in candidates:
        rs_val = c.get("rs_percentile")
        rs_display = f'P{rs_val:.0f}' if rs_val is not None else '—'
        sector_cell = _render_sector_cell(c.get("sector", ""), c.get("sector_rank"))
        mom_passes = c.get("momentum_passes", 0)
        acc_days = c.get("accumulation_days", 0)
        acc_class = "piotroski-hi" if acc_days >= 7 else ("piotroski-mid" if acc_days >= 4 else "dim")

        flip_age = c.get("days_since_flip", 0)
        # Fresh flips get accent highlight
        if flip_age <= 1:
            flip_display = f'<span class="streak">{flip_age}d</span>'
        elif flip_age <= 7:
            flip_display = f'<span class="mono">{flip_age}d</span>'
        else:
            flip_display = f'<span class="dim mono">{flip_age}d</span>'

        stop_dist = c.get("stop_distance_pct")
        stop_dist_display = f'{stop_dist:+.1f}%' if stop_dist is not None else '—'

        rows.append(f"""
<tr>
  <td class="ticker">{_tk(c)}</td>
  <td class="{_score_class(c["supertrend_score"])} num mono">{_fmt(c["supertrend_score"], ".0f")}</td>
  <td class="num">{flip_display}<br><span class="dim mono" style="font-size:11px">{escape(c.get("flip_date") or "")}</span></td>
  <td class="num mono {_rs_class(rs_val)}">{rs_display}</td>
  <td class="num mono">{mom_passes}/4</td>
  <td class="num mono {acc_class}">{acc_days}</td>
  <td class="num mono">{_fmt(c.get("close"), ".2f")}</td>
  <td class="num mono">{_fmt(c.get("supertrend_level"), ".2f")}</td>
  <td class="num mono">{stop_dist_display}</td>
  <td class="num mono {_piotroski_class(c.get("piotroski"))}">{_fmt(c.get("piotroski"))}</td>
  <td>{sector_cell}</td>
</tr>""")

    return f"""
<table class="candidates">
  <thead>
    <tr>
      <th>Ticker</th>
      <th class="num">Score</th>
      <th class="num">Flip Age</th>
      <th class="num">RS</th>
      <th class="num">Mom</th>
      <th class="num">AccDays</th>
      <th class="num">Current</th>
      <th class="num">ST Stop</th>
      <th class="num">% Above Stop</th>
      <th class="num">Piotroski</th>
      <th>Sector</th>
    </tr>
  </thead>
  <tbody>{"".join(rows)}</tbody>
</table>
<p class="dim" style="font-size:11px;margin-top:6px;">
  Supertrend (ATR 10, mult 2.5) matches TradingView free tier and your Positional Trading Tool. The ST Stop line trails upward as the trend continues — exit when price closes below it. Flip Age in days since the long signal fired; fresher flips (≤ 3 days) are typically the best risk/reward entries.
</p>
"""


def _render_recent_quality_supertrend_table(candidates: list[dict], today_str: str) -> str:
    """Historical quality Supertrend-long entries aggregated across the 7-day rolling archive."""
    if not candidates:
        return ('<div class="empty">No high-quality Supertrend entries recorded yet. '
                'This section fills in as the tool accumulates history.</div>')

    rows = []
    for c in candidates:
        pick_date = c.get("best_score_date", "")
        date_cell = (
            f'<span class="streak">{escape(pick_date)}</span>'
            if pick_date == today_str
            else f'<span class="dim">{escape(pick_date)}</span>'
        )
        seen = int(c.get("appearances", 1))
        seen_html = (
            f'<span class="streak">×{seen}</span>' if seen >= 3
            else (f'<span class="mono">×{seen}</span>' if seen >= 2
                  else f'<span class="dim mono">×{seen}</span>')
        )
        rs_val = c.get("peak_rs_percentile")
        rs_display = f'P{rs_val:.0f}' if rs_val is not None else '—'
        sector_cell = _render_sector_cell(c.get("sector", ""), c.get("sector_rank"))
        mom_passes = c.get("peak_momentum_passes", 0)
        acc_days = c.get("peak_accumulation_days", 0)
        flip_age = c.get("flip_age_now", c.get("peak_days_since_flip", 0))
        flip_cell = f'{escape(c.get("flip_date") or "—")}<br><span class="dim">{flip_age}d ago</span>'

        rows.append(f"""
<tr>
  <td class="mono">{date_cell}</td>
  <td class="ticker">{_tk(c)}</td>
  <td class="num mono">{seen_html}</td>
  <td class="{_score_class(c["best_score"])} num mono">{_fmt(c["best_score"], ".0f")}</td>
  <td class="num mono">{flip_cell}</td>
  <td class="num mono {_rs_class(rs_val)}">{rs_display}</td>
  <td class="num mono">{mom_passes}/4</td>
  <td class="num mono">{acc_days}</td>
  <td class="num mono">{_fmt(c.get("peak_close"), ".2f")}</td>
  <td class="num mono">{_fmt(c.get("peak_supertrend_level"), ".2f")}</td>
  <td class="num mono {_piotroski_class(c.get("piotroski"))}">{_fmt(c.get("piotroski"))}</td>
  <td>{sector_cell}</td>
</tr>""")

    return f"""
<table class="candidates">
  <thead>
    <tr>
      <th>Pick Date</th>
      <th>Ticker</th>
      <th class="num">Seen</th>
      <th class="num">Best Score</th>
      <th class="num">Flipped (age today)</th>
      <th class="num">RS</th>
      <th class="num">Mom</th>
      <th class="num">AccDays</th>
      <th class="num">Current*</th>
      <th class="num">ST Stop*</th>
      <th class="num">Piotroski</th>
      <th>Sector</th>
    </tr>
  </thead>
  <tbody>{"".join(rows)}</tbody>
</table>
<p class="dim" style="font-size:11px;margin-top:6px;">
  * Values from the pick date (ticker's peak-scoring day). Re-check today's chart before acting — the Supertrend trailing stop will have moved since.
</p>
"""


def _render_recovery_table(candidates: list[dict]) -> str:
    """Today's recovery candidates — 20 EMA crossed above 200 EMA from below,
    still within 10% distance (not yet extended), 20 EMA rising."""
    if not candidates:
        return ('<div class="empty">No stocks currently meeting the recovery criteria. '
                'Either no recent 20/200 EMA crossovers, or all recent crossers already moved too far above the 200 EMA.</div>')

    rows = []
    for c in candidates:
        rs_val = c.get("rs_percentile")
        rs_display = f'P{rs_val:.0f}' if rs_val is not None else '—'
        sector_cell = _render_sector_cell(c.get("sector", ""), c.get("sector_rank"))
        mom_passes = c.get("momentum_passes", 0)
        acc_days = c.get("accumulation_days", 0)
        acc_class = "piotroski-hi" if acc_days >= 7 else ("piotroski-mid" if acc_days >= 4 else "dim")

        days_since = c.get("days_since_cross", 999)
        if days_since <= 5:
            cross_display = f'<span class="streak">{days_since}d ago</span>'
        elif days_since <= 15:
            cross_display = f'<span class="mono">{days_since}d ago</span>'
        else:
            cross_display = f'<span class="dim mono">{days_since}d ago</span>'

        dist = c.get("distance_pct", 0)
        if dist <= 3:
            dist_display = f'<span class="streak">{dist:+.1f}%</span>'
        elif dist <= 7:
            dist_display = f'<span class="mono">{dist:+.1f}%</span>'
        else:
            dist_display = f'<span class="dim mono">{dist:+.1f}%</span>'

        rows.append(f"""
<tr>
  <td class="ticker">{_tk(c)}</td>
  <td class="{_score_class(c["recovery_score"])} num mono">{_fmt(c["recovery_score"], ".0f")}</td>
  <td class="num">{cross_display}</td>
  <td class="num">{dist_display}</td>
  <td class="num mono {_rs_class(rs_val)}">{rs_display}</td>
  <td class="num mono">{mom_passes}/4</td>
  <td class="num mono {acc_class}">{acc_days}</td>
  <td class="num mono">{_fmt(c.get("close"), ".2f")}</td>
  <td class="num mono">{_fmt(c.get("short_ema"), ".2f")}</td>
  <td class="num mono">{_fmt(c.get("long_ema"), ".2f")}</td>
  <td class="num mono {_piotroski_class(c.get("piotroski"))}">{_fmt(c.get("piotroski"))}</td>
  <td>{sector_cell}</td>
</tr>""")

    return f"""
<table class="candidates">
  <thead>
    <tr>
      <th>Ticker</th>
      <th class="num">Score</th>
      <th class="num">Cross Age</th>
      <th class="num">EMA Gap</th>
      <th class="num">RS</th>
      <th class="num">Mom</th>
      <th class="num">AccDays</th>
      <th class="num">Current</th>
      <th class="num">20 EMA</th>
      <th class="num">200 EMA</th>
      <th class="num">Piotroski</th>
      <th>Sector</th>
    </tr>
  </thead>
  <tbody>{"".join(rows)}</tbody>
</table>
<p class="dim" style="font-size:11px;margin-top:6px;">
  "Coming out of correction" — 20 EMA just crossed above 200 EMA from below. Looser gates than other sections (RS ≥ 60, sector top 7) because recovery stocks had recent weakness and RS is still rebuilding. Prefer rows with Cross Age ≤ 10 days and EMA Gap ≤ 5% — the stock is still close to the inflection, not yet extended.
</p>
"""


def _render_recent_quality_recovery_table(candidates: list[dict], today_str: str) -> str:
    """Historical quality recovery entries aggregated across the 7-day rolling archive."""
    if not candidates:
        return ('<div class="empty">No high-quality recovery entries recorded yet. '
                'This section fills in as the tool accumulates history.</div>')

    rows = []
    for c in candidates:
        pick_date = c.get("best_score_date", "")
        date_cell = (
            f'<span class="streak">{escape(pick_date)}</span>'
            if pick_date == today_str
            else f'<span class="dim">{escape(pick_date)}</span>'
        )
        seen = int(c.get("appearances", 1))
        seen_html = (
            f'<span class="streak">×{seen}</span>' if seen >= 3
            else (f'<span class="mono">×{seen}</span>' if seen >= 2
                  else f'<span class="dim mono">×{seen}</span>')
        )
        rs_val = c.get("peak_rs_percentile")
        rs_display = f'P{rs_val:.0f}' if rs_val is not None else '—'
        sector_cell = _render_sector_cell(c.get("sector", ""), c.get("sector_rank"))
        mom_passes = c.get("peak_momentum_passes", 0)
        acc_days = c.get("peak_accumulation_days", 0)
        cross_age = c.get("peak_days_since_cross", 0)
        dist = c.get("peak_distance_pct", 0)

        rows.append(f"""
<tr>
  <td class="mono">{date_cell}</td>
  <td class="ticker">{_tk(c)}</td>
  <td class="num mono">{seen_html}</td>
  <td class="{_score_class(c["best_score"])} num mono">{_fmt(c["best_score"], ".0f")}</td>
  <td class="num mono">{cross_age}d</td>
  <td class="num mono">{dist:+.1f}%</td>
  <td class="num mono {_rs_class(rs_val)}">{rs_display}</td>
  <td class="num mono">{mom_passes}/4</td>
  <td class="num mono">{acc_days}</td>
  <td class="num mono">{_fmt(c.get("peak_close"), ".2f")}</td>
  <td class="num mono">{_fmt(c.get("peak_short_ema"), ".2f")}</td>
  <td class="num mono {_piotroski_class(c.get("piotroski"))}">{_fmt(c.get("piotroski"))}</td>
  <td>{sector_cell}</td>
</tr>""")

    return f"""
<table class="candidates">
  <thead>
    <tr>
      <th>Pick Date</th>
      <th>Ticker</th>
      <th class="num">Seen</th>
      <th class="num">Best Score</th>
      <th class="num">Cross Age*</th>
      <th class="num">EMA Gap*</th>
      <th class="num">RS</th>
      <th class="num">Mom</th>
      <th class="num">AccDays</th>
      <th class="num">Current*</th>
      <th class="num">20 EMA*</th>
      <th class="num">Piotroski</th>
      <th>Sector</th>
    </tr>
  </thead>
  <tbody>{"".join(rows)}</tbody>
</table>
<p class="dim" style="font-size:11px;margin-top:6px;">
  * Values from the pick date (ticker's peak-scoring day). Re-check today's chart — the 20 EMA will have moved since.
</p>
"""


def _empty(msg: str) -> str:
    return f'<div class="empty">{escape(msg)}</div>'


def _rs_cell(rs_val) -> str:
    disp = f"P{rs_val:.0f}" if rs_val is not None else "—"
    return f'<td class="num mono {_rs_class(rs_val)}">{disp}</td>'


def _yes(flag: bool, label: str) -> str:
    return f'<span class="tag pos">{escape(label)}</span>' if flag else '<span class="dim">—</span>'


def _money(v: float | None) -> str:
    if v is None:
        return "—"
    for div, suf in ((1e12, "T"), (1e9, "B"), (1e6, "M"), (1e3, "K")):
        if abs(v) >= div:
            return f"${v / div:.1f}{suf}"
    return f"${v:.0f}"


def _shares(v: float | None) -> str:
    if v is None:
        return "—"
    return f"{v / 1e6:.1f}M" if v >= 1e6 else f"{v / 1e3:.0f}K"


def _liq_html(c: dict) -> str:
    """Liquidity levels: tier, avg shares/day, avg $/day, 1% of ADV (size ceiling)."""
    lq = c.get("liquidity")
    if not lq:
        return ""
    cls = {"Very high": "t-vh", "High": "t-h", "Adequate": "t-a"}.get(lq["tier"], "")
    tip = (f"Liquidity {lq['tier']}: avg {_shares(lq['avg_vol'])} shares/day, "
           f"{_money(lq['avg_dollar_vol'])}/day. Keeping a position under 1% of ADV "
           f"({_money(lq['one_pct_adv'])}) avoids moving the price.")
    return (f'<span class="liq {cls}" title="{escape(tip)}"><b>{escape(lq["tier"])}</b> · '
            f'{_shares(lq["avg_vol"])} sh · {_money(lq["avg_dollar_vol"])}/d · 1% ADV {_money(lq["one_pct_adv"])}</span>')


def _cf_badge(c: dict, compact: bool = False) -> str:
    """Badge for tickers appearing in 2+ sections today (row background via CSS :has)."""
    secs = c.get("confluence") or []
    if len(secs) < 2:
        return ""
    cls = "cf3" if len(secs) >= 3 else "cf2"
    label = f"×{len(secs)}" if compact else f"×{len(secs)} sections"
    return f'<span class="cf {cls}" title="In {len(secs)} sections today: {escape(", ".join(secs))}">{label}</span>'


def _tk(c: dict, compact: bool = False) -> str:
    if compact:
        lq = c.get("liquidity") or {}
        dot = {"Very high": "t-vh", "High": "t-h", "Adequate": "t-a"}.get(lq.get("tier"), "")
        dot_html = (f'<span class="ldot {dot}" title="Liquidity {escape(lq.get("tier", ""))}: '
                    f'{_money(lq.get("avg_dollar_vol"))}/day, 1% ADV {_money(lq.get("one_pct_adv"))}"></span>') if lq else ""
        return f'{dot_html}{escape(c["ticker"])}{_cf_badge(c, compact=True)}{_trade_chip(c)}{_live_chip(c)}'
    return f'{escape(c["ticker"])}{_cf_badge(c)}{_trade_chip(c)}{_live_chip(c)}{_plan_line(c)}{_liq_html(c)}'


_SETUP_LABELS = {"support": "Near support", "resistance": "Near resistance", "retest": "Break & retest", "holding": "Holding above BO",
                 "reversal": "Reversal", "mtf_rsi": "MTF RSI", "positional": "Positional",
                 "early_reversal": "Early reversal", "fair_value": "Fair value", "golden_cross_50": "Golden cross 50/200",
                 "base_support": "Base at support", "vcp": "VCP forming"}


def _render_setup_history_table(rows: list[dict], today_str: str) -> str:
    """7-day quality list for setup types stored in setups_archive.json."""
    if not rows:
        return _empty("No names have reached the quality bar in this section over the past 7 days yet. "
                      "This list fills in as daily runs accumulate.")
    body = []
    for c in rows:
        tr_cls, star = _hp_attrs(c)
        pick = c.get("best_score_date", "")
        date_cell = (f'<span class="streak">{escape(pick)}</span>' if pick == today_str
                     else f'<span class="dim">{escape(pick)}</span>')
        seen = int(c.get("appearances", 1))
        body.append(f"""
<tr{tr_cls}>
  <td class="mono">{date_cell}</td>
  <td><span class="tag">{escape(_SETUP_LABELS.get(c["setup"], c["setup"]))}</span></td>
  <td class="ticker">{_tk(c)}{star}</td>
  <td class="num mono">{'<span class="streak">' if seen >= 3 else ''}×{seen}{'</span>' if seen >= 3 else ''}</td>
  <td class="{_score_class(c["best_score"])} num mono">{_fmt(c["best_score"], ".0f")}</td>
  <td class="num mono">{_fmt(c.get("close"), ".2f")}</td>
  <td class="num mono">{_fmt(c.get("level"), ".2f")}</td>
  <td class="num mono">{_fmt(c.get("stop"), ".2f")}</td>
  <td class="num mono">{_fmt(c.get("target"), ".2f")}</td>
  <td>{_render_sector_cell(c.get("sector", ""), c.get("sector_rank"))}</td>
</tr>""")
    return f"""
<table class="candidates">
  <thead><tr>
    <th>Pick date</th><th>Setup</th><th>Ticker</th><th class="num">Seen</th><th class="num">Best score</th>
    <th class="num">Close*</th><th class="num">Level / entry*</th><th class="num">Stop*</th>
    <th class="num">Target*</th><th>Sector</th>
  </tr></thead>
  <tbody>{"".join(body)}</tbody>
</table>
<p class="dim" style="font-size:11px;margin-top:6px;">* From the ticker's best-scoring day this week. Re-check today's chart before acting.
Liquidity shown is today's.</p>
"""


def _pct(v: float | None, digits: int = 0) -> str:
    return "—" if v is None else f"{v * 100:.{digits}f}%"


def _render_positional_table(rows: list[dict]) -> str:
    if not rows:
        return _empty("No financially strong, fairly valued, non-extended names today "
                      "(or fundamentals are still being cached; this fills in over the first few runs).")
    body = []
    for c in rows:
        val_cls = "pos" if c["valuation_label"] == "Undervalued" else ""
        peg = "—" if c.get("peg_used") is None else f'{c["peg_used"]:.2f}'
        de = "—" if c.get("debt_to_equity") is None else f'{c["debt_to_equity"] / 100:.2f}×'
        body.append(f"""
<tr>
  <td class="ticker">{_tk(c)}</td>
  <td class="{_score_class(c["score"])} num mono">{_fmt(c["score"], ".0f")}</td>
  <td><span class="tag {val_cls}">{escape(c["valuation_label"])}</span></td>
  <td class="num mono">{_fmt(c.get("forward_pe"), ".1f")}</td>
  <td class="num mono">{peg}</td>
  <td class="num mono">{_pct(c.get("fcf_yield"), 1)}</td>
  <td class="num mono">{_pct(c.get("roe"))}</td>
  <td class="num mono">{_pct(c.get("profit_margin"))}</td>
  <td class="num mono">{_pct(c.get("revenue_growth"))}</td>
  <td class="num mono">{de}</td>
  <td class="num mono">{_money(c.get("market_cap"))}</td>
  <td class="num mono">+{c["pct_above_200"]:.1f}%</td>
  <td class="num mono">{c["rsi"]:.0f}</td>
  <td class="num mono">{_fmt(c["close"], ".2f")}</td>
  <td class="num mono">{_fmt(c["sma50"], ".2f")}</td>
  <td class="num mono">{_fmt(c["stop"], ".2f")}</td>
  <td class="num mono">{_fmt(c["target"], ".2f")}</td>
  <td>{_render_sector_cell(c.get("sector", ""), c.get("sector_rank"))}</td>
</tr>""")
    return f"""
<table class="candidates">
  <thead><tr>
    <th>Ticker</th><th class="num">Score</th><th>Valuation</th><th class="num">Fwd P/E</th><th class="num">PEG</th>
    <th class="num">FCF yield</th><th class="num">ROE</th><th class="num">Net margin</th><th class="num">Rev growth</th>
    <th class="num">Debt/Eq</th><th class="num">Mkt cap</th><th class="num">vs 200 SMA</th><th class="num">RSI</th>
    <th class="num">Current</th><th class="num">Add zone (50 SMA)</th><th class="num">Stop</th>
    <th class="num">Target</th><th>Sector</th>
  </tr></thead>
  <tbody>{"".join(body)}</tbody>
</table>
<p class="dim" style="font-size:11px;margin-top:6px;">
  Positional ideas (weeks to months): profitable, cash-generative, moderately levered companies at PEG ≤ 2 (or forward P/E ≤ 30
  when PEG is unavailable), in a long-term uptrend but not stretched: ≤ 15% above the 200 SMA, ≤ 8% above the 50 SMA, RSI ≤ 65.
  Add zone = the 50 SMA, where pullbacks often find buyers. Stop = 3% under the 200 SMA. Target = 52-week high (or +20%).
  Fundamentals come from Yahoo Finance (refreshed weekly) and can be stale or wrong: verify in the company's filings before
  committing capital.
</p>
"""


def _risk_badge(flags: list[str] | None) -> str:
    """Fake-breakout risk: 0 flags = Clean, 1 = Caution, 2+ = High risk."""
    flags = flags or []
    if not flags:
        return '<span class="tag pos">Clean</span>'
    cls, label = ("warn", "Caution") if len(flags) == 1 else ("neg", "High risk")
    return (f'<span class="tag {cls}" title="{escape("; ".join(flags))}">{label}</span>'
            f'<span class="flags">{escape(" · ".join(flags))}</span>')


def _hp_attrs(row: dict) -> tuple[str, str]:
    """(tr class attribute, star badge) for high-probability rows."""
    if row.get("high_probability"):
        return ' class="hp"', ' <span class="tag hp">★ High prob</span>'
    return "", ""


def _render_support_table(rows: list[dict]) -> str:
    if not rows:
        return _empty("No quality stocks within 3% of a tested support level today.")
    body = []
    for c in rows:
        tr_cls, star = _hp_attrs(c)
        body.append(f"""
<tr{tr_cls}>
  <td class="ticker">{_tk(c)}{star}</td>
  <td class="{_score_class(c["score"])} num mono">{_fmt(c["score"], ".0f")}</td>
  <td class="num mono">{_fmt(c["close"], ".2f")}</td>
  <td class="num mono">{_fmt(c["level"], ".2f")}</td>
  <td class="num mono">{c["distance_pct"]:.1f}%</td>
  <td class="num mono">×{c["touches"]}</td>
  <td class="num">{_yes(c.get("sma50_confluence"), "50 SMA")}</td>
  <td class="num">{_yes(c.get("dry_up"), "Dry-up")}</td>
  {_rs_cell(c.get("rs_percentile"))}
  <td class="num mono">{_fmt(c.get("stop"), ".2f")}</td>
  <td class="num mono">{_fmt(c.get("target"), ".2f")}</td>
  <td>{_render_sector_cell(c.get("sector", ""), c.get("sector_rank"))}</td>
</tr>""")
    return f"""
<table class="candidates">
  <thead><tr>
    <th>Ticker</th><th class="num">Score</th><th class="num">Current</th><th class="num">Support</th>
    <th class="num">Above by</th><th class="num">Touches</th><th class="num">Confluence</th>
    <th class="num">Volume</th><th class="num">RS</th><th class="num">Stop</th>
    <th class="num">Target (resistance)</th><th>Sector</th>
  </tr></thead>
  <tbody>{"".join(body)}</tbody>
</table>
<p class="dim" style="font-size:11px;margin-top:6px;">
  Buy-the-dip candidates: price is resting just above a horizontal level tested ≥ 2 times, inside a rising 200 SMA uptrend.
  Wait for a bounce candle off the level before entering. Stop = 3% below support; target = next resistance.
  Dry-up = last 5 sessions' volume &lt; 80% of the prior 20 (sellers exhausting).
  <span class="tag hp">★ High prob</span> = this support is an old resistance the stock just broke out of (see Recent Breakouts &amp; Retests).
</p>
"""


def _render_resistance_table(rows: list[dict]) -> str:
    if not rows:
        return _empty("No quality stocks within 3% below a tested resistance level today.")
    body = []
    for c in rows:
        acc = c.get("accumulation_days", 0)
        acc_class = "piotroski-hi" if acc >= 7 else ("piotroski-mid" if acc >= 4 else "dim")
        body.append(f"""
<tr>
  <td class="ticker">{_tk(c)}</td>
  <td class="{_score_class(c["score"])} num mono">{_fmt(c["score"], ".0f")}</td>
  <td class="num mono">{_fmt(c["close"], ".2f")}</td>
  <td class="num mono">{_fmt(c["level"], ".2f")}</td>
  <td class="num mono">{c["distance_pct"]:.1f}%</td>
  <td class="num mono">×{c["touches"]}</td>
  <td class="num">{_yes(c.get("dry_up"), "Tightening")}</td>
  {_rs_cell(c.get("rs_percentile"))}
  <td class="num mono">{c.get("momentum_passes", 0)}/4</td>
  <td class="num mono {acc_class}">{acc}</td>
  <td class="num mono">{_fmt(c.get("support_below"), ".2f")}</td>
  <td>{_render_sector_cell(c.get("sector", ""), c.get("sector_rank"))}</td>
</tr>""")
    return f"""
<table class="candidates">
  <thead><tr>
    <th>Ticker</th><th class="num">Score</th><th class="num">Current</th><th class="num">Resistance</th>
    <th class="num">Below by</th><th class="num">Touches</th><th class="num">Volume</th>
    <th class="num">RS</th><th class="num">Mom</th><th class="num">AccDays</th>
    <th class="num">Support below</th><th>Sector</th>
  </tr></thead>
  <tbody>{"".join(body)}</tbody>
</table>
<p class="dim" style="font-size:11px;margin-top:6px;">
  Breakout candidates pressing a ceiling tested ≥ 2 times. Set an alert at the Resistance level and only act on a close above it
  with volume ≥ 1.5× average. Tightening = volume contracting under the level (supply drying up, VCP-like).
</p>
"""


def _render_retest_table(rows: list[dict]) -> str:
    if not rows:
        return _empty("No recent breakouts are currently retesting their breakout level.")
    body = []
    for c in rows:
        bounce = '<span class="tag pos">Bounce today</span>' if c.get("bounce_today") else '<span class="dim">Testing</span>'
        tr_cls, star = _hp_attrs(c)
        body.append(f"""
<tr{tr_cls}>
  <td class="ticker">{_tk(c)}{star}</td>
  <td class="{_score_class(c["score"])} num mono">{_fmt(c["score"], ".0f")}</td>
  <td class="num mono">{c["breakout_age"]}d ago</td>
  <td class="num mono">{_fmt(c["breakout_level"], ".2f")}</td>
  <td class="num mono">{c["breakout_vol_mult"]:.1f}×</td>
  <td class="num mono">{_fmt(c["post_high"], ".2f")}</td>
  <td class="num mono">−{c["pullback_pct"]:.1f}%</td>
  <td class="num mono">{_fmt(c["close"], ".2f")}</td>
  <td class="num">{bounce}</td>
  <td class="num mono">×{c.get("resistance_touches", 0)}</td>
  <td>{_risk_badge(c.get("fake_flags"))}</td>
  {_rs_cell(c.get("rs_percentile"))}
  <td class="num mono">{_fmt(c.get("stop"), ".2f")}</td>
  <td class="num mono">{_fmt(c.get("tp1"), ".2f")}</td>
  <td>{_render_sector_cell(c.get("sector", ""), c.get("sector_rank"))}</td>
</tr>""")
    return f"""
<table class="candidates">
  <thead><tr>
    <th>Ticker</th><th class="num">Score</th><th class="num">Broke out</th><th class="num">BO level</th>
    <th class="num">BO volume</th><th class="num">Post-BO high</th><th class="num">Pullback</th>
    <th class="num">Current</th><th class="num">Status</th><th class="num">Prior tests</th>
    <th>Fakeout risk</th><th class="num">RS</th>
    <th class="num">Stop</th><th class="num">TP1 (2R)</th><th>Sector</th>
  </tr></thead>
  <tbody>{"".join(body)}</tbody>
</table>
<p class="dim" style="font-size:11px;margin-top:6px;">
  Break &amp; retest: the stock broke a 55-session high on volume, ran, then pulled back to the old breakout level and is holding it
  (old resistance acting as new support). "Bounce today" = closed up from the retest, the confirmation many traders wait for.
  Stop = 2% below the lower of the retest low or breakout level. Prior tests = swing highs at this level before the breakout.
</p>
"""


def _render_holding_table(rows: list[dict]) -> str:
    if not rows:
        return _empty("No other recent breakouts holding above their level.")
    body = []
    for c in rows:
        ext = c["extension_pct"]
        ext_html = (f'<span class="mono" style="color:var(--sig-neg);font-weight:600;">+{ext:.1f}%</span>' if ext > 10
                    else f'<span class="mono">+{ext:.1f}%</span>')
        body.append(f"""
<tr>
  <td class="ticker">{_tk(c)}</td>
  <td class="{_score_class(c["score"])} num mono">{_fmt(c["score"], ".0f")}</td>
  <td class="num mono">{c["breakout_age"]}d ago</td>
  <td class="num mono">{_fmt(c["breakout_level"], ".2f")}</td>
  <td class="num mono">{c["breakout_vol_mult"]:.1f}×</td>
  <td class="num mono">{_fmt(c["close"], ".2f")}</td>
  <td class="num">{ext_html}</td>
  <td class="num mono">−{c["pullback_pct"]:.1f}%</td>
  <td>{_risk_badge(c.get("fake_flags"))}</td>
  {_rs_cell(c.get("rs_percentile"))}
  <td class="num mono">{c.get("momentum_passes", 0)}/4</td>
  <td>{_render_sector_cell(c.get("sector", ""), c.get("sector_rank"))}</td>
</tr>""")
    return f"""
<table class="candidates">
  <thead><tr>
    <th>Ticker</th><th class="num">Score</th><th class="num">Broke out</th><th class="num">BO level</th>
    <th class="num">BO volume</th><th class="num">Current</th><th class="num">Above level</th>
    <th class="num">Off high</th><th>Fakeout risk</th><th class="num">RS</th><th class="num">Mom</th><th>Sector</th>
  </tr></thead>
  <tbody>{"".join(body)}</tbody>
</table>
<p class="dim" style="font-size:11px;margin-top:6px;">
  Breakouts from the last 20 sessions that have not retested yet. Above level &gt; 10% (red) = extended; avoid chasing and
  wait for these to move into the Break &amp; Retest table. Failed breakouts (closed &gt; 3% back below the level) are excluded.
</p>
"""


def _render_high_prob_table(rows: list[dict]) -> str:
    if not rows:
        return _empty("No high-probability retests today (needs: old resistance tested ≥ 2×, broken on volume, "
                      "retested as support, bounce today, zero fakeout flags).")
    return _render_retest_table(rows)


def _render_fake_table(rows: list[dict]) -> str:
    if not rows:
        return _empty("No recent breakouts have failed among quality names.")
    body = []
    for c in rows:
        status = ('<span class="tag neg">Failed</span>' if c["status"] == "failed"
                  else '<span class="tag warn">Failing</span>')
        body.append(f"""
<tr>
  <td class="ticker">{_tk(c)}</td>
  <td>{status}</td>
  <td class="num mono">{c["breakout_age"]}d ago</td>
  <td class="num mono">{_fmt(c["breakout_level"], ".2f")}</td>
  <td class="num mono">{_fmt(c["post_high"], ".2f")}</td>
  <td class="num mono">{_fmt(c["close"], ".2f")}</td>
  <td class="num mono" style="color:var(--sig-neg);">{c["extension_pct"]:+.1f}%</td>
  <td class="num mono">{c["breakout_vol_mult"]:.1f}×</td>
  <td><span class="flags" style="font-size:11px;">{escape(" · ".join(c.get("fake_flags", [])))}</span></td>
  {_rs_cell(c.get("rs_percentile"))}
  <td>{_render_sector_cell(c.get("sector", ""), c.get("sector_rank"))}</td>
</tr>""")
    return f"""
<table class="candidates">
  <thead><tr>
    <th>Ticker</th><th>Status</th><th class="num">Broke out</th><th class="num">BO level</th>
    <th class="num">Post-BO high</th><th class="num">Current</th><th class="num">vs level</th>
    <th class="num">BO volume</th><th>Why it looks fake</th><th class="num">RS</th><th>Sector</th>
  </tr></thead>
  <tbody>{"".join(body)}</tbody>
</table>
<p class="dim" style="font-size:11px;margin-top:6px;">
  Avoid list. Failed = closed &gt; 3% back below the breakout level; Failing = back below it by less than 3%.
  If you hold one of these, the breakout thesis is broken: tighten or exit. A later reclaim of the level can be re-evaluated fresh.
</p>
"""


def _render_mtf_rsi_table(rows: list[dict]) -> str:
    if not rows:
        return _empty("No stocks with monthly & weekly RSI > 60 and a fresh daily RSI bounce above 50 on good volume today.")
    body = []
    for c in rows:
        age = c["cross_age"]
        age_html = '<span class="streak">today</span>' if age == 0 else f'<span class="mono">{age}d ago</span>'
        acc = c.get("accumulation_days", 0)
        acc_class = "piotroski-hi" if acc >= 7 else ("piotroski-mid" if acc >= 4 else "dim")
        body.append(f"""
<tr>
  <td class="ticker">{_tk(c)}</td>
  <td class="{_score_class(c["score"])} num mono">{_fmt(c["score"], ".0f")}</td>
  <td class="num mono score-hi">{c["monthly_rsi"]:.0f}</td>
  <td class="num mono score-hi">{c["weekly_rsi"]:.0f}</td>
  <td class="num mono">{c["daily_rsi_dip"]:.0f} → {c["daily_rsi"]:.0f}</td>
  <td class="num">{age_html}</td>
  <td class="num mono">{c["cross_vol_mult"]:.1f}×</td>
  <td class="num mono {acc_class}">{acc}</td>
  {_rs_cell(c.get("rs_percentile"))}
  <td class="num mono">{_fmt(c["entry"], ".2f")}</td>
  <td class="num mono">{_fmt(c["stop"], ".2f")}</td>
  <td class="num mono">{_fmt(c["tp1"], ".2f")}</td>
  <td class="num mono">{_fmt(c["tp2"], ".2f")}</td>
  <td>{_render_sector_cell(c.get("sector", ""), c.get("sector_rank"))}</td>
</tr>""")
    return f"""
<table class="candidates">
  <thead><tr>
    <th>Ticker</th><th class="num">Score</th><th class="num">Monthly RSI</th><th class="num">Weekly RSI</th>
    <th class="num">Daily RSI dip → now</th><th class="num">Crossed 50</th><th class="num">Cross-day vol</th>
    <th class="num">AccDays</th><th class="num">RS</th><th class="num">Entry</th><th class="num">Stop</th>
    <th class="num">TP1 (2R)</th><th class="num">TP2 (3R)</th><th>Sector</th>
  </tr></thead>
  <tbody>{"".join(body)}</tbody>
</table>
<p class="dim" style="font-size:11px;margin-top:6px;">
  Higher-timeframe momentum intact (monthly and weekly RSI(14) &gt; 60) while the daily RSI dipped below 50 and has just
  crossed back above it on at least average volume: the short-term pullback is ending inside a strong trend.
  Stop = 1% under the 10-session low. Monthly RSI uses the in-progress month, as TradingView does.
</p>
"""


def _render_reversal_table(rows: list[dict]) -> str:
    if not rows:
        return _empty("No pullback-reversal triggers in quality uptrends today.")
    body = []
    for c in rows:
        body.append(f"""
<tr>
  <td class="ticker">{_tk(c)}</td>
  <td class="{_score_class(c["score"])} num mono">{_fmt(c["score"], ".0f")}</td>
  <td><span class="tag pos">{escape(c["trigger"])}</span></td>
  <td class="num mono">−{c["pullback_pct"]:.1f}%</td>
  <td class="num mono">{c["rsi_min5"]:.0f} → {c["rsi_now"]:.0f}</td>
  <td class="num">{_yes(c.get("near_sma50"), "50 SMA")}</td>
  <td class="num mono">{_fmt(c.get("today_vol_mult"), ".1f")}×</td>
  {_rs_cell(c.get("rs_percentile"))}
  <td class="num mono">{_fmt(c["entry"], ".2f")}</td>
  <td class="num mono">{_fmt(c["stop"], ".2f")}</td>
  <td class="num mono">{_fmt(c["tp1"], ".2f")}</td>
  <td class="num mono">{_fmt(c["high20"], ".2f")}</td>
  <td>{_render_sector_cell(c.get("sector", ""), c.get("sector_rank"))}</td>
</tr>""")
    return f"""
<table class="candidates">
  <thead><tr>
    <th>Ticker</th><th class="num">Score</th><th>Trigger</th><th class="num">Pullback</th>
    <th class="num">RSI low → now</th><th class="num">Support</th><th class="num">Vol</th>
    <th class="num">RS</th><th class="num">Entry</th><th class="num">Stop</th>
    <th class="num">TP1 (2R)</th><th class="num">Prior high</th><th>Sector</th>
  </tr></thead>
  <tbody>{"".join(body)}</tbody>
</table>
<p class="dim" style="font-size:11px;margin-top:6px;">
  Pullback-in-uptrend reversals: price above the 200 SMA, down 5–25% from its 20-day high, RSI dipped to ≤ 40, and today printed
  a bullish reversal candle. Stop = just under the 5-day low. Prior high = natural target. Counter-trend on the short timeframe,
  so size smaller than for breakouts.
</p>
"""


def _render_sector_breakdown(sector_counts: dict) -> str:
    if not sector_counts:
        return '<div class="dim">No signals to break down.</div>'
    sorted_items = sorted(sector_counts.items(), key=lambda kv: kv[1], reverse=True)
    items = "".join(
        f'<li><span>{escape(sector)}</span><span class="mono">{count}</span></li>'
        for sector, count in sorted_items
    )
    return f'<ul class="sector-list">{items}</ul>'


def _render_funnel(funnel: dict) -> str:
    min_score = funnel.get("min_show_score_used", 40)
    bo_cap = funnel.get("max_breakouts_cap", 5)
    wl_cap = funnel.get("max_watchlist_cap", 8)
    st_cap = funnel.get("max_supertrend_cap", 6)
    steps = [
        ("Eligible pool", funnel["eligible"]),
        ("Skipped (no data)", funnel.get("no_data", 0)),
        (f"Dropped by liquidity filter (price ≥ ${funnel.get('min_price', 10):.0f}, vol ≥ {funnel.get('min_avg_volume', 500000)/1e3:.0f}K, $vol ≥ ${funnel.get('min_avg_dollar_volume', 1e7)/1e6:.0f}M)", funnel.get("illiquid", 0)),
        ("Passed trend filter", funnel["trend_pass"]),
        ("Passed behavioral filter", funnel["behavioral_pass"]),
        ("Passed momentum confluence", funnel.get("momentum_pass", 0)),
        ("— Pattern triggered (→ breakouts)", funnel.get("pattern_pass", funnel.get("signals", 0))),
        ("— No pattern yet (→ watchlist pool)", funnel.get("watchlist_raw", 0)),
        (f"— Fresh Supertrend flips ≤ {funnel.get('supertrend_max_flip_age_days', 5)}d (→ supertrend pool)", funnel.get("supertrend_raw", 0)),
        ("— Supertrend whipsaw re-flips / older trends ignored", f'{funnel.get("supertrend_whipsaw", 0)} / {funnel.get("supertrend_old", 0)}'),
        ("— 20/200 EMA recovery (→ recovery pool)", funnel.get("recovery_raw", 0)),
        ("Dropped by RS gate (breakouts)", funnel.get("rs_gated", 0)),
        ("Dropped by sector gate (breakouts)", funnel.get("sector_gated", 0)),
        ("Final breakout signals (archived)", funnel["signals"]),
        ("Final watchlist entries (archived)", funnel.get("watchlist_signals", 0)),
        ("Final supertrend entries (archived)", funnel.get("supertrend_signals", 0)),
        ("Final recovery entries (archived)", funnel.get("recovery_signals", 0)),
        ("Elite breakouts qualified", funnel.get("elite_breakouts", 0)),
        ("Elite watchlist qualified", funnel.get("elite_watchlist", 0)),
        ("Elite supertrend qualified (fresh ≤ {}d flip)".format(funnel.get("supertrend_max_flip_age_days", 20)), funnel.get("elite_supertrend", 0)),
        ("Recovery qualified (looser gates: RS≥60, sec≤7)", funnel.get("qualified_recovery", 0)),
        (f"Breakouts shown (top {bo_cap})", funnel["shown"]),
        (f"Watchlist shown (top {wl_cap})", funnel.get("watchlist_shown", 0)),
        (f"Supertrend shown (top {st_cap})", funnel.get("supertrend_shown", 0)),
        (f"Recovery shown (top {funnel.get('max_recovery_cap', 6)})", funnel.get("recovery_shown", 0)),
        ("Quality base (behavioral + above rising 200 SMA)", funnel.get("quality_base_pass", 0)),
        ("— Near support / resistance (raw)", funnel.get("sr_raw", 0)),
        ("— Recent breakouts not failed (raw)", funnel.get("retest_raw", 0)),
        ("— Reversal candle triggers (raw)", funnel.get("reversal_raw", 0)),
        ("Support: gated → qualified → shown", f'{funnel.get("support_signals", 0)} → {funnel.get("support_qualified", 0)} → {funnel.get("support_shown", 0)}'),
        ("Resistance: gated → qualified → shown", f'{funnel.get("resistance_signals", 0)} → {funnel.get("resistance_qualified", 0)} → {funnel.get("resistance_shown", 0)}'),
        ("Break & retest: gated → qualified → shown", f'{funnel.get("retest_signals", 0)} → {funnel.get("retest_qualified", 0)} → {funnel.get("retest_shown", 0)}'),
        ("Holding above: gated → qualified → shown", f'{funnel.get("holding_signals", 0)} → {funnel.get("holding_qualified", 0)} → {funnel.get("holding_shown", 0)}'),
        ("★ High-probability retests shown", funnel.get("high_prob_shown", 0)),
        ("Fake / failed breakouts: gated → shown", f'{funnel.get("fake_signals", 0)} → {funnel.get("fake_shown", 0)}'),
        ("MTF RSI: raw → gated → qualified → shown", f'{funnel.get("mtf_rsi_raw", 0)} → {funnel.get("mtf_rsi_signals", 0)} → {funnel.get("mtf_rsi_qualified", 0)} → {funnel.get("mtf_rsi_shown", 0)}'),
        ("Positional: candidates → no fundamentals → pass → shown", f'{funnel.get("positional_raw", 0)} → {funnel.get("positional_no_data", 0)} → {funnel.get("positional_signals", 0)} → {funnel.get("positional_shown", 0)}'),
        ("Golden cross: raw → no fundamentals → pass → shown", f'{funnel.get("golden_raw", 0)} → {funnel.get("golden_no_data", 0)} → {funnel.get("golden_signals", 0)} → {funnel.get("golden_shown", 0)}'),
        ("Early reversals: signals → no fundamentals / not solid / higher TFs down → pass → shown",
         f'{funnel.get("earlyrev_raw", 0)} → {funnel.get("earlyrev_no_fund", 0)} / {funnel.get("earlyrev_not_solid", 0)} / '
         f'{funnel.get("earlyrev_htf", 0)} → {funnel.get("earlyrev_signals", 0)} → {funnel.get("earlyrev_shown", 0)}'),
        ("Fair value / GC 50/200: candidates (fresh crosses) → no fundamentals / not strong / not fair → pass → shown",
         f'{funnel.get("value_raw", 0)} ({funnel.get("value_raw_gc", 0)}) → {funnel.get("value_no_fund", 0)} / '
         f'{funnel.get("value_not_strong", 0)} / {funnel.get("value_not_fair", 0)} → {funnel.get("value_signals", 0)} → {funnel.get("value_shown", 0)}'),
        ("Bases at support: found (double bottoms) → gated by RS/sector → pass → shown",
         f'{funnel.get("bases_raw", 0)} ({funnel.get("bases_db", 0)}) → {funnel.get("bases_gated", 0)} → '
         f'{funnel.get("bases_signals", 0)} → {funnel.get("bases_shown", 0)}'),
        ("VCP forming: found → gated by RS ≥ 70 / sector → pass → shown",
         f'{funnel.get("vcp_raw", 0)} → {funnel.get("vcp_gated", 0)} → {funnel.get("vcp_signals", 0)} → {funnel.get("vcp_shown", 0)}'),
        ("EMA 20/50 crosses → not in an uptrend → pass → shown",
         f'{funnel.get("ema2050_raw", funnel.get("ema2050_signals", 0))} → {funnel.get("ema2050_not_uptrend", 0)} → '
         f'{funnel.get("ema2050_signals", 0)} → {funnel.get("ema2050_shown", 0)}'),
        ("Reversal: gated → qualified → shown", f'{funnel.get("reversal_signals", 0)} → {funnel.get("reversal_qualified", 0)} → {funnel.get("reversal_shown", 0)}'),
    ]
    items = "".join(
        f'<li><span class="step-name">{escape(name)}</span>'
        f'<span class="step-count mono">{count}</span></li>'
        for name, count in steps
    )
    return f'<ul class="funnel-list">{items}</ul>'


# ============================================================================
# Methodology block — explains what scores mean and how they're computed
# ============================================================================

def _render_methodology() -> str:
    """Static methodology section. Keep the numeric values in sync with
    SCORING and STOP_* constants in daily_scan.py."""
    return """
<section class="methodology">
  <h2 class="section">Methodology</h2>

  <details class="method-block" open>
    <summary>How the setup score is calculated</summary>
    <div class="method-body">
      <p>Setup score is a composite 0–100+ number. Every triggered component adds points; higher = stronger setup.</p>
      <table class="method-table">
        <thead><tr><th>Component</th><th class="num">Points</th></tr></thead>
        <tbody>
          <tr><td>20-day high (breakout above prior 20-session high)</td><td class="num mono">+10</td></tr>
          <tr><td>55-day high</td><td class="num mono">+20 (added on top of 20-day)</td></tr>
          <tr><td>52-week high (252-day)</td><td class="num mono">+30 (added on top of 20 and 55)</td></tr>
          <tr><td>Horizontal resistance break (tested cluster of swing highs)</td><td class="num mono">+25</td></tr>
          <tr><td>Volatility contraction break (ATR compression → range expansion)</td><td class="num mono">+25</td></tr>
          <tr><td>Volume confirmation bonus</td><td class="num mono">(vol_multiple − 1.5) × 10, capped at +15</td></tr>
          <tr><td>Base length bonus (days consolidating before breakout)</td><td class="num mono">days ÷ 5, capped at +10</td></tr>
          <tr><td>Fundamental quality (Piotroski F-score)</td><td class="num mono">score × 2, capped at +18 (not applied in manual mode)</td></tr>
          <tr><td>Trend context bonus (200 SMA rising AND within 15% of 52W high)</td><td class="num mono">+10</td></tr>
          <tr><td>Multi-day streak bonus (consecutive days on report)</td><td class="num mono">(streak − 1) × 5, capped at +15</td></tr>
        </tbody>
      </table>
      <p><strong>Reading scores.</strong> Only setups scoring ≥40 are shown. As a rough guide:</p>
      <ul>
        <li><strong style="color:var(--muted)">40–59:</strong> Emerging setup. One or two patterns triggered without much confirmation. Worth watching; not a primary trade.</li>
        <li><strong>60–79:</strong> Solid setup. Multiple patterns and/or strong volume, decent base length or streak.</li>
        <li><strong style="color:var(--sig-pos)">80+:</strong> High conviction. Multiple breakout patterns triggering together with volume, base length, and streak confirmation. Rare but strongest historical hit rates.</li>
      </ul>
      <p><strong>Why multi-day streak matters.</strong> The daily-run / weekend-review cadence exists so that stocks appearing 2–3 days in a row get flagged as stronger. First-day breakouts fail often; genuine ones tend to hold and re-appear.</p>
    </div>
  </details>

  <details class="method-block">
    <summary>How market breadth is calculated</summary>
    <div class="method-body">
      <p>Market breadth is the average of 5 sub-indicators, each normalised to 0–10:</p>
      <ul>
        <li><strong>% of eligible pool above 200-day SMA</strong> — linear: 0% → 0, 100% → 10</li>
        <li><strong>% of eligible pool above 50-day SMA</strong> — linear</li>
        <li><strong>New 52-week highs vs new 52-week lows ratio</strong> — 5:1 → 10, 1:1 → 5, 1:5 → 0</li>
        <li><strong>SPY 14-day rate of change</strong> — −5% → 0, 0% → 5, +5% → 10</li>
        <li><strong>VIX (inverted)</strong> — VIX 10 → 10, VIX 40 → 0</li>
      </ul>
      <p><strong>Weekly</strong> = today's snapshot. <strong>Monthly</strong> = 20-day rolling average of daily weekly-scores.</p>
      <p><strong>Verdict thresholds:</strong></p>
      <ul>
        <li><strong style="color:var(--sig-neg)">Adverse (&lt;4):</strong> Broad market weakness. Even good setups fail more often in this regime. Consider standing aside or sizing smaller.</li>
        <li><strong>Neutral (4–7):</strong> Normal environment. Trade setups on their own merits with standard risk management.</li>
        <li><strong style="color:var(--sig-pos)">Favorable (&gt;7):</strong> Broad participation. Higher hit rate on breakouts. Look for setups actively.</li>
      </ul>
    </div>
  </details>

  <details class="method-block">
    <summary>Column reference</summary>
    <div class="method-body">
      <ul>
        <li><strong>Score.</strong> Composite setup quality (see above). Sorted descending.</li>
        <li><strong>Patterns.</strong> Which breakout patterns triggered today. Multiple = stronger.</li>
        <li><strong>Entry.</strong> Today's closing price — your reference entry.</li>
        <li><strong>Stop.</strong> Suggested initial stop-loss. Computed as the tighter of (breakout price × 0.93) or the 20-day swing low. This caps risk near ~7% while still respecting a tight base if one exists.</li>
        <li><strong>TP1 / TP2.</strong> Take-profit targets at 2R and 3R, where R = entry − stop. TP1 is your first partial-exit target; TP2 is the runner target.</li>
        <li><strong>R:R.</strong> Reward-to-risk multiple at TP1. Higher = more attractive risk profile.</li>
        <li><strong>Piotroski.</strong> 0–9 fundamental quality score (green ≥ 7, red ≤ 3). Shown as "—" in manual mode — quality was pre-filtered by your screener.</li>
        <li><strong>Streak.</strong> Number of consecutive days this stock has appeared on the report. "×3" means today is the third consecutive appearance. Higher = more confirmation.</li>
        <li><strong>Sector.</strong> From your screener CSV, or "Unknown" if the column wasn't included.</li>
      </ul>
    </div>
  </details>

  <details class="method-block">
    <summary>Confluence layer (gates applied before any signal reaches the report)</summary>
    <div class="method-body">
      <p>Every signal must survive three independent gates in addition to the pattern checks. The idea is to filter out breakouts that lack supporting context — momentum, relative strength, or sector tailwinds.</p>
      <p><strong>Gate 1 — Momentum confluence.</strong> At least 3 of 4 must hold:</p>
      <ul>
        <li><strong>RSI(14) in 50–75</strong> — strong but not extended</li>
        <li><strong>ADX(14) ≥ 20</strong> — stock is actually trending, not chopping</li>
        <li><strong>Weekly MACD histogram positive</strong> — higher-timeframe alignment</li>
        <li><strong>Price in top 40% of 52-week range</strong> — already in a strength regime</li>
      </ul>
      <p><strong>Gate 2 — Relative Strength percentile.</strong> Each stock's 12-week return minus SPY's 12-week return is percentile-ranked across the eligible pool. Only tickers in the top 25% (RS ≥ 75) pass. Tickers in the top 10% (RS ≥ 90) get a <strong>+10 scoring bonus</strong>. This is the single most predictive filter for breakout follow-through.</p>
      <p><strong>Gate 3 — Sector regime.</strong> The 11 Sector SPDR ETFs (XLK, XLV, XLF, …) are ranked by 60-day return vs SPY. Only tickers whose sector ranks in the top 6 of 11 pass. Top-3 sectors award a <strong>+5 scoring bonus</strong>. Unmapped sectors (e.g., "Unknown") pass by default.</p>
      <p><strong>Market regime adjustment.</strong> When weekly breadth is Adverse (&lt; 4), the minimum shown score is raised from 40 to 75 — only the strongest setups surface during broad weakness.</p>
      <p><strong>Hidden bonus.</strong> If all 4 momentum checks pass (not just 3), the setup earns an additional <strong>+5 scoring bonus</strong>.</p>
    </div>
  </details>

  <details class="method-block">
    <summary>How Recent Quality Breakouts is ranked</summary>
    <div class="method-body">
      <p>The Recent Quality Breakouts section aggregates every signal from the past 7 days (rolling week, same rollover cadence as the Positional Trading Tool), then picks the top 10 by a composite <strong>keep score</strong>:</p>
      <table class="method-table">
        <thead><tr><th>Component</th><th class="num">Contribution</th></tr></thead>
        <tbody>
          <tr><td>Ticker's best score ever achieved (base)</td><td class="num mono">full value</td></tr>
          <tr><td>Recency bonus (latest appearance)</td><td class="num mono">+15 within 7 days, +5 within 21 days, 0 older</td></tr>
          <tr><td>Appearance bonus (times seen in archive)</td><td class="num mono">+2 per appearance, capped at +15</td></tr>
          <tr><td>Volume bonus (max multiple observed)</td><td class="num mono">+5 if ≥ 2× avg, +10 if ≥ 3× avg</td></tr>
        </tbody>
      </table>
      <p><strong>Eligibility:</strong> ticker's peak score must be ≥ 60 (the "solid setup" tier). Fresh tickers hitting 60+ enter the ranking; low-quality signals never do.</p>
      <p><strong>Effect of the composite:</strong></p>
      <ul>
        <li><strong>High-conviction stays sticky.</strong> A 90-score signal from three weeks ago still outranks a 65-score fresh signal.</li>
        <li><strong>Repeat winners rise.</strong> A ticker seen 6 times climbs above one-offs, all else equal.</li>
        <li><strong>Volume-confirmed setups get priority</strong> over low-volume ones at the same score.</li>
        <li><strong>Recency still matters</strong> — but as a tiebreaker, not a dominant factor.</li>
      </ul>
      <p><strong>Row data:</strong> the <strong>Pick Date</strong> is when the ticker's best score fired; <strong>Seen</strong> is total appearances in the archive; Entry / Stop / TPs are from that peak signal. Always sanity-check the current price against these — they can be days or weeks old.</p>
    </div>
  </details>

  <details class="method-block">
    <summary>How "today's" sections are curated (elite filter + caps)</summary>
    <div class="method-body">
      <p>The two "today" sections (Breakouts and Watchlist) are deliberately kept small so you can review in minutes, not hours. Every candidate that passes the base gates still gets archived — but only elite ones display today.</p>
      <p><strong>Elite filter — must pass ALL to display today:</strong></p>
      <table class="method-table">
        <thead><tr><th>Criterion</th><th>Threshold</th></tr></thead>
        <tbody>
          <tr><td>RS percentile</td><td class="mono">≥ 85 (top 15%, vs base gate 75)</td></tr>
          <tr><td>Momentum confluence passes</td><td class="mono">4 of 4 (vs base gate 3)</td></tr>
          <tr><td>Sector rank</td><td class="mono">≤ 4 (top 4 sectors, vs base gate 6)</td></tr>
          <tr><td>Accumulation days (watchlist only)</td><td class="mono">≥ 5</td></tr>
          <tr><td>Base score threshold</td><td class="mono">unchanged (40 or 75 in Adverse)</td></tr>
        </tbody>
      </table>
      <p><strong>Display caps:</strong> Breakouts max 5 rows, Watchlist max 8 rows. If more candidates qualify, the top ones by score win. If none qualify (common in weak markets), the section is empty and you fall back to the Recent Quality sections for broader context.</p>
      <p><strong>What this fixes:</strong> too many names to review wasted time and encouraged skimming. 5 breakouts and 8 watchlist entries is small enough to study each one properly, understand its chart, and make a real trade/no-trade decision. Everything below elite still accrues in the 7-day rolling archives — nothing is lost from this week, just not surfaced for daily review.</p>
      <p><strong>If this feels too strict:</strong> on a strong market day, 8-10 names may deserve attention. Loosen one gate at a time in <code>daily_scan.py</code>: drop <code>ELITE_RS_PERCENTILE_MIN</code> to 80, or <code>ELITE_MOMENTUM_PASSES_MIN</code> to 3. If too loose, tighten them. Watch the Funnel section — "Elite qualified" counts tell you how much headroom the filter has.</p>
    </div>
  </details>

  <details class="method-block">
    <summary>How Supertrend Longs is built and scored</summary>
    <div class="method-body">
      <p>The Supertrend-long section surfaces tickers where a <strong>fresh</strong> long flip has fired on the daily chart within the last <code>SUPERTREND_MAX_FLIP_AGE_DAYS</code> trading days (default 5). Supertrend is a trailing-stop indicator: when price is above the line, the trend is long and the line itself is your exit level. Uses the same parameters as the Positional Trading Tool: <strong>ATR period 10, multiplier 2.5</strong> (matches TradingView free tier).</p>
      <p><strong>Why the flip-age gate matters:</strong> without it, every sustained long trend keeps appearing day after day. The point of this section is "new signals I didn't see yesterday," not "every stock currently in a trend." Stale but still-strong trends live in the Recent Quality Supertrend history section instead.</p>
      <p>A ticker enters the pool when (a) it is liquid, has no −10% gap in 20 sessions and trades above a rising 200 SMA, (b) its Supertrend flipped long within the last 5 sessions, and (c) the short phase before that flip lasted at least 3 bars. A 1–2 bar dip below the line inside an ongoing uptrend is a whipsaw, not a new trend, so it is ignored. RS ≥ 75 and the sector gate apply; the Today list additionally needs RS ≥ 80 and 3 of 4 momentum checks. Weekly-list names are re-checked every day and removed once the trend flips back short, a newer flip replaces it, or the flip is more than 10 sessions old.</p>
      <p><strong>Accuracy.</strong> The calculation is a direct port of TradingView's <code>ta.supertrend</code> (Wilder ATR, hl2 bands, band carry-forward). Checked against an independent implementation on 6,400 checkpoints: identical direction and flip age; the line itself within 0.06% (ATR seeding).</p>
      <p><strong>Supertrend score (0 to ~122):</strong></p>
      <table class="method-table">
        <thead><tr><th>Component</th><th class="num">Points</th></tr></thead>
        <tbody>
          <tr><td>Flip recency (bars since direction change)</td><td class="num mono">+30 if today, +25 if 1-3d, +15 if 4-7d, +5 if 8-15d</td></tr>
          <tr><td>RS strength (percentile vs eligible pool)</td><td class="num mono">rs_percentile ÷ 2, up to +50</td></tr>
          <tr><td>Momentum confluence passes</td><td class="num mono">+5 per check, up to +20</td></tr>
          <tr><td>Sector strength bonus</td><td class="num mono">+2 per sector rank above 7, up to +12</td></tr>
          <tr><td>Accumulation days (last 25 sessions)</td><td class="num mono">+1 per day, up to +10</td></tr>
        </tbody>
      </table>
      <p><strong>How to read the row:</strong></p>
      <ul>
        <li><strong>Flip Age</strong> — bars since the long signal fired. 0d = flipped today, 1-3d = fresh entry zone, &gt; 15d = mature trend (good for riding, worse for entry)</li>
        <li><strong>Current</strong> — today's close</li>
        <li><strong>ST Stop</strong> — the Supertrend trailing-stop line. Exit if price closes below this.</li>
        <li><strong>% Above Stop</strong> — how far current price sits above the stop. Smaller = tighter risk, bigger = more room to breathe but also more at risk if stop is hit</li>
      </ul>
      <p><strong>Why this complements breakouts and watchlist:</strong></p>
      <ul>
        <li>Breakouts = specific chart pattern just fired (point-in-time trigger)</li>
        <li>Watchlist = quality setup building, waiting for trigger (pre-trigger)</li>
        <li>Supertrend = already in a trend, trailing-stop managed (continuation)</li>
      </ul>
      <p>A ticker appearing in multiple sections (e.g., both Breakouts and Supertrend) is confluence — multiple signal types confirming the same name. Those are often the best setups.</p>
      <p><strong>Recent Quality Supertrend (history)</strong> aggregates the past 7 days (rolling week) of Supertrend-long entries. Only tickers whose peak Supertrend score ever hit 70+ in that window are eligible. Keep score adds recency, repeat appearances, and accumulation bonuses.</p>
    </div>
  </details>

  <details class="method-block">
    <summary>Weekly quality lists: how they are built and what the live status means</summary>
    <div class="method-body">
      <p><strong>What goes in.</strong> Every stock that passed a section's gates on any day in the last 7 days is archived with its score and its trade plan (entry, SL, TP1, TP2). A name qualifies for the quality list if its best score that week cleared the section's bar (roughly 55–60% of that section's score scale).</p>
      <p><strong>Ranking.</strong> Best score + recency (seen within 1 day +15, within 3 days +8) + repeat appearances (+2 each, up to +10) + 10 if it was an elite Today pick at least once. Top 10 per list.</p>
      <p><strong>Live status.</strong> Each name's plan is replayed from its pick date to today's close, so the list shows what is tradeable <em>now</em>, not what was interesting days ago:</p>
      <ul>
        <li><span class="st st-buy">Buy zone</span> the signal is intact: price is above the stop and within 3% of the planned entry.</li>
        <li><span class="st st-pend">Order pending</span> the buy-stop / buy-limit has not been reached and has not expired (10 sessions).</li>
        <li><span class="st st-ext">Extended +x%</span> already ran more than 3% past the entry; wait for a pullback rather than chase.</li>
        <li><span class="st st-tp1">✓ TP1</span> / <span class="st st-tp2">✓ TP2</span> a target was already reached; it worked, but the easy entry is gone.</li>
        <li>Names that were <strong>stopped out</strong> or whose pending order <strong>expired</strong> are removed; the count is shown above the list.</li>
      </ul>
      <p><strong>Link to the Action Plan.</strong> Buy-zone and order-pending names are also candidates for the Action Plan, with conviction reduced by 3 points per session since the pick date, so a strong setup from earlier in the week can still be ranked if you were not looking that day.</p>
    </div>
  </details>

  <details class="method-block">
    <summary>Trade plans and outcome tracking (every section)</summary>
    <div class="method-body">
      <p>Every recommendation shown in a Today list gets a plan, shown under the ticker in the full tables and in the compact list: order type, entry, SL, TP1 and TP2, plus risk %.</p>
      <table class="method-table">
        <thead><tr><th>Section</th><th>Order &amp; entry</th><th>SL</th><th>TP1 / TP2</th></tr></thead>
        <tbody>
          <tr><td>Breakouts, Reversal, MTF RSI, Golden cross, 20/50 cross</td><td>Market, section's entry</td><td>Section's stop</td><td>Section's targets</td></tr>
          <tr><td>Watchlist</td><td>Buy-stop at the trigger</td><td>Pending stop</td><td>2R / 3R</td></tr>
          <tr><td>Near resistance</td><td>Buy-stop 0.5% above the level</td><td>Higher of support − 1% and entry − 2.5 × ATR</td><td>2R / 3R</td></tr>
          <tr><td>Break &amp; retest</td><td>Market, close</td><td>Under the retest low</td><td>2R / 3R</td></tr>
          <tr><td>Holding above breakout</td><td>Buy-limit 1% above the breakout level</td><td>Breakout level − 3%</td><td>2R / 3R</td></tr>
          <tr><td>Supertrend</td><td>Market, close</td><td>Supertrend line</td><td>2R / 3R</td></tr>
          <tr><td>Near support</td><td>Market, close</td><td>Support − 3%</td><td>2R / next resistance (or 3R)</td></tr>
          <tr><td>Recovery</td><td>Market, close</td><td>Higher of 200 EMA − 3% and 20-day low − 1%</td><td>2R / 3R</td></tr>
          <tr><td>Positional</td><td>Market, close</td><td>200 SMA − 3%</td><td>2R / 52-week high (or 3R)</td></tr>
        </tbody>
      </table>
      <p><strong>Trade log.</strong> Each recommendation is logged once in <code>data/trade_log.json</code> (key: section, ticker, signal date) with its levels frozen, and is not logged again while an earlier trade for the same section and ticker is still active. Trades are kept for 45 days. Every run replays the daily bars since the signal: market orders fill at the signal close; buy-stop / buy-limit orders stay <span class="st st-pend">Pending</span> until price reaches the entry and become <span class="st st-exp">Expired</span> after 10 sessions without a fill. After the fill: stop before TP1 = <span class="st st-stop">✗ SL</span> (stop checked first on a bar touching both, conservatively); TP1 = <span class="st st-tp1">✓ TP1</span> (half banked, the rest runs); TP2 = <span class="st st-tp2">✓ TP2</span>.</p>
      <p><strong>Where you see it.</strong> Each block's scoreboard (trades, outcome counts, hit rate = TP1-or-better as a share of resolved trades, average result); a status chip next to every ticker in every table (hover for the logged levels); and a full signal log per block under "Full detail tables". Results are per trade before costs, and assume fills exactly at the planned prices.</p>
    </div>
  </details>

  <details class="method-block">
    <summary>Data-health checks (why a run may refuse to publish)</summary>
    <div class="method-body">
      <p><strong>Bad-bar repair.</strong> If Yahoo returns a final daily bar with missing or impossible prices (blank, zero, or a close outside the day's high-low range), up to 3 such bars are removed and the previous complete session is used. The count appears as "repaired" in the data line.</p>
      <p><strong>Fail: the run stops and publishes nothing</strong> (the previous good report stays live, and no history, archive or log changes) if any of these hold:</p>
      <ul>
        <li>fewer than 80% of tickers downloaded;</li>
        <li>more than 40% of tickers have a latest bar older than SPY's;</li>
        <li>breadth is internally contradictory (with ≥ 50 tickers): 0% above both the 50- and 200-day averages; or new highs dominating while under 10% are above the 50-day average; or new lows dominating while over 90% are above it.</li>
      </ul>
      <p><strong>Warn: the report publishes with an amber banner</strong> if 80–95% of tickers downloaded, more than 10% are a session behind, or more than 10% needed a broken bar repaired.</p>
      <p>Every report shows a data line under the header: tickers downloaded, latest market bar date, stale and repaired counts, and which symbols returned no data (often delisted or renamed tickers to fix in your CSV).</p>
    </div>
  </details>

  <details class="method-block">
    <summary>EMA crossover strategies (20/50 and 20/200 golden cross), trade plans and the signal log</summary>
    <div class="method-body">
      <p><strong>Cross detection (both).</strong> Exponential moving averages on daily closes. A cross = the fast EMA was at or below the slow EMA on the prior bar and above it on this bar, and it must still be above today. The cross day's close is the signal price.</p>
      <table class="method-table">
        <thead><tr><th></th><th>20/50 EMA (simple)</th><th>20/200 EMA golden cross (positional)</th></tr></thead>
        <tbody>
          <tr><td>Window</td><td class="mono">cross in last 5 sessions</td><td class="mono">cross in last 10 sessions</td></tr>
          <tr><td>Gates</td><td>Uptrend only: close above the 200 SMA, 200 SMA rising over 20 sessions, 50 EMA above the 200 EMA (plus the global liquidity filter)</td><td>Price above both EMAs, 20 EMA rising, RSI &gt; 50, no −10% gap, RS ≥ 40, Positional quality + fair-value gates</td></tr>
          <tr><td>Entry</td><td>Cross-day close; skip if already &gt; 3% above</td><td>Cross-day close, or add on pullbacks to the 20 EMA</td></tr>
          <tr><td>Stop</td><td>10-day swing low − 1%, never more than 2.5 × ATR(14) below entry</td><td>Higher of (200 EMA at the cross − 3%) and (20-day low − 1%)</td></tr>
          <tr><td>Targets</td><td>TP1 = 2R, TP2 = 3R</td><td>TP1 = 2R, TP2 = larger of 3R and the prior 52-week high</td></tr>
          <tr><td>Exit rule</td><td>Daily close below the 50 EMA</td><td>Weekly close below the 200 EMA</td></tr>
          <tr><td>Ranking</td><td>Freshest cross first</td><td>Quality + valuation points, freshness (6–20), RS ÷ 5, sector</td></tr>
        </tbody>
      </table>
      <p><strong>Signal log.</strong> Each cross is recorded once in <code>data/crossover_log.json</code> (key: strategy, ticker, cross date) with its levels frozen, and kept for 45 days. Every run replays the daily bars after the signal day: a stop touch before TP1 marks it Stopped (on a bar that touches both, the stop is assumed first, conservatively); reaching TP1 marks TP1 hit, after which the stop is no longer counted (partial profit banked, runner trailing); reaching TP2 marks TP2 hit. The scoreboard shows counts, hit rate (TP1 or better as a share of resolved signals) and the average return to date. With a few weeks of data this tells you whether the simple 20/50 signal earns its place, and how the golden cross compares.</p>
      <p><strong>Recovery change.</strong> Recovery (20/200 EMA cross within 30 sessions) used to require 3 of 4 momentum checks, two of which (weekly MACD, 52-week range position) usually lag a fresh cross. It now requires close above both EMAs and RSI ≥ 50. Set <code>RECOVERY_STRICT_MOMENTUM = True</code> to restore the old gate.</p>
    </div>
  </details>

  <details class="method-block">
    <summary>Liquidity levels and the Positional (quality at a fair price) section</summary>
    <div class="method-body">
      <p><strong>Liquidity line under each ticker.</strong> Tier from the 20-session average dollar volume: Very high ≥ $100M/day, High ≥ $25M, Adequate ≥ $10M (the minimum to appear at all). Then average shares/day, average dollar volume/day, and <strong>1% of ADV</strong>: keeping your position below about 1% of a stock's average daily dollar volume means you can get in and out without moving the price, even on a fast exit. Hover the line for the full sentence.</p>
      <p><strong>Positional candidates</strong> come from the quality base (liquid, no crash gaps, above a rising 200 SMA) and must pass three groups of hard gates, then get scored.</p>
      <table class="method-table">
        <thead><tr><th>Group</th><th>Hard gates</th><th>Score (points)</th></tr></thead>
        <tbody>
          <tr><td>Financial quality</td><td>ROE ≥ 10%, net margin &gt; 0, free cash flow &gt; 0, debt/equity ≤ 2.0×</td><td>ROE 4–12, margin 2–10, revenue growth 0–10, debt 2–8, positive FCF 10 (max 50)</td></tr>
          <tr><td>Fair valuation</td><td>Forward P/E &gt; 0; PEG ≤ 2.0, or forward P/E ≤ 30 when PEG is missing</td><td>PEG 5–15 (or forward P/E 0–10), FCF yield 0–10, forward P/E below trailing +5 (max 30). Label: Undervalued if PEG ≤ 1 (or forward P/E ≤ 15), else Fair</td></tr>
          <tr><td>Not overextended</td><td>0–15% above 200 SMA, ≤ 8% above 50 SMA, daily RSI ≤ 65, weekly RSI ≤ 70</td><td>Closeness to 200 SMA 3–10, RSI 40–55 sweet spot 10 (max 20)</td></tr>
          <tr><td>Context</td><td>RS percentile ≥ 40</td><td>RS ÷ 5 (max 20), sector strength (max 12)</td></tr>
        </tbody>
      </table>
      <p><strong>Data source and caveats.</strong> Fundamentals come from Yahoo Finance via yfinance, cached in <code>data/fundamentals_cache.json</code> and refreshed weekly, at most 120 tickers per run (failed lookups retry after 3 days). The section fills in over the first few runs. Yahoo's figures can be stale, restated or missing; treat this as a shortlist and verify valuation in the filings before committing capital. A low PEG can also reflect a growth forecast that will not materialise.</p>
    </div>
  </details>

  <details class="method-block">
    <summary>Early reversals (ported from the Reversal Wave Toolkit script)</summary>
    <div class="method-body">
      <p>A long-only, daily-candle port of the script's reversal engine, restricted to financially solid companies. Logic follows the script bar by bar on closed daily candles.</p>
      <table class="method-table">
        <thead><tr><th>Step</th><th>Rule</th></tr></thead>
        <tbody>
          <tr><td>⚠ Warning</td><td>Low is a new 10-day low <em>and</em> below the band (20 EMA − 2 × ATR14), with ≥ 3 of 5 clues: RSI(14) ≤ 30 in the last 3 bars; lower wick ≥ 40% of the range; close back above the band; bullish divergence (new low, RSI above its prior 10-bar low); volume ≥ 1.5× its 20-day average</td></tr>
          <tr><td>BUY</td><td>A daily close above the warning candle's high within 5 bars. A close below the warning low cancels it (failed); no confirmation in 5 bars = expired. A newer warning replaces a pending one</td></tr>
          <tr><td>Stop / targets</td><td>SL = lowest low since the warning − 0.1 ATR, with at least 0.5 ATR of risk; skipped if risk &gt; 3 ATR. TP1 = 2R (the script's target), TP2 = 3R</td></tr>
          <tr><td>Higher timeframes</td><td>The script's trend line (ALMA 21, offset 0.85, sigma 6, with a 1.8 × ATR14 trail) on the last <em>completed</em> weekly and monthly bars; at least one must point up</td></tr>
          <tr><td>Financially solid</td><td>ROE ≥ 10%, net margin &gt; 0, free cash flow &gt; 0 and debt/equity ≤ 2× (Yahoo fundamentals, weekly cache). No valuation test: a quality name on sale is the point</td></tr>
          <tr><td>Other gates</td><td>Liquidity filter; no −10% gap-down in 20 sessions (often bad news; switch off with <code>REV_REQUIRE_BEHAVIORAL</code>)</td></tr>
        </tbody>
      </table>
      <p><strong>Score (0 to ~120).</strong> 12 per clue, weekly trend up +12, monthly up +8, financial quality ÷ 2 (up to +20), confirmation freshness (today +15, 1 day +10, 2 days +5), stop within 1.5 ATR +5.</p>
      <p><strong>Differences from the script.</strong> Daily bars only, so the "higher timeframes" are weekly and monthly. Warnings are planned as a buy-stop at the warning high, which fills intraday when touched, while the script waits for a daily close above it. The script's Fibonacci "trend pullback" entries are not included (the Pullback &amp; reversal block covers that ground), and there is no short side.</p>
    </div>
  </details>

  <details class="method-block" open>
    <summary>Swing tool structure and weekly execution (Dec 2026 review)</summary>
    <div class="method-body">
      <table class="method-table">
        <thead><tr><th>Decision</th><th>Why</th></tr></thead>
        <tbody>
          <tr><td>Swing sections kept</td><td>Monthly leaders (backbone: relative strength and trend), Breakout setups (breakouts, pre-breakout watch and VCP merged), Break &amp; retest, Bases at support and Early reversals (both on probation).</td></tr>
          <tr><td>Removed</td><td>EMA 20/50 (0 of 18 closed trades reached TP1, the only section the data clearly rejected), Supertrend flips (your dedicated Supertrend scanners cover them), Recovery (same 20/200 cross as the positional golden cross, on weaker stocks), Pullback &amp; reversal (near support replaced by Bases at support, single reversal candles too weak; the RSI-reset idea now triggers Monthly leaders entries). The detection code is kept and can be re-enabled in SWING_DISABLED.</td></tr>
          <tr><td>Positional area</td><td>Positional and Fair value &amp; golden cross 50/200 play out over quarters, so they are shown at the end with their own scoreboards and never feed the swing Action Plan.</td></tr>
          <tr><td>Weekly orders</td><td>"Buy at the close" became a buy-limit at that close, valid 5 sessions (filled only on a return to it, never chased). Breakout buy-stops are stop-limits 1.5% above the trigger. Confirmation buy-stops last 5 sessions.</td></tr>
          <tr><td>Trade rules</td><td>Stops ≥ 4% (TP1 2R ≥ 8%, worth the costs of a $500 trade) and ≤ 10%. After TP1, the stop on the rest moves to entry. A trade that has not reached TP1 after 15 sessions is closed. No entry with earnings inside ~3 weeks. At most one counter-trend idea.</td></tr>
          <tr><td>Measurement</td><td>The trade log restarted on the audited logic (the old one is kept in data/trade_log_pre_audit.json). Scoreboards show average R over closed trades, compared with a random-entry baseline in Diagnostics. A section's record only moves the Action Plan after 30 closed trades.</td></tr>
        </tbody>
      </table>
    </div>
  </details>

  <details class="method-block">
    <summary>Signal quality rules applied to every section (Dec 2026 audit)</summary>
    <div class="method-body">
      <table class="method-table">
        <thead><tr><th>Rule</th><th>What it does, and the fault it fixes</th></tr></thead>
        <tbody>
          <tr><td>Genuine crosses only</td><td>An EMA cross counts only if the fast EMA had been under the slow EMA for a real phase before it: 20/50 ≥ 5 sessions and ≥ 0.5% below; 20/200 (golden cross, Recovery) ≥ 15 sessions and ≥ 1% below; 50/200 ≥ 20 sessions and ≥ 1% below. Before, a single bar touching the slow EMA counted, so EMAs that had been above for months were flagged as "fresh crosses from below". Recovery also only needed a touch anywhere in 30 sessions; it now needs a genuine cross in the last 15. Every cross shows its date.</td></tr>
          <tr><td>Completed sessions only</td><td>A bar dated today is dropped until 16:20 New York time. A scan run during the session (e.g. a manual run at 17:00 UTC) used to score a midday price as the "close".</td></tr>
          <tr><td>Stop hygiene</td><td>Every stop is at least 1 × ATR(14) below entry (tighter stops get hit by normal daily noise), and signals whose stop is more than 10% below entry (12% for positional, golden-cross and fair-value holds) are dropped instead of shown.</td></tr>
          <tr><td>Near support needs confirmation</td><td>Resting on support is not a buy signal by itself. Entry is a buy-stop just above today's high (valid 3 sessions), or the close if today already closed above yesterday's high.</td></tr>
          <tr><td>Like-for-like valuation</td><td>Forward P/E (analysts' adjusted EPS) is compared with the stock's own history (reported GAAP EPS) only when the two earnings figures are on a comparable basis, and only for companies with stable, positive earnings. Fair-value targets are capped at +40%.</td></tr>
          <tr><td>Breadth highs/lows</td><td>New 52-week highs and lows are counted over the last 10 sessions and small samples are pulled toward neutral, so a handful of new highs no longer scores 10/10.</td></tr>
          <tr><td>Independent self-check</td><td>Before publishing, every signal is re-tested with a second, separately written implementation (plain-loop EMA, RSI and Supertrend matching Pine's ta.ema / ta.rsi / ta.supertrend) plus basic trade rules. Any disagreement removes the signal; the list is in Diagnostics. Weekly quality lists are re-checked the same way each day.</td></tr>
        </tbody>
      </table>
    </div>
  </details>

  <details class="method-block">
    <summary>Bases at support (consolidation, double bottom) and VCP forming</summary>
    <div class="method-body">
      <p>All three are read from daily candles with one swing-point routine (a zigzag: a swing high/low counts once price
      reverses ≥ max(4%, 2 ATR) from it; 3% / 1.5 ATR for VCPs). Every row shows its dates and levels so you can check it on a chart,
      and the self-check re-reads those bars before publishing.</p>
      <table class="method-table">
        <thead><tr><th>Pattern</th><th>Rules</th></tr></thead>
        <tbody>
          <tr><td>Context (bases)</td><td>200 SMA rising over 20 sessions; consolidations need close above the 200 SMA; a double bottom's 2nd low must be ≥ 90% of the 200 SMA (a dip in an uptrend, not a collapse). RS ≥ 40.</td></tr>
          <tr><td>Consolidation at support</td><td>Longest window of 15–40 sessions with a high-to-low range ≤ 12%; the floor visited ≥ 2 times (separate visits within 1.5%); volume in the last 10 sessions ≤ 90% of the 50 sessions before the base; close in the lower 40% of the range.</td></tr>
          <tr><td>Double bottom</td><td>Two consecutive swing lows 15–50 sessions apart, within 3% of each other; the highest high between them (neckline) ≥ 8% above the lows; ≥ 10% decline into the first low; no close &gt; 3% below the lows since. Stages: at 2nd low (within 12 sessions, close within 6%), neckline buy-stop (close within 4% below the neckline), confirmed (first close above the neckline ≤ 5 sessions ago, ≤ 5% above it).</td></tr>
          <tr><td>Strong support</td><td>+10 when a horizontal level tested ≥ 3 times sits within 2% of the pattern's support, +8 when the 50 or 200 SMA does.</td></tr>
          <tr><td>VCP forming</td><td>Close &gt; 50 SMA &gt; 200 SMA, 200 SMA rising, RS ≥ 70. Base from the highest high of the last 65 sessions (≥ 20 sessions ago). ≥ 2 pullbacks, each ≤ 85% of the previous, the first ≤ 35%, the last ≤ 10%; each low higher than the last; pivot within 8% of the base high and within 25% of the 52-week high; close within 6% below the pivot; 10-day volume below the prior 50-day average.</td></tr>
        </tbody>
      </table>
      <p><strong>Scores.</strong> Bases (0–100): RS × 0.2, trend 15, support confluence 18, pattern quality up to 38 (lows within 1% / tight range, undercut shakeout, lighter volume on the 2nd low, floor touches, dry-up, base length), stage up to 10. VCP (0–100): RS × 0.25, number of contractions 15, final tightness 15, volume dry-up 15, distance to pivot 10, pivot near the 52-week high 10, base length 10.</p>
      <p><strong>Limits.</strong> Pattern recognition by rules will miss some patterns you would accept by eye, and occasionally accept an untidy one; check the dates on a chart. Double bottoms in this universe are rare (often 0–3 at a time). These patterns are only tested on simulated prices so far.</p>
    </div>
  </details>

  <details class="method-block">
    <summary>Fair value &amp; golden cross 50/200 (fundamentals first, forward P/E weighted most)</summary>
    <div class="method-body">
      <p>Each row carries a <b>type</b>: <span class="vt vt-fair">Fair value</span>, <span class="vt vt-gc">Golden cross 50/200</span> or <span class="vt vt-both">Both</span>. Every row must first pass the fundamentals gate.</p>
      <table class="method-table">
        <thead><tr><th>Step</th><th>Rule</th></tr></thead>
        <tbody>
          <tr><td>Fundamentally strong</td><td>ROE ≥ 10%, net margin &gt; 0, free cash flow &gt; 0, debt/equity ≤ 2×, revenue growth ≥ 0 (when reported), forward P/E between 0 and 60</td></tr>
          <tr><td>Own P/E history</td><td>Close at each fiscal year end ÷ that year's diluted EPS (Yahoo annual income statement) within the 3-year price history, plus today's trailing P/E. Points with P/E &gt; 150 or more than 4× away from today's are dropped (one-off charges, splits). Median of ≥ 3 points</td></tr>
          <tr><td>Fair value type</td><td>Forward P/E ≤ 1.00× its own historical median (or ≤ 20 when there is no usable history). The bar is 1.00×, not higher, because forward P/E already sits below trailing P/E for any company growing earnings; close ≥ 95% of the 200 SMA and ≤ 25% above it; daily RSI ≤ 70</td></tr>
          <tr><td>Golden cross 50/200 type</td><td>50 EMA crossed above the 200 EMA in the last 10 sessions; close above both; 50 EMA rising. Valuation is scored and shown; skipped if forward P/E &gt; 1.5× its history</td></tr>
          <tr><td>Both</td><td>Meets both tests: fairly valued <em>and</em> a fresh 50/200 cross (+10 points)</td></tr>
        </tbody>
      </table>
      <p><strong>Value score (0–100), forward P/E = 55 points.</strong> Forward P/E vs own history: ≤ 0.70× 30, ≤ 0.80× 24, ≤ 0.90× 16, ≤ 1.00× 8. Forward P/E level: ≤ 12 15, ≤ 18 11, ≤ 25 6. Forward vs trailing P/E (earnings expected to grow): ≤ 0.85 10, &lt; 1 5. The other 45: financial quality ÷ 2 (up to 20), PEG ≤ 1 8 / ≤ 1.5 5 / ≤ 2 2, FCF yield ≥ 5% 7 / ≥ 3% 4 / ≥ 1.5% 2, revenue growth ≥ 10% +5, above the 200 SMA +5. Golden crosses add freshness (≤ 3 days +20, ≤ 6 +12, ≤ 10 +6). Shown at score ≥ 45, top 10.</p>
      <p><strong>Plans.</strong> Fair value: market entry at the close; SL = higher of the 20-day low − 2% and close − 3 ATR, with at least 1.5 ATR and at most 15% of risk; TP1 2R; TP2 = fair price (forward EPS × own historical P/E, capped at +40%) when above TP1, else 3R. Golden cross: entry = cross-day close; SL = higher of 200 EMA at the cross − 3% and the 20-day low − 1%; TP1 2R; TP2 = the largest of 3R, the 52-week high and the fair price (capped at +40%); exit on a weekly close below the 200 EMA.</p>
      <p><strong>Caveats.</strong> A stock can be "cheap vs its own history" because its future is worse (falling forecasts, disruption): check why. Forward P/E rests on analyst estimates, which can be stale. Annual EPS includes one-off items. The section fills over the first 2–3 runs while EPS history is fetched (120 tickers per run, refreshed weekly). It overlaps with the Positional block, which uses a PEG-based test instead.</p>
    </div>
  </details>

  <details class="method-block">
    <summary>Fake-breakout detection, high-probability retests, liquidity filter, multi-timeframe RSI</summary>
    <div class="method-body">
      <p><strong>Liquidity filter (all sections).</strong> Before any pipeline runs, a ticker needs a price ≥ $10, a 20-session average volume ≥ 500K shares and average dollar volume ≥ $10M. Thin names produce unreliable breakouts, wide spreads and slippage. The funnel shows how many were dropped.</p>
      <p><strong>Fakeout risk badge.</strong> Every breakout is checked for warning signs. 0 flags = <span class="tag pos">Clean</span>, 1 = <span class="tag warn">Caution</span>, 2+ = <span class="tag neg">High risk</span> (hover or read the small text for the reasons).</p>
      <table class="method-table">
        <thead><tr><th>Flag</th><th>Meaning</th><th>Applies to</th></tr></thead>
        <tbody>
          <tr><td>Weak close / upper wick</td><td>Breakout day closed in the bottom half of its range: sellers rejected the move</td><td>Today + recent</td></tr>
          <tr><td>Marginal volume</td><td>Breakout volume under 2× average: little institutional commitment</td><td>Today + recent</td></tr>
          <tr><td>Extended &gt; 5% above level</td><td>Bought far above the pivot: poor risk/reward, prone to snap back</td><td>Today</td></tr>
          <tr><td>Gap-and-fade</td><td>Opened above the level, closed below the open</td><td>Today</td></tr>
          <tr><td>Adverse market regime</td><td>Weekly breadth &lt; 4: breakouts fail more often in weak tapes</td><td>Today</td></tr>
          <tr><td>No follow-through</td><td>Never got 3% above the level after breaking out</td><td>Recent</td></tr>
          <tr><td>Heavy selling since</td><td>A down day after the breakout traded more volume than the breakout day</td><td>Recent</td></tr>
          <tr><td>Back below level</td><td>Today's close is under the breakout level</td><td>Recent</td></tr>
        </tbody>
      </table>
      <p>Retest and Holding rows lose 5 score points per flag. Breakouts that close back below the level move to <strong>Fake / Failed Breakouts</strong> (Failing = below by &lt; 3%, Failed = below by &gt; 3%).</p>
      <p><strong><span class="tag hp">★ High probability</span> retest</strong> requires all of: the breakout level was an <em>old resistance</em> with ≥ 2 swing highs within 1.5% of it in the 120 sessions before the break; price broke it on volume, pulled back and is now retesting it as support; it closed up today (bounce); and it carries zero fakeout flags. These get +15 score, a gold row highlight, their own subsection, and the same highlight in Near Support when the support level is that broken resistance.</p>
      <p><strong>Multi-Timeframe RSI Momentum.</strong> RSI(14) on monthly and weekly closes both ≥ 60 (higher-timeframe trend strong), and daily RSI crossed from below 50 to ≥ 50 within the last 3 sessions, with volume on the cross day ≥ 1.0× its 20-session average. Gates: liquidity, behavioral, RS ≥ 60, sector ≤ 7. Score: monthly and weekly RSI above 60 (up to 15 each), cross freshness (today 20, 1d 15, 2d 10), cross-day volume (5–15), daily dip depth (≤ 40 +10, ≤ 45 +5), RS ÷ 2, sector, accumulation days. Price history is 3 years so monthly RSI has enough bars.</p>
    </div>
  </details>

  <details class="method-block">
    <summary>How Support &amp; Resistance, Break &amp; Retest, and Reversal sections work</summary>
    <div class="method-body">
      <p><strong>Shared quality base.</strong> These three sections scan every ticker, not just main trend-filter survivors, because their setups are often mid-pullback. Each ticker must still pass: no −10% gap-down in 20 sessions, and close above a 200 SMA that is higher than 20 sessions ago. Each section then applies its own RS and sector gates, a minimum score, and a display cap, so only the technically strongest names show.</p>

      <p><strong>Support &amp; Resistance levels.</strong> Swing highs and lows (5 bars each side) from the last 120 sessions are clustered: pivots within 1.5% merge into one horizontal level. A level needs ≥ 2 touches. Old highs and old lows are pooled, so a former ceiling can show up as today's floor (role reversal). "Near" = within 3%.</p>
      <table class="method-table">
        <thead><tr><th>Score component</th><th>Near Support</th><th>Near Resistance</th></tr></thead>
        <tbody>
          <tr><td>Closeness to level (≤ 1% / ≤ 2% / ≤ 3%)</td><td class="mono">20 / 15 / 10</td><td class="mono">20 / 15 / 10</td></tr>
          <tr><td>Touches (4 each, max 5)</td><td class="mono">up to 20</td><td class="mono">up to 20</td></tr>
          <tr><td>RS percentile ÷ 2</td><td class="mono">up to 50</td><td class="mono">up to 50</td></tr>
          <tr><td>Sector strength</td><td class="mono">up to 12</td><td class="mono">up to 12</td></tr>
          <tr><td>Volume dry-up (5d avg &lt; 80% of prior 20d)</td><td class="mono">+10</td><td class="mono">+10</td></tr>
          <tr><td>Level within 2% of 50 SMA</td><td class="mono">+10</td><td class="mono">—</td></tr>
          <tr><td>Momentum passes × 5 / accumulation days</td><td class="mono">—</td><td class="mono">up to 20 / up to 10</td></tr>
          <tr><td>Gates</td><td class="mono">RS ≥ 60, sector ≤ 6</td><td class="mono">RS ≥ 70, sector ≤ 6</td></tr>
        </tbody>
      </table>

      <p><strong>Break &amp; Retest.</strong> Finds the most recent close above the prior 55-session high on ≥ 1.5× volume, 1–20 sessions ago (same-day breakouts are in Today's Breakouts). It is a <em>retest</em> when price has pulled back ≥ 3% from its post-breakout high, a low in the last 3 sessions came within 2% of the breakout level, and today's close is still at or above the level. Otherwise it is <em>holding above</em>. A close more than 3% below the level marks a failed breakout, which is dropped. Score: retest 25 (holding 10), bounce today +10, breakout volume above 1.5× up to +15, freshness up to +10, extended &gt; 10% −10, plus RS ÷ 2, momentum × 5, sector. Gates: RS ≥ 70, sector ≤ 6.</p>

      <p><strong>Reversal Swing.</strong> A pullback inside an intact uptrend: down 5–25% from the 20-day high, RSI(14) at or below 40 within the last 5 sessions, and today's candle is a bullish engulfing, an outside reversal (undercut prior low, closed above prior high), or a hammer (lower wick ≥ 2× body, close in top third). Score: trigger 15–20, pullback depth in the 8–15% sweet spot +15, RSI rebound ≥ 5 points +10, pullback low within 2% of the 50 SMA +10, today's volume ≥ 1.2× average +10, plus RS ÷ 2 and sector. Gates: RS ≥ 55, sector ≤ 7. Entry = today's close, stop = 1% under the 5-day low, TP1 = 2R; the prior 20-day high is the natural target.</p>

      <p><strong>How these differ from existing sections:</strong> Watchlist triggers are simple 20/55-day highs; Near Resistance uses multi-touch horizontal levels. Recovery is a 20/200 EMA turnaround from a downtrend; Reversal Swing is a short pullback inside an existing uptrend. These sections are recomputed from price history each day and are not archived.</p>
    </div>
  </details>

  <details class="method-block">
    <summary>How Recovery Setups are built and scored</summary>
    <div class="method-body">
      <p>Recovery surfaces stocks "coming out of correction" — the 20 EMA has recently crossed above the 200 EMA from below and the 20 EMA is still close to the 200 EMA (not yet extended). These are classic turnaround setups: a stock went through a correction, found a bottom, and is now rebuilding its uptrend.</p>
      <p><strong>Entry conditions (all must hold):</strong></p>
      <ul>
        <li>20 EMA currently above 200 EMA</li>
        <li>20 EMA within 10% above 200 EMA (not yet extended)</li>
        <li>Crossover from below happened within the last 30 trading days</li>
        <li>20 EMA is rising (compared to 5 bars ago)</li>
        <li>No -10% gap-down in last 20 sessions (behavioral filter)</li>
        <li>Momentum confluence ≥ 3 of 4</li>
      </ul>
      <p><strong>Looser gates than other sections:</strong> Recovery accepts <strong>RS ≥ 60</strong> (not 85) and <strong>sector top 7</strong> (not 4). Why: a stock that just emerged from a correction has not yet rebuilt its relative strength — if we required RS ≥ 85, we'd never catch the turnaround at the inflection point, only after it had already run.</p>
      <p><strong>Recovery score (0 to ~142):</strong></p>
      <table class="method-table">
        <thead><tr><th>Component</th><th class="num">Points</th></tr></thead>
        <tbody>
          <tr><td>Freshness (days since cross)</td><td class="num mono">+30 if ≤ 5d, +25 if ≤ 10d, +15 if ≤ 20d, +5 if ≤ 30d</td></tr>
          <tr><td>Closeness (gap between EMAs)</td><td class="num mono">+20 if ≤ 3%, +15 if ≤ 5%, +10 if ≤ 7%, +5 if ≤ 10%</td></tr>
          <tr><td>RS strength</td><td class="num mono">rs_percentile ÷ 2, up to +50</td></tr>
          <tr><td>Momentum confluence passes</td><td class="num mono">+5 per check, up to +20</td></tr>
          <tr><td>Sector strength bonus</td><td class="num mono">+2 per rank above 7, up to +12</td></tr>
          <tr><td>Accumulation days</td><td class="num mono">+1 per day, up to +10</td></tr>
        </tbody>
      </table>
      <p><strong>How to read the row:</strong></p>
      <ul>
        <li><strong>Cross Age</strong> — days since 20 EMA crossed 200 EMA. Smaller = fresher = better. Highlighted green if ≤ 5 days.</li>
        <li><strong>EMA Gap</strong> — how far 20 EMA sits above 200 EMA. Smaller = closer to inflection point = better. Highlighted green if ≤ 3%.</li>
        <li><strong>Trade entry mechanics:</strong> look for the first pullback into the 20 EMA, or wait for a close above the recent swing high. Stop below the 200 EMA (or below recent swing low). Target: measured move from the correction depth, or trail with the 20 EMA.</li>
      </ul>
      <p><strong>Why this fills a gap:</strong> Breakouts and Supertrend both require strength (recent highs, trending long). Recovery catches names BEFORE they get strong — the turnaround phase. These setups can have outsized reward if the recovery continues, but have higher failure rates than confirmed breakouts, so size smaller.</p>
    </div>
  </details>

  <details class="method-block">
    <summary>How the Swing-Ready Watchlist is built and scored</summary>
    <div class="method-body">
      <p>The watchlist surfaces stocks that passed every quality gate (trend, behavioral, momentum confluence, RS percentile, sector regime) but <em>didn't</em> trigger any breakout pattern today. These are "stalking list" setups — quality candidates waiting for the trigger. Entering on the trigger (via buy-stop or alert) often gives better R:R than chasing a breakout already in motion.</p>
      <p><strong>Watchlist score (0 to ~112):</strong></p>
      <table class="method-table">
        <thead><tr><th>Component</th><th class="num">Points</th></tr></thead>
        <tbody>
          <tr><td>RS strength (percentile vs eligible pool)</td><td class="num mono">rs_percentile ÷ 2, up to +50</td></tr>
          <tr><td>Momentum confluence passes</td><td class="num mono">+5 per check (RSI, ADX, Weekly MACD, 52W pos), up to +20</td></tr>
          <tr><td>Sector strength bonus</td><td class="num mono">+2 per sector rank above 7, up to +12</td></tr>
          <tr><td>Accumulation days (IBD-style, last 25 sessions)</td><td class="num mono">+2 per day, cap at +20</td></tr>
          <tr><td>52W range position bonus</td><td class="num mono">+10 if in top 25% of 52W range</td></tr>
        </tbody>
      </table>
      <p><strong>Pending Trigger / Stop / TPs:</strong> the Trigger is the nearest resistance (20-day high; 55-day as fallback). Stop and TPs are computed from the trigger using the same logic as a fired breakout (stop = tighter of 7% below trigger or 20-day swing low; TP1 = 2R, TP2 = 3R). These are inactive until price actually breaks the Trigger — set alerts and let the setup come to you.</p>
      <p><strong>Recent Quality Watchlist (history)</strong> aggregates the past 7 days (rolling week) of watchlist entries. Only tickers whose peak watchlist score ever hit 70+ in that window are eligible. Composite ranking (keep score) adds bonuses for recency, repeat appearances, and accumulation.</p>
      <p><strong>What to look for:</strong></p>
      <ul>
        <li><strong>% to Go</strong> close to 0 (e.g., &lt; 3%): the trigger is imminent — prime alert candidate</li>
        <li><strong>AccDays ≥ 7:</strong> clear institutional accumulation under the surface</li>
        <li><strong>Repeat appearances</strong> on the history view: setup has been building for weeks</li>
      </ul>
    </div>
  </details>
</section>
"""


# ============================================================================
# Top-level renderer
# ============================================================================

# Category colours (one per strategy family)
PANEL_COLORS = {
    "breakout": "#2A6FDB", "watch": "#138A8A", "retest": "#C8961E", "trend": "#7B4FBF",
    "pullback": "#2E7D5B", "recovery": "#D9731A", "positional": "#1F3A5F", "diag": "#6B6B75",
    "ema2050": "#6B8E23", "earlyrev": "#8D4E2A", "value": "#A33A5A", "leaders": "#7A5C00",
    "bases": "#3D6E99",
}

CATEGORY_GUIDE = {
    "value": (
        "Fundamentally strong companies (ROE ≥ 10%, profitable, positive free cash flow, debt/equity ≤ 2×, revenue not "
        "shrinking) judged against their OWN past: today's forward P/E vs the stock's median P/E over the last ~3 fiscal "
        "years. Forward P/E carries 55 of the 100 valuation points. Each row is typed: Fair value (forward P/E at or below its "
        "history, price near or above the 200 SMA), Golden cross 50/200 (50 EMA crossed above the 200 EMA in the last 10 "
        "sessions, price above both) or Both.",
        "POSITIONAL, not part of the swing Action Plan. Weeks-to-months holds. Fair value: enter at the close, SL under the 20-day low (1.5–3 ATR, max 15%), TP1 2R, TP2 = "
        "fair price (forward EPS × its historical P/E). Golden cross: enter at the cross-day close (skip if > 3% above it), "
        "SL = higher of 200 EMA − 3% and 20-day low − 1%, exit on a weekly close below the 200 EMA. 'Both' rows are the "
        "strongest. Check the latest filings and the earnings date before buying."),
    "earlyrev": (
        "Early bottoms in financially solid companies (ROE ≥ 10%, profitable, positive free cash flow, debt/equity ≤ 2×). "
        "⚠ Warning = a new 10-day low that pierces the lower band (20 EMA − 2 ATR) with ≥ 3 of 5 clues: RSI ≤ 30, rejection "
        "wick, close back inside the band, bullish RSI divergence, volume spike. BUY = a close above the warning candle's "
        "high within 5 bars. Weekly or monthly trend must still point up (a dip inside a bigger uptrend, not a falling knife).",
        "BUY rows: a buy-limit (↓) at the BUY close, valid all week. ⚠ rows: a buy-stop (↑) at the warning high. SL just "
        "under the lowest low since the warning (≥ 4%); TP1 2R / TP2 3R. A close below the warning low cancels the setup. "
        "Counter-trend and still on probation: the Action Plan takes at most ONE of these at a time."),
    "ema2050": (
        "Liquid stocks in an uptrend whose 20 EMA made a genuine cross above its 50 EMA in the last 5 sessions (it "
        "had been under the 50 EMA for ≥ 5 sessions and ≥ 0.5% below it; 1–3 day dips are whipsaws and ignored). "
        "Uptrend = price above a rising 200 SMA and the 50 EMA above the 200 EMA, so the cross marks the end of a dip "
        "inside a bigger uptrend. The cross date is shown so you can check it on TradingView. Each signal is logged for 45 days and its "
        "outcome tracked, so the scoreboard shows whether it is working.",
        "Entry = cross-day close (skip if price is already > 3% above it). Stop = 10-day swing low − 1%, at least 1 ATR "
        "and at most 2.5 ATR below entry; signals with a stop > 10% away are dropped. Take partial profit at TP1 (2R), the rest at TP2 (3R); exit early on a daily close below the 50 EMA. "
        "Expect more false signals than the gated sections; prefer names that also appear elsewhere (coloured rows)."),
    "breakout": (
        "Stocks clearing a 20/55/252-day high, horizontal resistance or a volatility contraction today on ≥ 1.5× volume, "
        "with top-15% relative strength, 4/4 momentum and a strong sector.",
        "Enter near the close or next session if price holds above the breakout level. Skip High fakeout risk rows or "
        "anything > 5% above the level. Use the shown stop; take partial profits at TP1 (2R)."),
    "watch": (
        "Everything breakout-related in one list. Coiling: quality names just under a trigger (20/55-day high), under a "
        "horizontal resistance tested ≥ 2 times AND tight (10-day range ≤ 8% or volatility contracting), or forming a VCP "
        "(2–4 pullbacks that each get shallower, e.g. 20% → 11% → 5%, on drying-up volume). Triggered: names that broke out "
        "today on ≥ 1.5× volume with top-15% relative strength.",
        "Coiling rows: place the buy-stop-LIMIT (↑) at the weekend; it fills only if price trades through the trigger without "
        "gapping more than 1.5% above it, so you never chase. Triggered rows: a buy-limit at the breakout close (↓), filled "
        "only on a pullback to it. Valid ≥ 5 sessions, stops ≥ 4% (TP1 ≥ 8%), TP1 2R / TP2 3R from the fill."),
    "bases": (
        "Stocks in an uptrend (rising 200 SMA) sitting on a strong support and building a base: a tight consolidation "
        "(sideways ≤ 12% for 3–8 weeks, floor tested ≥ 2×, volume drying up, price back in the lower 40% of the range) or a "
        "double bottom (two lows within 3%, 3–10 weeks apart, ≥ 8% rally between them). Support is marked stronger when "
        "a 3+ touch level or the 50/200 SMA sits within 2%. Dates are shown so you can check each pattern on a chart.",
        "At support / at 2nd low: buy only once the bounce confirms (buy-stop above today's high, valid 5 sessions, or a "
        "buy-limit at the close if it already closed above yesterday's high); SL 1.5% under the support. Double-bottom "
        "'neckline ↑': buy-stop 0.5% above the neckline (valid 10 sessions), SL under the 2nd low. Confirmed: buy-limit at the "
        "close, SL 3% under the neckline. Stops ≥ 4%; TP1 2R; TP2 = the measured move or 3R. On probation (new section)."),
    "retest": (
        "Recent breakouts (last 20 sessions): pullbacks to the old breakout level (the lowest-risk entry), names still "
        "holding above, and failed breakouts. ★ = old resistance tested ≥ 2× now holding as support, bounced today.",
        "Retests: a buy-limit (↓) at the retest close, valid all week, SL just under the retest low (≥ 4%), TP1 2R / TP2 3R; "
        "prefer ★ and 'Bounce today'. Holders: a buy-limit 1% above the breakout level waits for the retest, SL 3% under "
        "the level. Never buy from the Avoid list."),
    "trend": (
        "Daily Supertrend (ATR 10 × 2.5) long flips from the last 5 sessions, in liquid stocks above a rising 200 SMA. A flip "
        "only counts if the short phase before it lasted ≥ 3 bars (1–2 day dips are ignored as whipsaws). The flip date is "
        "shown, so you can check it on TradingView. Same settings as the Positional Trading Tool.",
        "Enter at the close, ideally within ~3 days of the flip. SL = the Supertrend line (trail it up daily and exit on a "
        "close below it); TP1 2R / TP2 3R of the initial risk. Older flips are for riding, not new entries."),
    "pullback": (
        "Buying dips inside uptrends: price resting on tested support, bullish reversal candles after a 5–25% pullback, "
        "and RSI resets (monthly & weekly RSI > 60, daily RSI back above 50).",
        "Near-support names get a buy-stop (↑) just above today's high, valid 3 sessions: you only buy once price "
        "confirms the bounce (or at the close if today already closed above yesterday's high). Reversal candles and RSI "
        "resets enter at the close. Stops sit under the level or the 5-day low, never inside one day's range (≥ 1 ATR). "
        "Short-term counter-trend, so size smaller than breakouts."),
    "recovery": (
        "Stocks coming out of a correction: the 20 EMA made a genuine cross above the 200 EMA in the last 15 sessions "
        "(after ≥ 15 sessions and ≥ 1% below it, so a touch-and-lift is not counted) and is still within 10% of it. The "
        "cross date is shown so you can check it. Looser RS gates, because relative strength is still rebuilding.",
        "Higher reward, higher failure rate. Entry at the close (or better on a pullback to the 20 EMA); SL = higher of "
        "200 EMA − 3% and the 20-day low − 1%; TP1 2R / TP2 3R. Size small."),
    "positional": (
        "Profitable, cash-generative, moderately levered companies at PEG ≤ 2, in a long-term uptrend but not stretched "
        "(≤ 15% above the 200 SMA, RSI ≤ 65). Plus golden crosses: the 20 EMA crossed above the 200 EMA in the last "
        "10 sessions in a fundamentally sound, fairly valued company. Fundamentals from Yahoo, refreshed weekly.",
        "POSITIONAL, not part of the swing Action Plan. Weeks-to-months holds. Build in tranches near the 50 SMA add zone; stop 3% under the 200 SMA. Golden cross: "
        "enter at the cross-day close or on a pullback to the 20 EMA; stop = higher of 200 EMA − 3% and 20-day low − 1%; "
        "TP1 2R, TP2 = 52-week high or 3R; exit on a weekly close below the 200 EMA. Verify filings first."),
}


def _sc(r: dict) -> float:
    for k in ("score", "watchlist_score", "supertrend_score", "recovery_score", "best_score"):
        if r.get(k) is not None:
            return float(r[k])
    return 0.0


# (setup label, entry key, stop key, target key) per today-table kind
_TODAY_FIELDS = {
    "breakout":   ("Triggered today", "entry",   "stop",             "tp1"),
    "watchlist":  ("Trigger",         "trigger", "stop_pending",     "tp1_pending"),
    "resistance": ("Resistance",      "level",   "support_below",    None),
    "high_prob":  ("★ Retest",        "close",   "stop",             "tp1"),
    "retest":     ("Retest",          "close",   "stop",             "tp1"),
    "holding":    ("Holding",         "close",   "breakout_level",   None),
    "supertrend": ("ST flip",         "close",   "supertrend_level", None),
    "support":    ("Support",         "close",   "stop",             "target"),
    "reversal":   ("Reversal",        "entry",   "stop",             "tp1"),
    "mtf_rsi":    ("RSI reset",       "entry",   "stop",             "tp1"),
    "recovery":   ("Recovery",        "close",   "long_ema",         None),
    "positional": ("Positional",      "close",   "stop",             "target"),
    "golden_cross": ("Golden ×",      "entry",   "stop",             "tp1"),
    "ema2050":    ("20/50 ×",         "entry",   "stop",             "tp1"),
    "early_reversal": ("Reversal",    "entry",   "stop",             "tp1"),
    "fair_value": ("Fair value",      "close",   "stop",             "tp1"),
    "golden_cross_50": ("GC 50/200",  "entry",   "stop",             "tp1"),
    "base_support": ("Base",          "close",   "stop",             "tp1"),
    "vcp":        ("VCP",             "pivot",   "stop",             "tp1"),
}
# (label, level key) per weekly-list kind
_WEEK_FIELDS = {
    "breakout":   ("Breakout",   "peak_entry"),
    "watchlist":  ("Trigger",    "peak_trigger"),
    "supertrend": ("ST flip",    "peak_close"),
    "recovery":   ("Recovery",   "peak_close"),
}


_STATUS_CLS = {"Open": "st-open", "TP1 hit": "st-tp1", "TP2 hit": "st-tp2", "Stopped": "st-stop",
               "Pending": "st-pend", "Expired": "st-exp", "Time exit": "st-exp"}
_STATUS_SHORT = {"TP1 hit": "✓ TP1", "TP2 hit": "✓ TP2", "Stopped": "✗ SL", "Pending": "Pending", "Expired": "Expired",
                 "Time exit": "⏱ Time"}


def _trade_chip(c: dict) -> str:
    """Outcome of this ticker's logged trade for this section (from the trade log)."""
    t = c.get("trade")
    if not t or not t.get("status"):
        return ""
    st = t["status"]
    label = _STATUS_SHORT.get(st)
    if st == "Open":
        res = t.get("result_pct")
        if t.get("days", 0) == 0:
            label = "New"          # logged today, no bars since the signal yet
        else:
            label = (f"Open {0.0 if abs(res) < 0.05 else res:+.1f}%") if res is not None else "Open"
    tip = (f"Logged {t.get('signal_date', '')}: {t.get('entry_type', 'market').replace('_', '-')} entry {t.get('entry')}, "
           f"SL {t.get('stop')}, TP1 {t.get('tp1')}, TP2 {t.get('tp2')} → {st}"
           + (f" on {t['exit_date']}" if t.get("exit_date") else "")
           + (f", result {(0.0 if abs(t['result_pct']) < 0.05 else t['result_pct']):+.1f}%" if t.get("result_pct") is not None else ""))
    return f'<span class="st {_STATUS_CLS.get(st, "st-open")}" title="{escape(tip)}">{escape(label)}</span>'


def _live_chip(c: dict) -> str:
    """Live status of a weekly quality-list name: is its plan still tradeable today?"""
    lv = c.get("live")
    if not lv:
        return ""
    pl = c.get("plan") or {}
    tip = {"Buy zone": "Signal still valid: price is within 3% of the planned entry and above the stop.",
           "Order pending": "The buy-stop / buy-limit has not been reached yet and has not expired.",
           "No plan": "Archived before plans were stored; no levels to check."}.get(lv["label"], "")
    if lv["label"].startswith("Extended"):
        tip = f"Already ran past the entry. Wait for a pullback towards {pl.get('entry', '')} rather than chasing."
    if lv["label"].startswith("✓"):
        tip = "Target already reached since the pick date: this one worked, but the easy entry is gone."
    return f'<span class="st {lv["cls"]}" title="{escape(tip)}">{escape(lv["label"])}</span>'


def _plan_line(c: dict) -> str:
    pl = c.get("plan")
    if not pl:
        return ""
    order = {"market": "Entry", "buy_stop": "Buy-stop", "buy_limit": "Buy-limit"}[pl.get("entry_type", "market")]
    return (f'<span class="plan"><span class="k">{order}</span> {pl["entry"]:.2f} · <span class="k">SL</span> {pl["stop"]:.2f} '
            f'· <span class="k">TP</span> {pl["tp1"]:.2f} / {pl["tp2"]:.2f} · <span class="k">risk</span> {pl["risk_pct"]:.1f}%</span>')


def _status_chip(status: str | None) -> str:
    return f'<span class="st {_STATUS_CLS.get(status or "Open", "st-open")}">{escape(status or "Open")}</span>'


def _ret(v: float | None) -> str:
    if v is None:
        return "—"
    if abs(v) < 0.05:
        v = 0.0
    return f'<span class="{"pos-ret" if v >= 0 else "neg-ret"}">{v:+.1f}%</span>'


def _scoreboard(sb: dict | None, label: str) -> str:
    if not sb or not sb.get("signals"):
        return (f'<div class="scoreboard"><b>{label}</b>: no logged trades yet. Every recommendation shown here is '
                f'logged and tracked for {sb.get("days", 45) if sb else 45} days.</div>')
    hr = f'{sb["hit_rate"]}%' if sb.get("hit_rate") is not None else "—"
    return (f'<div class="scoreboard"><b>{label}</b> · last {sb["days"]} days: {sb["signals"]} trades · '
            f'{_status_chip("TP2 hit")} {sb["tp2_hit"]} {_status_chip("TP1 hit")} {sb["tp1_hit"]} '
            f'{_status_chip("Stopped")} {sb["stopped"]} {_status_chip("Open")} {sb["open"]} '
            f'{_status_chip("Pending")} {sb["pending"]} {_status_chip("Expired")} {sb["expired"]} '
            f'{_status_chip("Time exit")} {sb.get("time_exit", 0)} · '
            f'hit rate (TP1+ of resolved) <b>{hr}</b> · avg result <b>{_ret(sb.get("avg_result"))}</b> · '
            f'avg R of {sb.get("closed", 0)} closed <b>{_fmt(sb.get("avg_r"), "+.2f")}</b>'
            + (' <span class="dim">(judge after 30 closed)</span>' if sb.get("closed", 0) < 30 else "") + '</div>')


_STRAT_LABELS = {"baseline": "Random baseline", "breakout": "Breakout", "watchlist": "Watchlist", "resistance": "Near resistance",
                 "retest": "Break & retest", "holding": "Holding above", "supertrend": "Supertrend",
                 "support": "Near support", "reversal": "Reversal", "mtf_rsi": "MTF RSI", "recovery": "Recovery",
                 "positional": "Positional", "golden_cross": "Golden cross", "ema2050": "20/50 cross", "leader": "Monthly leader",
                 "early_reversal": "Early reversal", "fair_value": "Fair value", "golden_cross_50": "Golden cross 50/200",
                 "base_support": "Base at support", "vcp": "VCP forming",
                 "mom_breakout": "Base breakout", "mom_pullback": "RSI(2) pullback",
                 "ma_pullback": "Bounce off 50/100/200-day"}


def _mini_log(rows: list[dict], cap: int = 8) -> str:
    if not rows:
        return '<div class="more">No trades logged yet.</div>'
    body = "".join(
        f'<tr><td class="tk">{escape(r["ticker"])}</td><td><span class="setup">{escape(_STRAT_LABELS.get(r["strategy"], r["strategy"]))}</span></td>'
        f'<td class="num mono">{escape(r["signal_date"][5:])}</td><td>{_status_chip(r.get("status"))}</td>'
        f'<td class="num mono">{_ret(r.get("result_pct"))}</td></tr>' for r in rows[:cap])
    more = f'<div class="more">+{len(rows) - cap} more in Full detail</div>' if len(rows) > cap else ""
    return ('<table class="mini"><thead><tr><th>Ticker</th><th>Setup</th><th class="num">Signal</th>'
            f'<th>Status</th><th class="num">Result</th></tr></thead><tbody>{body}</tbody></table>{more}')


def _render_signal_log_table(rows: list[dict]) -> str:
    if not rows:
        return _empty("No trades logged yet for this section.")
    order = {"market": "Market", "buy_stop": "Buy-stop", "buy_limit": "Buy-limit"}
    body = "".join(f"""
<tr>
  <td class="mono">{escape(r["signal_date"])}</td><td class="ticker">{_tk(r, compact=True)}</td>
  <td><span class="setup">{escape(_STRAT_LABELS.get(r["strategy"], r["strategy"]))}</span></td>
  <td>{order.get(r.get("entry_type", "market"), "Market")}</td>
  <td class="num mono">{_fmt(r["entry"], ".2f")}</td><td class="num mono">{_fmt(r["stop"], ".2f")}</td>
  <td class="num mono">{_fmt(r["tp1"], ".2f")}</td><td class="num mono">{_fmt(r["tp2"], ".2f")}</td>
  <td class="mono">{escape(r.get("fill_date") or "—")}</td>
  <td>{_status_chip(r.get("status"))}</td><td class="mono">{escape(r.get("exit_date") or "—")}</td>
  <td class="num mono">{r.get("days", 0)}</td><td class="num mono">{_fmt(r.get("current"), ".2f")}</td>
  <td class="num mono">{_ret(r.get("result_pct"))}</td><td class="num mono">{_ret(r.get("max_gain_pct"))}</td>
</tr>""" for r in rows)
    return f"""
<table class="candidates">
  <thead><tr><th>Signal date</th><th>Ticker</th><th>Setup</th><th>Order</th><th class="num">Entry</th>
  <th class="num">SL</th><th class="num">TP1</th><th class="num">TP2</th><th>Filled</th><th>Status</th>
  <th>Resolved</th><th class="num">Days</th><th class="num">Current</th><th class="num">Result</th>
  <th class="num">Max gain</th></tr></thead>
  <tbody>{body}</tbody>
</table>
<p class="dim" style="font-size:11px;margin-top:6px;">Levels are frozen on the signal day. Market orders fill at the
signal close; buy-stop and buy-limit orders stay Pending until price reaches the entry, and expire after 10 sessions.
After the fill: a stop touch before TP1 = ✗ Stopped (stop checked first on a bar touching both); TP1 = ✓ TP1 (half banked,
the rest runs with no stop counted); TP2 = ✓ TP2. Result = Stopped: SL vs entry; TP2: TP2 vs entry; TP1: half at TP1 and
half at the latest close; Open: latest close vs entry.</p>
"""


_CLUE_SHORT = [("rsi_oversold", "RSI≤30"), ("rejection_wick", "Wick"), ("back_inside_band", "Inside band"),
               ("rsi_divergence", "Divergence"), ("volume_spike", "Vol spike")]


def _render_earlyrev_table(rows: list[dict]) -> str:
    if not rows:
        return _empty("No early-reversal warnings or fresh BUY confirmations in financially solid names today.")
    body = []
    for r in rows:
        if r["status"] == "confirmed":
            status = (f'<span class="tag pos">BUY</span> <span class="dim">confirmed {escape(r["confirm_date"][5:])}'
                      f' ({r["confirm_age"]}d ago)</span>')
            order, entry = "Market", r["entry"]
        else:
            when = "warned today" if r["bars_since"] == 0 else f'day {r["bars_since"]} of 5'
            status = (f'<span class="tag warn">⚠ Warning</span> <span class="dim">{when}, '
                      f'fails below {_fmt(r["fail"], ".2f")}</span>')
            order, entry = "Buy-stop ↑", r["trigger"]
        clues = " ".join(f'<span class="{"tag pos" if r["clues"].get(k) else "dim"}" style="font-size:10px">'
                         f'{"✓" if r["clues"].get(k) else "·"} {lbl}</span>' for k, lbl in _CLUE_SHORT)
        arrow = lambda d: ('<span style="color:var(--sig-pos)">▲</span>' if d == 1 else
                           '<span style="color:var(--sig-neg)">▼</span>' if d == -1 else '<span class="dim">—</span>')
        de = "—" if r.get("debt_to_equity") is None else f'{r["debt_to_equity"] / 100:.2f}×'
        body.append(f"""
<tr>
  <td class="ticker">{_tk(r)}</td>
  <td class="{_score_class(r["score"])} num mono">{_fmt(r["score"], ".0f")}</td>
  <td>{status}</td>
  <td class="mono">{escape(r["warning_date"])}</td>
  <td class="num mono">{r["clue_count"]}/5<br>{clues}</td>
  <td class="num">W {arrow(r.get("htf_weekly"))} · M {arrow(r.get("htf_monthly"))}</td>
  <td class="num mono">{_pct(r.get("roe"))} · {_pct(r.get("profit_margin"))} · {de}</td>
  <td>{order}</td>
  <td class="num mono">{_fmt(entry, ".2f")}</td><td class="num mono">{_fmt(r["stop"], ".2f")}</td>
  <td class="num mono">{_fmt(r["tp1"], ".2f")}</td><td class="num mono">{_fmt(r["tp2"], ".2f")}</td>
  <td class="num mono">{r["risk_atr"]:.1f} ATR</td>
  <td>{_render_sector_cell(r.get("sector", ""), r.get("sector_rank"))}</td>
</tr>""")
    return f"""
<table class="candidates">
  <thead><tr><th>Ticker</th><th class="num">Score</th><th>Status</th><th>Warning bar</th><th class="num">Clues</th>
  <th class="num">Higher TFs</th><th class="num">ROE · margin · D/E</th><th>Order</th><th class="num">Entry</th>
  <th class="num">SL</th><th class="num">TP1 (2R)</th><th class="num">TP2 (3R)</th><th class="num">Risk</th><th>Sector</th></tr></thead>
  <tbody>{"".join(body)}</tbody>
</table>
<p class="dim" style="font-size:11px;margin-top:6px;">Ported from the Reversal Wave Toolkit script (long side, daily candles). Warning bar = a new
10-day low below the 20 EMA − 2 ATR band with ≥ 3 clues. BUY = close above that bar's high within 5 bars; a close below its
low cancels it. Higher TFs = the script's ALMA wave trend on the last completed weekly (W) and monthly (M) bar; at least one
must be ▲. SL = lowest low since the warning − 0.1 ATR (minimum 0.5 ATR of risk); setups needing more than 3 ATR are skipped.</p>
"""


_VT_CLS = {"Fair value": "vt-fair", "Golden cross 50/200": "vt-gc", "Both": "vt-both"}
_VAL_CLS = {"Below history": "pos", "In line": "pos", "Above history": "warn", "Well above history": "neg",
            "No reliable history": ""}


def _render_value_table(rows: list[dict]) -> str:
    if not rows:
        return _empty("No fundamentally strong, fairly valued names or fresh 50/200 golden crosses today "
                      "(or fundamentals and EPS history are still being cached; this fills in over the first 2–3 runs).")
    sm = lambda x: f'<br><span class="dim nw" style="font-size:10px">{x}</span>'
    body = []
    for r in rows:
        pl = r.get("plan") or {}
        vt = r.get("value_type", "")
        if r.get("hist_pe"):
            lo, hi = r.get("hist_pe_range") or (None, None)
            rng = f' ({lo:.0f}–{hi:.0f})' if lo is not None else ""
            if r.get("pe_basis") == "trailing":
                pe_cell = (f'trailing <b>{_fmt(r.get("trailing_pe"), ".1f")}</b> vs {r["hist_pe"]:.1f} = <b>{r["pe_ratio_vs_hist"]:.2f}×</b>'
                           + sm(f'fwd {_fmt(r.get("forward_pe"), ".1f")} not comparable (fwd EPS {r.get("eps_step") or 0:.2f}× GAAP)'))
            else:
                pe_cell = (f'<b>{_fmt(r.get("forward_pe"), ".1f")}</b> vs {r["hist_pe"]:.1f} = <b>{r["pe_ratio_vs_hist"]:.2f}×</b>'
                           + sm(f'own median{rng}, {r.get("hist_pe_points", 0)} pts'))
        else:
            why_no = "EPS unstable / cyclical" if not r.get("eps_stable") else "too few years"
            pe_cell = f'<b>{_fmt(r.get("forward_pe"), ".1f")}</b>' + sm(f"no reliable history ({why_no})")
        cross = "—"
        if r.get("cross_date"):
            cross = ('<span class="streak">today</span>' if r["cross_age"] == 0 else f'{r["cross_age"]}d ago') + sm(escape(r["cross_date"][5:]))
        de = "—" if r.get("debt_to_equity") is None else f'{r["debt_to_equity"] / 100:.2f}×'
        peg = "—" if not r.get("peg") else f'{r["peg"]:.2f}'
        fair = "—" if not r.get("fair_price") else _fmt(r["fair_price"], ".2f") + sm(
            ("≥ " if r.get("upside_capped") else "") + _ret(r.get("upside_pct")) + (" (capped)" if r.get("upside_capped") else ""))
        e_mark = {"buy_stop": "↑", "buy_limit": "↓"}.get(pl.get("entry_type"), "")
        body.append(f"""
<tr>
  <td class="ticker">{_tk(r)}</td>
  <td><span class="vt {_VT_CLS.get(vt, "")}">{escape(vt)}</span></td>
  <td class="{_score_class(r["score"])} num mono nw">{_fmt(r["score"], ".0f")}{sm(f'P/E {r.get("forward_pe_pts", 0)}/55')}</td>
  <td class="nw"><span class="tag {_VAL_CLS.get(r.get("valuation_label"), "")}">{escape(r.get("valuation_label", ""))}</span></td>
  <td class="num mono nw">{pe_cell}</td>
  <td class="num mono nw">{_fmt(r.get("trailing_pe"), ".1f")}{sm("PEG " + peg)}</td>
  <td class="num mono nw">{_pct(r.get("roe"))} · {_pct(r.get("profit_margin"))}{sm(f'FCF {_pct(r.get("fcf_yield"), 1)} · rev {_pct(r.get("revenue_growth"))} · D/E {de}')}</td>
  <td class="num mono nw">{cross}</td>
  <td class="num mono nw">{r["pct_above_200"]:+.1f}%</td>
  <td class="num mono nw">{e_mark}{_fmt(pl.get("entry"), ".2f")}{sm("now " + _fmt(r.get("close"), ".2f"))}</td>
  <td class="num mono nw">{_fmt(pl.get("stop"), ".2f")}{sm(_fmt(pl.get("risk_pct"), ".1f") + "%")}</td>
  <td class="num mono nw">{_fmt(pl.get("tp1"), ".2f")}{sm(_fmt(pl.get("tp2"), ".2f"))}</td>
  <td class="num mono nw">{fair}</td>
  <td>{_render_sector_cell(r.get("sector", ""), r.get("sector_rank"))}</td>
</tr>""")
    return f"""
<div style="overflow-x:auto">
<table class="candidates">
  <thead><tr><th>Ticker</th><th>Type</th><th class="num">Score</th><th>Valuation</th>
  <th class="num">Fwd P/E vs own history</th><th class="num">Trailing P/E<br>PEG</th>
  <th class="num">ROE · margin<br>FCF · rev · D/E</th><th class="num">50/200<br>cross</th><th class="num">vs 200<br>SMA</th>
  <th class="num">Entry</th><th class="num">SL<br>risk</th><th class="num">TP1 (2R)<br>TP2</th>
  <th class="num">Fair price<br>upside</th><th>Sector</th></tr></thead>
  <tbody>{"".join(body)}</tbody>
</table>
</div>
<p class="dim" style="font-size:11px;margin-top:6px;">Own historical P/E = median of (close at each fiscal year end ÷ that
year's diluted EPS) over the last ~3 years plus today's trailing P/E; outliers (P/E &gt; 150, or 4× away from today's) are
dropped. History is only used when annual EPS stayed positive and within 2× (no cyclicals or one-off swings), and forward
P/E is only compared with it when analysts' forward EPS is 0.85–1.40× the reported (GAAP) trailing EPS; otherwise the
comparison uses trailing P/E (same GAAP basis) at half weight. Fair price = EPS on the same basis × that historical P/E,
capped at +40%. "No reliable history" rows count as fair only at a forward P/E ≤ 20 with comparable earnings bases.
Golden-cross rows valued &gt; 1.5× their history are skipped.</p>
"""


def _render_bases_table(rows: list[dict]) -> str:
    if not rows:
        return _empty("No consolidations or double bottoms on strong support in uptrending stocks today.")
    sm = lambda x: f'<br><span class="dim nw" style="font-size:10px">{x}</span>'
    body = []
    for r in rows:
        pl = r.get("plan") or {}
        e_mark = {"buy_stop": "↑", "buy_limit": "↓"}.get(pl.get("entry_type"), "")
        if r.get("pattern") == "Double bottom":
            line1 = "lows {} {:.2f} · {} {:.2f} ({:+.1f}%)".format(
                r["low1_date"][5:], r["low1"], r["low2_date"][5:], r["low2"], r["lows_diff_pct"])
            line2 = "neckline {:.2f} ({}) · +{:.0f}% between".format(r["neckline"], r["neckline_date"][5:], r["peak_pct"])
            what = "Double bottom" + sm(line1) + sm(line2)
            qual = ("undercut shakeout · " if r.get("undercut") else "") + (
                "vol at 2nd low {:.2f}× the 1st".format(r["vol_ratio_lows"]) if r.get("vol_ratio_lows") else "")
        else:
            line1 = "since {} ({} sessions) · range {:.1f}%".format(r["base_start"][5:], r["base_len"], r["range_pct"])
            line2 = "{:.2f}–{:.2f} · floor tested {}×".format(r["support"], r["base_high"], r["floor_touches"])
            what = "Consolidation" + sm(line1) + sm(line2)
            qual = "volume {:.2f}× pre-base".format(r["dry_up_ratio"]) + (" · bounced today" if r.get("bounce_today") else "")
        stage = escape(r.get("stage", ""))
        valid = "valid {} sessions".format(pl["expiry_sessions"]) if pl.get("expiry_sessions") else "at the close"
        notes = escape(", ".join(r.get("support_notes") or [])) or "pattern low only"
        body.append(f"""
<tr>
  <td class="ticker">{_tk(r)}</td>
  <td class="nw">{what}</td>
  <td class="nw"><span class="tag">{stage}</span>{sm(escape(qual)) if qual else ""}</td>
  <td class="{_score_class(r["score"])} num mono">{_fmt(r["score"], ".0f")}</td>
  <td class="num mono nw">{_fmt(r.get("support"), ".2f")}{sm(notes)}</td>
  <td class="num mono">{_fmt(r.get("close"), ".2f")}</td>
  <td class="num mono nw">{e_mark}{_fmt(pl.get("entry"), ".2f")}{sm(valid)}</td>
  <td class="num mono nw">{_fmt(pl.get("stop"), ".2f")}{sm(_fmt(pl.get("risk_pct"), ".1f") + "%")}</td>
  <td class="num mono nw">{_fmt(pl.get("tp1"), ".2f")}{sm(_fmt(pl.get("tp2"), ".2f"))}</td>
  <td class="num mono">{_fmt(r.get("rs_percentile"), ".0f")}</td>
  <td>{_render_sector_cell(r.get("sector", ""), r.get("sector_rank"))}</td>
</tr>""")
    return f"""
<div style="overflow-x:auto"><table class="candidates">
  <thead><tr><th>Ticker</th><th>Pattern (check on chart)</th><th>Stage</th><th class="num">Score</th>
  <th class="num">Support<br>confluence</th><th class="num">Close</th><th class="num">Entry</th><th class="num">SL<br>risk</th>
  <th class="num">TP1 (2R)<br>TP2</th><th class="num">RS</th><th>Sector</th></tr></thead>
  <tbody>{"".join(body)}</tbody>
</table></div>"""


def _render_vcp_table(rows: list[dict]) -> str:
    if not rows:
        return _empty("No VCPs forming in leading stocks today.")
    sm = lambda x: f'<br><span class="dim nw" style="font-size:10px">{x}</span>'
    body = []
    for r in rows:
        pl = r.get("plan") or {}
        cs = " → ".join("{:.0f}%".format(d) for d in r.get("contractions") or [])
        base_txt = "base since {} ({} sessions)".format(r["base_start"][5:], r["base_len"])
        piv_txt = "{} · {:.1f}% away".format(r["pivot_date"][5:], r["dist_to_pivot_pct"])
        valid = "valid {} sessions".format(pl.get("expiry_sessions", 10))
        body.append(f"""
<tr>
  <td class="ticker">{_tk(r)}</td>
  <td class="nw">{cs}{sm(base_txt)}</td>
  <td class="{_score_class(r["score"])} num mono">{_fmt(r["score"], ".0f")}</td>
  <td class="num mono nw">{r["pivot"]:.2f}{sm(piv_txt)}</td>
  <td class="num mono nw">{r["last_low"]:.2f}{sm(r["last_low_date"][5:])}</td>
  <td class="num mono">{r["dry_up_ratio"]:.2f}×</td>
  <td class="num mono">{r["pivot_from_high"]:.1f}%</td>
  <td class="num mono nw">↑{_fmt(pl.get("entry"), ".2f")}{sm(valid)}</td>
  <td class="num mono nw">{_fmt(pl.get("stop"), ".2f")}{sm(_fmt(pl.get("risk_pct"), ".1f") + "%")}</td>
  <td class="num mono nw">{_fmt(pl.get("tp1"), ".2f")}{sm(_fmt(pl.get("tp2"), ".2f"))}</td>
  <td class="num mono">{_fmt(r.get("rs_percentile"), ".0f")}</td>
  <td>{_render_sector_cell(r.get("sector", ""), r.get("sector_rank"))}</td>
</tr>""")
    return f"""
<div style="overflow-x:auto"><table class="candidates">
  <thead><tr><th>Ticker</th><th>Contractions</th><th class="num">Score</th><th class="num">Pivot</th>
  <th class="num">Last low</th><th class="num">Volume<br>vs prior</th><th class="num">Pivot below<br>52W high</th>
  <th class="num">Buy-stop</th><th class="num">SL<br>risk</th><th class="num">TP1 (2R)<br>TP2</th><th class="num">RS</th><th>Sector</th></tr></thead>
  <tbody>{"".join(body)}</tbody>
</table></div>"""


def _render_ema2050_table(rows: list[dict]) -> str:
    if not rows:
        return _empty("No 20/50 EMA crosses in uptrending stocks in the last 5 sessions.")
    body = "".join(f"""
<tr>
  <td class="ticker">{_tk(r)}</td>
  <td class="num mono">{'<span class="streak">today</span>' if r["cross_age"] == 0 else f'{r["cross_age"]}d ago'}</td>
  <td class="num mono">{_fmt(r["ema20"], ".2f")}</td><td class="num mono">{_fmt(r["ema50"], ".2f")}</td>
  <td class="num mono">+{r["gap_pct"]:.2f}%</td>
  <td class="num mono">{_fmt(r["entry"], ".2f")}</td><td class="num mono">{_fmt(r["close"], ".2f")}</td>
  <td class="num mono">{_ret(r["from_entry_pct"])}</td>
  <td class="num mono">{_fmt(r["stop"], ".2f")}</td><td class="num mono">{r["risk_pct"]:.1f}%</td>
  <td class="num mono">{_fmt(r["tp1"], ".2f")}</td><td class="num mono">{_fmt(r["tp2"], ".2f")}</td>
  <td class="num mono">{"—" if r.get("pct_above_200") is None else f'{r["pct_above_200"]:+.1f}%'}</td>
  {_rs_cell(r.get("rs_percentile"))}
  <td>{_render_sector_cell(r.get("sector", ""), r.get("sector_rank"))}</td>
</tr>""" for r in rows)
    return f"""
<table class="candidates">
  <thead><tr><th>Ticker</th><th class="num">Crossed</th><th class="num">20 EMA</th><th class="num">50 EMA</th>
  <th class="num">Gap</th><th class="num">Entry (cross close)</th><th class="num">Current</th><th class="num">vs entry</th>
  <th class="num">Stop</th><th class="num">Risk</th><th class="num">TP1 (2R)</th><th class="num">TP2 (3R)</th>
  <th class="num">vs 200 SMA</th><th class="num">RS</th><th>Sector</th></tr></thead>
  <tbody>{body}</tbody>
</table>
<p class="dim" style="font-size:11px;margin-top:6px;">Uptrend filter: close above a rising 200 SMA and the 50 EMA above the
200 EMA. No other quality gates: RS and sector are shown for context only.
Signals that have already hit their stop are removed from this list (they stay in the log).
Skip names already &gt; 3% above the entry (chasing). Exit rule: daily close back below the 50 EMA.</p>
"""


def _render_golden_table(rows: list[dict]) -> str:
    if not rows:
        return _empty("No fresh golden crosses in fundamentally sound, fairly valued names "
                      "(or their fundamentals are still being cached).")
    body = []
    for r in rows:
        peg = "—" if r.get("peg_used") is None else f'{r["peg_used"]:.2f}'
        body.append(f"""
<tr>
  <td class="ticker">{_tk(r)}</td>
  <td class="{_score_class(r["score"])} num mono">{_fmt(r["score"], ".0f")}</td>
  <td class="num mono">{'<span class="streak">today</span>' if r["cross_age"] == 0 else f'{r["cross_age"]}d ago'}</td>
  <td><span class="tag {'pos' if r["valuation_label"] == 'Undervalued' else ''}">{escape(r["valuation_label"])}</span></td>
  <td class="num mono">{_fmt(r.get("forward_pe"), ".1f")}</td><td class="num mono">{peg}</td>
  <td class="num mono">{_pct(r.get("roe"))}</td><td class="num mono">{r["rsi"]:.0f}</td>
  <td class="num mono">{_fmt(r["entry"], ".2f")}</td><td class="num mono">{_fmt(r["close"], ".2f")}</td>
  <td class="num mono">{_ret(r["from_entry_pct"])}</td><td class="num mono">{_fmt(r["ema20"], ".2f")}</td>
  <td class="num mono">{_fmt(r["stop"], ".2f")}</td><td class="num mono">{r["risk_pct"]:.1f}%</td>
  <td class="num mono">{_fmt(r["tp1"], ".2f")}</td><td class="num mono">{_fmt(r["tp2"], ".2f")}</td>
  <td>{_render_sector_cell(r.get("sector", ""), r.get("sector_rank"))}</td>
</tr>""")
    return f"""
<table class="candidates">
  <thead><tr><th>Ticker</th><th class="num">Score</th><th class="num">Crossed</th><th>Valuation</th>
  <th class="num">Fwd P/E</th><th class="num">PEG</th><th class="num">ROE</th><th class="num">RSI</th>
  <th class="num">Entry (cross close)</th><th class="num">Current</th><th class="num">vs entry</th>
  <th class="num">Add zone (20 EMA)</th><th class="num">Stop</th><th class="num">Risk</th>
  <th class="num">TP1 (2R)</th><th class="num">TP2</th><th>Sector</th></tr></thead>
  <tbody>{"".join(body)}</tbody>
</table>
<p class="dim" style="font-size:11px;margin-top:6px;">Golden cross = 20 EMA crossed above the 200 EMA from below in
the last 10 sessions, price above both EMAs, 20 EMA rising, RSI &gt; 50, plus the Positional quality and fair-value gates.
Stop = higher of (200 EMA at the cross − 3%) and (20-day low − 1%). TP2 = 52-week high or 3R, whichever is larger.
Exit rule: weekly close back below the 200 EMA.</p>
"""


def _mini_today(items: list[tuple[str, dict]], cap: int = 10) -> str:
    if not items:
        return '<div class="more">Nothing today.</div>'
    items = sorted(items, key=lambda kv: _sc(kv[1]), reverse=True)
    rows = []
    for kind, r in items[:cap]:
        label = _TODAY_FIELDS[kind][0]
        if kind == "supertrend" and r.get("days_since_flip") is not None:
            label = f'ST flip {r["days_since_flip"]}d ago'
        elif kind == "golden_cross" and r.get("cross_date"):
            label = f'20/200 × {r["cross_date"][5:]}'
        elif kind == "ema2050" and r.get("cross_date"):
            label = f'20/50 × {r["cross_date"][5:]}'
        elif kind == "recovery" and r.get("recovery_cross_date"):
            label = f'20/200 × {r["recovery_cross_date"][5:]}'
        elif kind == "fair_value":
            up = r.get("upside_pct")
            label = "Fair value" + (f' · {"≥" if r.get("upside_capped") else ""}{up:.0f}% to fair' if up else "")
        elif kind == "golden_cross_50":
            label = (f'Both · 50/200 × {r.get("cross_date", "")[5:]}' if r.get("value_type") == "Both"
                     else f'50/200 × {r.get("cross_date", "")[5:]}')
        elif kind == "base_support":
            pat = "Double bottom" if r.get("pattern") == "Double bottom" else "Base"
            st = {"At 2nd low": "at 2nd low", "Neckline buy-stop": "neckline ↑", "Confirmed": "confirmed",
                  "At support": "at support"}.get(r.get("stage"), "")
            label = f"{pat} · {st}"
        elif kind == "vcp":
            cs = r.get("contractions") or []
            label = f'VCP {len(cs)}T · last {cs[-1]:.0f}%' if cs else "VCP"
        elif kind == "early_reversal":
            age = r.get("confirm_age", 0)
            label = ((f'Rev BUY {age}d ago' if age else "Rev BUY today") if r.get("status") == "confirmed"
                     else f'⚠ Warn, {r.get("bars_left", 0)}d left')
        pl = r.get("plan") or {}
        tr_cls = ' class="hp"' if r.get("high_probability") else ""
        e_mark = {"buy_stop": "↑", "buy_limit": "↓"}.get(pl.get("entry_type"), "")
        rows.append(
            f'<tr{tr_cls}><td class="tk">{_tk(r, compact=True)}</td><td><span class="setup">{label}</span></td>'
            f'<td class="num mono">{_sc(r):.0f}</td><td class="num mono">{e_mark}{_fmt(pl.get("entry"), ".2f")}</td>'
            f'<td class="num mono">{_fmt(pl.get("stop"), ".2f")}</td>'
            f'<td class="num mono tp">{_fmt(pl.get("tp1"), ".2f")}<br><span class="dim">{_fmt(pl.get("tp2"), ".2f")}</span></td></tr>')
    more = f'<div class="more">+{len(items) - cap} more in Full detail</div>' if len(items) > cap else ""
    return ('<table class="mini"><thead><tr><th>Ticker</th><th>Setup</th><th class="num">Score</th>'
            '<th class="num">Entry</th><th class="num">SL</th><th class="num">TP1<br>TP2</th></tr></thead>'
            f'<tbody>{"".join(rows)}</tbody></table>{more}'
            '<div class="more">↑ = buy-stop (enter only if price rises to it) · ↓ = buy-limit (enter on a pullback to it)</div>')


def _mini_week(items: list[tuple[str, dict]], today_str: str, cap: int = 8) -> str:
    """Compact weekly quality list. Rows arrive already ranked (actionable first)."""
    if not items:
        return '<div class="more">No names have reached the quality bar this week yet.</div>'
    items = sorted(items, key=lambda kv: (not (kv[1].get("live") or {}).get("actionable", False),
                                          -kv[1].get("keep_score", _sc(kv[1]))))
    rows = []
    for kind, r in items[:cap]:
        if kind == "setup":   # short labels keep the compact list inside its column
            label, level = _TODAY_FIELDS.get(r["setup"], (_SETUP_LABELS.get(r["setup"], r["setup"]),))[0], r.get("level")
            if r.get("value_type") == "Both":
                label = "Both (GC + fair)"
            if r.get("setup") == "base_support" and r.get("pattern"):
                label = "Double bottom" if r["pattern"] == "Double bottom" else "Base at support"
        else:
            label, lk = _WEEK_FIELDS[kind]
            level = r.get(lk)
            if kind == "supertrend" and r.get("flip_date"):
                label = f'ST flip {r["flip_date"][5:]}'
        pl = r.get("plan") or {}
        e_mark = {"buy_stop": "↑", "buy_limit": "↓"}.get(pl.get("entry_type"), "")
        entry = f'{e_mark}{_fmt(pl.get("entry"), ".2f")}' if pl else _fmt(level, ".2f")
        tr_cls = ' class="hp"' if r.get("high_probability") else ""
        pick = r.get("best_score_date", "")
        pick_html = '<span class="streak">today</span>' if pick == today_str else escape(pick[5:])
        rows.append(
            f'<tr{tr_cls}><td class="tk">{_tk(r, compact=True)}</td><td><span class="setup">{escape(label)}</span></td>'
            f'<td class="num mono">{_sc(r):.0f}</td><td class="num mono">×{r.get("appearances", 1)}</td>'
            f'<td class="num mono">{pick_html}</td><td class="num mono">{entry}</td>'
            f'<td class="num mono">{_fmt(pl.get("stop"), ".2f")}</td></tr>')
    more = f'<div class="more">+{len(items) - cap} more in Full detail</div>' if len(items) > cap else ""
    return ('<table class="mini"><thead><tr><th>Ticker</th><th>Setup</th><th class="num">Best</th>'
            '<th class="num">Seen</th><th class="num">Picked</th><th class="num">Entry</th><th class="num">SL</th></tr></thead>'
            f'<tbody>{"".join(rows)}</tbody></table>{more}')


def _category(cid: str, title: str, today_items: list, week_items: list, detail_html: str,
              today_str: str, avoid: list[dict] | None = None, week_html: str | None = None,
              week_title: str = "This week's quality list", week_n: int | None = None) -> str:
    summary, how = CATEGORY_GUIDE[cid]
    avoid_html = ""
    if avoid:
        avoid_html = ('<div class="avoid"><b>Avoid (failed breakouts):</b> '
                      + ", ".join(escape(a["ticker"]) for a in avoid) + "</div>")
    return f"""
<section class="cat" id="p-{cid}" style="--pc:{PANEL_COLORS[cid]}">
  <div class="cat-head"><span class="c-title">{title}</span>
    <span class="c-counts">today {len(today_items)} · {"history" if week_html else "this week"} {week_n if week_n is not None else len(week_items)}</span></div>
  <div class="cat-grid">
    <div class="cat-guide"><h4>What it is</h4><p>{escape(summary)}</p><h4>How to use it</h4><p>{escape(how)}</p></div>
    <div class="cat-col today"><h4>Today <span class="n">{len(today_items)}</span></h4>{_mini_today(today_items)}{avoid_html}</div>
    <div class="cat-col week"><h4>{week_title} <span class="n">{week_n if week_n is not None else len(week_items)}</span></h4>{week_html if week_html is not None else _mini_week(week_items, today_str)}</div>
  </div>
  <details class="detail"><summary>Full detail tables</summary><div class="detail-body">{detail_html}</div></details>
</section>"""


def _render_health(h: dict | None) -> str:
    """One-line data summary on every report, plus an amber banner on WARN runs.
    (FAIL runs never publish, so they never reach this function.)"""
    if not h:
        return ""
    nd = ", ".join(h.get("no_data", [])) or "none"
    exp = h.get("expected_date")
    line = (f'<div class="health">Data: <span class="{"ok" if h["level"] == "ok" else ""}">'
            f'{"OK" if h["level"] == "ok" else "Partial"}</span> · {h["fetched"]}/{h["eligible"]} tickers downloaded '
            f'({h["fetch_rate"]}%) · latest market bar {escape(h["reference_date"])}'
            + (f' (expected {escape(exp)})' if exp and exp != h["reference_date"] else "")
            + f' · {len(h.get("stale", []))} stale · {len(h.get("repaired", []))} broken bars removed'
            + f' · {len(h.get("volume_filled", []))} volume filled · no data: {escape(nd)}</div>')
    info = "".join(f'<div class="health" style="opacity:.8">ℹ {escape(i)}</div>' for i in h.get("info", []))
    if h["level"] != "warn":
        return line + info
    items = "".join(f"<li>{escape(w)}</li>" for w in h.get("warn", []))
    head = ("⚠ This report is a session behind." if h.get("behind") else "⚠ Partial data in this run.")
    return (f'<div class="health-banner"><b>{head}</b> The report is usable; details:<ul>{items}</ul></div>{line}{info}')


_ORDER_LABEL = {"market": "Market", "buy_stop": "Buy-stop ↑", "buy_limit": "Buy-limit ↓"}
# Which strategy block each Action Plan idea comes from (for the deep-dive link)
_STRATEGY_BLOCK = {"breakout": "watch", "watchlist": "watch", "resistance": "watch", "retest": "retest",
                   "holding": "retest", "supertrend": "trend", "support": "pullback", "reversal": "pullback",
                   "mtf_rsi": "pullback", "recovery": "recovery", "positional": "positional",
                   "golden_cross": "positional", "ema2050": "ema2050", "early_reversal": "earlyrev", "leader": "leaders", "base_support": "bases", "vcp": "watch",
                   "fair_value": "value", "golden_cross_50": "value", "mom_breakout": "breakout", "mom_pullback": "momentum", "ma_pullback": "momentum"}


_ML_CLS = {"Breaking out": "go", "Buy zone: bounce off 20 EMA": "go", "RSI reset: daily back above 50": "go", "Near 20 EMA: wait for bounce": "wait",
           "Extended: wait for pullback": "wait",
           "Below 20 EMA: wait to reclaim": "wait", "Holding trend": "wait", "At 50 SMA: watch only": "watch"}


def _render_monthly_leaders(ml: dict | None, track_html: str = "") -> str:
    """Top panel: this month's leader shortlist, fixed between monthly selections."""
    if not ml:
        return ""
    rows = ml.get("rows", [])
    active = [r for r in rows if not r.get("removed_on")]
    month_name = pd_month(ml["month"])
    body = []
    for r in sorted(rows, key=lambda x: (bool(x.get("removed_on")), x.get("rank", 99))):
        out = bool(r.get("removed_on"))
        pl = r.get("plan") or {}
        if out:
            status = f'<span class="mls out">Removed {escape(r["removed_on"][5:])}</span><br><span class="dim" style="font-size:10px">{escape(r.get("removed_reason", ""))}</span>'
            order = "—"
        else:
            st = r.get("state", "")
            status = f'<span class="mls {_ML_CLS.get(st, "watch")}">{escape(st)}</span>'
            if pl:
                mark = {"buy_stop": "Buy-stop ↑ ", "buy_limit": "Buy-limit ↓ "}.get(pl.get("entry_type"), "Entry ")
                exp = " · valid {} sessions".format(pl["expiry_sessions"]) if pl.get("expiry_sessions") else ""
                order = (f'{mark}<b>{pl["entry"]:.2f}</b> · SL {pl["stop"]:.2f} · TP1 {pl["tp1"]:.2f} · TP2 {pl["tp2"]:.2f}'
                         f'<br><span class="dim" style="font-size:10px">risk {pl["risk_pct"]:.1f}%{exp}</span>')
            elif r.get("no_plan_reason"):
                order = f'<span class="dim">No order: {escape(r["no_plan_reason"])}</span>'
            else:
                order = '<span class="dim">No order today</span>'
        notes = []
        if r.get("kept"):
            notes.append('<span class="mlk" title="Was already on last month\'s list and still ranks inside the top 20">kept</span>')
        if r.get("earnings_soon"):
            notes.append(f'<span class="mlk" style="color:#9B2C22;border-color:#E3A29B">earnings {escape(r["next_earnings"][5:])}</span>')
        for fl in r.get("flags") or []:
            notes.append(f'<span class="mlk">{escape(fl)}</span>')
        if not r.get("fund_known", True):
            notes.append('<span class="mlk" title="Fundamentals not cached at selection: scored neutral">no fundamentals</span>')
        body.append(f"""
<tr class="{'out' if out else ''}">
  <td class="num">{r.get("rank", "")}</td>
  <td class="tk">{_tk(r, compact=True)}<br><span class="dim" style="font-size:10px">{escape((r.get("name") or "")[:22])}</span></td>
  <td>{status}</td>
  <td>{order}</td>
  <td class="num">{_ret(r.get("return_pct"))}<br><span class="dim" style="font-size:10px">from {_fmt(r.get("entry_close"), ".2f")}</span></td>
  <td class="num">{_fmt(r.get("score"), ".0f")}</td>
  <td class="num">{_fmt(r.get("rs_rating"), ".0f")}</td>
  <td class="num">{_fmt(r.get("vs_spy_3m"), "+.1f")}% · {_fmt(r.get("vs_spy_6m"), "+.1f")}%</td>
  <td class="num">{_fmt(r.get("smoothness"), ".2f")}</td>
  <td class="num">{_fmt(r.get("pct_from_high"), "+.1f")}%</td>
  <td>{"".join(notes)}</td>
</tr>""")
    table = (f"""<table class="ml"><thead><tr><th class="num">#</th><th>Ticker</th><th>Today</th><th>Order (if you want in)</th>
<th class="num">Since pick</th><th class="num">Score</th><th class="num">RS</th><th class="num">vs SPY 3m · 6m</th>
<th class="num">Trend R²</th><th class="num">From 52W high</th><th>Notes</th></tr></thead><tbody>{"".join(body)}</tbody></table>"""
             if rows else _empty("No stock passed every leadership gate at the last selection. That happens in weak markets; "
                                 "the list stays empty until the next selection."))
    lr, sr = ml.get("list_return_pct"), ml.get("spy_return_pct")
    pool = ml.get("pool") or {}
    funnel = (f'{pool.get("measured", 0)} liquid stocks measured → {pool.get("template", 0)} in a stage-2 uptrend → '
              f'{pool.get("beats_spy", 0)} beat SPY over 3 and 6 months → {pool.get("rs", 0)} with RS ≥ 70 → '
              f'{pool.get("base_ok", 0)} base intact → {pool.get("fund_ok", 0)} fundamentals OK → top {ml.get("size")} picked')
    hist_rows = "".join(
        f'<tr><td>{escape(h["month"])}</td><td class="num">{_ret(h.get("list_return_pct"))}</td>'
        f'<td class="num">{_ret(h.get("spy_return_pct"))}</td>'
        f'<td>{"beat SPY" if (h.get("list_return_pct") or 0) > (h.get("spy_return_pct") or 0) else "lagged SPY"}</td>'
        f'<td>{escape(", ".join(m["ticker"] + (" ✗" if m.get("removed_on") else "") for m in h.get("members", [])))}</td></tr>'
        for h in ml.get("history", []))
    hist_html = (f'<table class="ml"><thead><tr><th>Month</th><th class="num">List (equal weight)</th><th class="num">SPY</th>'
                 f'<th>Result</th><th>Members (✗ = removed mid-month)</th></tr></thead><tbody>{hist_rows}</tbody></table>'
                 if hist_rows else '<p class="dim">The first completed month appears here after the next selection.</p>')
    changes = []
    if ml.get("dropped"):
        changes.append(f'Dropped at this selection: {escape(", ".join(ml["dropped"]))}.')
    if ml.get("reserve"):
        changes.append(f'Next in line (not added mid-month): {escape(", ".join(ml["reserve"]))}.')
    rebuilt = " · <b>new list today</b>" if ml.get("rebuilt_today") else ""
    if ml.get("as_of", ml["month"])[:7] != ml["month"]:
        rebuilt += f" · picked late in {escape(month_name)}, kept until {escape(ml.get('next_rebalance', ''))} (lists live ≥ 10 sessions)"
    return f"""
<section class="cat" id="p-leaders" style="--pc:{PANEL_COLORS['leaders']};margin-top:-6px">
  <div class="cat-head"><span class="c-title">Monthly leaders · {escape(month_name)}</span>
    <span class="c-counts">{len(active)} of {ml.get("size")} active · selected {escape(ml["selected_on"])} ({escape(ml.get("regime", ""))} market){rebuilt}</span></div>
  <div class="ml-sched">
    <div>List since selection<b>{_ret(lr)}</b></div>
    <div>SPY since selection<b>{_ret(sr)}</b></div>
    <div>Sessions held<b>{ml.get("sessions_held", 0)}</b></div>
    <div>Next selection<b>{escape(ml.get("next_rebalance", ""))}</b></div>
  </div>
  <div class="ml-wrap">{table}
    <p class="dim" style="font-size:11px;margin:8px 0 0">These are the month's strongest stocks, not buy signals by
    themselves. Buy one only when <b>Today</b> is green (a pullback to a rising 20 EMA, or a breakout on volume). When it is
    amber, place the order shown and let price come to you. A ticker from this list that also appears in the Action Plan
    gets +8 conviction there.</p>
  </div>
  <details class="detail"><summary>How the list is picked, and when it changes</summary><div class="detail-body" style="font-size:12px;line-height:1.55">
    <p><b>Gates (all must pass):</b> liquid; stage-2 uptrend (close &gt; 50 SMA &gt; 150 SMA &gt; 200 SMA, 200 SMA rising,
    ≥ 30% above the 52-week low and within 25% of the high); 3- and 6-month return above SPY; RS rating ≥ 70 (weighted
    3/6/9/12-month momentum, percentile of the universe); no more than 25% off the 3-month high; not unprofitable and revenue
    not shrinking (when fundamentals are cached).</p>
    <p><b>Score (0–100):</b> RS rating 30 · risk-adjusted momentum (6-month return ÷ volatility) 20 · trend smoothness
    (R² of the 6-month price trend) 15 · accumulation (50-day up/down volume) 10 · revenue/earnings growth, ROE and
    margin 15 · closeness to the 52-week high 10. Minus 6 if &gt; 25% above the 50 SMA, minus 6 if up &gt; 30% in a month
    (parabolic moves make poor swing entries). Max 2 per sector once your CSV has sectors.</p>
    <p><b>When it changes.</b> Once a month, on the first completed session of the month, and only if the current list is
    at least 10 sessions old (a list first built late in a month is kept through the next one). Size follows the market:
    8 names when Favorable, 6 Neutral, 4 Adverse. <b>Hysteresis:</b> a member that still ranks in the top 20 keeps its
    place, so the list only turns over when leadership really changes. <b>Mid-month:</b> names are only removed, never
    added. Removal happens after two closes below the 50 SMA, a close more than 12% under the high since selection, or a
    gap down of 8% or more. If a selection day's scan fails, the next healthy run makes the selection.</p>
    <p><b>Entries.</b> Green = a trigger today: a breakout above the 20-day high on ≥ 1.3× volume, a pullback that
    touched the rising 20 EMA in the last 3 sessions and closed up above it today, or an RSI reset (weekly and monthly
    RSI above 60, daily RSI back above 50 within 3 sessions). Green orders are buy-limits at the trigger close, valid a week. Green rows and the "below 20 EMA" buy-stop
    go to the Action Plan and the trade log; amber "wait" orders stay in this panel. Green: market at the close; stop = higher of the 50 SMA − 1% and entry − 2.5 ATR (at least 1 ATR,
    at most 10%); TP1 2R, TP2 3R. Extended: buy-limit at the 20 EMA (valid 5 sessions). Below the 20 EMA: buy-stop above
    today's high (valid 3 sessions).</p>
    <p class="dim">{funnel}. {" ".join(changes)}</p>
    <h3 class="subsection">Past months</h3>{hist_html}
    {track_html}
  </div></details>
</section>"""


def pd_month(ym: str) -> str:
    import calendar
    y, m = ym.split("-")
    return f"{calendar.month_name[int(m)]} {y}"


# ============================================================================
# STRATEGY v3 blocks: market switch, momentum setups, evidence
# ============================================================================

CSS_V3 = """
.sw { border-radius: 12px; padding: 12px 18px; margin: 0 0 18px; display: flex; flex-wrap: wrap; gap: 8px 26px; align-items: center; border: 2px solid; }
.sw.on { background: #E8F6EE; border-color: #2E9E5B; } .sw.caution { background: #FFF6E0; border-color: #C8961E; }
.sw.off { background: #FDECEA; border-color: #C0392B; }
.sw .state { font-size: 20px; font-weight: 800; letter-spacing: 0.02em; }
.sw.on .state { color: #17663A; } .sw.caution .state { color: #8A6200; } .sw.off .state { color: #A93226; }
.sw .what { font-size: 13px; font-weight: 600; }
.sw .checks { font-size: 12px; color: var(--muted); display: flex; flex-wrap: wrap; gap: 4px 14px; }
.sw .ok { color: #17663A; } .sw .no { color: #A93226; }
.navlink { display: inline-block; font-size: 13px; font-weight: 700; padding: 6px 12px; border-radius: 8px; background: #1F3A5F; color: #fff !important; text-decoration: none; }
.navlink:hover { opacity: 0.9; }
.vd { display: inline-block; font-size: 11px; font-weight: 800; padding: 2px 8px; border-radius: 4px; color: #fff; }
.vd.pass { background: #2E9E5B; } .vd.fail { background: #A93226; } .vd.na { background: #9AA0AA; }
.checklist { list-style: none; padding: 0; margin: 6px 0 10px; font-size: 12px; }
.checklist li { margin: 2px 0; }
.ev-grid { display: grid; grid-template-columns: 1fr 1fr; gap: 16px; }
@media (max-width: 900px) { .ev-grid { grid-template-columns: 1fr; } }
.ev-card { border: 1px solid var(--rule); border-radius: 10px; padding: 10px 12px; }
.ev-card h4 { margin: 0 0 6px; font-size: 14px; }
table.ev { width: 100%; border-collapse: collapse; font-size: 12px; }
table.ev th { text-align: right; font-size: 10px; text-transform: uppercase; color: var(--muted); padding: 4px 6px; border-bottom: 1px solid var(--rule); }
table.ev th:first-child, table.ev td:first-child { text-align: left; }
table.ev td { text-align: right; padding: 4px 6px; border-bottom: 1px solid var(--rule); white-space: nowrap; }
table.ev tr.hl td { font-weight: 700; background: #F4F7FB; }
.caveat { font-size: 11.5px; color: var(--muted); line-height: 1.45; }
.blocked { font-size: 12px; background: #FFF6E0; border-left: 4px solid #C8961E; padding: 6px 10px; margin: 6px 0 10px; border-radius: 4px; }
.pos { color: #17663A; } .neg { color: #A93226; }
"""


def _n(x, fmt="{:.2f}", dash="—"):
    return dash if x is None else fmt.format(x)


def _sgn(x, fmt="{:+.2f}", suffix=""):
    if x is None:
        return "—"
    cls = "pos" if x > 0 else "neg" if x < 0 else ""
    return f'<span class="{cls}">{fmt.format(x)}{suffix}</span>'


def _render_switch(strategy: dict | None) -> str:
    if not strategy:
        return ""
    sw = strategy["switch"]
    st = sw["state"]
    what = {"ON": f"Uptrend: up to {sw['cap']} swing positions.",
            "CAUTION": f"Mixed tape: at most {sw['cap']} swing positions, best setups only.",
            "OFF": "Downtrend: no new swing trades. Manage open positions and stay in cash."}[st]
    checks = " ".join(f'<span class="{"ok" if v else "no"}">{"✓" if v else "✗"} {escape(k)}</span>' for k, v in sw["checks"].items())
    spy, qqq = sw["spy"], sw.get("qqq") or {}
    lv = (f'SPY {spy["close"]:.2f} · 50d {spy["sma50"]:.2f} · 200d {spy["sma200"]:.2f}'
          + (f' &nbsp;|&nbsp; QQQ {qqq["close"]:.2f} · 200d {qqq["sma200"]:.2f}' if qqq else ""))
    return f"""
<section class="sw {st.lower()}" id="market-switch">
  <div><div class="state">MARKET SWITCH: {st}</div><div class="what">{what}</div></div>
  <div><div class="checks">{checks}</div><div class="checks">{lv}</div></div>
  <div style="margin-left:auto"><a class="navlink" href="positional.html">Positional strategy (3-12 months) →</a></div>
</section>"""


def _verdict_chip(v: dict | None) -> str:
    if v is None:
        return '<span class="vd na">NOT TESTED YET</span>'
    return '<span class="vd pass">EDGE CONFIRMED</span>' if v.get("pass") else '<span class="vd fail">NOT PROVEN</span>'


def _render_mom_setups(strategy: dict | None, date_str: str) -> str:
    if not strategy:
        return ""
    td, vd, sb = strategy["today"], strategy["verdict"], strategy["scoreboard"]

    def blocked_line(rows):
        r0 = next((r for r in rows if not r.get("allowed", True)), None)
        return f'<div class="blocked">Not in the Action Plan: {escape(r0["blocked_reason"])}.</div>' if r0 else ""

    bo_rows = "".join(f"""<tr>
  <td class="tk"><b>{_tk(r, compact=True)}</b></td><td class="num mono">{r['rs_pct']:.0f}</td>
  <td class="dim" style="font-size:11px">{escape(r.get('sector') or '')}<br>{escape(r.get('industry') or '')}</td>
  <td class="num mono">{r['close']:.2f}</td><td class="num mono"><b>{r['plan']['entry']:.2f}</b></td>
  <td class="num mono">{r['plan']['limit']:.2f}</td><td class="num mono">{r['plan']['stop']:.2f}</td>
  <td class="num mono">{r['plan']['risk_pct']:.1f}%</td><td class="num mono">{r['plan']['tp1']:.2f}</td>
  <td class="num mono">{r['plan']['base_depth']:.1f}%</td><td class="num mono">{r['plan']['from_pivot_pct']:.1f}%</td>
  <td>{'<span class="lbl take">Eligible</span>' if r.get('allowed') else '<span class="lbl bench">Research</span>'}</td></tr>"""
                      for r in td["breakouts"])
    bo_tbl = (f"""<table class="ap-table"><thead><tr><th>Ticker</th><th class="num">RS</th><th>Sector / industry</th><th class="num">Close</th>
<th class="num">Buy-stop</th><th class="num">Limit</th><th class="num">Stop</th><th class="num">Risk</th><th class="num">Sell 1/3 at</th>
<th class="num">Base depth</th><th class="num">Under pivot</th><th></th></tr></thead><tbody>{bo_rows}</tbody></table>"""
              if bo_rows else '<div class="empty">No leader is coiling under a pivot today.</div>')
    pb_rows = "".join(f"""<tr>
  <td class="tk"><b>{_tk(r, compact=True)}</b></td><td class="num mono">{r['rs_pct']:.0f}</td>
  <td class="num mono">{r['plan']['rsi2']:.1f}</td><td class="num mono"><b>{r['plan']['entry']:.2f}</b></td>
  <td class="num mono">{r['plan']['stop']:.2f}</td><td class="num mono">{r['plan']['risk_pct']:.1f}%</td>
  <td class="num mono">{r['plan']['sma5']:.2f}</td>
  <td>{'<span class="lbl take">Eligible</span>' if r.get('allowed') else '<span class="lbl bench">Daily check</span>'}</td></tr>"""
                      for r in td["pullbacks"])
    pb_tbl = (f"""<table class="ap-table"><thead><tr><th>Ticker</th><th class="num">RS</th><th class="num">RSI(2)</th>
<th class="num">Buy-limit (next session only)</th><th class="num">Disaster stop</th><th class="num">Risk</th><th class="num">5-day avg (exit above)</th><th></th></tr></thead>
<tbody>{pb_rows}</tbody></table>""" if pb_rows else '<div class="empty">No oversold leader today.</div>')
    ld = td["leaders"]
    ld_html = (" ".join(f'<span class="cf cf2" title="RS {r["rs_pct"]:.0f} · {r["from_high_pct"]}% under the 52-week high">'
                        f'{escape(r["ticker"])} {r["rs_pct"]:.0f}</span>' for r in ld[:40])
               or '<span class="dim">No stock passes the leader screen today (typical in a correction).</span>')
    log_rows = "".join(
        f'<tr><td class="mono">{escape(r["date"])}</td><td class="tk">{escape(r["ticker"])}</td>'
        f'<td>{ {"breakout": "Breakout", "pullback": "RSI(2) pullback", "ma_pullback": "50/100-day"}.get(r["kind"], r["kind"]) }</td><td class="num mono">{r["plan"]["entry"]:.2f}</td>'
        f'<td class="num mono">{r["plan"]["stop"]:.2f}</td><td>{escape(r.get("status", "?"))}</td>'
        f'<td class="num mono">{_sgn(r.get("r"), "{:+.2f}", "R") if r.get("r") is not None else (_sgn(r.get("r_open"), "{:+.2f}", "R open") if r.get("r_open") is not None else "—")}</td></tr>'
        for r in strategy["log"][:25])

    def sbl(k):
        s = sb.get(k) or {}
        st = s.get("status", {})
        return (f'{s.get("signals", 0)} signals in {s.get("days", 180)} days · {s.get("closed", 0)} closed · '
                f'win rate {_n(s.get("win_rate"), "{:.0f}%")} · avg {_n(s.get("avg_r"), "{:+.2f}R")} · PF {_n(s.get("pf"))} · '
                + ", ".join(f"{k2} {v}" for k2, v in sorted(st.items())))
    return f"""
<details class="panel" id="p-mom" open style="--pc:#1F3A5F">
  <summary><span class="p-title">Momentum swing setups</span><span class="p-desc">The only two entries the Action Plan uses.
  Leaders = top 20% relative strength, within 15% of the 52-week high, above a rising 50 and 200-day average.</span></summary>
  <div class="panel-body">
    <h3 class="subsection">1 · Breakouts from tight bases {_verdict_chip(vd.get("breakout"))}</h3>
    <p class="dim" style="font-size:12px;margin:2px 0 6px">Weekend order: buy-stop-limit at the pivot, valid 5 sessions. After the fill:
    stop as shown; sell 1/3 at +2R and move the stop to your entry; then every weekend raise the stop to 1% under the 20-day EMA;
    close a trade still below +1R after 15 sessions. No fixed upper target: the trailing stop lets winners run.</p>
    {blocked_line(td["breakouts"])}{bo_tbl}
    <h3 class="subsection">2 · Pullbacks in leaders: RSI(2) &lt; 10 (daily check) {_verdict_chip(vd.get("pullback"))}</h3>
    <p class="dim" style="font-size:12px;margin:2px 0 6px">Needs 5 minutes after each US close: buy-limit at the close for the next
    session only; sell at the next open after a close above the 5-day average, or after 7 sessions; disaster stop 2.5 ATR (max 10%).</p>
    {blocked_line(td["pullbacks"])}{pb_tbl}
    <h3 class="subsection">Today's leaders ({len(ld)})</h3>
    <div class="legend" style="margin:4px 0 8px">{ld_html}</div>
    <h3 class="subsection">Forward record (live signals, same simulator as the backtest)</h3>
    <div class="caveat">Breakouts: {sbl("breakout")}<br>RSI(2) pullbacks: {sbl("pullback")}<br>50/100-day pullbacks: {sbl("ma_pullback")}</div>
    {('<table class="ap-table"><thead><tr><th>Signal</th><th>Ticker</th><th>Setup</th><th class="num">Entry</th><th class="num">Stop</th><th>Status</th><th class="num">Result</th></tr></thead><tbody>'
      + log_rows + '</tbody></table>') if log_rows else '<div class="empty">No live signals logged yet.</div>'}
  </div>
</details>"""


def _render_ma_pullbacks(strategy: dict | None) -> str:
    """Section: pullbacks to the 50 / 100-day average in quality uptrends (swing page only)."""
    if not strategy or "ma_pullbacks" not in strategy["today"]:
        return ""
    td = strategy["today"]
    v = strategy["verdict"].get("ma_pullback")
    sb = strategy["scoreboard"].get("ma_pullback") or {}

    def chk_html(checks):
        out = []
        for c in checks or []:
            sym, cls = ("✓", "pos") if c["ok"] else ("✗", "neg") if c["ok"] is False else ("·", "dim")
            out.append(f'<span class="{cls}" title="{escape(c["text"])}">{sym} {escape(c["name"])}</span>')
        return "<br>".join(out)

    rows = "".join(f"""<tr>
  <td class="tk"><b>{_tk(r, compact=True)}</b></td><td class="num mono">{r['rs_pct']:.0f}</td>
  <td class="dim" style="font-size:11px">{escape(r.get('sector') or '')}<br>{escape(r.get('industry') or '')}</td>
  <td class="num mono">{r['plan']['ma']}-day<br><span class="dim">{r['plan']['ma_level']:.2f}</span></td>
  <td class="num mono">{r['plan']['depth']:.1f}%</td><td class="num mono">{r['close']:.2f}</td>
  <td class="num mono"><b>{r['plan']['entry']:.2f}</b></td><td class="num mono">{r['plan']['limit']:.2f}</td>
  <td class="num mono">{r['plan']['stop']:.2f}</td><td class="num mono">{r['plan']['risk_pct']:.1f}%</td>
  <td class="num mono">{r['plan']['tp1']:.2f}</td><td style="font-size:11px;line-height:1.5">{chk_html(r.get('checks'))}</td>
  <td>{'<span class="lbl take">Eligible</span>' if r.get('allowed') and all(c['ok'] is not False for c in r.get('checks') or []) else '<span class="lbl bench">Research</span>'}</td></tr>"""
                   for r in td["ma_pullbacks"])
    tbl = (f"""<table class="ap-table"><thead><tr><th>Ticker</th><th class="num">RS</th><th>Sector / industry</th><th class="num">Average</th>
<th class="num">Pullback</th><th class="num">Close</th><th class="num">Buy-stop</th><th class="num">Limit</th><th class="num">Stop</th>
<th class="num">Risk</th><th class="num">Sell 1/3 at</th><th>Story checks</th><th></th></tr></thead><tbody>{rows}</tbody></table>"""
           if rows else '<div class="empty">No stock bounced off its 50 or 100-day average with a confirmed close this week.</div>')
    blocked = ""
    r0 = next((r for r in td["ma_pullbacks"] if not r.get("allowed", True)), None)
    if r0:
        blocked = f'<div class="blocked">Not in the Action Plan: {escape(r0["blocked_reason"])}.</div>'
    watch = "".join(
        f'<tr><td class="tk"><b>{escape(r["ticker"])}</b></td><td class="num mono">{r["rs_pct"]:.0f}</td>'
        f'<td class="num mono">{r["close"]:.2f}</td><td class="num mono">{r["ma"]}-day {r["ma_level"]:.2f}</td>'
        f'<td class="num mono">+{r["above_ma_pct"]:.1f}%</td><td class="num mono">{r["depth"]:.1f}%</td>'
        f'<td style="font-size:11px">{chk_html(r.get("checks"))}</td></tr>' for r in td["ma_watch"])
    watch_tbl = (f"""<table class="ap-table"><thead><tr><th>Ticker</th><th class="num">RS</th><th class="num">Close</th>
<th class="num">Average</th><th class="num">Above it</th><th class="num">Pullback</th><th>Story checks</th></tr></thead><tbody>{watch}</tbody></table>"""
                 if watch else '<div class="empty">Nothing is approaching its 50 or 100-day average right now.</div>')
    bt = ((strategy.get("backtest") or {}).get("swing") or {}).get("strategies", {}).get("ma_pullback") or {}
    var_rows = ""
    if bt:
        main = bt["gated"]
        var_rows = _ev_row("<b>Main rules: 50/100-day, confirmed</b>", main["all"], True)
        for vv in bt.get("variants", []):
            var_rows += _ev_row(("&nbsp;&nbsp;neighbour: " if vv["neighbour"] else "") + escape(vv["name"]), vv["all"])
        b = main["baseline"]
        var_rows += (f'<tr><td>Random entries, same exits ({b.get("seeds")} runs)</td><td></td><td>{_n(b.get("win_rate"), "{:.0f}%")}</td>'
                     f'<td>{_sgn(b.get("avg_r"), "{:+.2f}")}</td><td></td><td>{_sgn(b.get("return_pct"), "{:+.0f}", "%")}</td><td colspan="3"></td></tr>')
    var_tbl = (f"""<table class="ev"><thead><tr><th>Version (with market switch)</th><th>Trades</th><th>Win</th><th>Avg R</th><th>PF</th>
<th>Return</th><th>CAGR</th><th>Max DD</th><th>Hold</th></tr></thead><tbody>{var_rows}</tbody></table>"""
               if var_rows else '<div class="empty">Backtest not available yet.</div>')
    checks = "".join(f'<li>{"✓" if c["ok"] else "✗" if c["ok"] is False else "·"} {escape(c["text"])}</li>'
                     for c in (v or {}).get("checks", []))
    st = sb.get("status", {})
    fwd = (f'{sb.get("signals", 0)} live signals · {sb.get("closed", 0)} closed · win rate {_n(sb.get("win_rate"), "{:.0f}%")} · '
           f'avg {_n(sb.get("avg_r"), "{:+.2f}R")} · ' + ", ".join(f"{k} {n}" for k, n in sorted(st.items())))
    return f"""
<details class="panel" id="p-mapb" open style="--pc:#2E6B5E">
  <summary><span class="p-title">Pullbacks to the 50 / 100-day average</span><span class="p-desc">Strong, financially solid stocks
  in an uptrend that pulled back to their 50 or 100-day average and closed back above it. Same exits as breakouts.</span></summary>
  <div class="panel-body">
    <h3 class="subsection">This week's orders {_verdict_chip(v)}</h3>
    <p class="dim" style="font-size:12px;margin:2px 0 6px"><b>Rules.</b> Uptrend: above a rising 200-day, 50-day above the 200-day, relative
    strength in the upper 40%. Pullback: at least 5% off the 20-day high, a low within 1% of the 50-day (or the 100-day, if it fell through
    the 50 and the 100 is above the 200) in the last 5 sessions. <b>Confirmation:</b> a close back above the average and above the previous
    day's high. Order: buy-stop above that day's high, valid 5 sessions; stop under the 5-day low (3-8%). <b>Story checks:</b> no gap-down
    over 5% in 20 sessions, financially solid, and analysts' forward EPS estimate not cut by more than 3% (we record estimates weekly; the
    check switches on after ~3 weeks of history). Exits: sell 1/3 at +2R, stop to entry, trail 1% under the 20-day EMA, time exit after 15
    sessions under +1R.</p>
    {blocked}{tbl}
    <h3 class="subsection">Approaching the zone (set a price alert at the average)</h3>{watch_tbl}
    <h3 class="subsection">Is this trustworthy? Backtest of the rules and their variants</h3>
    <ul class="checklist">{checks}</ul>
    {var_tbl}
    <p class="caveat">How to read it: the main rules feed the Action Plan only if every check above passes, including "not luck" (average
    at least 2 standard errors above zero) and "robust" (nudging the touch distance or pullback depth one step either way still makes
    money). The other rows answer your questions directly: is the 100-day worth adding (vs "50-day only"), does waiting for the
    confirmation close pay (vs "no confirmation"), does skipping gap-downs help (vs "no story check"). The estimate-cut and financial
    checks cannot be backtested with free data; they apply live only. Forward record: {fwd}.</p>
  </div>
</details>"""


# ============================================================================
# Dec 15: the three selection sections (CANSLIM growth, momentum, MA zone)
# ============================================================================

def _pct(x, d=0):
    return "—" if x is None else _sgn(x * 100, "{:+." + str(d) + "f}", "%")


def _entry_cell(r: dict) -> str:
    b, m = r.get("breakout"), r.get("bounce")
    if b:
        return (f'<b>Base breakout</b><br><span class="mono">buy-stop {b["entry"]:.2f} · stop {b["stop"]:.2f}</span>'
                f'<br><span class="dim">risk {b["risk_pct"]:.1f}% · sell 1/3 at {b["tp1"]:.2f}</span>')
    if m:
        return (f'<b>Bounce off {m["ma"]}-day</b><br><span class="mono">buy-stop {m["entry"]:.2f} · stop {m["stop"]:.2f}</span>'
                f'<br><span class="dim">risk {m["risk_pct"]:.1f}% · sell 1/3 at {m["tp1"]:.2f}</span>')
    a50 = r.get("above50_pct")
    if a50 is not None and a50 > 8:
        return f'<span class="dim">Wait: {a50:+.0f}% above the 50-day (extended). Buy point = a new base or a pullback to the 50-day ({r["sma50"]:.2f}).</span>'
    if r.get("watch"):
        w = r["watch"]
        return f'<span class="dim">Approaching the {w["ma"]}-day ({w["ma_level"]:.2f}): set an alert, wait for the bounce.</span>'
    if a50 is not None and a50 < 0:
        return f'<span class="dim">Below the 50-day: no buy point.</span>'
    return '<span class="dim">No buy point yet: waiting for a tight base or a pullback.</span>'


def _letters(r: dict) -> str:
    out = []
    for k, title in (("C", "sales growth this quarter >= 25%"), ("A", "TTM / annual sales growth >= 25%"),
                     ("N", "within 15% of the 52-week high"), ("L", "relative strength >= 80"), ("M", "market switch ON")):
        ok = r["canslim"].get(k)
        out.append(f'<span class="{"pos" if ok else "neg"}" title="{k}: {title}">{k}</span>')
    return " ".join(out)


def _render_canslim(sec: dict, strategy: dict) -> str:
    rows_all = sec["canslim"]
    rows = [r for r in rows_all if (r.get("above50_pct") or 0) >= 0]
    lagging = [r for r in rows_all if (r.get("above50_pct") or 0) < 0]
    have, tot = sec["growth_coverage"]
    body = "".join(f"""<tr><td class="tk"><b>{_tk(r, compact=True)}</b></td>
<td class="dim" style="font-size:11px">{escape(r.get('sector') or '')}<br>{escape(r.get('industry') or '')}</td>
<td class="num mono">{_n(r.get('mcap_b'), '${:.0f}B')}</td><td class="num mono">${r['dvol_m']:.0f}M</td><td class="num mono">{r['avg_vol_m']:.1f}M</td>
<td class="num mono">{_pct(r['rev_q'])}<br><span class="dim" title="previous quarter">{('prev ' + format(r['rev_q_prev'] * 100, '+.0f') + '%') if r.get('rev_q_prev') is not None else ''}</span></td>
<td class="num mono">{_pct(r['rev_ttm'])}<br><span class="dim">{escape(r.get('rev_basis') or '')}</span></td>
<td class="num mono">{_pct(r.get('eps_q'))}</td><td class="num mono">{r['rs_pct']:.0f}</td>
<td class="num mono">{_n(r.get('from_high_pct'), '-{:.0f}%')}</td><td class="mono" style="white-space:nowrap">{_letters(r)}</td>
<td style="font-size:12px;min-width:220px">{_entry_cell(r)}</td></tr>""" for r in rows)
    head = """<table class="ap-table"><thead><tr><th>Ticker</th><th>Sector / industry</th><th class="num">Mkt cap</th><th class="num">$ vol/day</th>
<th class="num">Avg vol</th><th class="num">Sales growth qtr YoY</th><th class="num">Sales growth TTM</th><th class="num">EPS growth qtr</th>
<th class="num">RS</th><th class="num">From high</th><th>CANSLIM</th><th>Buy point</th></tr></thead><tbody>"""
    tbl = (head + body + "</tbody></table>" if rows else
           '<div class="empty">No growth stock that passes your filters is above its 50-day today.</div>')
    if lagging:
        lag_body = "".join(f"""<tr><td class="tk"><b>{escape(r['ticker'])}</b></td><td class="dim" style="font-size:11px">{escape(r.get('sector') or '')}</td>
<td class="num mono">{_pct(r['rev_q'])}</td><td class="num mono">{_pct(r['rev_ttm'])}</td><td class="num mono">{r['rs_pct']:.0f}</td>
<td class="num mono">{r['above50_pct']:+.1f}%</td><td class="num mono">{_n(r.get('from_high_pct'), '-{:.0f}%')}</td></tr>""" for r in lagging)
        tbl += (f'<details style="margin-top:10px"><summary class="dim" style="cursor:pointer;font-size:12px">{len(lagging)} more growth stocks '
                f'pass your filters but trade below their 50-day (no buy point; the market disagrees with the growth story for now)</summary>'
                f'<table class="ap-table"><thead><tr><th>Ticker</th><th>Sector</th><th class="num">Sales qtr</th><th class="num">Sales TTM</th>'
                f'<th class="num">RS</th><th class="num">vs 50-day</th><th class="num">From high</th></tr></thead><tbody>{lag_body}</tbody></table></details>')
    cov = ("" if have >= tot * 0.8 else
           f'<div class="blocked">Sales data collected for {have} of {tot} liquid stocks so far (fundamentals refresh 120 stocks per run); '
           f'this list fills up over the next runs.</div>')
    return f"""
<details class="panel" id="p-canslim" open style="--pc:#7A3E9D">
  <summary><span class="p-title">1 · CANSLIM growth leaders</span><span class="p-desc">Market cap ≥ $1B, ≥ $100M a day, ≥ 2M shares a day,
  price ≥ $10, sales growth ≥ 25% in the latest quarter (vs a year ago) and over the trailing 12 months. {len(rows_all)} pass,
  {len(rows)} above their 50-day.</span></summary>
  <div class="panel-body">{cov}
  <p class="dim" style="font-size:12px;margin:2px 0 8px">Ranked by relative strength. The letters show which other CANSLIM rules each stock meets
  (green = yes): <b>N</b> near its high, <b>L</b> a leader (RS ≥ 80), <b>M</b> the market switch is ON. A growth stock is only bought at a buy
  point: a breakout from a tight base, or a confirmed bounce off its 50/100/200-day average. "TTM" uses the last 8 quarters when Yahoo has them;
  otherwise the latest fiscal year (labelled).</p>
  {tbl}</div>
</details>"""


def _render_momentum(sec: dict) -> str:
    rows = sec["momentum"]
    body = "".join(f"""<tr><td class="num mono">{i}</td><td class="tk"><b>{_tk(r, compact=True)}</b></td>
<td class="dim" style="font-size:11px">{escape(r.get('sector') or '')}<br>{escape(r.get('industry') or '')}</td>
<td class="num mono"><b>{r['rs_pct']:.0f}</b></td><td class="num mono">{_n(r.get('mom_3m'), '{:+.0f}%')}</td>
<td class="num mono">{_n(r.get('mom_6m'), '{:+.0f}%')}</td><td class="num mono">{_n(r.get('mom_12m'), '{:+.0f}%')}</td>
<td class="num mono">{_n(r.get('range_pos'), '{:.0f}%')}</td><td class="num mono">{r['above50_pct']:+.1f}%</td>
<td class="num mono">{_n(r.get('mcap_b'), '${:.0f}B')}</td><td class="num mono">${r['dvol_m']:.0f}M</td><td class="num mono">{r['avg_vol_m']:.1f}M</td>
<td>{'<span class="lbl take">CANSLIM</span>' if 'CANSLIM' in r['sections'] else ''}</td>
<td style="font-size:12px;min-width:220px">{_entry_cell(r)}</td></tr>""" for i, r in enumerate(rows, 1))
    tbl = (f"""<table class="ap-table"><thead><tr><th class="num">#</th><th>Ticker</th><th>Sector / industry</th><th class="num">RS</th>
<th class="num">3m</th><th class="num">6m</th><th class="num">12m</th><th class="num">52w range</th><th class="num">vs 50-day</th>
<th class="num">Mkt cap</th><th class="num">$ vol/day</th><th class="num">Avg vol</th><th></th><th>Buy point</th></tr></thead><tbody>{body}</tbody></table>"""
           if rows else '<div class="empty">No liquid stock is above its 50-day and in the top 30% of its 52-week range today.</div>')
    return f"""
<details class="panel" id="p-momentum" open style="--pc:#1F3A5F">
  <summary><span class="p-title">2 · Highest momentum</span><span class="p-desc">Price ≥ $10, ≥ 2M shares and ≥ $100M a day, market cap ≥ $1B,
  above the 50-day, close in the top 30% of the 52-week range. {sec['momentum_n']} pass; the strongest {len(rows)} shown.</span></summary>
  <div class="panel-body">
  <p class="dim" style="font-size:12px;margin:2px 0 8px">Ranked by relative strength: the weighted 3/6/9/12-month return (40/20/20/20), as a percentile
  of your universe. "52w range" = where the close sits between the 52-week low (0%) and high (100%). A momentum stock is bought at a buy point,
  not at any price.</p>
  {tbl}</div>
</details>"""


def _render_zone(sec: dict, strategy: dict) -> str:
    v = strategy["verdict"].get("ma_pullback")

    def chk_html(checks):
        out = []
        for c in checks or []:
            sym, cls = ("✓", "pos") if c["ok"] else ("✗", "neg") if c["ok"] is False else ("·", "dim")
            out.append(f'<span class="{cls}" title="{escape(c["text"])}">{sym} {escape(c["name"])}</span>')
        return "<br>".join(out)
    rows = "".join(f"""<tr><td class="tk"><b>{_tk(r, compact=True)}</b></td><td class="num mono">{r['rs_pct']:.0f}</td>
<td class="dim" style="font-size:11px">{escape(r.get('sector') or '')}<br>{escape(r.get('industry') or '')}</td>
<td class="num mono"><b>{r['plan']['ma']}-day</b><br><span class="dim">{r['plan']['ma_level']:.2f}</span></td>
<td class="num mono">{r['plan']['depth']:.1f}%</td><td class="num mono">{r['close']:.2f}</td><td class="num mono"><b>{r['plan']['entry']:.2f}</b></td>
<td class="num mono">{r['plan']['stop']:.2f}</td><td class="num mono">{r['plan']['risk_pct']:.1f}%</td><td class="num mono">{r['plan']['tp1']:.2f}</td>
<td style="font-size:11px;line-height:1.5">{chk_html(r.get('checks'))}</td></tr>""" for r in sec["zone_orders"])
    tbl = (f"""<table class="ap-table"><thead><tr><th>Ticker</th><th class="num">RS</th><th>Sector / industry</th><th class="num">Average</th>
<th class="num">Pullback</th><th class="num">Close</th><th class="num">Buy-stop</th><th class="num">Stop</th><th class="num">Risk</th>
<th class="num">Sell 1/3 at</th><th>Story checks</th></tr></thead><tbody>{rows}</tbody></table>"""
           if rows else '<div class="empty">No good stock bounced off its 50, 100 or 200-day average with a confirmed close this week.</div>')
    watch = "".join(f"""<tr><td class="tk"><b>{escape(r['ticker'])}</b></td><td class="num mono">{r['rs_pct']:.0f}</td>
<td class="num mono">{r['close']:.2f}</td><td class="num mono">{r['ma']}-day {r['ma_level']:.2f}</td><td class="num mono">+{r['above_ma_pct']:.1f}%</td>
<td class="num mono">{r['depth']:.1f}%</td><td style="font-size:11px">{chk_html(r.get('checks'))}</td></tr>""" for r in sec["zone_watch"])
    wtbl = (f"""<table class="ap-table"><thead><tr><th>Ticker</th><th class="num">RS</th><th class="num">Close</th><th class="num">Average</th>
<th class="num">Above it</th><th class="num">Pullback</th><th>Story checks</th></tr></thead><tbody>{watch}</tbody></table>"""
            if watch else '<div class="empty">No good stock is approaching its 50, 100 or 200-day right now.</div>')
    return f"""
<details class="panel" id="p-zone" open style="--pc:#2E6B5E">
  <summary><span class="p-title">3 · Good stocks near the 50 / 100 / 200-day</span><span class="p-desc">Liquid, financially solid stocks in an
  uptrend that pulled back to a key average. {len(sec['zone_orders'])} confirmed bounces, {len(sec['zone_watch'])} approaching.
  </span></summary>
  <div class="panel-body">
  <h3 class="subsection">Confirmed bounces: weekend orders {_verdict_chip(v)}</h3>
  <p class="dim" style="font-size:12px;margin:2px 0 6px"><b>Good stock</b> = passes the liquidity filters, market cap ≥ $1B, financially solid
  (positive FCF, margin and EPS, debt/equity ≤ 200%), relative strength in the upper 40%, above a rising 200-day with the 50-day above the
  200-day, no gap-down over 5% in 20 sessions, analysts' EPS estimate not cut. <b>Zone</b>: a low within 1% of the 50, 100 or 200-day in the
  last 5 sessions after a pullback of ≥ 5% (the deepest average touched counts; the 100-day only while it is above the 200-day).
  <b>Confirmation</b>: a close back above the average and above the previous day's high. Buy-stop above that day's high, stop under the 5-day
  low (3-8%).</p>
  {tbl}
  <h3 class="subsection">Approaching the zone (set a price alert at the average)</h3>{wtbl}</div>
</details>"""


def _render_ma_variants(strategy: dict | None) -> str:
    bt = (((strategy or {}).get("backtest") or {}).get("swing") or {}).get("strategies", {}).get("ma_pullback") or {}
    if not bt:
        return ""
    rows = _ev_row("<b>Main rules: 50/100/200-day, confirmed</b>", bt["gated"]["all"], True)
    for vv in bt.get("variants", []):
        rows += _ev_row(("&nbsp;&nbsp;neighbour: " if vv["neighbour"] else "") + escape(vv["name"]), vv["all"])
    b = bt["gated"]["baseline"]
    rows += (f'<tr><td>Random entries, same exits ({b.get("seeds")} runs)</td><td></td><td>{_n(b.get("win_rate"), "{:.0f}%")}</td>'
             f'<td>{_sgn(b.get("avg_r"), "{:+.2f}")}</td><td></td><td>{_sgn(b.get("return_pct"), "{:+.0f}", "%")}</td><td colspan="3"></td></tr>')
    return (f'<h3 class="subsection">Bounce off the averages: which rules matter?</h3>'
            f'<table class="ev"><thead><tr><th>Version (with market switch)</th><th>Trades</th><th>Win</th><th>Avg R</th><th>PF</th>'
            f'<th>Return</th><th>CAGR</th><th>Max DD</th><th>Hold</th></tr></thead><tbody>{rows}</tbody></table>'
            f'<p class="caveat">"50-day only" and "no 200-day" show whether the deeper averages add or cost money; "no confirmation" shows '
            f'whether waiting for the bounce close pays; neighbours nudge one setting each way (robustness).</p>')


def _render_forward(strategy: dict | None) -> str:
    """Forward record of every live buy point (same simulator as the backtest)."""
    if not strategy:
        return ""
    sb = strategy.get("scoreboard") or {}
    names = {"breakout": "Base breakouts", "ma_pullback": "Bounces off the 50/100/200-day"}

    def line(k):
        s_ = sb.get(k) or {}
        st = s_.get("status", {})
        return (f'{names[k]}: {s_.get("signals", 0)} signals in {s_.get("days", 180)} days · {s_.get("closed", 0)} closed · '
                f'win rate {_n(s_.get("win_rate"), "{:.0f}%")} · avg {_n(s_.get("avg_r"), "{:+.2f}R")} · '
                + ", ".join(f"{a} {b}" for a, b in sorted(st.items())))
    rows = "".join(
        f'<tr><td class="mono">{escape(r["date"])}</td><td class="tk">{escape(r["ticker"])}</td>'
        f'<td>{ {"breakout": "Base breakout", "ma_pullback": "MA bounce"}.get(r["kind"], r["kind"]) }</td>'
        f'<td class="num mono">{r["plan"]["entry"]:.2f}</td><td class="num mono">{r["plan"]["stop"]:.2f}</td><td>{escape(r.get("status", "?"))}</td>'
        f'<td class="num mono">{_sgn(r.get("r"), "{:+.2f}", "R") if r.get("r") is not None else (_sgn(r.get("r_open"), "{:+.2f}", "R open") if r.get("r_open") is not None else "—")}</td></tr>'
        for r in (strategy.get("log") or [])[:25])
    tbl = ('<table class="ap-table"><thead><tr><th>Signal</th><th>Ticker</th><th>Buy point</th><th class="num">Entry</th><th class="num">Stop</th>'
           '<th>Status</th><th class="num">Result</th></tr></thead><tbody>' + rows + '</tbody></table>') if rows else \
        '<div class="empty">No live signals logged yet.</div>'
    return (f'<h3 class="subsection">Forward record (live buy points, replayed with the backtest simulator)</h3>'
            f'<div class="caveat">{line("breakout")}<br>{line("ma_pullback")}</div>{tbl}')


def _render_selection_method(strategy: dict | None) -> str:
    return """
<details class="panel" id="p-method" style="--pc:#555">
  <summary><span class="p-title">How the selection works</span><span class="p-desc">From your universe to an order, in five steps.</span></summary>
  <div class="panel-body" style="font-size:13px;line-height:1.55">
  <p><b>1 · Universe filters</b> (every section, the plan and the backtest): price ≥ $10, 50-day average volume ≥ 2M shares and ≥ $100M a day,
  market cap ≥ $1B (live only).</p>
  <p><b>2 · Three sections</b> pick the stocks worth trading: CANSLIM growth (sales growth ≥ 25% quarter and TTM), highest momentum (above the
  50-day, top 30% of the 52-week range, ranked by relative strength), and good stocks near the 50/100/200-day.</p>
  <p><b>3 · Two buy points</b> (the only orders): a breakout from a tight base near the high (buy-stop above the pivot), or a confirmed bounce off
  the 50/100/200-day (buy-stop above the bounce day's high). Both: stop 3-8% and ≥ 1 ATR, sell 1/3 at +2R and move the stop to entry, then
  trail 1% under the 20-day EMA each weekend; close a trade still under +1R after 15 sessions.</p>
  <p><b>4 · Evidence gate</b>: each buy point is backtested weekly on your stocks with the universe filters applied point-in-time. It feeds the
  Action Plan only if it is clearly better than random entries and not luck (see Evidence).</p>
  <p><b>5 · Action Plan</b>: only buy points in stocks that belong to at least one section; capped by the market switch (ON 4, CAUTION 2, OFF 0);
  max 2 per sector and 1 per industry; no earnings within ~3 weeks; ranked by relative strength × the buy point's tested edge, +10 for a
  CANSLIM growth stock.</p>
  </div>
</details>"""


# ============================================================================
# Dec 15 (v2): market score, sector leadership, swing candidates
# ============================================================================

CSS_V5 = """
.mk { border-radius: 12px; padding: 14px 18px; margin: 0 0 18px; border: 2px solid; background: var(--surface); }
.mk.bullish { border-color: #1E8449; } .mk.constructive { border-color: #52A36B; } .mk.neutral { border-color: #C8961E; }
.mk.cautious { border-color: #D35400; } .mk.bearish { border-color: #C0392B; }
.mk-top { display: flex; flex-wrap: wrap; align-items: center; gap: 10px 26px; }
.mk-score { font-size: 40px; font-weight: 800; line-height: 1; }
.mk-lab { font-size: 18px; font-weight: 800; letter-spacing: 0.03em; }
.mk-sub { font-size: 13px; color: var(--muted); }
.mk-bar { position: relative; height: 10px; border-radius: 5px; margin: 10px 0 4px;
  background: linear-gradient(90deg, #C0392B 0%, #D35400 30%, #C8961E 45%, #52A36B 60%, #1E8449 75%, #1E8449 100%); }
.mk-bar i { position: absolute; top: -4px; width: 4px; height: 18px; background: #111; border-radius: 2px; }
.mk-scale { display: flex; justify-content: space-between; font-size: 10px; color: var(--muted); }
.mk-grid { display: grid; grid-template-columns: repeat(4, 1fr); gap: 10px; margin-top: 12px; }
@media (max-width: 900px) { .mk-grid { grid-template-columns: 1fr 1fr; } }
.mk-card { border: 1px solid var(--rule); border-radius: 8px; padding: 8px 10px; font-size: 12px; }
.mk-card h5 { margin: 0 0 4px; font-size: 12px; display: flex; justify-content: space-between; }
.mk-card .it { display: flex; justify-content: space-between; color: var(--muted); }
.spark { display: block; margin-top: 6px; }
.chk { font-size: 11px; white-space: nowrap; }
.heat { display: inline-block; min-width: 34px; text-align: right; padding: 1px 4px; border-radius: 3px; }
.lc { display: inline-block; margin: 2px 4px 2px 0; padding: 1px 7px; border-radius: 4px; font-size: 11.5px; font-weight: 700;
      border: 1px solid; line-height: 1.5; white-space: nowrap; }
.lc.cand { background: #1E6B3A; border-color: #1E6B3A; color: #FFFFFF; }
.lc.up { background: #E6F4EA; border-color: #7BB68E; color: #14532D; }
.lc.oth { background: #F3F4F6; border-color: #D1D5DB; color: #374151; font-weight: 600; }
.lc .rs { font-weight: 500; opacity: .8; margin-left: 3px; }
.lc-legend { font-size: 12px; margin: 4px 0 8px; color: var(--ink); }
.lc-legend .lc { margin-right: 2px; }
table.lead td { vertical-align: top; }
"""


def _heat(x, scale=10.0, fmt="{:+.1f}"):
    if x is None:
        return "—"
    a = max(-1.0, min(1.0, x / scale))
    bg = f"rgba(30,132,73,{a * 0.45:.2f})" if a >= 0 else f"rgba(192,57,43,{-a * 0.45:.2f})"
    return f'<span class="heat" style="background:{bg}">{fmt.format(x)}</span>'


def _spark(hist):
    if not hist or len(hist) < 2:
        return ""
    w, h = 260, 40
    vals = [v for _, v in hist]
    pts = " ".join(f"{i * w / (len(vals) - 1):.1f},{h - v / 100 * h:.1f}" for i, v in enumerate(vals))
    return (f'<svg class="spark" width="{w}" height="{h}" viewBox="0 0 {w} {h}">'
            f'<line x1="0" x2="{w}" y1="{h - 0.6 * h:.1f}" y2="{h - 0.6 * h:.1f}" stroke="#bbb" stroke-dasharray="3 3"/>'
            f'<line x1="0" x2="{w}" y1="{h - 0.45 * h:.1f}" y2="{h - 0.45 * h:.1f}" stroke="#ddd" stroke-dasharray="3 3"/>'
            f'<polyline fill="none" stroke="#1F3A5F" stroke-width="2" points="{pts}"/></svg>')


def _render_market(m: dict | None, link: bool = True) -> str:
    if not m or m.get("score") is None:
        return '<section class="mk neutral"><b>Market score not available</b> (index data missing).</section>'
    lab = m["label"]
    cards = "".join(
        f'<div class="mk-card"><h5><span>{escape(g)}</span><span>{c["points"]:.0f} / {c["max"]:.0f}</span></h5>'
        + "".join(f'<div class="it"><span>{escape(i["name"])}</span><span>{i["points"]:.1f} / {i["max"]:.0f}</span></div>' for i in c["items"])
        + "</div>" for g, c in m["components"].items())
    b = m.get("breadth") or {}
    br = (f'Breadth (your {int(b.get("n") or 0)} stocks): {_n(b.get("pct_above50"), "{:.0f}%")} above the 50-day · '
          f'{_n(b.get("pct_above200"), "{:.0f}%")} above the 200-day · new 52-week highs {_n(b.get("new_highs"), "{:.0f}")} vs lows '
          f'{_n(b.get("new_lows"), "{:.0f}")} · advancers {_n(b.get("adv"), "{:.0f}")} vs decliners {_n(b.get("dec"), "{:.0f}")} · '
          f'{_n(b.get("pct_trend_template"), "{:.0f}%")} in a full uptrend (trend template)')
    chg = lambda x: "" if x is None else f'{m["score"] - x:+.0f}'
    what = {"BULLISH": "Full exposure: take every valid breakout.", "CONSTRUCTIVE": "Most setups work: 3 positions.",
            "NEUTRAL": "Mixed: 2 positions, only the best setups.", "CAUTIOUS": "Weak market: 1 position at most.",
            "BEARISH": "Stay in cash: no new swing trades."}[lab]
    nav = ('<div style="margin-left:auto;display:flex;gap:8px;flex-wrap:wrap"><a class="navlink" href="positional.html">Positional page →</a>'
           '<a class="navlink" href="accumulation.html">Accumulation zones →</a></div>') if link else ""
    return f"""
<section class="mk {lab.lower()}" id="market-score">
  <div class="mk-top">
    <div><div class="mk-score">{m["score"]:.0f}<span style="font-size:16px;color:var(--muted)"> / 100</span></div></div>
    <div><div class="mk-lab">MARKET: {lab}</div>
      <div class="mk-sub">Scaling factor <b>×{m["factor"]:.2f}</b> → up to <b>{m["positions"]}</b> swing positions. {what}</div>
      <div class="mk-sub">1 week ago {_n(m.get("week_ago"), "{:.0f}")} ({chg(m.get("week_ago"))}) · 1 month ago {_n(m.get("month_ago"), "{:.0f}")} ({chg(m.get("month_ago"))})</div></div>
    <div>{_spark(m.get("history"))}<div class="mk-sub" style="font-size:10px">last 60 sessions (dashed: 45 and 60)</div></div>
    {nav}
  </div>
  <div class="mk-bar"><i style="left:calc({m["score"]:.0f}% - 2px)"></i></div>
  <div class="mk-scale"><span>0 BEARISH ×0</span><span>30 CAUTIOUS ×0.25</span><span>45 NEUTRAL ×0.5</span><span>60 CONSTRUCTIVE ×0.75</span><span>75 BULLISH ×1</span><span>100</span></div>
  <div class="mk-grid">{cards}</div>
  <div class="mk-sub" style="margin-top:8px">{br}</div>
</section>"""


def _chips(stocks: list[dict], limit: int = 12) -> str:
    out = []
    for m in stocks[:limit]:
        cls = "cand" if m["candidate"] else "up" if m["template"] else "oth"
        tip = ("swing candidate (passes every rule)" if m["candidate"] else "full uptrend, misses a swing rule"
               if m["template"] else "not in a full uptrend") + (" · breakout setup" if m["breakout"] else "")
        out.append(f'<span class="lc {cls}" title="{escape(m["ticker"])}: {tip}, RS {m["rs"]:.0f}">{escape(m["ticker"])}'
                   f'{" ▲" if m["breakout"] else ""}<span class="rs">{m["rs"]:.0f}</span></span>')
    if len(stocks) > limit:
        rest = ", ".join(m["ticker"] for m in stocks[limit:])
        out.append(f'<span class="dim" style="font-size:11px" title="{escape(rest)}">+{len(stocks) - limit} more</span>')
    return "".join(out)


_CHIP_LEGEND = ('<div class="lc-legend">Your stocks, strongest first: '
                '<span class="lc cand">ABC<span class="rs">92</span></span> swing candidate (passes every swing rule) · '
                '<span class="lc up">ABC<span class="rs">85</span></span> full uptrend (trend template) but misses another rule · '
                '<span class="lc oth">ABC<span class="rs">40</span></span> not in a full uptrend · '
                '▲ breakout from a tight base set up this week · the small number = relative strength (0-100).</div>')


def _render_sectors(v: dict) -> str:
    def etf_rows(kind):
        rows = [r for r in v["etfs"] if r["kind"] == kind]
        return "".join(
            f'<tr><td class="num mono">{r["rank"]}</td><td class="tk"><b>{escape(r["ticker"])}</b></td><td>{escape(r["name"])}</td>'
            f'<td class="dim">{escape(r["parent"]) if kind == "Industry" else ""}</td>'
            f'<td class="num mono">{_heat(r["w1"], 4)}</td><td class="num mono">{_heat(r["m1"], 8)}</td><td class="num mono">{_heat(r["m3"], 15)}</td>'
            f'<td class="num mono">{_heat(r["m6"], 25)}</td><td class="num mono">{_heat(r["vs_spy_3m"], 10)}</td>'
            f'<td>{"✓" if r["above50"] else "✗"} / {"✓" if r["above200"] else "✗"}</td></tr>' for r in rows)
    eh = ('<table class="ap-table"><thead><tr><th class="num">#</th><th>ETF</th><th>Group</th><th></th><th class="num">1w</th><th class="num">1m</th>'
          '<th class="num">3m</th><th class="num">6m</th><th class="num">vs SPY 3m</th><th>&gt; 50d / 200d</th></tr></thead><tbody>')
    etf_html = (f'<div class="ev-grid"><div><h4 style="margin:4px 0">Sectors (SPDR ETFs)</h4>{eh}{etf_rows("Sector")}</tbody></table></div>'
                f'<div><h4 style="margin:4px 0">Industries &amp; themes (ETFs)</h4>{eh}{etf_rows("Industry")}</tbody></table></div></div>'
                if v["etfs"] else '<div class="empty">Sector / industry ETFs not downloaded.</div>')

    lh = ('<table class="ap-table lead"><thead><tr><th class="num">Rank</th><th>{label}</th><th class="num">1m</th><th class="num">3m</th>'
          '<th class="num">6m</th><th class="num">vs SPY 3m</th><th class="num">Your stocks</th><th class="num">In uptrend</th>'
          '<th class="num">Candidates</th><th>Your stocks in it, strongest first</th></tr></thead><tbody>')

    def lead_rows(rows, label_fn):
        return "".join(
            f'<tr><td class="num mono"><b>{r["rank"]}</b><span class="dim"> / {r["of"]}</span></td><td>{label_fn(r)}</td>'
            f'<td class="num mono">{_heat(r["m1"], 8)}</td><td class="num mono">{_heat(r["m3"], 15)}</td><td class="num mono">{_heat(r["m6"], 25)}</td>'
            f'<td class="num mono">{_heat(r["vs_spy_3m"], 10)}</td><td class="num mono">{r["n"]}</td><td class="num mono">{r["pct_template"]}%</td>'
            f'<td class="num mono">{r["n_candidates"]}</td><td>{_chips(r["stocks"])}</td></tr>' for r in rows)
    themes = v.get("themes") or []
    th_html = ((lh.format(label="Theme (ETF)") + lead_rows(themes, lambda r: f'<b>{escape(r["name"])}</b> <span class="dim">{escape(r["etf"])} · '
                                                                         f'{escape(r["parent"])}</span>') + "</tbody></table>")
               if themes else '<div class="empty">No theme matched your stocks yet (industries arrive with the fundamentals, 120 stocks per run).</div>')
    secs = v.get("sector_rows") or []
    sec_html = ((lh.format(label="Sector (ETF)") + lead_rows(secs, lambda r: f'<b>{escape(r["name"])}</b> <span class="dim">{escape(r["etf"])}</span>')
                 + "</tbody></table>") if secs else '<div class="empty">No sector data yet.</div>')
    oth = v.get("other_industries") or []
    oth_rows = "".join(f'<tr><td><b>{escape(g["group"])}</b> <span class="dim">{escape(g["sector"])}</span></td><td class="num mono">{g["n"]}</td>'
                       f'<td class="num mono">{g["avg_rs"]}</td><td class="num mono">{g["pct_template"]}%</td><td>{_chips(g["stocks"])}</td></tr>' for g in oth)
    oth_html = (f'<details style="margin-top:8px"><summary class="dim" style="cursor:pointer;font-size:12px">{len(oth)} more industries in your list '
                f'that no theme ETF covers (ranked by your stocks\' average relative strength)</summary>'
                f'<table class="ap-table lead"><thead><tr><th>Industry</th><th class="num">Stocks</th><th class="num">Avg RS</th>'
                f'<th class="num">In uptrend</th><th>Your stocks, strongest first</th></tr></thead><tbody>{oth_rows}</tbody></table></details>') if oth else ""
    top = ", ".join(f'{escape(t["name"])} ({escape(t["etf"])})' for t in themes[:3]) or "—"
    return f"""
<details class="panel" id="p-sectors" open style="--pc:#7A3E9D">
  <summary><span class="p-title">Sector &amp; industry leadership</span><span class="p-desc">Strongest groups first. Strength = 1-month 30% /
  3-month 40% / 6-month 30% return. Leading themes that contain your stocks: {top}.</span></summary>
  <div class="panel-body">
  <h3 class="subsection">Whole market: sector and industry ETFs</h3>{etf_html}
  <h3 class="subsection">Leading themes → your stocks in them</h3>
  <p class="dim" style="font-size:12px;margin:2px 0 4px">In the order the whole market ranks the theme (the industry ETF table above). Only themes
  with at least one of your stocks are shown. A stock can sit in several themes (CrowdStrike: software, cybersecurity and cloud): themes come
  from Yahoo's industry plus a list of well-known pure plays, because Yahoo files cybersecurity, cloud and AI names under "Software".</p>
  {_CHIP_LEGEND}{th_html}{oth_html}
  <h3 class="subsection">Leading sectors → your stocks in them</h3>
  <p class="dim" style="font-size:12px;margin:2px 0 4px">In the order of the sector ETF ranking; only sectors with your stocks.</p>
  {sec_html}
  <p class="caveat">"In uptrend" = % of your stocks in that group passing the trend template. Industry momentum is one of the best-documented
  effects in markets (Moskowitz &amp; Grinblatt 1999): shortlist from the leading themes first. Only your liquid stocks are shown.</p>
  </div>
</details>"""


def _render_candidates(v: dict, strategy: dict) -> str:
    td = strategy["today"]
    vd = strategy["verdict"].get("breakout")

    def checks(r):
        return " ".join(f'<span class="chk {"pos" if ok else "neg"}">{"✓" if ok else "✗"} {escape(k)}</span>' for k, ok in r["checks"].items())
    rows = "".join(f"""<tr><td class="num mono">{i}</td><td class="tk"><b>{_tk(r, compact=True)}</b></td>
<td class="dim" style="font-size:11px">{escape(r.get('industry') or r.get('sector') or '')}<br>group {_n(r.get('group_pct'), '{:.0f}')}</td>
<td class="num mono"><b>{r['score']:.0f}</b></td><td class="num mono">{r['rs_pct']:.0f}</td>
<td class="num mono">{_n(r.get('mom_1m'), '{:+.0f}%')}</td><td class="num mono">{_n(r.get('mom_3m'), '{:+.0f}%')}</td>
<td class="num mono">{_n(r.get('from_high_pct'), '-{:.0f}%')}</td><td class="num mono">{_n(r.get('depth15'), '{:.0f}%')}</td>
<td style="font-size:11px">{escape('; '.join(r.get('growth_why') or [])) or '<span class="dim">no growth data / below 25%</span>'}</td>
<td style="font-size:12px;min-width:200px">{_entry_cell(r)}</td></tr>""" for i, r in enumerate(v["candidates"], 1))
    tbl = (f"""<table class="ap-table"><thead><tr><th class="num">#</th><th>Ticker</th><th>Industry</th><th class="num">Score</th><th class="num">RS</th>
<th class="num">1m</th><th class="num">3m</th><th class="num">From high</th><th class="num">15d range</th><th>Growth (CANSLIM C / A)</th><th>Buy point</th></tr></thead>
<tbody>{rows}</tbody></table>""" if rows else '<div class="empty">No stock passes every swing rule today (typical in a weak market).</div>')
    br = "".join(f"""<tr><td class="tk"><b>{_tk(r, compact=True)}</b></td><td class="num mono">{r['score']:.0f}</td>
<td class="dim" style="font-size:11px">{escape(r.get('industry') or '')}</td><td class="num mono">{r['close']:.2f}</td>
<td class="num mono"><b>{r['plan']['entry']:.2f}</b></td><td class="num mono">{r['plan']['limit']:.2f}</td><td class="num mono">{r['plan']['stop']:.2f}</td>
<td class="num mono">{r['plan']['risk_pct']:.1f}%</td><td class="num mono">{r['plan']['tp1']:.2f}</td><td class="num mono">{r['plan']['base_depth']:.1f}%</td>
<td class="num mono">{r['plan']['from_pivot_pct']:.1f}%</td></tr>""" for r in td["breakouts"])
    btbl = (f"""<table class="ap-table"><thead><tr><th>Ticker</th><th class="num">Score</th><th>Industry</th><th class="num">Close</th><th class="num">Buy-stop</th>
<th class="num">Limit</th><th class="num">Stop</th><th class="num">Risk</th><th class="num">Sell 1/3 at</th><th class="num">Base depth</th><th class="num">Under pivot</th></tr></thead>
<tbody>{br}</tbody></table>""" if br else '<div class="empty">No candidate is coiling in a tight base under its pivot this week.</div>')
    alm = "".join(f'<tr><td class="tk"><b>{escape(r["ticker"])}</b></td><td class="num mono">{r["score"]:.0f}</td><td>{checks(r)}</td></tr>' for r in v["almost"])
    atbl = (f'<details style="margin-top:8px"><summary class="dim" style="cursor:pointer;font-size:12px">{len(v["almost"])} stocks in a full uptrend that '
            f'miss one rule (why they are out)</summary><table class="ap-table"><thead><tr><th>Ticker</th><th class="num">Score</th><th>Rules</th></tr></thead>'
            f'<tbody>{alm}</tbody></table></details>') if alm else ""
    return f"""
<details class="panel" id="p-momentum" open style="--pc:#1F3A5F">
  <summary><span class="p-title">Swing candidates: leaders in leading groups</span><span class="p-desc">{v['n_candidates']} of {v['n_liquid']} liquid
  stocks pass every rule; the best {len(v['candidates'])} by swing score.</span></summary>
  <div class="panel-body">
  <p class="dim" style="font-size:12px;margin:2px 0 8px"><b>Rules (all must pass):</b> price ≥ $10, ≥ $50M traded a day, market cap ≥ $1B;
  <b>trend template</b> (close &gt; 50 &gt; 150 &gt; 200-day, 200-day rising, ≥ 30% above the 52-week low, within 25% of the high);
  relative strength ≥ 70; close in the top 30% of the 52-week range; industry (or sector) in the stronger half of groups.
  <b>Swing score</b> (0-100, for ranking): relative strength 35, group strength 20, growth 20 (sales ≥ 25% this quarter and TTM,
  accelerating, EPS ≥ 25%; neutral if unknown), closeness to the high 15, tightness of the last 15 sessions 10.</p>
  {tbl}{atbl}
  <h3 class="subsection" id="p-breakout">Breakouts from tight bases: this week's orders {_verdict_chip(vd)}</h3>
  <p class="dim" style="font-size:12px;margin:2px 0 6px">Candidates with RS ≥ 80 and a base ≤ 12% deep over 15 sessions, closing within 5% under
  a pivot near the 52-week high. Buy-stop-limit above the pivot (limit +1.5%), valid 5 sessions; stop under the last 7 lows (3-8%, ≥ 1 ATR);
  sell 1/3 at +2R and move the stop to entry; trail 1% under the 20-day EMA each weekend; close a trade still under +1R after 15 sessions.</p>
  {btbl}
  </div>
</details>"""


def _render_breakout_evidence(strategy: dict | None) -> str:
    bt = (((strategy or {}).get("backtest") or {}).get("swing") or {})
    b = (bt.get("strategies") or {}).get("breakout")
    if not b:
        return ""
    rows = _ev_row("<b>Main rules (candidates + market score)</b>", b["gated"]["all"], True)
    for vv in b.get("variants", []):
        rows += _ev_row(("&nbsp;&nbsp;neighbour: " if vv["neighbour"] else "") + escape(vv["name"]), vv["all"])
    lv = "".join(f'<tr><td>{escape(x["level"])}</td><td>{x["trades"]}</td><td>{_n(x["win_rate"], "{:.0f}%")}</td><td>{_sgn(x["avg_r"], "{:+.2f}")}</td></tr>'
                 for x in b.get("by_market_level", []))
    mc = "".join(f'<tr><td>{escape(x["level"])} (×{x["factor"]})</td><td>{x["days"]}</td><td>{_sgn(x["avg_fwd20"], "{:+.2f}", "%")}</td>'
                 f'<td>{_n(x["pct_up"], "{:.0f}%")}</td><td>{_sgn(x["worst"], "{:+.1f}", "%")}</td></tr>' for x in bt.get("market_check", []))
    return (f'<h3 class="subsection">Which rules matter? Breakout variants (same period)</h3>'
            f'<table class="ev"><thead><tr><th>Version</th><th>Trades</th><th>Win</th><th>Avg R</th><th>PF</th><th>Return</th><th>CAGR</th>'
            f'<th>Max DD</th><th>Hold</th></tr></thead><tbody>{rows}</tbody></table>'
            + (f'<div class="ev-grid" style="margin-top:10px"><div class="ev-card"><h4>Breakouts by market level on the signal day (no cap)</h4>'
               f'<table class="ev"><thead><tr><th>Level</th><th>Trades</th><th>Win</th><th>Avg R</th></tr></thead><tbody>{lv}</tbody></table></div>'
               f'<div class="ev-card"><h4>Does the market score work? SPY next 20 sessions by level</h4>'
               f'<table class="ev"><thead><tr><th>Level</th><th>Days</th><th>Avg</th><th>Up</th><th>Worst</th></tr></thead><tbody>{mc}</tbody></table></div></div>'
               if (lv or mc) else "")
            + '<p class="caveat">A filter earns its place if the main rules beat the row without it. The market score earns its place if breakouts '
              'and SPY do better at higher levels than at lower ones. Neighbours nudge the base rules one step each way (robustness).</p>')


def _render_swing_method() -> str:
    return """
<details class="panel" id="p-method" style="--pc:#555">
  <summary><span class="p-title">How the swing selection works</span><span class="p-desc">From your list to an order, and why each step is there.</span></summary>
  <div class="panel-body" style="font-size:13px;line-height:1.55">
  <p><b>1 · Market score (0-100, daily).</b> Trend of SPY / QQQ / IWM (30), breadth of your stocks (35: above 50 / 200-day, new highs vs
  lows, advance/decline line, % in full uptrends), stress (20: VIX, distribution days), risk appetite (15: discretionary vs staples, high
  yield vs treasuries, small vs large caps). Levels: ≥ 75 bullish ×1 (4 positions), ≥ 60 constructive ×0.75 (3), ≥ 45 neutral ×0.5 (2),
  ≥ 30 cautious ×0.25 (1), below 30 bearish ×0 (cash). Most breakouts fail in weak markets; this is CANSLIM's "M".</p>
  <p><b>2 · Leading groups.</b> Industries ranked by 1 / 3 / 6-month strength; candidates must be in the stronger half.</p>
  <p><b>3 · Leaders.</b> Minervini's trend template, relative strength ≥ 70, top 30% of the 52-week range, ≥ $50M a day, cap ≥ $1B.
  Why not your earlier filters as hard gates: a 2M-share minimum only removes high-priced stocks; sales growth alone has a poor record
  (fast-growing companies often disappoint), so growth is a score component, not a gate.</p>
  <p><b>4 · Buy point.</b> Only a breakout from a tight base near the high (O'Neil's pivot / Minervini's contraction): it gives a defined
  entry and a close stop (3-8%), so risk is fixed at $50.</p>
  <p><b>5 · Evidence gate.</b> Tested weekly on your stocks with every rule applied point-in-time; it feeds the Action Plan only if it beats
  random entries and is not luck. Growth and market cap cannot be backtested (no free history).</p>
  </div>
</details>"""


def _ev_row(label, m, hl=False):
    if not m:
        return ""
    return (f'<tr class="{"hl" if hl else ""}"><td>{label}</td><td>{m.get("trades", "—")}</td><td>{_n(m.get("win_rate"), "{:.0f}%")}</td>'
            f'<td>{_sgn(m.get("avg_r"), "{:+.2f}")}</td><td>{_n(m.get("pf"))}</td><td>{_sgn(m.get("return_pct"), "{:+.0f}", "%")}</td>'
            f'<td>{_sgn(m.get("cagr_pct"), "{:+.1f}", "%")}</td><td>{_n(m.get("max_dd_pct"), "{:.0f}%")}</td><td>{_n(m.get("avg_hold"), "{:.0f}")}</td></tr>')


def _render_evidence(strategy: dict | None) -> str:
    if not strategy:
        return ""
    bt = strategy.get("backtest") or {}
    sw = bt.get("swing") or {}
    if sw.get("error") or not sw.get("strategies"):
        body = f'<div class="empty">Backtest not available: {escape(str(sw.get("error", "not run yet")))}</div>'
    else:
        cards = []
        names = {"breakout": "Base breakouts (weekly buy-stop orders)",
                 "ma_pullback": "Bounces off the 50/100/200-day (weekly buy-stop orders)"}
        for k, b in sw["strategies"].items():
            g, u = b["gated"], b["ungated"]
            base = g["baseline"]
            checks = "".join(f'<li>{"✓" if c["ok"] else "✗" if c["ok"] is False else "·"} {escape(c["text"])}</li>' for c in b["verdict"]["checks"])
            cards.append(f"""<div class="ev-card"><h4>{names.get(k, k)} {_verdict_chip(b["verdict"])}</h4>
<table class="ev"><thead><tr><th>Version</th><th>Trades</th><th>Win</th><th>Avg R</th><th>PF</th><th>Return</th><th>CAGR</th><th>Max DD</th><th>Hold</th></tr></thead><tbody>
{_ev_row("With the market score", g["all"], True)}
{_ev_row("&nbsp;&nbsp;before the last 12 months", g["in_sample"])}
{_ev_row("&nbsp;&nbsp;last 12 months (test)", g["out_of_sample"])}
{_ev_row("No market filter", u["all"])}
<tr><td>Random entries, same rules (avg of {base.get("seeds")} runs)</td><td></td><td>{_n(base.get("win_rate"), "{:.0f}%")}</td>
<td>{_sgn(base.get("avg_r"), "{:+.2f}")}</td><td></td><td>{_sgn(base.get("return_pct"), "{:+.0f}", "%")}</td><td colspan="3"></td></tr>
</tbody></table>
<ul class="checklist">{checks}</ul>
<div class="caveat">{b.get("signals", 0)} setups found; the portfolio takes the strongest ones while slots are free (4 max, fewer as the market score falls).
Return / CAGR = $ result on a ${int(g["all"].get("capital") or 2000)} account trading $500 positions with ≤ $50 risk, after {sw.get("cost_pct", 0.1)}% cost per side.</div></div>""")
        bm = sw.get("benchmarks") or {}
        days = sw.get("score_days") or sw.get("switch_days") or {}
        dtxt = ", ".join(f"{k.lower()} {v}" for k, v in days.items())
        body = (f'<div class="caveat" style="margin-bottom:8px">Tested {escape(sw["start"])} → {escape(sw["end"])} ({sw["years"]} years) on '
                f'{sw["tickers"]} of your stocks in {sw.get("groups", 0)} groups, every swing rule applied day by day; run {escape(bt.get("run_date", ""))}, '
                f'refreshed weekly. Sessions per market level: {dtxt}. Same period: SPY {_sgn(bm.get("spy_return_pct"), "{:+.0f}", "%")} '
                f'({_sgn(bm.get("spy_cagr_pct"), "{:+.1f}", "%")}/yr), your universe equal-weighted {_sgn(bm.get("ew_return_pct"), "{:+.0f}", "%")} '
                f'({_sgn(bm.get("ew_cagr_pct"), "{:+.1f}", "%")}/yr). Last 12 months: SPY {_sgn(bm.get("spy_oos_pct"), "{:+.0f}", "%")}, '
                f'universe {_sgn(bm.get("ew_oos_pct"), "{:+.0f}", "%")}.</div>'
                f'<div class="ev-grid">{"".join(cards)}</div>')
    return f"""
<details class="panel" id="p-evidence" style="--pc:#1F3A5F">
  <summary><span class="p-title">Evidence: does the strategy have an edge?</span><span class="p-desc">Walk-forward backtest on your own
  stocks and real daily bars, after costs, against random entries. A setup feeds the Action Plan only if every check passes.</span></summary>
  <div class="panel-body">{body}
  {_render_breakout_evidence(strategy)}
  {_render_forward(strategy)}
  <p class="caveat" style="margin-top:10px"><b>Read this with care.</b> (1) Survivorship bias: the test uses today's list of stocks, so names
  that collapsed or were delisted are missing; that flatters every long strategy, which is why the yardstick is random entries from the
  SAME list, not SPY. (2) Historical earnings dates are not available for free, so the test cannot skip earnings like the live plan does.
  (3) Prices are not dividend-adjusted. (4) A passed test is evidence, not a guarantee: the forward record above is
  what confirms it over the next months.</p>
  </div>
</details>"""


def _render_action_plan(ap: dict | None, market_data: dict | None, date_str: str) -> str:
    """Top-of-page decision panel: open positions (browser-only) + ranked, sized ideas."""
    if not ap:
        return ""
    import json as _json
    cap = ap["regime_cap"]
    sz = ap["sizing"]
    rows, n_take = [], 0
    for c in ap["candidates"]:
        pl = c["plan"]
        take = c["eligible"] and n_take < cap
        n_take += 1 if take else 0
        lbl = '<span class="lbl take">TAKE</span>' if take else '<span class="lbl bench">Bench</span>'
        others = [x for x in c["sections"] if x != c["strategy"]]
        notes = [f'<span class="warn">{escape(n)}</span>' for n in c.get("notes", [])]
        if c["high_probability"]:
            notes.append("★ high-probability retest")
        if others:
            notes.append("also in: " + ", ".join(escape(_STRAT_LABELS.get(x, x)) for x in others))
        if c.get("monthly_leader") and c["strategy"] != "leader":
            notes.append("★ monthly leader")
        if c.get("picked"):
            notes.append(f"from this week's quality list (picked {escape(c['picked'][5:])}), still in its buy zone")
        if c.get("earnings") and not any("Earnings" in n for n in c.get("notes", [])):
            notes.append(f"next earnings {escape(c['earnings'])}")
        if c.get("detail"):
            notes.insert(0, escape(c["detail"]))
        if c.get("in_sections"):
            notes.insert(1, "in: " + escape(", ".join(c["in_sections"])))
        if c.get("industry") and not any(c["industry"] in n for n in c.get("notes", [])):
            notes.append(escape(c["industry"]))
        rr = ((pl["tp1"] - pl["entry"]) / (pl["entry"] - pl["stop"])) if pl.get("tp1") else None
        tp1_txt = f"{pl['tp1']:.2f}" if pl.get("tp1") else "—"
        tp2_txt = (f"{pl['tp2']:.2f}" if pl.get("tp2") else
                   ('<span class="dim" style="font-size:11px">trail 20 EMA</span>' if c.get("rule") == "mom"
                    else '<span class="dim" style="font-size:11px">close &gt; 5-day avg</span>' if c.get("rule") == "pb" else "—"))
        row = {"ticker": c["ticker"], "liquidity": c["liquidity"], "trade": c.get("trade")}
        strat = escape(_STRAT_LABELS.get(c["strategy"], c["strategy"]))
        rows.append(f"""
<tr class="ap-row {'ap-take' if take else 'ap-bench'}" data-ticker="{escape(c['ticker'])}" data-rank="{c['rank']}"
    data-eligible="{1 if c['eligible'] else 0}" data-entry="{pl['entry']}" data-stop="{pl['stop']}" data-tp1="{pl.get('tp1') or ''}"
    data-tp2="{pl.get('tp2') or ''}" data-shares="{c['shares']}" data-strategy="{strat}" data-type="{pl['entry_type']}" data-rule="{c.get('rule', '')}">
  <td class="ap-lbl">{lbl}</td><td class="num mono">{c['rank']}</td>
  <td class="tk"><b>{_tk(row, compact=True)}</b></td>
  <td><a class="setup ap-link" href="#p-{_STRATEGY_BLOCK.get(c['strategy'], 'breakout')}" title="Open this section's details">{strat} ↓</a></td>
  <td class="num mono"><b>{c['conviction']:.0f}</b></td>
  <td>{"Buy-stop-limit ↑" if pl.get("limit") else _ORDER_LABEL[pl['entry_type']]}{f'<br><span class="dim" style="font-size:10px">limit {pl["limit"]:.2f}</span>' if pl.get("limit") else ""}</td>
  <td class="num mono">{pl['entry']:.2f}</td><td class="num mono">{pl['stop']:.2f}</td>
  <td class="num mono">{tp1_txt}</td><td class="num mono">{tp2_txt}</td>
  <td class="num mono">{c['shares']:g}</td><td class="num mono">${c['position_usd']:.0f}</td>
  <td class="num mono">${c['risk_usd']:.0f}</td><td class="num mono">{f"1 : {rr:.1f}" if rr else "—"}</td>
  <td class="mono">{escape(c['valid_until'])}</td>
  <td class="ap-notes">{" · ".join(notes) or "—"}</td>
  <td><button class="ap-btn" data-take="1">I took this</button></td>
</tr>""")
    _bl = {"breakout": "Base breakout", "ma_pullback": "Bounce off the 50/100/200-day"}
    blocked = "".join(f'<div class="blocked">{escape(_bl.get(k, k))}: {escape(v)}.</div>'
                      for k, v in (ap.get("blocked") or {}).items() if v and not (k == "pullback" and "daily-check" in v))
    empty_msg = ("The market switch is OFF: no new swing trades. Manage open positions; nothing new to do."
                 if ap.get("v3") and cap == 0 else
                 "No setup passed your rules today. Manage your open positions; nothing new to do.")
    table = (blocked + f'<div class="empty">{empty_msg}</div>'
             if not rows else blocked + f"""
<table class="ap-table">
  <thead><tr><th></th><th class="num">#</th><th>Ticker</th><th>Setup</th><th class="num">Conviction</th><th>Order</th>
  <th class="num">Entry</th><th class="num">SL</th><th class="num">Sell 1/3 (2R)</th><th class="num">Rest</th><th class="num">Shares</th>
  <th class="num">Position</th><th class="num">Risk</th><th class="num">R:R (TP1)</th><th>Valid until</th><th>Notes</th><th></th></tr></thead>
  <tbody id="ap-rows">{"".join(rows)}</tbody>
</table>""")
    sector_warn = ("" if ap.get("sector_data") else
                   '<div class="ap-notes" style="margin:6px 0 0;max-width:none;"><span class="warn">No sector data in your CSV, so the '
                   '"max 2 per sector" rule cannot work yet.</span> Add a Sector column to input/manual_universe.csv.</div>')
    payload = _json.dumps({"md": market_data or {}, "regime": ap["regime"], "cap": cap, "max": sz["max_positions"],
                           "size": sz["trade_size"], "risk": sz["risk"], "fractional": sz["fractional"],
                           "date": date_str}).replace("</", "<\\/")
    return f"""
<section class="ap" id="action-plan">
  <div class="ap-head"><span class="t">Action Plan</span>
    <span class="s">Market score <b>{escape(ap['regime'])}</b> → at most <b>{cap}</b> open positions ·
    ${sz['trade_size']} per trade, max ${sz['risk']} risk · {'fractional shares on' if sz['fractional'] else 'whole shares only'}</span></div>
  <div class="ap-body">
    <div class="ap-steps">
      <div><b>1 · Manage open positions.</b> Do what the Action column says: exit, sell 1/3 at +2R (then the stop moves to your entry), raise the stop to the 20-day EMA level shown, or close a trade still under +1R after 15 sessions. Positions live only in this browser.</div>
      <div><b>2 · Weekend plan: place the TAKE orders exactly as shown.</b> Breakouts are buy-stop-limits ↑ valid until "valid until" (one week); nothing is bought "now". Right after a fill, enter the stop as a good-till-cancelled order and a limit sell for 1/3 of the shares at the 2R level. No order if the market switch is OFF.</div>
      <div><b>3 · Click "I took this"</b> after placing an order, and Close it here when you exit. Free slots and picks update automatically.</div>
    </div>
    <h3>My open positions</h3>
    <div class="ap-slots" id="ap-slots">Open positions: 0 of max {cap} → {cap} new trade(s) allowed (add your positions below).</div>
    <div id="pos-wrap"><div class="ap-notes">No positions stored in this browser yet.</div></div>
    <details><summary class="ap-notes" style="cursor:pointer">Add a position manually</summary>
      <form class="pos-form" id="pos-form">
        <label>Ticker<input name="t" required></label><label>Entry<input name="entry" type="number" step="any" required></label>
        <label>Shares<input name="shares" type="number" step="any" required></label><label>Stop<input name="stop" type="number" step="any" required></label>
        <label>TP1 (+2R)<input name="tp1" type="number" step="any" required></label><label>TP2 (blank = trail)<input name="tp2" type="number" step="any"></label>
        <label>Rules<select name="rule"><option value="mom">Base breakout / MA bounce</option><option value="">Older section (TP2)</option></select></label>
        <button class="ap-btn" type="submit">Add</button>
      </form>
    </details>
    <details><summary class="ap-notes" style="cursor:pointer">Back up / move positions to another device</summary>
      <button class="ap-btn" id="pos-export" type="button">Show backup text</button>
      <button class="ap-btn" id="pos-import" type="button">Restore from text</button>
      <textarea class="pos-io" id="pos-io" placeholder="Backup text appears here; paste backup text here to restore."></textarea>
    </details>
    <div class="ap-notes" style="margin-top:6px;max-width:none;">Privacy: positions are saved only in this browser (localStorage) on this device.
    They are never uploaded or committed, and the public page does not contain them. Clearing browser data deletes them, so keep a backup.</div>

    <h3>Today's ranked ideas</h3>
    {table}
    {sector_warn}
    <div class="ap-notes" style="margin-top:6px;max-width:none;">Only breakouts from tight bases in swing candidates (leaders in leading
    groups) feed this plan, and only while the breakout passes its backtest. Ranked by swing score (relative strength, group strength, growth,
    closeness to the high, tightness). Rules: open positions capped by the market score (×1 = 4, ×0.75 = 3, ×0.5 = 2, ×0.25 = 1, ×0 = none),
    one idea per ticker, max 2 per sector and 1 per industry, no entry with earnings inside ~3 weeks, stop between 3% (and 1 ATR) and 8%,
    share prices above ${sz['trade_size']} are benched. Shares = smaller of ${sz['trade_size']} ÷ entry and ${sz['risk']} ÷ (entry − SL).</div>
  </div>
  <script id="ap-data" type="application/json">{payload}</script>
</section>"""


_AP_SCRIPT = r"""
(function () {
  var el = document.getElementById("ap-data");
  if (!el) return;
  var D = JSON.parse(el.textContent), KEY = "swingTool.positions.v1";
  function load() { try { return JSON.parse(localStorage.getItem(KEY) || "[]"); } catch (e) { return []; } }
  function save(ps) { try { localStorage.setItem(KEY, JSON.stringify(ps)); } catch (e) { alert("Could not save in this browser."); } }
  function r2(x) { return Math.round(x * 100) / 100; }
  function f2(x) { return (x == null || isNaN(x)) ? "—" : Number(x).toFixed(2); }
  function esc(x) { return String(x).replace(/[&<>"]/g, function (c) { return {"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;"}[c]; }); }

  function bdays(a, b) {          // weekdays from date a (exclusive) to date b (inclusive)
    if (!a || !b) return 0;
    var d = new Date(a + "T12:00:00Z"), e = new Date(b + "T12:00:00Z"), n = 0;
    while (d < e) { d.setUTCDate(d.getUTCDate() + 1); var w = d.getUTCDay(); if (w && w < 6) n++; }
    return n;
  }
  function action(p, m) {
    if (!m) return {cls: "nodata", text: "Not in today's scan data: check the chart yourself"};
    if (p.rule === "mom" || p.rule === "pb") return actionV3(p, m);
    if (m.l <= p.stop) return {cls: "exit", text: "EXIT: stop touched (low " + f2(m.l) + " ≤ SL " + f2(p.stop) + "). If your stop order was live, you are already out."};
    if (p.tp2 && m.h >= p.tp2) return {cls: "tp", text: "TP2 reached (high " + f2(m.h) + "): close the rest"};
    if (!p.tp1Taken && m.h >= p.tp1) return {cls: "tp", text: "TP1 reached: sell half, then tick 'TP1 taken' (stop moves to entry)"};
    var held = bdays(p.opened, m.d);
    if (!p.tp1Taken && held >= 15) return {cls: "exit", text: "Time exit: " + held + " sessions without reaching TP1. Close it to free the slot for a better idea"};
    var risk0 = p.entry - (p.initStop || p.stop), rNow = risk0 > 0 ? (m.c - p.entry) / risk0 : 0;
    if (!p.tp1Taken && rNow < 1) return {cls: "hold", text: "Hold: keep the planned stop until the trade is 1R in profit (now " + rNow.toFixed(1) + "R)"};
    var c = [p.stop];
    if (m.st && m.st < m.c) c.push(m.st);
    if (m.low10 && m.low10 * 0.99 < m.c) c.push(r2(m.low10 * 0.99));
    if (p.tp1Taken) c.push(p.entry);
    var ns = r2(Math.max.apply(null, c));
    if (ns > p.stop * 1.005) return {cls: "trail", text: "Raise stop to " + f2(ns) + " (trailing: Supertrend / 10-day low)", ns: ns};
    return {cls: "hold", text: "Hold: no action"};
  }

  function actionV3(p, m) {
    var risk0 = p.entry - (p.initStop || p.stop), rNow = risk0 > 0 ? (m.c - p.entry) / risk0 : 0;
    var held = bdays(p.opened, m.d);
    if (m.l <= p.stop) return {cls: "exit", text: "EXIT: stop touched (low " + f2(m.l) + " ≤ SL " + f2(p.stop) + "). If your stop order was live, you are already out."};
    if (p.rule === "pb") {
      if (m.sma5 && m.c > m.sma5) return {cls: "exit", text: "EXIT at the next open: closed above the 5-day average (" + f2(m.sma5) + ")"};
      if (held >= 7) return {cls: "exit", text: "Time exit at the next open: " + held + " sessions held"};
      return {cls: "hold", text: "Hold: exit after the first close above the 5-day average (now " + f2(m.sma5) + ")"};
    }
    if (!p.tp1Taken && m.h >= p.tp1) return {cls: "tp", text: "+2R reached: sell 1/3, then tick 'TP1 taken' (stop moves to your entry)"};
    if (!p.tp1Taken) {
      if (held >= 15 && rNow < 1) return {cls: "exit", text: "Time exit: " + held + " sessions and still under +1R (" + rNow.toFixed(1) + "R). Close it to free the slot"};
      return {cls: "hold", text: "Hold: keep the initial stop until +2R (now " + rNow.toFixed(1) + "R)"};
    }
    var ns = r2(Math.max(p.stop, p.entry, m.ema20 ? m.ema20 * 0.99 : 0));
    if (ns > p.stop * 1.002) return {cls: "trail", text: "Raise the stop to " + f2(ns) + " (1% under the 20-day EMA)", ns: ns};
    return {cls: "hold", text: "Hold the rest: stop " + f2(p.stop) + " trails the 20-day EMA each weekend"};
  }

  function render() {
    var ps = load(), held = {}, cap = Math.min(D.cap, D.max);
    ps.forEach(function (p) { held[p.t] = 1; });
    var free = Math.max(0, cap - ps.length);
    var slots = document.getElementById("ap-slots");
    slots.className = "ap-slots" + (free === 0 ? " full" : "");
    slots.textContent = "Open positions: " + ps.length + " of max " + cap + " (market " + D.regime + ") → " +
      (free === 0 ? "no new trades today; manage what you hold." : free + " new trade(s) allowed.");
    var wrap = document.getElementById("pos-wrap");
    if (!ps.length) { wrap.innerHTML = '<div class="ap-notes">No positions stored in this browser yet.</div>'; }
    else {
      var h = '<table class="ap-table"><thead><tr><th>Ticker</th><th>Setup</th><th class="num">Entry</th><th class="num">Shares</th>' +
        '<th class="num">SL</th><th class="num">TP1</th><th class="num">TP2</th><th class="num">Last</th><th class="num">P/L</th>' +
        '<th class="num">R</th><th>Action</th><th></th></tr></thead><tbody>';
      ps.forEach(function (p, i) {
        var m = D.md[p.t], a = action(p, m), last = m ? m.c : null;
        var pl = last != null ? (last - p.entry) * p.shares : null, risk0 = p.entry - (p.initStop || p.stop);
        var R = (last != null && risk0 > 0) ? (last - p.entry) / risk0 : null;
        h += "<tr class='pos-row' data-ticker='" + esc(p.t) + "'><td><b>" + esc(p.t) + "</b><div class='ap-notes'>since " + esc(p.opened || "") + "</div></td><td>" + esc(p.strat || "") +
          "</td><td class='num mono'>" + f2(p.entry) + "</td><td class='num mono'>" + p.shares + "</td><td class='num mono'>" + f2(p.stop) +
          "</td><td class='num mono'>" + f2(p.tp1) + "</td><td class='num mono'>" + f2(p.tp2) + "</td><td class='num mono'>" + f2(last) +
          "</td><td class='num mono' style='color:" + (pl >= 0 ? "var(--sig-pos)" : "var(--sig-neg)") + "'>" + (pl == null ? "—" : (pl >= 0 ? "+$" : "−$") + Math.abs(pl).toFixed(0)) +
          "</td><td class='num mono'>" + (R == null ? "—" : R.toFixed(1)) + "</td><td><span class='act " + a.cls + "'>" + esc(a.text) + "</span>" +
          (a.ns ? " <button class='ap-btn' data-act='trail' data-i='" + i + "' data-ns='" + a.ns + "'>Apply</button>" : "") +
          "</td><td><label class='ap-notes'><input type='checkbox' data-act='tp1' data-i='" + i + "'" + (p.tp1Taken ? " checked" : "") + "> TP1 taken</label> " +
          "<button class='ap-btn' data-act='stop' data-i='" + i + "'>Edit SL</button> <button class='ap-btn danger' data-act='close' data-i='" + i + "'>Close</button></td></tr>";
      });
      wrap.innerHTML = h + "</tbody></table>";
    }
    var rows = Array.prototype.slice.call(document.querySelectorAll(".ap-row"));
    rows.sort(function (a, b) { return a.dataset.rank - b.dataset.rank; });
    var n = 0;
    rows.forEach(function (r) {
      var l = r.querySelector(".ap-lbl");
      r.classList.remove("ap-take", "ap-bench", "ap-held");
      if (held[r.dataset.ticker]) { r.classList.add("ap-held"); l.innerHTML = '<span class="lbl held">Held</span>'; return; }
      if (r.dataset.eligible === "1" && n < free) { r.classList.add("ap-take"); l.innerHTML = '<span class="lbl take">TAKE</span>'; n++; }
      else { r.classList.add("ap-bench"); l.innerHTML = '<span class="lbl bench">Bench</span>'; }
    });
  }

  document.addEventListener("click", function (e) {
    var b = e.target.closest("button"); if (!b) return;
    var ps = load();
    if (b.dataset.take) {
      var d = b.closest(".ap-row").dataset;
      var fill = prompt("Fill price for " + d.ticker + "?", d.entry); if (fill === null) return;
      var sh = prompt("Shares bought?", d.shares); if (sh === null) return;
      ps.push({t: d.ticker, entry: +fill, shares: +sh, stop: +d.stop, initStop: +d.stop, tp1: +d.tp1, tp2: d.tp2 ? +d.tp2 : null,
               strat: d.strategy, rule: d.rule || null, opened: D.date, tp1Taken: false});
      save(ps); render(); return;
    }
    var i = +b.dataset.i;
    if (b.dataset.act === "close" && confirm("Remove " + ps[i].t + " from your open positions?")) { ps.splice(i, 1); save(ps); render(); }
    if (b.dataset.act === "trail") { ps[i].stop = +b.dataset.ns; save(ps); render(); }
    if (b.dataset.act === "stop") { var v = prompt("New stop for " + ps[i].t + "?", ps[i].stop); if (v !== null && +v > 0) { ps[i].stop = +v; save(ps); render(); } }
    if (b.id === "pos-export") { document.getElementById("pos-io").value = JSON.stringify(ps); }
    if (b.id === "pos-import") {
      try { var x = JSON.parse(document.getElementById("pos-io").value); if (Array.isArray(x)) { save(x); render(); } }
      catch (err) { alert("That backup text is not valid."); }
    }
  });
  document.addEventListener("change", function (e) {
    var c = e.target; if (c.dataset.act !== "tp1") return;
    var ps = load(), p = ps[+c.dataset.i]; p.tp1Taken = c.checked; if (c.checked) p.stop = Math.max(p.stop, p.entry);
    save(ps); render();
  });
  var form = document.getElementById("pos-form");
  if (form) form.addEventListener("submit", function (e) {
    e.preventDefault(); var f = new FormData(form), ps = load();
    ps.push({t: String(f.get("t")).toUpperCase().trim(), entry: +f.get("entry"), shares: +f.get("shares"), stop: +f.get("stop"),
             initStop: +f.get("stop"), tp1: +f.get("tp1"), tp2: f.get("tp2") ? +f.get("tp2") : null, rule: f.get("rule") || null,
             strat: "Manual", opened: D.date, tp1Taken: false});
    save(ps); form.reset(); render();
  });
  function openFromHash() {
    var id = location.hash.slice(1), n = id && document.getElementById(id);
    while (n) { if (n.tagName === "DETAILS") n.open = true; n = n.parentElement; }
  }
  window.addEventListener("hashchange", openFromHash); openFromHash();
  render();
})();
"""


def _sub(title: str, note: str = "") -> str:
    note_html = f' <span class="count">· {note}</span>' if note else ""
    return f'<h3 class="subsection">{title}{note_html}</h3>'


def _history(label: str, n: int, table: str) -> str:
    return f'<h3 class="subsection">{label} <span class="count">· {n}</span></h3>{table}'


def render(
    *,
    date_str: str,
    generated_at_utc: str,
    breadth: dict,
    candidates: list[dict],
    watchlist: list[dict] | None = None,
    supertrend: list[dict] | None = None,
    recovery: list[dict] | None = None,
    support: list[dict] | None = None,
    resistance: list[dict] | None = None,
    retest: list[dict] | None = None,
    holding: list[dict] | None = None,
    reversal: list[dict] | None = None,
    fake: list[dict] | None = None,
    high_prob: list[dict] | None = None,
    mtf_rsi: list[dict] | None = None,
    positional: list[dict] | None = None,
    recent_quality: list[dict],
    recent_quality_watchlist: list[dict] | None = None,
    recent_quality_supertrend: list[dict] | None = None,
    recent_quality_recovery: list[dict] | None = None,
    recent_resistance: list[dict] | None = None,
    recent_retest: list[dict] | None = None,
    recent_pullback: list[dict] | None = None,
    recent_positional: list[dict] | None = None,
    data_health: dict | None = None,
    golden_cross: list[dict] | None = None,
    ema2050: list[dict] | None = None,
    early_reversal: list[dict] | None = None,
    recent_earlyrev: list[dict] | None = None,
    self_check: dict | None = None,
    monthly_leaders: dict | None = None,
    value: list[dict] | None = None,
    recent_value: list[dict] | None = None,
    bases: list[dict] | None = None,
    recent_bases: list[dict] | None = None,
    vcp: list[dict] | None = None,
    recent_vcp: list[dict] | None = None,
    hidden_blocks: list[str] | None = None,
    strategy: dict | None = None,
    positional_blocks: list[str] | None = None,
    trade_rules: dict | None = None,
    trade_logs: dict | None = None,
    trade_scoreboards: dict | None = None,
    strategy_scoreboards: dict | None = None,
    action_plan: dict | None = None,
    market_data: dict | None = None,
    quality_meta: dict | None = None,
    sector_counts: dict,
    funnel: dict,
    eligible_refreshed_at: str,
) -> str:
    """Assemble the dashboard: one colour-coded block per strategy category."""
    L = lambda x: x or []
    watchlist, supertrend, recovery = L(watchlist), L(supertrend), L(recovery)
    support, resistance, retest, holding = L(support), L(resistance), L(retest), L(holding)
    reversal, fake, high_prob, mtf_rsi, positional = L(reversal), L(fake), L(high_prob), L(mtf_rsi), L(positional)
    rq, rq_wl, rq_st, rq_rec = L(recent_quality), L(recent_quality_watchlist), L(recent_quality_supertrend), L(recent_quality_recovery)
    rq_res, rq_ret, rq_pb, rq_pos = L(recent_resistance), L(recent_retest), L(recent_pullback), L(recent_positional)
    golden_cross, ema2050 = L(golden_cross), L(ema2050)
    early_reversal, rq_rev = L(early_reversal), L(recent_earlyrev)
    value, rq_val = L(value), L(recent_value)
    bases, rq_bases, vcp, rq_vcp = L(bases), L(recent_bases), L(vcp), L(recent_vcp)
    trade_logs, trade_scoreboards, strategy_scoreboards = trade_logs or {}, trade_scoreboards or {}, strategy_scoreboards or {}
    CAT_STRATS = {"breakout": ["breakout"], "watch": ["breakout", "watchlist", "resistance", "vcp"], "bases": ["base_support"], "retest": ["retest", "holding"],
                  "trend": ["supertrend"], "pullback": ["support", "reversal", "mtf_rsi"], "recovery": ["recovery"],
                  "positional": ["positional", "golden_cross"], "ema2050": ["ema2050"],
                  "earlyrev": ["early_reversal"], "value": ["fair_value", "golden_cross_50"],
                  "leaders": ["leader"]}

    def track(cid: str) -> str:
        """Per-strategy scoreboards + full signal log for a block's Full detail."""
        sbs = "".join(_scoreboard(strategy_scoreboards.get(st), _STRAT_LABELS[st]) for st in CAT_STRATS[cid])
        rows = trade_logs.get(cid, [])
        return (_sub("Trade outcomes", f"every recommendation in this block, tracked for {f.get('crossover_log_days', 45)} days")
                + sbs + _render_signal_log_table(rows))
    f = funnel

    # ---- Confluence: tickers in 2+ sections TODAY (fake = avoid list and ★ = subset of retest: excluded) ----
    section_rows = {
        "Breakouts": candidates, "Watchlist": watchlist, "Near resistance": resistance,
        "Break & retest": retest, "Holding above": holding, "Supertrend": supertrend,
        "Near support": support, "Reversal": reversal, "MTF RSI": mtf_rsi,
        "Recovery": recovery, "Positional": positional,
        "Golden cross": golden_cross, "EMA 20/50 cross": ema2050, "Early reversal": early_reversal,
        "Fair value / GC 50/200": value, "Bases at support": bases, "VCP": vcp,
    }
    sections_by_ticker: dict[str, set] = {}
    for name, rows in section_rows.items():
        for r in rows:
            sections_by_ticker.setdefault(r["ticker"], set()).add(name)
    for rows in list(section_rows.values()) + [high_prob, fake, rq, rq_wl, rq_st, rq_rec, rq_res, rq_ret, rq_pb, rq_pos,
                                               rq_rev, rq_val, rq_bases, rq_vcp, *trade_logs.values()]:
        for r in rows:
            r["confluence"] = sorted(sections_by_ticker.get(r["ticker"], ()))
    multi = sorted(((t, sorted(sec)) for t, sec in sections_by_ticker.items() if len(sec) >= 2),
                   key=lambda kv: -len(kv[1]))

    cats = [
        ("breakout", "Breakouts",
         [("breakout", r) for r in candidates],
         [("breakout", r) for r in rq],
         _sub("Today's breakouts", f"top {f.get('max_breakouts_cap', 5)}") + _render_candidates_table(candidates)
         + _history("This week's quality breakouts", len(rq), _render_recent_quality_table(rq, date_str)) + track("breakout"), None),
        ("watch", "Breakout setups: coiling, VCP &amp; triggered",
         [("watchlist", r) for r in watchlist] + [("resistance", r) for r in resistance] + [("vcp", r) for r in vcp]
         + [("breakout", r) for r in candidates],
         [("watchlist", r) for r in rq_wl] + [("setup", r) for r in rq_res] + [("setup", r) for r in rq_vcp]
         + [("breakout", r) for r in rq],
         _sub("Triggered today", f"broke out today · top {f.get('max_breakouts_cap', 5)}") + _render_candidates_table(candidates)
         + _history("This week's quality breakouts", len(rq), _render_recent_quality_table(rq, date_str))
         + _sub("Swing-ready watchlist", f"top {f.get('max_watchlist_cap', 8)}") + _render_watchlist_table(watchlist)
         + _sub("Near resistance", f"top {f.get('max_resistance_cap', 10)}") + _render_resistance_table(resistance)
         + _sub("VCP forming", f"volatility contraction, buy-stop at the pivot · top {f.get('max_vcp_cap', 8)}") + _render_vcp_table(vcp)
         + _history("This week's quality VCPs", len(rq_vcp), _render_setup_history_table(rq_vcp, date_str))
         + _history("This week's quality watchlist", len(rq_wl), _render_recent_quality_watchlist_table(rq_wl, date_str))
         + _history("This week's quality near-resistance names", len(rq_res), _render_setup_history_table(rq_res, date_str)) + track("watch"), None),
        ("bases", "Bases at support: consolidation &amp; double bottom",
         [("base_support", r) for r in bases],
         [("setup", r) for r in rq_bases],
         _sub("Today's bases on strong support", f"uptrend context · top {f.get('max_bases_cap', 10)}") + _render_bases_table(bases)
         + _history("This week's quality bases", len(rq_bases), _render_setup_history_table(rq_bases, date_str))
         + track("bases"),
         None),
        ("retest", "Break &amp; retest",
         [("high_prob" if r.get("high_probability") else "retest", r) for r in retest] + [("holding", r) for r in holding],
         [("setup", r) for r in rq_ret],
         _sub('<span class="tag hp">★</span> High-probability: old resistance retested as support') + _render_high_prob_table(high_prob)
         + _sub("Break &amp; retest", f"top {f.get('max_retest_cap', 8)}") + _render_retest_table(retest)
         + _sub("Holding above breakout", f"top {f.get('max_holding_cap', 8)}") + _render_holding_table(holding)
         + _sub("Fake / failed breakouts", "avoid list") + _render_fake_table(fake)
         + _history("This week's quality breakouts-in-progress", len(rq_ret), _render_setup_history_table(rq_ret, date_str)) + track("retest"), fake),
        ("trend", "Trend following: Supertrend flips",
         [("supertrend", r) for r in supertrend],
         [("supertrend", r) for r in rq_st],
         _sub("Today's Supertrend longs", f"fresh flips ≤ {f.get('supertrend_max_flip_age_days', 20)}d") + _render_supertrend_table(supertrend)
         + _history("This week's quality Supertrend names", len(rq_st), _render_recent_quality_supertrend_table(rq_st, date_str)) + track("trend"), None),
        ("pullback", "Pullback &amp; reversal",
         [("support", r) for r in support] + [("reversal", r) for r in reversal] + [("mtf_rsi", r) for r in mtf_rsi],
         [("setup", r) for r in rq_pb],
         _sub("Near support", f"top {f.get('max_support_cap', 10)}") + _render_support_table(support)
         + _sub("Reversal swing setups", f"top {f.get('max_reversal_cap', 6)}") + _render_reversal_table(reversal)
         + _sub("Multi-timeframe RSI momentum") + _render_mtf_rsi_table(mtf_rsi)
         + _history("This week's quality pullback names", len(rq_pb), _render_setup_history_table(rq_pb, date_str)) + track("pullback"), None),
        ("recovery", "Recovery: coming out of correction",
         [("recovery", r) for r in recovery],
         [("recovery", r) for r in rq_rec],
         _sub("Today's recovery setups", f"top {f.get('max_recovery_cap', 6)}") + _render_recovery_table(recovery)
         + _history("This week's quality recovery names", len(rq_rec), _render_recent_quality_recovery_table(rq_rec, date_str)) + track("recovery"), None),
        ("positional", "Positional: quality at a fair price &amp; golden crosses",
         [("positional", r) for r in positional] + [("golden_cross", r) for r in golden_cross],
         [("setup", r) for r in rq_pos],
         _sub("Today's positional candidates", f"top {f.get('max_positional_cap', 8)}") + _render_positional_table(positional)
         + _sub("Golden cross (20 EMA over 200 EMA)", f"fresh ≤ {f.get('gc_max_age', 10)} sessions, quality + fair value, top {f.get('max_golden_cap', 8)}")
         + _render_golden_table(golden_cross)
         + _history("This week's quality positional names", len(rq_pos), _render_setup_history_table(rq_pos, date_str))
         + track("positional"),
         None),
        ("ema2050", "EMA 20/50 crossover (uptrend only)",
         [("ema2050", r) for r in ema2050],
         [],
         _sub("Today's 20/50 crosses", f"last {f.get('ema2050_max_age', 5)} sessions, freshest first")
         + _render_ema2050_table(ema2050)
         + track("ema2050"),
         None),
        ("earlyrev", "Early reversals: financially solid names",
         [("early_reversal", r) for r in early_reversal],
         [("setup", r) for r in rq_rev],
         _sub("Today's early reversals", f"BUY confirmations (≤ 2 sessions) and live ⚠ warnings, top {f.get('max_earlyrev_cap', 8)}")
         + _render_earlyrev_table(early_reversal)
         + _history("This week's quality early reversals", len(rq_rev), _render_setup_history_table(rq_rev, date_str))
         + track("earlyrev"),
         None),
        ("value", "Fair value &amp; golden cross 50/200: strong fundamentals",
         [(r.get("strategy", "fair_value"), r) for r in value],
         [("setup", r) for r in rq_val],
         _sub("Today's fair-value &amp; 50/200 golden-cross names",
              f"type shown per row · forward P/E vs own history weighted most · top {f.get('max_value_cap', 10)}")
         + _render_value_table(value)
         + _history("This week's quality fair-value / golden-cross names", len(rq_val), _render_setup_history_table(rq_val, date_str))
         + track("value"),
         None),
    ]
    # Swing blocks (in this order) and the separate positional area; removed sections are not shown.
    hidden = set(hidden_blocks or []) | {"breakout"}           # breakouts now live inside "watch"
    pos_ids = list(positional_blocks or [])
    swing_order = ["watch", "retest", "bases", "earlyrev"]
    swing_cats = sorted((c for c in cats if c[0] not in hidden and c[0] not in pos_ids),
                        key=lambda c: swing_order.index(c[0]) if c[0] in swing_order else 99)
    pos_cats = [c for c in cats if c[0] in pos_ids]
    cats = swing_cats + pos_cats
    week_override = {}
    for cid, _t, _today, week, _d, _a in cats:
        sb = _scoreboard(trade_scoreboards.get(cid), "Scoreboard")
        if cid == "ema2050":   # no weekly quality list: show the recent trades instead
            week_override[cid] = (sb + _mini_log(trade_logs.get(cid, [])),
                                  f"Scoreboard &amp; recent trades ({f.get('crossover_log_days', 45)} days)",
                                  len(trade_logs.get(cid, [])))
        else:
            qm = (quality_meta or {}).get(cid)
            qline = ""
            if qm:
                qline = (f'<div class="qmeta"><b>{qm["actionable"]}</b> of {qm["listed"]} still actionable today '
                         f'(<span class="st st-buy">Buy zone</span> or <span class="st st-pend">Order pending</span>)'
                         + (f' · {qm["dropped"]} removed this week (stopped out or expired)' if qm["dropped"] else "") + '</div>')
            week_override[cid] = (sb + qline + _mini_week(week, date_str), "Scoreboard + this week's quality list", len(week))

    def top_names(items):
        names = [r["ticker"] for _, r in sorted(items, key=lambda kv: _sc(kv[1]), reverse=True)]
        return ", ".join(dict.fromkeys(names)) or "—"

    glance = "".join(
        f'<a href="#p-{cid}" style="--pc:{PANEL_COLORS[cid]}"><div class="g-title">{title}</div>'
        f'<div class="g-count{" zero" if not today else ""}">{len(today)}</div>'
        f'<div class="g-sub">today · {len(week)} this week</div>'
        f'<div class="g-top" title="{escape(top_names(today))}">{escape(top_names(today))}</div></a>'
        for cid, title, today, week, _d, _a in swing_cats
    )
    multi_html = (
        "".join(f'<span class="cf {"cf3" if len(sec) >= 3 else "cf2"}" title="{escape(", ".join(sec))}">'
                f'{escape(t)} ×{len(sec)}</span> ' for t, sec in multi)
        if multi else '<span class="dim">none today</span>'
    )
    def _blocks(cs):
        return "".join(
            _category(cid, title, today, week, detail, date_str, avoid,
                      *(week_override[cid] if cid in week_override else (None, "This week's quality list", None)))
            for cid, title, today, week, detail, avoid in cs)
    cats_html = _blocks(swing_cats)
    pos_html = _blocks(pos_cats)
    base_sb = strategy_scoreboards.get("baseline")
    baseline_html = (f'<h3 class="subsection">Random-entry baseline</h3><p class="dim" style="font-size:12px;margin:4px 0 8px;">'
                     f'Every day {5} liquid stocks are picked at random and "bought" with a plain 2-ATR stop and the same order '
                     f'and exit rules. A section only has an edge if its closed-trade average R beats this over time.</p>'
                     + _scoreboard(base_sb, "Baseline"))
    sc = self_check or {}
    sc_rows = "".join(
        f'<tr><td class="ticker">{escape(x["ticker"])}</td><td>{escape(_STRAT_LABELS.get(x["section"], x["section"]))}</td>'
        f'<td>{"would have been shown today" if x["shown"] else "gated, not shown"}</td><td>{escape(x["reason"])}</td></tr>'
        for x in sc.get("removed", [])[:60])
    ws = sc.get("whipsaw_crosses", {})
    ws_txt = ", ".join(f'{_STRAT_LABELS.get(k, k)} {v}' for k, v in ws.items() if v) or "none"
    self_check_html = f"""
  <h3 class="subsection">Signal self-check</h3>
  <p class="dim" style="font-size:12px;margin:4px 0 8px;">Every planned signal is re-tested with a second, independent
  implementation (plain-loop EMA, RSI and Supertrend) and basic trade rules. {sc.get("checked", 0)} checked today,
  {len(sc.get("removed", []))} removed. Whipsaw crosses rejected at detection (EMA under the other for too short or too
  shallow a phase): {escape(ws_txt)}.</p>
  {('<table class="candidates"><thead><tr><th>Ticker</th><th>Section</th><th>Status</th><th>Why it was removed</th></tr></thead><tbody>'
    + sc_rows + '</tbody></table>') if sc_rows else '<p class="dim">Nothing removed today.</p>'}"""
    diag_body = f"""
  <h3 class="subsection">Breadth of your universe (context only: the market switch decides position limits)</h3>
  {_render_breadth_panel(breadth)}
  {_render_forward(strategy)}"""

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>Swing Scan — {escape(date_str)}</title>
<style>{CSS}{CSS_V3}{CSS_V5}</style>
</head>
<body>
<div class="container">
  <header class="masthead">
    <div class="masthead-top">
      <div>
        <h1 class="title">Swing Scan</h1>
        <div class="title-sub">Momentum leaders in a healthy market, tested on your own universe. <a href="positional.html">Positional strategy →</a>
        · <a href="accumulation.html">Accumulation zones (200-day / 50-EMA) →</a></div>
      </div>
      <div class="date-block">
        <div class="date-primary">{escape(date_str)}</div>
        <div class="date-secondary">Generated {escape(generated_at_utc)}</div>
      </div>
    </div>
  </header>

  {_render_health(data_health)}
  {_render_market((strategy or {}).get("market"))}
  {_render_action_plan(action_plan, market_data, date_str)}
  {_render_sectors(strategy["view"]) if strategy and strategy.get("view") else ""}
  {_render_candidates(strategy["view"], strategy) if strategy and strategy.get("view") else ""}
  {_render_evidence(strategy)}

  <div class="research" style="padding:12px 16px">Positional trading (3-12 month holds) now has its own page with a tested
  quality + value + momentum strategy and a tracked model portfolio: <a class="navlink" href="positional.html">Open the positional page →</a></div>

  <details class="panel" id="p-diag" style="--pc:{PANEL_COLORS['diag']}">
    <summary><span class="p-title">Diagnostics</span><span class="p-desc">Universe breadth, signal self-check, sector distribution and the full filter funnel.</span></summary>
    <div class="panel-body">{diag_body}</div>
  </details>
  {_render_swing_method()}

  <footer>
    <div>Eligible universe last refreshed: {escape(eligible_refreshed_at)}</div>
    <div>Not investment advice. For personal research use.</div>
  </footer>
</div>
<script>{_AP_SCRIPT}</script>
</body>
</html>
"""


def write_report(html: str, reports_dir: Path, date_str: str) -> Path:
    reports_dir.mkdir(parents=True, exist_ok=True)
    path = reports_dir / f"{date_str}.html"
    path.write_text(html, encoding="utf-8")
    return path


# ============================================================================
# Root index — landing page listing all reports
# ============================================================================

def render_index(reports_dir: Path, latest: dict | None = None) -> str:
    """Render root index.html. Lists every dated report (newest first).

    Args:
      reports_dir: folder containing YYYY-MM-DD.html files
      latest: dict with keys {date, weekly_breadth, monthly_breadth,
              signals, shown, top_ticker, top_score, eligible} for today's
              scan. If None, index shows history only.
    """
    # Discover all report files, newest first
    if reports_dir.exists():
        report_files = sorted(
            [p for p in reports_dir.glob("*.html") if p.stem not in ("index", "positional", "accumulation")],
            key=lambda p: p.stem,
            reverse=True,
        )
    else:
        report_files = []

    # Latest-scan panel (uses current scan data if provided, else parses filename)
    if latest is None and report_files:
        latest = {"date": report_files[0].stem}

    if latest is None:
        latest_panel = (
            '<section class="breadth"><div class="breadth-metric" '
            'style="grid-column: 1 / -1;"><div class="label">Status</div>'
            '<div class="value" style="font-size:16px;font-weight:400;'
            'margin-top:6px;">No reports generated yet. Wait for the next '
            'scheduled scan or trigger one manually.</div></div></section>'
        )
    else:
        verdict = verdict_from_score(latest.get("weekly_breadth", 5.0))
        vcolor = verdict_color(verdict)
        weekly = latest.get("weekly_breadth")
        monthly = latest.get("monthly_breadth")
        top_desc = "—"
        if latest.get("top_ticker") and latest.get("top_score") is not None:
            top_desc = f'{escape(latest["top_ticker"])} @ {latest["top_score"]:.0f}'

        breadth_line = ""
        if weekly is not None and monthly is not None:
            breadth_line = (
                f'<div class="breadth-metric">'
                f'<div class="label">Week / Month Breadth</div>'
                f'<div class="value mono">{weekly:.1f}'
                f'<span class="max"> / {monthly:.1f}</span></div></div>'
                f'<div class="breadth-verdict">'
                f'<div class="label">Environment</div>'
                f'<div style="margin-top:8px;">'
                f'<span class="verdict-tag" style="background:{vcolor}">'
                f'{escape(verdict)}</span></div></div>'
            )

        signals_line = ""
        if latest.get("signals") is not None:
            signals_line = (
                f'<p style="text-align:center;color:var(--muted);'
                f'font-size:13px;margin-top:16px;">'
                f'{latest["signals"]} breakout signals today, '
                f'{latest.get("shown", 0)} scored ≥ 40. '
                f'Top pick: <strong style="color:var(--ink)">{top_desc}</strong>.</p>'
            )

        latest_panel = f"""
<section class="breadth">
  <div class="breadth-metric">
    <div class="label">Latest Scan</div>
    <div class="value mono" style="font-size:22px;">{escape(latest["date"])}</div>
  </div>
  {breadth_line}
</section>
<div style="text-align:center;padding:20px 0 4px 0;">
  <a href="reports/{escape(latest["date"])}.html"
     style="display:inline-block;padding:10px 24px;background:var(--accent);
            color:var(--surface);text-decoration:none;font-weight:500;
            font-size:14px;letter-spacing:0.02em;">
    Open Latest Report →
  </a>
</div>
{signals_line}
"""

    # History list — all past reports
    if report_files:
        history_rows = "".join(
            f'<li><a href="reports/{escape(p.stem)}.html" class="mono">'
            f'{escape(p.stem)}</a></li>'
            for p in report_files
        )
        history_html = f"""
<h2 class="section">All Reports</h2>
<ul class="report-list">{history_rows}</ul>
<p style="color:var(--muted);font-size:12px;margin-top:12px;">
  {len(report_files)} report{"s" if len(report_files) != 1 else ""} archived.
</p>
"""
    else:
        history_html = ""

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>Breakout Swing Scan</title>
<style>{CSS}
.report-list {{ list-style: none; padding: 0; margin: 0;
  display: grid; grid-template-columns: repeat(auto-fill, minmax(150px, 1fr));
  gap: 8px; }}
.report-list li a {{ display: block; padding: 8px 12px;
  border: 1px solid var(--rule); background: var(--surface);
  color: var(--ink); text-decoration: none; font-size: 13px;
  text-align: center; transition: background 0.15s; }}
.report-list li a:hover {{ background: rgba(42, 74, 107, 0.06);
  border-color: var(--accent); }}
</style>
</head>
<body>
<div class="container">
  <header class="masthead">
    <div class="masthead-top">
      <div>
        <h1 class="title">Breakout Swing Scan</h1>
        <div class="title-sub">Daily breakout candidates from a curated US universe. Runs Mon–Fri after US market close.</div>
      </div>
    </div>
    {latest_panel}
  </header>
  {history_html}
  <footer>
    <div>Reports refresh Mon–Fri at ~22:00 UTC.</div>
    <div>Not investment advice. For personal research use.</div>
  </footer>
</div>
</body>
</html>
"""


def write_index(html: str, output_path: Path = Path("index.html")) -> Path:
    output_path.write_text(html, encoding="utf-8")
    return output_path
