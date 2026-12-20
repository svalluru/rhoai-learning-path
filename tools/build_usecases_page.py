#!/usr/bin/env python3
"""Build visual learning pages from docs/flows.yaml + docs/flows/*.yaml: one self-contained HTML page per area,
plus learning/index.html.

    python3 tools/build_usecases_page.py            # all areas -> learning/area-NN-<slug>.html + index
    python3 tools/build_usecases_page.py a07        # one area
    python3 tools/build_usecases_page.py a03 --check  # validate only: fields, 10 senior Q&As, PDF chapters, diagram overlaps

Diagrams are inline SVG drawn here (no CDN, works offline). Screenshots from docs/walkthrough-shots/ are
linked only when present locally (they are git-ignored), so the generated pages stay local too.
"""
from __future__ import annotations

import html
import math
import re
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "docs/flows.yaml"
SRC_DIR = ROOT / "docs/flows"
PDF_DIR = Path.home() / "Downloads/rhoai36"
OUT_DIR = ROOT / "learning"
SHOTS = ROOT / "docs/walkthrough-shots"

KINDS = {  # role -> (colour, tag shown in the box)
    "person": ("#6a6e73", "PERSON"), "app": ("#0066cc", "APP / AGENT"), "model": ("#5e40be", "MODEL"),
    "data": ("#3e8635", "DATA"), "tool": ("#c58c00", "TOOL"), "guard": ("#c9190b", "GUARDRAIL"),
    "platform": ("#009596", "PLATFORM"), "code": ("#a2006f", "YOUR CODE"),
}
BADGES = [("rhoai", "RHOAI", "#ee0000"), ("openshift", "OpenShift", "#0066cc"),
          ("other", "Other product", "#c58c00"), ("code", "Your code", "#a2006f")]
GUIDE_FILES = {g: f"rhoai-{g.lower()}-3-6-pdf.pdf" for g in
               ("Administer", "Configure", "Deploy", "Develop", "Observe", "Optimize", "Reference", "Secure")}
LEARN_ORDER = [3, 4, 11, 7, 8, 9, 6, 5, 2, 10, 1]  # suggested study order (area numbers)

W, H, CW, RH, PAD = 150, 56, 190, 96, 24  # box size, column/row pitch, padding
esc = html.escape


# ------------------------------------------------------------------ SVG flow diagram
def box_xy(n):
    c, r = n["at"]
    return PAD + c * CW, PAD + 30 + r * RH  # top-left


def clip(cx, cy, dx, dy):
    """Point on the border of the box centred at (cx, cy) in direction (dx, dy)."""
    if dx == 0 and dy == 0:
        return cx, cy
    t = min((W / 2) / abs(dx) if dx else 1e9, (H / 2) / abs(dy) if dy else 1e9)
    return cx + dx * t, cy + dy * t


def svg_flow(flow: dict, uid: str) -> str:
    nodes = {n["id"]: n for n in flow["nodes"]}
    for i, n in enumerate(flow["nodes"]):
        n.setdefault("at", [i, 0])
    maxc = max(n["at"][0] for n in nodes.values())
    maxr = max(n["at"][1] for n in nodes.values())
    width, height = PAD * 2 + maxc * CW + W, PAD * 2 + 60 + maxr * RH + H
    pairs = {(a, b) for a, b, _ in flow["steps"]}
    parts = [f'<svg class="flow" width="{width:.0f}" height="{height:.0f}" viewBox="0 0 {width:.0f} {height:.0f}" role="img" '
             f'aria-label="{esc(flow.get("name", "flow"))}" xmlns="http://www.w3.org/2000/svg">',
             f'<defs><marker id="ah{uid}" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" '
             f'orient="auto-start-reverse"><path d="M0,0 L10,5 L0,10 z" fill="currentColor"/></marker></defs>']
    arrows, labels = [], []
    for k, (a, b, _) in enumerate(flow["steps"], 1):
        (ax, ay), (bx, by) = box_xy(nodes[a]), box_xy(nodes[b])
        acx, acy, bcx, bcy = ax + W / 2, ay + H / 2, bx + W / 2, by + H / 2
        same_row = abs(acy - bcy) < 1
        gap_cols = abs(nodes[a]["at"][0] - nodes[b]["at"][0])
        if same_row and gap_cols > 1.01:  # would cross boxes in between: arc above (forward) or below (back)
            up = bcx > acx
            sy, ey = (ay, by) if up else (ay + H, by + H)
            lift = 34 + 10 * gap_cols
            qy = (sy - lift) if up else (sy + lift)
            arrows.append(f'<path d="M{acx:.0f},{sy:.0f} Q{(acx + bcx) / 2:.0f},{qy:.0f} {bcx:.0f},{ey:.0f}" '
                          f'class="arr" marker-end="url(#ah{uid})"/>')
            mx, my = (acx + bcx) / 2, (sy + 2 * qy + ey) / 4
        else:
            dx, dy = bcx - acx, bcy - acy
            off = 7 if (b, a) in pairs else 0  # two-way pair: draw side by side
            ln = math.hypot(dx, dy) or 1
            ox, oy = -dy / ln * off, dx / ln * off
            x1, y1 = clip(acx, acy, dx, dy)
            x2, y2 = clip(bcx, bcy, -dx, -dy)
            arrows.append(f'<line x1="{x1 + ox:.0f}" y1="{y1 + oy:.0f}" x2="{x2 + ox:.0f}" y2="{y2 + oy:.0f}" '
                          f'class="arr" marker-end="url(#ah{uid})"/>')
            mx, my = (x1 + x2) / 2 + ox * 1.6, (y1 + y2) / 2 + oy * 1.6
        labels.append(f'<g class="num"><circle cx="{mx:.0f}" cy="{my:.0f}" r="10"/>'
                      f'<text x="{mx:.0f}" y="{my + 4:.0f}">{k}</text></g>')
    boxes = []
    for n in nodes.values():
        x, y = box_xy(n)
        col, tag = KINDS.get(n["kind"], ("#6a6e73", n["kind"].upper()))
        lines = n["label"].split("\n")
        ty = y + H / 2 - (len(lines) - 1) * 7 + 9
        # Lines over ~20 characters would spill past the box edge: squeeze them to fit the box width.
        fit = lambda l: f' textLength="{W - 10}" lengthAdjust="spacingAndGlyphs"' if len(l) > 20 else ""
        txt = "".join(f'<tspan x="{x + W / 2:.0f}" y="{ty + i * 14:.0f}"{fit(l)}>{esc(l)}</tspan>'
                      for i, l in enumerate(lines))
        boxes.append(f'<g class="node"><rect x="{x:.0f}" y="{y:.0f}" width="{W}" height="{H}" rx="9" '
                     f'style="stroke:{col};fill:{col}1f"/>'
                     f'<text class="tag" x="{x + W / 2:.0f}" y="{y + 12:.0f}" style="fill:{col}">{tag}</text>'
                     f'<text class="lbl" x="{x + W / 2:.0f}">{txt}</text></g>')
    parts += arrows + boxes + labels + ["</svg>"]
    steps = "".join(f"<li>{esc(t)}</li>" for _, _, t in flow["steps"])
    return (f'<figure><figcaption>{esc(flow.get("name", ""))}</figcaption>{"".join(parts)}'
            f'<ol class="steps">{steps}</ol></figure>')


# ------------------------------------------------------------------ page pieces
def uc_num(key: str, d: dict | None = None) -> int:
    """Lab number: explicit `uc:` field (for a second card on the same lab, e.g. uc04gw), else digits in the key."""
    return int((d or {}).get("uc") or re.search(r"\d+", key).group())


def readme_for(uc: str, d: dict | None = None) -> Path | None:
    hits = sorted((ROOT / "labs").glob(f"day*/uc{uc_num(uc, d):02d}-*/README.md"))
    return hits[0] if hits else None


def legend() -> str:
    return '<div class="legend">' + "".join(
        f'<span><i style="background:{c}"></i>{t.title() if t.isupper() else t}</span>' for c, t in KINDS.values()) + "</div>"


def badge_block(b: dict) -> str:
    rows = []
    for key, name, col in BADGES:
        items = b.get(key) or []
        val = ", ".join(esc(i) for i in items) if items else '<span class="muted">none</span>'
        rows.append(f'<div class="brow"><span class="bdg" style="background:{col}">{name}</span>{val}</div>')
    return '<div class="badges">' + "".join(rows) + "</div>"


def uc_card(uc: str, d: dict) -> str:
    rd = readme_for(uc, d)
    link = f'<a href="../{rd.relative_to(ROOT)}">Lab README</a>' if rd else ""
    shots = [s for s in d.get("shots", []) if (SHOTS / s).exists()]
    shot_html = "".join(f'<a href="../docs/walkthrough-shots/{s}" target="_blank"><img src="../docs/walkthrough-shots/{s}" '
                        f'alt="{esc(uc)} screenshot" loading="lazy"></a>' for s in shots)
    flows = "".join(svg_flow(f, f"{uc}{i}") for i, f in enumerate(d["flows"]))
    num = uc_num(uc, d)
    status = (f'<span class="status">{esc(d["status"])}</span>' if d.get("status") else "")
    text = " ".join([d["title"], d["problem"], d["example"], d.get("lesson", "")]).lower()
    return f'''<details class="card" id="{uc}" open data-text="{esc(text)}">
<summary><span class="ucn">UC{num}</span> {esc(d["title"])} <span class="day">Day {d["day"]}</span>{status}</summary>
<p class="problem">{esc(d["problem"])}</p>
<p class="example"><b>Real-world example:</b> {esc(d["example"])}</p>
{flows}
<h4>What's RHOAI, what's OpenShift, what's your code</h4>{badge_block(d.get("badges", {}))}
<div class="facts">
<div><b>What we saw on the cluster</b><p>{esc(d.get("result", ""))}</p></div>
<div><b>Production lesson</b><p>{esc(d.get("lesson", ""))}</p></div>
<div><b>Gotcha</b><p>{esc(d.get("gotcha", ""))}</p></div>
</div>
{f'<div class="shots">{shot_html}</div>' if shot_html else ""}
<p class="links">{link}</p>
</details>'''


def landscape_table(rows: list[dict]) -> str:
    head = "<tr><th>Category</th><th>In RHOAI / the labs</th><th>Other open source</th><th>Cloud / commercial</th><th>When customers pick it</th></tr>"
    body = "".join(f"<tr><td><b>{esc(r['category'])}</b></td><td>{md(r['rhoai'])}</td><td>{esc(r['oss'])}</td>"
                   f"<td>{esc(r['cloud'])}</td><td>{esc(r['pick'])}</td></tr>" for r in rows)
    return f'<div class="tw"><table>{head}{body}</table></div>'


def md(s: str) -> str:
    s = re.sub(r"`([^`]+)`", r"<code>\1</code>", esc(s))
    return re.sub(r"\*\*([^*]+)\*\*", r"<b>\1</b>", s)


def md_block(text: str) -> str:
    """Paragraphs, '- ' bullet lists and '1. ' numbered lists."""
    out, kind = [], None
    for line in text.strip().splitlines():
        m_ul, m_ol = re.match(r"\s*-\s+(.*)", line), re.match(r"\s*\d+\.\s+(.*)", line)
        new = "ul" if m_ul else "ol" if m_ol else None
        if new != kind:
            if kind:
                out.append(f"</{kind}>")
            if new:
                out.append(f"<{new}>")
            kind = new
        if new:
            out.append(f"<li>{md((m_ul or m_ol).group(1))}</li>")
        elif line.strip():
            out.append(f"<p>{md(line.strip())}</p>")
    if kind:
        out.append(f"</{kind}>")
    return "".join(out)


def selfcheck_block(items: list, sources: list) -> str:
    qa = []
    for i, it in enumerate(items, 1):
        if isinstance(it, str):
            it = {"q": it, "a": "", "level": ""}
        lvl = it.get("level", "")
        tag = f'<span class="lvl lvl-{lvl.lower()}">{esc(lvl)}</span>' if lvl else ""
        body = md_block(it["a"]) if it.get("a") else '<p class="muted">Answer not written yet.</p>'
        qa.append(f'<details class="qa"><summary><span class="qn">Q{i}</span>{tag}{esc(it["q"])}</summary>'
                  f'<div class="ans">{body}</div></details>')
    src = "".join(f'<li><a href="{esc(u)}">{esc(n)}</a></li>' for n, u in sources)
    src_html = (f'<p class="note">Questions chosen from common topics on these interview-prep sites; '
                f'answers written for this page and tied to the labs:</p><ul class="note">{src}</ul>') if src else ""
    return "".join(qa) + src_html


CSS = """
:root{--bg:#fff;--fg:#151515;--muted:#6a6e73;--line:#d2d2d2;--side:#f5f5f5;--accent:#ee0000}
@media (prefers-color-scheme:dark){:root{--bg:#1b1d21;--fg:#e0e0e0;--muted:#a3a3a3;--line:#3c3f42;--side:#24272b}}
*{box-sizing:border-box}body{margin:0;font:15px/1.55 system-ui,-apple-system,"Red Hat Text",sans-serif;background:var(--bg);color:var(--fg)}
header{padding:22px 32px 14px;border-bottom:4px solid var(--accent);background:var(--side)}
header h1{margin:0 0 4px;font-size:26px}header .tag{color:var(--muted);margin:0}
nav{position:sticky;top:0;z-index:5;background:var(--bg);border-bottom:1px solid var(--line);padding:8px 32px;display:flex;gap:14px;flex-wrap:wrap;align-items:center}
nav a{color:var(--fg);text-decoration:none;font-weight:600;font-size:14px}nav a:hover{color:var(--accent)}
#q{margin-left:auto;padding:5px 9px;border:1px solid var(--line);border-radius:5px;background:var(--bg);color:var(--fg);min-width:240px}
main{max-width:1240px;margin:0 auto;padding:10px 32px 60px}h2{border-bottom:2px solid var(--line);padding-bottom:4px;margin-top:34px}
.learn li{margin:3px 0}.concepts{display:grid;grid-template-columns:repeat(auto-fill,minmax(260px,1fr));gap:10px}
.concept{border:1px solid var(--line);border-left:4px solid var(--accent);border-radius:6px;padding:8px 12px;background:var(--side)}
.concept b{display:block}.concept span{font-size:14px;color:var(--fg)}
.card{border:1px solid var(--line);border-radius:10px;padding:10px 18px 14px;margin:18px 0;background:var(--bg)}
.card>summary{cursor:pointer;font-size:19px;font-weight:700;padding:4px 0}
.ucn{background:var(--accent);color:#fff;border-radius:5px;padding:1px 8px;margin-right:6px;font-size:15px}
.day{color:var(--muted);font-weight:400;font-size:14px;margin-left:6px}.problem{font-size:16px;margin:8px 0 2px}.example{color:var(--muted);margin:2px 0 10px}
figure{margin:14px 0;padding:10px 12px;border:1px dashed var(--line);border-radius:8px}figcaption{font-weight:700;margin-bottom:4px}
svg.flow{max-width:100%;height:auto;color:var(--fg);display:block;margin:0 auto}
svg .arr{stroke:currentColor;stroke-width:1.6;fill:none;opacity:.75}
svg .node rect{stroke-width:2}svg .tag{font:700 9px system-ui,sans-serif;text-anchor:middle;letter-spacing:.06em}
svg .lbl{font:600 12.5px system-ui,sans-serif;text-anchor:middle;fill:currentColor}
svg .num circle{fill:var(--accent)}svg .num text{fill:#fff;font:700 11px system-ui,sans-serif;text-anchor:middle}
.steps{margin:6px 0 0;padding-left:26px}.steps li{margin:2px 0}.steps li::marker{color:var(--accent);font-weight:700}
.legend{display:flex;flex-wrap:wrap;gap:12px;font-size:13px;color:var(--muted);margin:6px 0}.legend i{display:inline-block;width:12px;height:12px;border-radius:3px;margin-right:5px;vertical-align:-1px}
h4{margin:14px 0 6px}.badges{display:grid;gap:4px}.brow{font-size:14px}.bdg{display:inline-block;min-width:104px;text-align:center;color:#fff;border-radius:4px;padding:0 8px;margin-right:8px;font-size:12px;font-weight:700}
.muted{color:var(--muted)}.facts{display:grid;grid-template-columns:repeat(auto-fit,minmax(250px,1fr));gap:10px;margin-top:12px}
.facts div{background:var(--side);border-radius:7px;padding:8px 12px}.facts p{margin:4px 0 0;font-size:14px}
.shots{display:flex;gap:10px;flex-wrap:wrap;margin-top:10px}.shots img{height:120px;border:1px solid var(--line);border-radius:5px}
.links a{color:var(--accent);font-weight:600}.tw{overflow-x:auto}table{border-collapse:collapse;width:100%;font-size:14px}
th,td{border:1px solid var(--line);padding:6px 8px;vertical-align:top;text-align:left}th{background:var(--side)}
code{background:var(--side);padding:0 4px;border-radius:3px}.note{color:var(--muted);font-size:13px}
.read li{margin:3px 0}.hide{display:none}
.status{font-size:12px;font-weight:600;color:#fff;background:#6a6e73;border-radius:10px;padding:1px 9px;margin-left:8px;vertical-align:2px}
.crumb{margin:0 0 4px;font-size:13px}.crumb a{color:var(--accent);text-decoration:none}
.areas{display:grid;grid-template-columns:repeat(auto-fill,minmax(330px,1fr));gap:14px}
.area{display:block;border:1px solid var(--line);border-left:5px solid var(--accent);border-radius:8px;padding:12px 16px;color:var(--fg);text-decoration:none;background:var(--side)}
.area:hover{outline:2px solid var(--accent)}.area b{font-size:17px}.area .n{color:var(--accent);font-weight:800;margin-right:6px}.area p{margin:6px 0 0;font-size:14px;color:var(--muted)}
.qa{border:1px solid var(--line);border-radius:8px;margin:8px 0;background:var(--bg)}
.qa>summary{cursor:pointer;padding:10px 14px;font-weight:600;list-style:none;display:flex;gap:10px;align-items:baseline}
.qa>summary::-webkit-details-marker{display:none}
.qa>summary::before{content:"▶";color:var(--accent);font-size:12px;transition:transform .15s;display:inline-block}
.qa[open]>summary::before{transform:rotate(90deg)}
.qn{color:var(--accent);font-weight:700}.lvl{font-size:11px;font-weight:700;border-radius:10px;padding:1px 8px;color:#fff;white-space:nowrap}
.lvl-basic{background:#3e8635}.lvl-intermediate{background:#c58c00}.lvl-senior{background:#a2006f}
.ans{padding:2px 18px 10px 38px;border-top:1px solid var(--line)}.ans p{margin:8px 0}.ans li{margin:3px 0}
"""

JS = """
const q=document.getElementById('q');q&&q.addEventListener('input',()=>{const v=q.value.toLowerCase().trim();
document.querySelectorAll('.card').forEach(c=>c.classList.toggle('hide',!!v&&!c.dataset.text.includes(v)&&!c.id.includes(v)))});
document.getElementById('toggle').addEventListener('click',e=>{e.preventDefault();const cs=[...document.querySelectorAll('.card')];
const open=cs.some(c=>!c.open);cs.forEach(c=>c.open=open)});
document.getElementById('qa-all').addEventListener('click',e=>{e.preventDefault();const qs=[...document.querySelectorAll('.qa')];
const open=qs.some(q=>!q.open);qs.forEach(q=>q.open=open)});
"""


def area_page(aid: str, a: dict, ucs: dict) -> str:
    concepts = "".join(f'<div class="concept"><b>{esc(t)}</b><span>{esc(x)}</span></div>' for t, x in a["concepts"])
    learn = "".join(f"<li>{esc(x)}</li>" for x in a["learn"])
    cards = "".join(uc_card(u, ucs[u]) for u in a["ucs"])
    read = "".join(f'<li><b>{esc(g)} guide</b> ({esc(GUIDE_FILES.get(g, ""))}) → {esc(ch)} → <i>{esc(sec)}</i></li>'
                   for g, ch, sec in a["read"])
    up = "".join(f'<li><a href="{esc(u)}">{esc(n)}</a></li>' for n, u in a.get("upstream", []))
    selfcheck = selfcheck_block(a["selfcheck"], a.get("selfcheck_sources", []))
    nav_ucs = " ".join(f'<a href="#{u}">UC{uc_num(u, ucs[u])}</a>' for u in a["ucs"])
    return f'''<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Area {a["num"]}: {esc(a["title"])}</title><style>{CSS}</style></head><body>
<header><p class="crumb"><a href="index.html">← All areas</a></p><h1>Area {a["num"]}: {esc(a["title"])}</h1><p class="tag">{esc(a["tagline"])}</p></header>
<nav><a href="#learn">What you'll learn</a><a href="#concepts">Concepts</a><a href="#big">Big picture</a>
<a href="#ucs">Use cases</a>{nav_ucs}<a href="#landscape">Industry landscape</a><a href="#read">Read</a><a href="#check">Interview Q&amp;A</a>
<a href="#" id="toggle">Expand/collapse all</a><input id="q" placeholder="Filter use cases…"></nav>
<main>
<h2 id="learn">What you'll learn</h2><ul class="learn">{learn}</ul>
<h2 id="concepts">Concepts in plain words</h2><div class="concepts">{concepts}</div>
<h2 id="big">The big picture</h2>{legend()}{svg_flow(a["big_picture"], aid)}
<h2 id="ucs">Use cases from the labs</h2>
<p class="note">Each diagram shows how a request or job moves: follow the red numbers; the same numbers explain each step below the picture.
Box colours show the role of each part.</p>{legend()}
{cards}
<h2 id="landscape">Industry landscape</h2>
<p>What customers use for the same jobs, besides the RHOAI stack. <span class="note">As of Dec 2026; product names change often, check before quoting.</span></p>
{landscape_table(a["landscape"])}<p><b>Same concept, different names:</b> {esc(a["same_names"])}</p>
<h2 id="read">Read next</h2><p>RHOAI 3.6 guides (in <code>~/Downloads/rhoai36/</code>):</p><ul class="read">{read}</ul>
<p>Upstream docs:</p><ul class="read">{up}</ul>
<h2 id="check">Interview questions</h2><p>Try to answer each one out loud first, then click the arrow to check. <a href="#" id="qa-all">Show/hide all answers</a></p>{selfcheck}
</main><script>{JS}</script></body></html>'''


def slug(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-")[:40]


def load() -> dict:
    data = {"areas": {}, "ucs": {}}
    for f in [SRC, *sorted(SRC_DIR.glob("*.yaml"))] if SRC_DIR.exists() else [SRC]:
        d = yaml.safe_load(f.read_text()) or {}
        for k in ("areas", "ucs"):
            dup = set(d.get(k, {})) & set(data[k])
            if dup:
                sys.exit(f"{f.name}: duplicate {k} {sorted(dup)}")
            data[k].update(d.get(k, {}))
    return data


def pdf_titles() -> dict[str, set]:
    try:
        from pypdf import PdfReader
    except ImportError:
        return {}
    out = {}
    for g, f in GUIDE_FILES.items():
        if (PDF_DIR / f).exists():
            anc: dict = {}  # title -> set of ancestor titles (plus itself)
            def walk(o, parents):
                last = None
                for x in o:
                    if isinstance(x, list):
                        walk(x, parents + [last] if last else parents)
                    else:
                        last = x.title.strip()
                        anc.setdefault(last, set()).update(parents + [last])
            walk(PdfReader(str(PDF_DIR / f)).outline, [])
            out[g] = anc
    return out


def seg_hits_box(x1, y1, x2, y2, bx, by, m=4) -> bool:
    """Does the segment pass through the rectangle (shrunk by m)?"""
    for i in range(1, 40):
        t = i / 40
        x, y = x1 + (x2 - x1) * t, y1 + (y2 - y1) * t
        if bx + m < x < bx + W - m and by + m < y < by + H - m:
            return True
    return False


def check_flow(flow: dict, where: str) -> list[str]:
    errs, nodes = [], {n["id"]: n for n in flow["nodes"]}
    for i, n in enumerate(flow["nodes"]):
        n.setdefault("at", [i, 0])
        if n.get("kind") not in KINDS:
            errs.append(f"{where}: node {n['id']} has unknown kind {n.get('kind')}")
    pos = [tuple(n["at"]) for n in nodes.values()]
    for p in set(pos):
        if pos.count(p) > 1:
            errs.append(f"{where}: two boxes at {list(p)}")
    for a, b in (map(tuple, [(x, y) for x in nodes.values() for y in nodes.values() if x is not y])):
        (ax, ay), (bx, by) = box_xy(a), box_xy(b)
        if abs(ax - bx) < W and abs(ay - by) < H and id(a) < id(b):
            errs.append(f"{where}: boxes {a['id']} and {b['id']} overlap")
    for k, step in enumerate(flow["steps"], 1):
        if len(step) != 3 or step[0] not in nodes or step[1] not in nodes:
            errs.append(f"{where}: step {k} references unknown node or is malformed: {step}")
            continue
        a, b = nodes[step[0]], nodes[step[1]]
        (ax, ay), (bx, by) = box_xy(a), box_xy(b)
        acx, acy, bcx, bcy = ax + W / 2, ay + H / 2, bx + W / 2, by + H / 2
        if abs(acy - bcy) < 1 and abs(a["at"][0] - b["at"][0]) > 1.01:
            up = bcx > acx
            sy, ey = (ay, by) if up else (ay + H, by + H)
            qy = sy - (34 + 10 * abs(a["at"][0] - b["at"][0])) if up else sy + 34 + 10 * abs(a["at"][0] - b["at"][0])
            pts = [((1 - t) ** 2 * acx + 2 * (1 - t) * t * (acx + bcx) / 2 + t * t * bcx,
                    (1 - t) ** 2 * sy + 2 * (1 - t) * t * qy + t * t * ey) for t in [i / 30 for i in range(3, 28)]]
            segs = list(zip(pts, pts[1:]))
        else:
            segs = [((acx, acy), (bcx, bcy))]
        for o in nodes.values():
            if o is a or o is b:
                continue
            ox, oy = box_xy(o)
            if any(seg_hits_box(p[0], p[1], q[0], q[1], ox, oy) for p, q in segs):
                errs.append(f"{where}: arrow {k} ({a['id']}→{b['id']}) crosses box {o['id']}")
    return errs


def check_area(aid: str, a: dict, ucs: dict, titles: dict) -> list[str]:
    errs = []
    for f in ("num", "title", "tagline", "learn", "concepts", "big_picture", "landscape", "same_names", "read",
              "upstream", "selfcheck", "selfcheck_sources", "ucs"):
        if not a.get(f):
            errs.append(f"{aid}: missing {f}")
    for f, n in (("concepts", 2), ("read", 3), ("upstream", 2), ("selfcheck_sources", 2)):
        for item in a.get(f) or []:
            if not isinstance(item, list) or len(item) != n:
                errs.append(f"{aid}: {f} entry must have {n} parts (quote text with commas): {item}")
    qs = a.get("selfcheck") or []
    if len(qs) != 10 or any(not isinstance(q, dict) or q.get("level") != "Senior" or not q.get("a") for q in qs):
        errs.append(f"{aid}: selfcheck must be 10 Senior questions with answers (has {len(qs)})")
    for row in a.get("landscape", []):
        for f in ("category", "rhoai", "oss", "cloud", "pick"):
            if not row.get(f):
                errs.append(f"{aid}: landscape row {row.get('category')} missing {f}")
    for g, ch, sec in [r for r in a.get("read", []) if isinstance(r, list) and len(r) == 3]:
        if g not in GUIDE_FILES:
            errs.append(f"{aid}: unknown guide {g}")
        elif g in titles and (ch not in titles[g] or sec not in titles[g]):
            errs.append(f"{aid}: not a bookmark in {g}: '{ch}' / '{sec}'")
        elif g in titles and ch not in titles[g][sec]:
            errs.append(f"{aid}: in {g}, '{sec}' is not inside chapter '{ch}'")
    if a.get("big_picture"):
        errs += check_flow(a["big_picture"], f"{aid} big picture")
    for u in a.get("ucs", []):
        d = ucs.get(u)
        if not d:
            errs.append(f"{aid}: no entry for {u}")
            continue
        for f in ("title", "day", "problem", "example", "flows", "badges", "result", "lesson", "gotcha"):
            if not d.get(f):
                errs.append(f"{u}: missing {f}")
        if not readme_for(u, d):
            errs.append(f"{u}: no lab README found")
        for i, fl in enumerate(d.get("flows", []), 1):
            errs += check_flow(fl, f"{u} flow {i}")
    return errs


def index_page(areas: dict) -> str:
    by_num = {a["num"]: (aid, a) for aid, a in areas.items()}
    cards = []
    for step, n in enumerate([n for n in LEARN_ORDER if n in by_num] + sorted(set(by_num) - set(LEARN_ORDER)), 1):
        aid, a = by_num[n]
        cards.append(f'<a class="area" href="area-{n:02d}-{slug(a["title"])}.html"><span class="n">{step}.</span>'
                     f'<b>Area {n}: {esc(a["title"])}</b><p>{esc(a["tagline"])}</p>'
                     f'<p>Labs: {", ".join(f"UC{uc_num(u)}" for u in a["ucs"])}</p></a>')
    return f'''<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>AI platform learning areas</title><style>{CSS}</style></head><body>
<header><h1>AI platform concepts: learning areas</h1><p class="tag">Built from the RHOAI 3.6 docs and the 38 tested labs, kept generic so
each concept carries over to any stack. Cards are in suggested study order.</p></header>
<main><h2>Areas</h2><div class="areas">{"".join(cards)}</div></main></body></html>'''


def main() -> int:
    data = load()
    only = {x for x in sys.argv[1:] if not x.startswith("-")}
    if "--check" in sys.argv:
        titles, bad = pdf_titles(), 0
        if not titles:
            print("note: PDFs or pypdf not available; chapter names not verified")
        for aid, a in data["areas"].items():
            if only and aid not in only:
                continue
            errs = check_area(aid, a, data["ucs"], titles)
            bad += len(errs)
            print("\n".join(errs) if errs else f"{aid}: OK")
        return 1 if bad else 0
    OUT_DIR.mkdir(exist_ok=True)
    for aid, a in data["areas"].items():
        if only and aid not in only:
            continue
        missing = [u for u in a["ucs"] if u not in data["ucs"]]
        if missing:
            sys.exit(f"{aid}: no flows for {missing}")
        out = OUT_DIR / f"area-{a['num']:02d}-{slug(a['title'])}.html"
        out.write_text(area_page(aid, a, data["ucs"]), encoding="utf-8")
        print(f"wrote {out.relative_to(ROOT)}")
    (OUT_DIR / "index.html").write_text(index_page(data["areas"]), encoding="utf-8")
    print(f"wrote {(OUT_DIR / 'index.html').relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
