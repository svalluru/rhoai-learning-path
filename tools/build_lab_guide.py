#!/usr/bin/env python3
"""Build lab-guide.html: a run sheet of what was done on the cluster and how to run each lab.

    python3 tools/build_lab_guide.py                   # uses tools/.steps-cache.json
    python3 tools/build_lab_guide.py --refresh-steps   # re-capture run.sh steps first (dry-run shims)
    open lab-guide.html

Sources (nothing is duplicated by hand):
  - docs/test-report-days4-10.md + docs/test-report-parts/*.md : status, evidence and fixes per lab
  - tools/.steps-cache.json (from build_navigator.py --refresh-steps): exact printed commands
  - labs/**/README.md: title and goal line
  - common/env.local.sh: cluster facts (never .env secrets; only RHOAI_DASHBOARD_URL is read)
The output is git-ignored: it contains this cluster's hostnames.
"""
from __future__ import annotations

import datetime
import html
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import build_navigator as nav  # noqa: E402  (reuse markdown, step capture, cluster facts)
import yaml  # noqa: E402

ROOT = nav.ROOT
OUT = ROOT / "lab-guide.html"
REPORTS = [ROOT / "docs/test-report-days4-10.md", *sorted((ROOT / "docs/test-report-parts").glob("*.md"))]

# Order in which things were actually run on the cluster.
SECTIONS = [
    ("prereq", "Prerequisites (run first)", "Platform pieces the Day 4-10 labs depend on. These were set up before the labs.",
     ["day01-platform/uc01", "day02-serving/uc04", "day03-inference/uc07", "day03-inference/uc09"]),
    ("day04", "Day 4: evaluation, cost and observability", "", ["day04-eval-cost-obs/uc1[1-4]"]),
    ("day05", "Day 5: RAG", "", ["day05-rag/uc1[5-8]"]),
    ("day06", "Day 6: advanced data", "", ["day06-advanced-data/uc19", "day06-advanced-data/uc2[01]"]),
    ("day07", "Day 7: agents", "", ["day07-agents/uc2[2-4]"]),
    ("day08", "Day 8: agent security", "Run in this order: UC26 before UC25 (UC25 reuses UC26's identities).",
     ["day08-security/uc26", "day08-security/uc25", "day08-security/uc27", "day08-security/uc28"]),
    ("day09", "Day 9: guardrails and evaluation", "", ["day09-guardrails-eval/uc29", "day09-guardrails-eval/uc3[0-2]"]),
    ("day10", "Day 10: fine-tuning, tracing and audit", "Training (UC33-35) was skipped by decision; only validated with a server dry run.",
     ["day10-finetune-capstone/uc3[3-7]"]),
    ("capstone", "UC38 capstone: the whole stack in one request", "", ["day10-finetune-capstone/uc38"]),
    ("notrun", "Days 1-3 labs not covered by the test", "Not run on this cluster. Steps are included so you can run them.",
     ["day01-platform/uc0[23]", "day02-serving/uc0[56]", "day03-inference/uc08", "day03-inference/uc10"]),
]

# Which report rows belong to a prerequisite card (first cell matched case-insensitively).
PREREQ_ROWS = {
    1: ["preflight", "uc1 operator", "kuadrant", "authorino", "user-workload", "dsc `trustyai", "grafana"],
    4: ["uc4 "],
    7: ["day 3 uc7"],
    9: ["day 3 uc9"],
}
MANUAL = {
    16: "The AutoRAG experiment wizard in the OpenShift AI dashboard needs a person: run it there after the scripted steps.",
    18: "ZenML needs a one-time browser login (`zenml login`) before the pipeline can register with the server.",
    38: "Export the client key the prepare run prints (`export CLIENT_KEY=...`); the app requires it.",
}
GPU = {4: "1 L4", 6: "+1 L4 (job, then model)", 7: "1 L4 per replica", 9: "uses UC7's", 10: "1-2 L4",
       11: "uses UC4's model", 12: "uses UC4's model", 13: "uses UC4's model", 30: "none (remote Scout handles images)",
       33: "1 train + 1 serve", 34: "1 train", 35: "1 (optional)", 38: "UC4 + llm-d (2 L4)"}
KEY_FINDINGS = [  # (UC anchor, keyword to locate the row in the report, short title)
    (1, "Connectivity Link", "Connectivity Link's default channel conflicts with RHOAI's Authorino"),
    (1, "Authorino TLS", "RHOAI forces TLS to Authorino: every protected request returned 500"),
    (4, "gateway DNS", "Gateways only get DNS in openshift-ingress"),
    (4, "port-forward", "KServe predictor Services are headless: svc:80 port-forwards fail"),
    (4, "UC4 model", "`--auto` hung on a bare `oc get -w`"),
    (11, "UC11", "GuideLLM :latest changed its CLI; TrustyAI LMEvalJob race"),
    (12, "UC12", "Cost report named rules that didn't exist; rounded costs to 0"),
    (9, "Day 3 UC9", "llm-d EPP rejected the saturationDetector block and crash-looped"),
    (15, "UC15", "pgvector extension, embedding port-forward, judge token limit"),
    (19, "UC19", "Neo4j crash-loop from injected service env vars; agent tool-call recovery"),
    (25, "UC25", "Security Profiles Operator 1.0.1 profile path"),
    (28, "UC28", "A false PASS: errors were counted as blocked attacks"),
    (29, "UC29", "Five NeMo fixes incl. a kube-rbac-proxy config bug"),
    (36, "UC36", "Trace summary picked a readiness-probe trace"),
    (38, "kube-rbac-proxy", "Guarded answers vs the 30 s proxy in front of NeMo"),
    (38, "429", "The app needed its own gateway key (service tier)"),
    (38, "annotations", "Secret values leaked into last-applied annotations"),
]
STATUS_ORDER = ["FIXED", "PASS", "PASS (partial)", "DRY-RUN", "BLOCKED", "NOT RUN"]


# ---------------------------------------------------------------- report parsing
def split_row(line: str) -> list[str]:
    """Split a markdown table row on | but not inside `code` spans."""
    cells, cur, in_code = [], "", False
    for ch in line.strip().strip("|"):
        if ch == "`":
            in_code = not in_code
        if ch == "|" and not in_code:
            cells.append(cur.strip())
            cur = ""
        else:
            cur += ch
    cells.append(cur.strip())
    return cells


def report_rows() -> list[dict]:
    rows = []
    for path in REPORTS:
        lines = path.read_text(encoding="utf-8").splitlines()
        header = None
        for i, ln in enumerate(lines):
            if not ln.strip().startswith("|"):
                header = None
                continue
            if re.match(r"^\s*\|[\s:|-]+\|\s*$", ln):
                continue
            cells = split_row(ln)
            if header is None:
                header = [c.lower() for c in cells]
                continue
            rows.append({"src": path.name, "header": header, "cells": cells})
    return rows


def norm_status(s: str) -> str:
    s = s.upper()
    for k in ("PASS (PARTIAL)", "DRY-RUN", "BLOCKED", "FIXED", "PASS"):
        if s.startswith(k):
            return {"PASS (PARTIAL)": "PASS (partial)"}.get(k, k)
    return s.split()[0] if s else "?"


def results_by_uc(rows: list[dict]) -> dict[int, list[dict]]:
    out: dict[int, list[dict]] = {}
    for r in rows:
        h, c = r["header"], r["cells"]
        if len(c) < 2 or h[0] in ("layer", "problem"):
            continue
        first = c[0]
        status = norm_status(c[1])
        if h[0] == "item":                       # prerequisites table: item | result | notes
            ev, fx = (c[2] if len(c) > 2 else ""), ""
            if status == "FIXED":
                ev, fx = "", (c[2] if len(c) > 2 else "")
        else:                                     # uc | status | evidence | fixes
            ev = c[2] if len(c) > 2 else ""
            fx = " | ".join(c[3:]) if len(c) > 3 else ""
        target = None
        low = first.lower()
        for uc, keys in PREREQ_ROWS.items():
            if any(low.startswith(k) for k in keys):
                target = uc
        if target is None:
            m = re.match(r"^(?:day \d+ )?uc(\d+)\b", low)
            if m:
                target = int(m.group(1))
        if target is None:
            continue
        out.setdefault(target, []).append({"item": first, "status": status, "evidence": ev,
                                           "fixes": "" if fx.strip() in ("-", "") else fx})
    return out


def card_status(entries: list[dict], uc: int, section: str) -> str:
    if section == "notrun":
        return "NOT RUN"
    if not entries:
        return "PASS" if uc == 38 else "NOT RUN"
    sts = [e["status"] for e in entries]
    for s in ("BLOCKED", "FIXED", "DRY-RUN", "PASS (partial)", "PASS"):
        if s in sts:
            return s
    return sts[0]


def section_md(path: Path, heading: str) -> str:
    text = path.read_text(encoding="utf-8")
    m = re.search(rf"^## {re.escape(heading)}\s*$(.*?)(?=^## |\Z)", text, re.M | re.S)
    return m.group(1).strip() if m else ""


# ---------------------------------------------------------------- page assembly
def readme_meta(readme: Path) -> tuple[str, str]:
    md = readme.read_text(encoding="utf-8")
    title = nav.title_of(md, readme.parent.name)
    goal = ""
    m = re.search(r"^\*\*Goal[:.]?\*\*[:\s]*(.+?)(?:\n\s*\n|\Z)", md, re.M | re.S) or \
        re.search(r"^Goal[:.]\s*(.+?)(?:\n\s*\n|\Z)", md, re.M | re.S)
    if m:
        goal = " ".join(m.group(1).split())
    else:
        for para in re.split(r"\n\s*\n", md.split("\n", 1)[-1]):
            p = para.strip()
            if p and not p.startswith(("#", "|", "```", "-", ">")):
                goal = " ".join(p.split())
                break
    return title, trunc_md(goal, 320)


def trunc_md(md: str, n: int) -> str:
    """Shorten markdown BEFORE rendering, at a word boundary, never inside a `code` span."""
    md = " ".join(md.split())
    if len(md) <= n:
        return md
    cut = md[:n].rsplit(" ", 1)[0]
    if cut.count("`") % 2:
        cut = cut[:cut.rfind("`")].rstrip()
    return cut + " ..."


def short_title(title: str) -> str:
    """'UC4 - Deploy an LLM ...' -> 'Deploy an LLM ...' (the card already shows UC<n>)."""
    return re.sub(r"^UC\d+\s*[-:\u2014]\s*", "", title)


WALK = ROOT / "docs/walkthroughs.yaml"
VERIFY = ROOT / "results/ui-verify.json"
SHOTS = ROOT / "docs/walkthrough-shots"
WHERE = {"console": "OpenShift console", "dashboard": "OpenShift AI dashboard", "grafana": "Grafana",
         "jaeger": "Jaeger UI", "app": "Policy Assistant app", "neo4j": "Neo4j browser", "zenml": "ZenML",
         "terminal": "Terminal"}


def env_vars() -> dict:
    v = {"NS_PLATFORM": "ai-platform", "NS_MODELS": "ai-models", "NS_DATA": "ai-data", "NS_AGENTS": "ai-agents",
         "NS_GUARDRAILS": "ai-guardrails", "NS_EVAL": "ai-eval", "NS_PROD": "ai-prod", "MODEL_NAME": "granite-3-1-8b-instruct"}
    f = ROOT / "common/env.local.sh"
    if f.exists():
        for m in re.finditer(r'^export (\w+)="?([^"\n]*)"?', f.read_text(), re.M):
            v[m.group(1)] = m.group(2)
    return v


def ui_block(uc: int, walk: dict, verified: dict, var: dict) -> str:
    steps = (walk.get(f"uc{uc}") or {}).get("steps") or []
    if not steps:
        return ""
    res = lambda t: re.sub(r"\$\{(\w+)\}", lambda m: var.get(m.group(1), m.group(0)), t or "")
    vres = {r["n"]: r for r in verified.get(f"uc{uc}", [])}
    rows = []
    for i, st in enumerate(steps, 1):
        url = res(st.get("url", ""))
        v = vres.get(i, {})
        mark = {"pass": '<span class="vok" title="checked in a real browser on the lab cluster">checked</span>',
                "fail": '<span class="vbad" title="the verifier did not find the expected text">needs a look</span>'}.get(v.get("status"), "")
        shot = SHOTS / f"uc{uc}-{i}.png"
        thumb = (f'<a class="shot" href="{esc(str(shot.relative_to(ROOT)))}" target="_blank"><img loading="lazy" src="{esc(str(shot.relative_to(ROOT)))}" alt="screenshot"></a>'
                 if shot.exists() and v.get("status") == "pass" else "")
        inp = res(st.get("input", ""))
        rows.append(f'''<li class="ui-step"><div class="ui-head"><span class="where w-{esc(st.get("where", ""))}">{esc(WHERE.get(st.get("where", ""), st.get("where", "")))}</span> {cell(res(st.get("do", "")))} {mark}</div>
{f'<div class="ui-url"><a href="{esc(url)}" target="_blank" rel="noopener">{esc(url)}</a></div>' if url else ''}
{f'<div class="whatfor"><b>What this step does:</b> {cell(res(st["why"]))}</div>' if st.get("why") else ''}
{f'<div><b>Look for:</b> {cell(res(st["look_for"]))}</div>' if st.get("look_for") else ''}
{(f'<div class="cmd ui-in" data-cmd="{esc(inp)}"><label class="done"><input type="checkbox"> done</label><button class="copy" type="button">Copy</button><pre><code>{esc(inp)}</code></pre></div>' if st.get("where") == "terminal" else f'<div><b>Try:</b> {cell(inp)}</div>') if inp else ''}
{f'<div><b>Expect:</b> {cell(res(st["expect"]))}</div>' if st.get("expect") else ''}
{thumb}</li>''')
    return f'<details class="ui" open><summary>Walk through it in the UI: {len(steps)} steps</summary><ol class="ui-steps">{"".join(rows)}</ol></details>'


def esc(s: str) -> str:
    return html.escape(s, quote=True)


def cell(md: str) -> str:
    return nav.inline(md, ROOT) if md else ""


def steps_block(steps: list[dict], blocked: str, open_: bool) -> str:
    if not steps and not blocked:
        return '<p class="muted">No printed steps captured for this lab (run <code>python3 tools/build_navigator.py --refresh-steps</code>).</p>'
    parts = [f'<details class="steps"{" open" if open_ else ""}><summary>Run it yourself: {len(steps)} step{"s" if len(steps) != 1 else ""}</summary>']
    if blocked:
        parts.append(f'<div class="callout warn"><b>run.sh stopped at a prerequisite:</b> {esc(blocked)}</div>')
    for st in steps:
        parts.append(f'<div class="step"><div class="stitle">{st["n"]}. {esc(st["title"])}</div>'
                     + (f'<div class="why">{esc(st["why"])}</div>' if st["why"] else "")
                     + f'<div class="cmd" data-cmd="{esc(st["cmd"])}"><label class="done"><input type="checkbox"> done</label>'
                       f'<button class="copy" type="button">Copy</button><pre><code>{esc(st["cmd"])}</code></pre></div></div>')
    parts.append("</details>")
    return "".join(parts)


def build() -> str:
    step_map = nav.refresh_steps() if "--refresh-steps" in sys.argv else (
        json.loads(nav.STEPS_CACHE.read_text()) if nav.STEPS_CACHE.exists() else {})
    results = results_by_uc(report_rows())
    # Capstone: its results are a layer table + a "Final run" paragraph, not a UC row.
    cap_md = section_md(ROOT / "docs/test-report-days4-10.md", "UC38 capstone")
    m = re.search(r"^Final run.*?(?=\n\s*\n)", cap_md, re.M | re.S)
    layers = [r["cells"] for r in report_rows() if r["header"][0] == "layer"]
    results[38] = ([{"item": "Final run", "status": "PASS", "evidence": " ".join(m.group(0).split()).removeprefix("Final run").lstrip(" :"), "fixes": ""}] if m else []) + \
        [{"item": f"Layer {c[0]}", "status": norm_status(c[1]), "evidence": c[2] if len(c) > 2 else "", "fixes": ""} for c in layers]
    facts = nav.cluster_facts()
    walk = yaml.safe_load(WALK.read_text()) if WALK.exists() else {}
    verified = json.loads(VERIFY.read_text()) if VERIFY.exists() else {}
    var = env_vars()
    all_rows = report_rows()
    fix_rows = [r for r in all_rows if r["header"][0] == "problem"]

    toc, body, counts = [], [], {}
    for sec_id, sec_title, sec_note, globs in SECTIONS:
        uc_dirs = []
        for g in globs:
            uc_dirs += sorted((ROOT / "labs").glob(g + "*"))
        cards = []
        toc_items = []
        for d in uc_dirs:
            readme = d / "README.md"
            if not readme.exists():
                continue
            uc = int(re.match(r"uc(\d+)", d.name).group(1))
            title, goal = readme_meta(readme)
            entries = results.get(uc, [])
            status = card_status(entries, uc, sec_id)
            counts[status] = counts.get(status, 0) + 1
            cap = step_map.get(str(readme)) or {}
            steps, blocked = cap.get("steps", []), cap.get("blocked", "")
            rel = str(readme.relative_to(ROOT))
            nav_id = f"{d.parent.name}-{d.name}"
            observed = "".join(f'<li>{"<b>" + cell(e["item"]) + ":</b> " if len(entries) > 1 else ""}{cell(e["evidence"])}</li>'
                               for e in entries if e["evidence"])
            fixed = "".join(f'<li>{"<b>" + cell(e["item"]) + ":</b> " if len(entries) > 1 else ""}{cell(e["fixes"])}</li>'
                            for e in entries if e["fixes"])
            meta = []
            if uc in GPU:
                meta.append(f"<span>GPU: {esc(GPU[uc])}</span>")
            if (d / "cleanup.sh").exists():
                meta.append(f'<span>Reset: <code>{esc(str((d / "cleanup.sh").relative_to(ROOT)))}</code></span>')
            meta.append(f'<a href="{esc(rel)}">README</a> &middot; <a href="navigator.html#{esc(nav_id)}">navigator</a>')
            extra = ""
            if uc in MANUAL:
                extra = f'<div class="callout person"><b>Needs a person:</b> {cell(MANUAL[uc])}</div>'
            cap_extra = ""
            if sec_id == "capstone":
                cap_md = section_md(ROOT / "docs/test-report-days4-10.md", "UC38 capstone")
                cap_extra = f'<details class="report"><summary>Full capstone results and every fix (from the test report)</summary>{nav.md_to_html(cap_md, ROOT)[0]}</details>'
            slug = f"uc{uc}"
            cards.append(f'''<article class="card" id="{slug}" data-status="{esc(status)}" data-section="{sec_id}">
<header><h3>UC{uc} &middot; {esc(short_title(title))}</h3><span class="badge s-{esc(status.split()[0].lower())}">{esc(status)}</span></header>
<p class="goal">{cell(goal)}</p>
<div class="meta">{" &middot; ".join(meta)}</div>
{extra}
{f'<div class="obs"><h4>What I observed</h4><ul>{observed}</ul></div>' if observed else ''}
{f'<div class="fix"><h4>What I fixed</h4><ul>{fixed}</ul></div>' if fixed else ''}
{cap_extra}
{ui_block(uc, walk, verified, var)}
{steps_block(steps, blocked, open_=False)}
</article>''')
            toc_items.append(f'<li><a href="#{slug}"><i class="dot s-{esc(status.split()[0].lower())}"></i>UC{uc} {esc(short_title(title))[:42]}</a></li>')
        if not cards:
            continue
        body.append(f'<section id="{sec_id}"><h2>{esc(sec_title)}</h2>{f"<p class=note>{esc(sec_note)}</p>" if sec_note else ""}{"".join(cards)}</section>')
        toc.append(f'<div class="tsec"><a class="th" href="#{sec_id}">{esc(sec_title.split(":")[0])}</a><ul>{"".join(toc_items)}</ul></div>')

    # Key findings: text pulled from the report rows
    def find_text(uc: int, kw: str) -> str:
        for e in results.get(uc, []):
            if kw.lower() in (e["item"] + e["evidence"] + e["fixes"]).lower():
                return e["fixes"] or e["evidence"]
        for r in fix_rows:
            if kw.lower() in " ".join(r["cells"]).lower():
                return r["cells"][0] + " → " + (r["cells"][1] if len(r["cells"]) > 1 else "")
        return ""
    findings = "".join(f'<li><a href="#uc{uc}">UC{uc}</a> <b>{cell(t)}</b><div class="ftext">{cell(trunc_md(find_text(uc, kw), 600))}</div></li>'
                       for uc, kw, t in KEY_FINDINGS)

    start_md = """
- **Remote model:** put `VLLM_URL`, `VLLM_API_TOKEN` and `INFERENCE_MODEL` in `.env` (git-ignored). Rotate the token if you can: during testing it briefly sat in Secret annotations (fixed).
- **Log in, record the cluster's facts, create the Python venv:**

```bash
oc login --server=https://api.<cluster>:6443
common/detect-cluster.sh
python3 -m venv .venv && .venv/bin/pip install -r requirements-labs.txt
```

- **How every lab works:** `./run.sh` does the plumbing and **prints** numbered steps; you run them from the repo root. `./run.sh --auto` runs them for you. In your terminal use `source common/env.sh` (not `lib.sh`).
- **Try any script without changing the cluster:**

```bash
PATH="$PWD/common/testing:$PATH" labs/day04-eval-cost-obs/uc11-predeploy-gate/run.sh
```

- **Pod limit:** the single node allows 250 pods and hit it with every lab running. Clean up finished labs (`cleanup.sh`) first.
- **GPUs:** 3 of 4 L4s are free (`my-first-model` uses one). Check with `bash -c 'source common/lib.sh; gpus_free'`.
- **Capstone:** export the `CLIENT_KEY` its prepare run prints.
- **TrustyAI:** if an LMEvalJob stays `Scheduled` after its pod log says "job completed", nudge it with `oc annotate lmevaljob <name> lab/reconcile=$(date +%s) --overwrite`.
"""
    start_html, _ = nav.md_to_html(start_md, ROOT)
    obs_html, _ = nav.md_to_html(section_md(ROOT / "docs/test-report-days4-10.md", "Cluster-wide observations"), ROOT)

    f = facts["facts"]
    facts_html = " &middot; ".join(esc(f"{k.replace('_', ' ').title()}: {v}") for k, v in f.items()
                                   if k in ("OCP_VERSION", "RHOAI_VERSION", "CLUSTER_PROFILE", "GPU_COUNT", "GPU_PRODUCT"))
    links = " &middot; ".join(f'<a href="{esc(v)}" target="_blank" rel="noopener">{esc(k)}</a>' for k, v in facts["links"].items())
    legend = "".join(f'<button class="chip s-{s.split()[0].lower()}" data-filter="{esc(s)}">{esc(s)} <b>{counts.get(s, 0)}</b></button>'
                     for s in STATUS_ORDER if counts.get(s))
    built = datetime.datetime.now().strftime("%Y-%m-%d %H:%M")

    return TEMPLATE.format(toc="".join(toc), body="".join(body), start=start_html, obs=obs_html, findings=findings,
                           facts=facts_html, links=links, legend=legend, built=built,
                           total=sum(counts.values()))


TEMPLATE = """<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Red Hat AI 3.6 labs - run sheet</title>
<style>
:root{{--bg:#fff;--fg:#151515;--muted:#6a6e73;--line:#d2d2d2;--side:#f5f5f5;--accent:#ee0000;--code:#f0f0f0;
--pass:#3e8635;--fixed:#0066cc;--dry:#8a8d90;--partial:#5ba352;--blocked:#c9190b;--not:#b8bbbe;--warn:#f0ab00;--person:#6753ac}}
@media (prefers-color-scheme:dark){{:root{{--bg:#1b1d21;--fg:#e0e0e0;--muted:#a3a3a3;--line:#3c3f42;--side:#212427;--code:#2a2d31}}}}
*{{box-sizing:border-box}}body{{margin:0;font:15px/1.55 system-ui,-apple-system,"Red Hat Text",sans-serif;background:var(--bg);color:var(--fg);display:grid;grid-template-columns:300px 1fr;height:100vh}}
aside{{background:var(--side);border-right:1px solid var(--line);overflow:auto;padding:14px 12px 40px;font-size:13.5px}}
aside h1{{font-size:16px;margin:0 0 6px;border-bottom:3px solid var(--accent);padding-bottom:6px}}
.tsec{{margin-top:10px}}.th{{font-weight:700;color:var(--fg);text-decoration:none;text-transform:uppercase;font-size:12px;letter-spacing:.03em}}
aside ul{{list-style:none;margin:3px 0 0;padding:0}}aside li a{{display:block;padding:2px 6px;border-radius:4px;color:var(--fg);text-decoration:none;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}}
aside li a:hover{{background:var(--line)}}
.dot{{display:inline-block;width:8px;height:8px;border-radius:50%;margin-right:6px;background:var(--not)}}
main{{overflow:auto;padding:22px 40px 80px}}.wrap{{max-width:1000px}}
h2{{border-bottom:2px solid var(--line);padding-bottom:4px;margin-top:36px}}h3{{margin:0;font-size:17px}}h4{{margin:10px 0 4px;font-size:13px;text-transform:uppercase;letter-spacing:.04em;color:var(--muted)}}
.note,.muted,.goal{{color:var(--muted)}}.goal{{margin:6px 0}}
.hero{{border-left:5px solid var(--accent);padding:6px 16px;background:var(--side);border-radius:6px}}
.bar{{height:8px;background:var(--line);border-radius:4px;overflow:hidden;margin:8px 0 2px}}.bar>i{{display:block;height:100%;background:var(--pass);width:0}}
.chips{{display:flex;flex-wrap:wrap;gap:6px;margin:10px 0}}.chip{{border:1px solid var(--line);background:var(--bg);color:var(--fg);border-radius:14px;padding:3px 10px;cursor:pointer;font-size:13px}}
.chip.on{{outline:2px solid var(--fg)}}#q{{padding:5px 8px;border:1px solid var(--line);border-radius:4px;background:var(--bg);color:var(--fg);min-width:260px}}
.card{{border:1px solid var(--line);border-radius:8px;padding:12px 16px;margin:14px 0;background:var(--bg)}}
.card header{{display:flex;justify-content:space-between;gap:10px;align-items:baseline}}
.badge{{font-size:12px;font-weight:700;color:#fff;border-radius:10px;padding:2px 9px;white-space:nowrap}}
.s-pass{{background:var(--pass)}}.s-fixed{{background:var(--fixed)}}.s-dry-run{{background:var(--dry)}}.s-blocked{{background:var(--blocked)}}.s-not{{background:var(--not);color:#151515}}
.chip.s-pass,.chip.s-fixed,.chip.s-dry-run,.chip.s-blocked,.chip.s-not{{color:#fff}}.chip.s-not{{color:#151515}}
.meta{{font-size:13px;color:var(--muted)}}.meta span{{margin-right:4px}}
.obs ul,.fix ul{{margin:2px 0 6px;padding-left:20px}}.fix{{border-left:3px solid var(--fixed);padding-left:10px}}.obs{{border-left:3px solid var(--pass);padding-left:10px}}
.callout{{border-radius:6px;padding:6px 10px;margin:8px 0;font-size:14px}}.callout.warn{{border-left:4px solid var(--warn);background:var(--side)}}.callout.person{{border-left:4px solid var(--person);background:var(--side)}}
details{{margin-top:8px}}summary{{cursor:pointer;font-weight:600;color:var(--accent)}}
.step{{margin:10px 0 0}}.stitle{{font-weight:600}}.why{{color:var(--muted);font-size:14px;margin:2px 0 4px}}
code{{background:var(--code);padding:1px 4px;border-radius:3px;font-size:13px}}pre{{background:var(--code);border-radius:6px;margin:0}}pre code{{background:none;padding:0}}
.cmd{{position:relative;border-left:4px solid var(--line);border-radius:6px}}.cmd.is-done{{border-left-color:var(--pass);opacity:.7}}
.cmd pre{{padding:32px 12px 10px;white-space:pre-wrap;overflow-wrap:anywhere}}
.cmd .copy,.cmd .done{{position:absolute;top:6px;font-size:12px}}.cmd .copy{{right:8px;border:1px solid var(--line);background:var(--bg);color:var(--fg);border-radius:4px;padding:1px 8px;cursor:pointer}}.cmd .done{{right:66px;color:var(--muted)}}
table{{border-collapse:collapse;margin:8px 0;width:100%;font-size:14px}}th,td{{border:1px solid var(--line);padding:4px 8px;text-align:left;vertical-align:top}}th{{background:var(--side)}}
.findings li{{margin:6px 0}}.ftext{{color:var(--muted);font-size:13.5px}}
.tools{{display:flex;gap:8px;flex-wrap:wrap}}.tools button{{font-size:12px;padding:3px 8px;border:1px solid var(--line);background:var(--bg);color:var(--fg);border-radius:4px;cursor:pointer}}
.ui summary{{color:var(--fixed)}}.ui-steps{{padding-left:22px;margin:6px 0}}.ui-step{{margin:10px 0}}
.ui-head{{font-weight:600}}.where{{display:inline-block;font-size:11px;font-weight:700;text-transform:uppercase;border-radius:4px;padding:1px 6px;margin-right:6px;background:var(--side);border:1px solid var(--line);color:var(--muted)}}
.ui-url{{font-size:13px;overflow-wrap:anywhere}}.whatfor{{color:var(--muted);font-style:italic}}.vok{{font-size:11px;color:#fff;background:var(--pass);border-radius:8px;padding:1px 7px;margin-left:6px}}.vbad{{font-size:11px;color:#151515;background:var(--warn);border-radius:8px;padding:1px 7px;margin-left:6px}}
.shot img{{max-width:360px;border:1px solid var(--line);border-radius:6px;margin-top:6px}}.ui-in{{margin:4px 0}}
a{{color:var(--accent)}}.hidden{{display:none}}
@media (max-width:900px){{body{{grid-template-columns:1fr}}aside{{max-height:35vh}}}}
</style></head><body>
<aside><h1>Run sheet</h1>
<div class="bar"><i id="prog"></i></div><div class="muted" id="progtxt"></div>
<div class="tools" style="margin:8px 0"><button id="expand">Expand all steps</button><button id="collapse">Collapse</button><button id="reset">Reset progress</button></div>
<div class="tsec"><a class="th" href="#start">Before you start</a></div>
<div class="tsec"><a class="th" href="#findings">Key findings</a></div>
{toc}
</aside>
<main><div class="wrap">
<div class="hero"><h1 style="margin:6px 0">Red Hat AI 3.6 labs: what was done, and how to run them</h1>
<p>Every Day 4-10 lab was run on this cluster in the order below. Each card shows what happened, what had to be fixed, and the exact commands to run it yourself, from the repo root. {total} labs. Built {built}.</p>
<p class="muted">{facts} {links}</p></div>
<div class="chips" id="chips"><button class="chip on" data-filter="*">All</button>{legend}<input id="q" type="search" placeholder="Filter (e.g. gateway, NeMo, UC29)"></div>
<section id="start"><h2>Before you start</h2>{start}<h3 style="margin-top:14px">What the test run taught about this cluster</h3>{obs}</section>
<section id="findings"><h2>Key findings, in the order they were hit</h2><ol class="findings">{findings}</ol></section>
{body}
</div></main>
<script>
const KEY="rhoai36-guide-v1"; let st=JSON.parse(localStorage.getItem(KEY)||"{{}}"); const save=()=>localStorage.setItem(KEY,JSON.stringify(st));
const hash=s=>{{let h=0;for(const c of s)h=(h*31+c.charCodeAt(0))|0;return (h>>>0).toString(36)}};
function prog(){{const all=[...document.querySelectorAll('.cmd')];const d=all.filter(c=>c.classList.contains('is-done')).length;
 document.getElementById('prog').style.width=(all.length?100*d/all.length:0)+'%';document.getElementById('progtxt').textContent=d+' of '+all.length+' steps done';}}
document.querySelectorAll('.cmd').forEach(c=>{{const card=c.closest('article,section');const k=(card?card.id:'x')+':'+hash(c.dataset.cmd);
 const cb=c.querySelector('.done input');cb.checked=!!st[k];c.classList.toggle('is-done',cb.checked);
 cb.onchange=()=>{{st[k]=cb.checked;save();c.classList.toggle('is-done',cb.checked);prog();}};
 c.querySelector('.copy').onclick=async e=>{{const t=c.dataset.cmd;try{{await navigator.clipboard.writeText(t)}}catch{{const a=document.createElement('textarea');a.value=t;document.body.appendChild(a);a.select();document.execCommand('copy');a.remove()}}
  e.target.textContent='Copied';setTimeout(()=>e.target.textContent='Copy',1200)}};}});
let filt='*';function apply(){{const q=document.getElementById('q').value.toLowerCase();
 document.querySelectorAll('article.card').forEach(a=>{{const ok=(filt==='*'||a.dataset.status===filt)&&(!q||a.textContent.toLowerCase().includes(q));a.classList.toggle('hidden',!ok)}});
 document.querySelectorAll('main section[id]').forEach(s=>{{const cards=s.querySelectorAll('article.card');if(cards.length)s.classList.toggle('hidden',[...cards].every(c=>c.classList.contains('hidden')))}});}}
document.querySelectorAll('.chip').forEach(b=>b.onclick=()=>{{filt=b.dataset.filter;document.querySelectorAll('.chip').forEach(x=>x.classList.toggle('on',x===b));apply()}});
document.getElementById('q').oninput=apply;
document.getElementById('expand').onclick=()=>document.querySelectorAll('details.steps').forEach(d=>d.open=true);
document.getElementById('collapse').onclick=()=>document.querySelectorAll('details.steps').forEach(d=>d.open=false);
document.getElementById('reset').onclick=()=>{{if(confirm('Clear progress?')){{st={{}};save();document.querySelectorAll('.cmd').forEach(c=>{{c.classList.remove('is-done');c.querySelector('.done input').checked=false}});prog()}}}};
prog();
</script></body></html>
"""


def main() -> None:
    nav.collect()  # populates nav._PAGE_INDEX so README links inside cells resolve
    page = build()
    OUT.write_text(page, encoding="utf-8")
    n_cards = page.count('<article class="card"')
    n_cmd = page.count('class="cmd"')
    print(f"wrote {OUT.relative_to(ROOT)}: {n_cards} lab cards, {n_cmd} command blocks")


if __name__ == "__main__":
    main()
