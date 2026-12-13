"""Sections -> build/reports/stats.md and a self-contained stats.html (no internet needed:
inline CSS, inline SVG charts, a few lines of JavaScript to sort tables)."""

from __future__ import annotations

import datetime as dt
import math
from html import escape

from acad.stats.core import Chart, Section, Table


def _cell(v: object) -> str:
    if v is None:
        return ""
    if isinstance(v, float):
        return f"{v:g}"
    return str(v)


# ---------------------------------------------------------------------------------------------
# markdown
# ---------------------------------------------------------------------------------------------

def _md_table(t: Table) -> list[str]:
    out = []
    if t.title:
        out.append(f"\n### {t.title}\n")
    align = ["---:" if i in t.numeric else "---" for i in range(len(t.columns))]
    out.append("| " + " | ".join(t.columns) + " |")
    out.append("|" + "|".join(align) + "|")
    for r in t.rows:
        out.append("| " + " | ".join(_cell(v).replace("|", "\\|") for v in r) + " |")
    if t.note:
        out.append(f"\n{t.note}")
    return out


def _md_chart(c: Chart) -> list[str]:
    """Charts become small tables in markdown."""
    cols = ["", *c.series]
    rows = [[lab, *(s[i] for s in c.series.values())] for i, lab in enumerate(c.labels)]
    return _md_table(Table(cols, rows, c.title, c.note, set(range(1, len(cols)))))


def markdown(sections: list[Section], today: dt.date) -> str:
    lines = ["# Statistics\n", f"Generated {today.isoformat()} by `acad stats`.\n"]
    for s in sections:
        lines.append(f"\n## {s.title}\n")
        if s.intro:
            lines.append(s.intro + "\n")
        for t in s.tables:
            lines += _md_table(t)
        for c in s.charts:
            lines += _md_chart(c)
    return "\n".join(lines) + "\n"


# ---------------------------------------------------------------------------------------------
# HTML
# ---------------------------------------------------------------------------------------------

def _nice_max(v: float) -> tuple[float, float]:
    """A round axis maximum and tick step for values up to v."""
    if v <= 0:
        return 1, 1
    raw = v / 4
    mag = 10 ** math.floor(math.log10(raw))
    step = next(m * mag for m in (1, 2, 2.5, 5, 10) if m * mag >= raw)
    step = max(step, 1)
    return step * math.ceil(v / step), step


def wrap(text: str, width: int) -> list[str]:
    """Greedy word wrap for axis labels."""
    lines: list[str] = []
    for word in text.split():
        if lines and len(lines[-1]) + 1 + len(word) <= width:
            lines[-1] += " " + word
        else:
            lines.append(word)
    return lines or [text]


def svg_chart(c: Chart) -> str:
    n = len(c.labels)
    if not n:
        return ""
    totals = [sum(s[i] for s in c.series.values()) for i in range(n)]
    top, step = _nice_max(max(totals))
    w_plot = max(320, min(820, 70 * n))
    left, right, head, foot = 44, 12, 14, 64
    width, height = left + w_plot + right, 230
    plot_h = height - head - foot
    slot = w_plot / n
    bar = min(46, slot * 0.62)

    def y(v: float) -> float:
        return head + plot_h - v / top * plot_h

    parts = [f'<svg viewBox="0 0 {width} {height}" role="img" aria-label="{escape(c.title)}" '
             f'class="chart">']
    t = 0.0
    while t <= top + 1e-9:
        yy = y(t)
        parts.append(f'<line x1="{left}" x2="{left + w_plot}" y1="{yy:.1f}" y2="{yy:.1f}" '
                     f'class="grid"/><text x="{left - 6}" y="{yy + 4:.1f}" class="tick" '
                     f'text-anchor="end">{t:g}</text>')
        t += step
    for i, lab in enumerate(c.labels):
        x = left + slot * i + (slot - bar) / 2
        base = 0.0
        tip = [f"{lab}"]
        for k, (name, vals) in enumerate(c.series.items()):
            v = vals[i]
            if v:
                parts.append(f'<rect x="{x:.1f}" y="{y(base + v):.1f}" width="{bar:.1f}" '
                             f'height="{y(base) - y(base + v):.1f}" class="s{k % 6}" rx="2">'
                             f'<title>{escape(lab)}: {escape(name)} {v:g}</title></rect>')
                tip.append(f"{name} {v:g}")
            base += v
        if totals[i]:
            parts.append(f'<text x="{x + bar / 2:.1f}" y="{y(totals[i]) - 4:.1f}" '
                         f'class="val" text-anchor="middle">{totals[i]:g}</text>')
        cx = left + slot * (i + 0.5)
        for j, ln in enumerate(wrap(lab, max(4, int(slot / 6.2)))[:3]):
            if ln:
                parts.append(f'<text x="{cx:.1f}" y="{head + plot_h + 16 + 13 * j}" '
                             f'class="lab" text-anchor="middle">{escape(ln)}</text>')
    parts.append("</svg>")
    legend = ""
    if len(c.series) > 1:
        legend = '<div class="legend">' + "".join(
            f'<span><i class="s{k % 6}"></i>{escape(name)}</span>'
            for k, name in enumerate(c.series)) + "</div>"
    note = f'<p class="note">{escape(c.note)}</p>' if c.note else ""
    return (f'<figure><figcaption>{escape(c.title)}</figcaption>{legend}'
            f'{"".join(parts)}{note}</figure>')


def html_table(t: Table) -> str:
    head = "".join(
        f'<th class="{"num" if i in t.numeric else ""}" data-i="{i}">{escape(col)}</th>'
        for i, col in enumerate(t.columns))
    body = []
    for r in t.rows:
        cells = []
        for i, v in enumerate(r):
            cls = ' class="num"' if i in t.numeric else ""
            sort = f' data-v="{v}"' if isinstance(v, int | float) else ""
            cells.append(f"<td{cls}{sort}>{escape(_cell(v))}</td>")
        body.append("<tr>" + "".join(cells) + "</tr>")
    title = f"<h3>{escape(t.title)}</h3>" if t.title else ""
    note = f'<p class="note">{escape(t.note)}</p>' if t.note else ""
    return (f'{title}<div class="tw"><table class="sortable"><thead><tr>{head}</tr></thead>'
            f'<tbody>{"".join(body)}</tbody></table></div>{note}')


CSS = """
:root{--bg:#f7f7f5;--card:#fff;--fg:#1d1d1f;--muted:#6b6b70;--line:#e3e3e0;--accent:#2f5d8a;
--s0:#2f6f9f;--s1:#e0894a;--s2:#5a9e6f;--s3:#9b6bb3;--s4:#c9a227;--s5:#c25b6e}
@media (prefers-color-scheme:dark){:root{--bg:#161618;--card:#1f1f22;--fg:#ececee;
--muted:#a0a0a6;--line:#333338;--accent:#8db8e0;--s0:#5b9bd0;--s1:#f0a067;--s2:#79c08e;
--s3:#b892cc;--s4:#e0bd4a;--s5:#e07a8c}}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--fg);
font:15px/1.5 -apple-system,BlinkMacSystemFont,"Segoe UI",Helvetica,Arial,sans-serif}
header{padding:28px 16px 8px;max-width:1100px;margin:auto}
header h1{margin:0;font-size:26px}
header p{margin:4px 0 0;color:var(--muted)}
nav{max-width:1100px;margin:8px auto 0;padding:0 16px;display:flex;flex-wrap:wrap;gap:8px}
nav a{color:var(--accent);text-decoration:none;border:1px solid var(--line);
border-radius:999px;padding:3px 12px;background:var(--card);font-size:14px}
main{max-width:1100px;margin:auto;padding:8px 16px 48px}
section{background:var(--card);border:1px solid var(--line);border-radius:10px;
padding:18px 20px;margin:18px 0}
h2{margin:0 0 6px;font-size:20px}
h3{margin:18px 0 6px;font-size:15px}
.intro,.note{color:var(--muted);margin:4px 0 10px}
.note{font-size:13px}
.tw{overflow-x:auto}
table{border-collapse:collapse;width:100%;font-size:14px}
th,td{padding:5px 10px;border-bottom:1px solid var(--line);text-align:left;vertical-align:top}
th{cursor:pointer;user-select:none;white-space:nowrap;font-weight:600;
position:sticky;top:0;background:var(--card)}
th:hover{color:var(--accent)}
th.asc::after{content:" ▲";font-size:10px}th.desc::after{content:" ▼";font-size:10px}
.num{text-align:right;font-variant-numeric:tabular-nums}
tbody tr:hover{background:color-mix(in srgb,var(--accent) 7%,transparent)}
figure{margin:14px 0}figcaption{font-weight:600;margin-bottom:4px}
.chart{width:100%;max-width:840px;height:auto;display:block}
.grid{stroke:var(--line)}
.tick,.lab{fill:var(--muted);font-size:11px}.val{fill:var(--fg);font-size:11px}
.s0{fill:var(--s0);background:var(--s0)}.s1{fill:var(--s1);background:var(--s1)}
.s2{fill:var(--s2);background:var(--s2)}.s3{fill:var(--s3);background:var(--s3)}
.s4{fill:var(--s4);background:var(--s4)}.s5{fill:var(--s5);background:var(--s5)}
.legend{display:flex;gap:14px;font-size:13px;color:var(--muted);margin:2px 0 4px}
.legend i{display:inline-block;width:10px;height:10px;border-radius:2px;margin-right:5px}
code{font-size:13px;background:color-mix(in srgb,var(--fg) 8%,transparent);
padding:1px 4px;border-radius:4px}
"""

JS = """
document.querySelectorAll('table.sortable th').forEach(th=>th.addEventListener('click',()=>{
const t=th.closest('table'),i=+th.dataset.i,b=t.tBodies[0],num=th.classList.contains('num');
const asc=!th.classList.contains('asc');t.querySelectorAll('th').forEach(h=>
h.classList.remove('asc','desc'));th.classList.add(asc?'asc':'desc');
const key=r=>{const c=r.cells[i];if(!c)return '';if(num){const v=c.dataset.v;
return v===undefined?-Infinity:+v}return c.textContent.toLowerCase()};
[...b.rows].sort((x,y)=>{const a=key(x),c=key(y);return (a<c?-1:a>c?1:0)*(asc?1:-1)})
.forEach(r=>b.appendChild(r))}));
"""


def _inline_code(text: str) -> str:
    """Escape, then turn `code` spans into <code>."""
    parts = escape(text).split("`")
    return "".join(f"<code>{p}</code>" if i % 2 else p for i, p in enumerate(parts))


def html(sections: list[Section], today: dt.date, name: str) -> str:
    nav = "".join(f'<a href="#{s.key}">{escape(s.title)}</a>' for s in sections)
    body = []
    for s in sections:
        inner = [f"<h2>{escape(s.title)}</h2>"]
        if s.intro:
            inner.append(f'<p class="intro">{_inline_code(s.intro)}</p>')
        inner += [svg_chart(c) for c in s.charts]
        inner += [html_table(t) for t in s.tables]
        body.append(f'<section id="{s.key}">{"".join(inner)}</section>')
    return (f'<!doctype html><html lang="en"><head><meta charset="utf-8">'
            f'<meta name="viewport" content="width=device-width,initial-scale=1">'
            f'<title>Statistics</title><style>{CSS}</style></head><body>'
            f'<header><h1>Statistics</h1><p>{escape(name)} · generated {today.isoformat()} '
            f'by <code>acad stats</code></p></header><nav>{nav}</nav>'
            f'<main>{"".join(body)}</main><script>{JS}</script></body></html>\n')
