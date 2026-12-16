#!/usr/bin/env python3
"""Build navigator.html: a single-file, offline page to walk through the labs.

    python3 tools/build_navigator.py                   # writes ./navigator.html
    python3 tools/build_navigator.py --refresh-steps   # also capture each run.sh's printed steps
    open navigator.html

--refresh-steps runs every labs/**/run.sh (and prod-app deploy.sh lab) in PREPARE mode with the
dry-run shims from common/testing first on PATH, so nothing on the cluster changes; it needs
`oc login` for the read-only lookups. The exact commands (with your cluster's values) are cached
in tools/.steps-cache.json and shown at the top of each lab page with Copy / Done buttons.

Sources: README.md files under labs/, prod-app/, the top-level README, plus non-secret cluster
facts from common/env.local.sh (written by common/detect-cluster.sh). From .env only
RHOAI_DASHBOARD_URL is read; tokens are never read. Re-run whenever READMEs change.
Progress (step checkboxes) is stored in the browser's localStorage, keyed by page + command.
"""
from __future__ import annotations

import html
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "navigator.html"
STEPS_CACHE = ROOT / "tools" / ".steps-cache.json"   # git-ignored; contains rendered cluster values

FACT_KEYS = ["CLUSTER_PROFILE", "OCP_VERSION", "RHOAI_VERSION", "APPS_DOMAIN", "GPU_COUNT", "GPU_PRODUCT",
             "GPU_MEMORY_MB", "STORAGE_CLASS", "UWM_ENABLED"]


# ---------------------------------------------------------------- minimal markdown
def inline(text: str, base: Path) -> str:
    text = html.escape(text, quote=False)
    text = re.sub(r"`([^`]+)`", lambda m: f"<code>{m.group(1)}</code>", text)
    text = re.sub(r"\*\*([^*]+)\*\*", r"<strong>\1</strong>", text)
    text = re.sub(r"(?<![\w*])\*([^*\n]+)\*(?![\w*])", r"<em>\1</em>", text)

    def link(m):
        label, href = m.group(1), m.group(2)
        if not re.match(r"^(https?:|mailto:|#)", href):
            target = (base / href).resolve()
            try:
                href = str(target.relative_to(ROOT))
            except ValueError:
                pass
            page = page_id_for(target)
            if page:
                return f'<a href="#{page}" data-page="{page}">{label}</a>'
        return f'<a href="{href}" target="_blank" rel="noopener">{label}</a>'

    return re.sub(r"\[([^\]]+)\]\(([^)\s]+)\)", link, text)


_PAGE_INDEX: dict[str, str] = {}


def page_id_for(path: Path) -> str | None:
    p = path if path.name == "README.md" else path / "README.md"
    return _PAGE_INDEX.get(str(p))


def md_to_html(md: str, base: Path) -> tuple[str, int]:
    """Returns (html, number_of_command_blocks)."""
    out, lines, i, n_cmd = [], md.splitlines(), 0, 0
    para: list[str] = []

    def flush():
        if para:
            out.append(f"<p>{inline(' '.join(para), base)}</p>")
            para.clear()

    while i < len(lines):
        ln = lines[i]
        fence = re.match(r"^\s*```(\w*)", ln)
        if fence:
            flush()
            lang, body = fence.group(1), []
            i += 1
            while i < len(lines) and not re.match(r"^\s*```", lines[i]):
                body.append(lines[i])
                i += 1
            code = "\n".join(body)
            # dedent fenced blocks that sit inside list items
            indent = min((len(b) - len(b.lstrip()) for b in body if b.strip()), default=0)
            code = "\n".join(b[indent:] for b in body)
            is_cmd = lang in ("bash", "sh", "shell", "console", "") and any(
                re.match(r"^\s*(\$ )?(oc|helm|python|\./|labs/|prod-app/|common/|curl|export|cd |source|podman|kubectl|tools/|[A-Z_]+=)", b)
                for b in code.splitlines()) and not any(re.match(r"^\S+/\s{3,}\S", b) for b in code.splitlines())
            if is_cmd:
                n_cmd += 1
                out.append(f'<div class="cmd" data-cmd="{html.escape(code, quote=True)}">'
                           f'<label class="done"><input type="checkbox"> done</label>'
                           f'<button class="copy" type="button">Copy</button>'
                           f'<pre><code>{html.escape(code)}</code></pre></div>')
            else:
                out.append(f"<pre class='plain'><code>{html.escape(code)}</code></pre>")
            i += 1
            continue
        h = re.match(r"^(#{1,4})\s+(.*)", ln)
        if h:
            flush()
            lvl = len(h.group(1)) + 1
            out.append(f"<h{lvl}>{inline(h.group(2), base)}</h{lvl}>")
            i += 1
            continue
        if ln.strip().startswith("|") and i + 1 < len(lines) and re.match(r"^\s*\|[\s:|-]+\|\s*$", lines[i + 1]):
            flush()
            rows = []
            while i < len(lines) and lines[i].strip().startswith("|"):
                rows.append([c.strip() for c in lines[i].strip().strip("|").split("|")])
                i += 1
            head, body = rows[0], rows[2:]
            t = "<table><thead><tr>" + "".join(f"<th>{inline(c, base)}</th>" for c in head) + "</tr></thead><tbody>"
            t += "".join("<tr>" + "".join(f"<td>{inline(c, base)}</td>" for c in r) + "</tr>" for r in body)
            out.append(t + "</tbody></table>")
            continue
        li = re.match(r"^(\s*)([-*]|\d+\.)\s+(.*)", ln)
        if li:
            flush()
            ordered = li.group(2)[0].isdigit()
            tag = "ol" if ordered else "ul"
            items = []
            while i < len(lines):
                m = re.match(r"^(\s*)([-*]|\d+\.)\s+(.*)", lines[i])
                if not m:
                    if lines[i].startswith("  ") and lines[i].strip() and not re.match(r"^\s*```", lines[i]) and items:
                        items[-1] += " " + lines[i].strip()
                        i += 1
                        continue
                    break
                items.append(m.group(3))
                i += 1
            rendered = []
            for it in items:
                cb = re.match(r"^\[( |x)\]\s+(.*)", it)
                if cb:
                    rendered.append(f'<li class="check"><label><input type="checkbox" class="ckpt"{" checked" if cb.group(1) == "x" else ""}> {inline(cb.group(2), base)}</label></li>')
                else:
                    rendered.append(f"<li>{inline(it, base)}</li>")
            out.append(f"<{tag}>{''.join(rendered)}</{tag}>")
            continue
        if not ln.strip():
            flush()
        else:
            para.append(ln.strip())
        i += 1
    flush()
    return "\n".join(out), n_cmd


# ---------------------------------------------------------------- collect pages
def title_of(md: str, fallback: str) -> str:
    m = re.search(r"^#\s+(.+)", md, re.M)
    return re.sub(r"[`*]", "", m.group(1)).strip() if m else fallback


def collect(step_map: dict | None = None) -> list[dict]:
    step_map = step_map or {}
    pages: list[dict] = []

    def add(pid, group, path: Path, label=None):
        _PAGE_INDEX[str(path)] = pid
        pages.append({"id": pid, "group": group, "path": path, "label": label})

    add("overview", "Start", ROOT / "README.md", "Overview")
    for day in sorted((ROOT / "labs").glob("day*")):
        num = int(re.match(r"day(\d+)", day.name).group(1))
        group = f"Day {num}"
        if (day / "README.md").exists():
            add(day.name, group, day / "README.md", f"Day {num} overview")
        for uc in sorted(day.glob("uc*")):
            if (uc / "README.md").exists():
                add(f"{day.name}-{uc.name}", group, uc / "README.md")
    if (ROOT / "prod-app/README.md").exists():
        add("prod-app", "Production app", ROOT / "prod-app/README.md", "Policy Assistant")
    for p in pages:
        md = p["path"].read_text(encoding="utf-8")
        p["title"] = title_of(md, p["path"].parent.name)
        p["html"], p["ncmd"] = md_to_html(md, p["path"].parent)
        cap = step_map.get(str(p["path"])) or {}
        sh, ns = steps_html(p["id"], cap.get("steps", []), cap.get("blocked", ""))
        if sh:
            p["html"], p["ncmd"] = sh + p["html"], p["ncmd"] + ns
        d = p["path"].parent
        p["verify"] = sum(f.read_text(errors="ignore").count("VERIFY") for f in d.rglob("*")
                          if f.is_file() and f.suffix in (".yaml", ".yml", ".py", ".sh") and "rendered" not in f.parts
                          ) if d.name.startswith("uc") else 0
        uc = re.match(r"uc(\d+)", p["path"].parent.name)
        p["short"] = p["label"] or (f"UC{int(uc.group(1))} " + re.sub(r"^UC\d+\s*[-:—]\s*", "", p["title"]) if uc else p["title"])
        p["rel"] = str(p["path"].relative_to(ROOT))
        del p["path"]
    return pages


ANSI = re.compile(r"\x1b\[[0-9;]*m")


def parse_steps(out: str) -> list[dict]:
    steps, cur, mode = [], None, None
    for raw in ANSI.sub("", out).splitlines():
        m = re.match(r"^Step (\d+): (.*)", raw)
        if m:
            cur = {"n": int(m.group(1)), "title": m.group(2).strip(), "why": [], "cmd": []}
            steps.append(cur)
            mode = "why"
            continue
        if cur is None:
            continue
        if raw.startswith("  $ "):
            cur["cmd"].append(raw[4:])
            mode = "cmd"
        elif mode == "cmd" and raw and not re.match(r"^(\[|\s{2}\S)", raw):
            cur["cmd"].append(raw)          # continuation of a multi-line command
        elif mode == "why" and raw.startswith("  "):
            cur["why"].append(raw.strip())
        elif not raw.strip():
            mode = None if mode == "cmd" else mode
    for st in steps:
        st["why"] = " ".join(st["why"])
        st["cmd"] = "\n".join(st["cmd"]).strip()
    return [st for st in steps if st["cmd"]]


def refresh_steps() -> dict:
    import os
    import subprocess
    from concurrent.futures import ThreadPoolExecutor
    env = dict(os.environ, PATH=f"{ROOT / 'common/testing'}:{os.environ['PATH']}", TERM="dumb", SHOW_ALL_STEPS="1")
    targets = {str(p.parent / "README.md"): [str(p)] for p in sorted((ROOT / "labs").glob("day*/uc*/run.sh"))}
    targets[str(ROOT / "prod-app/README.md")] = [str(ROOT / "prod-app/scripts/deploy.sh"), "lab"]

    def run(item):
        readme, cmd = item
        try:
            r = subprocess.run(cmd, cwd=ROOT, env=env, capture_output=True, text=True, timeout=300, stdin=subprocess.DEVNULL)
            out = ANSI.sub("", r.stdout + "\n" + r.stderr)
            blocked = [ln.replace("[FAIL]", "").strip() for ln in out.splitlines() if ln.startswith("[FAIL]")]
            return readme, {"steps": parse_steps(out), "rc": r.returncode, "blocked": blocked[-1] if blocked else ""}
        except subprocess.TimeoutExpired:
            return readme, {"steps": [], "rc": "timeout"}

    with ThreadPoolExecutor(max_workers=6) as ex:
        res = dict(ex.map(run, targets.items()))
    STEPS_CACHE.write_text(json.dumps(res, indent=1))
    bad = {Path(k).parent.name: v["rc"] for k, v in res.items() if v["rc"] not in (0,) or not v["steps"]}
    print(f"captured steps for {len(res)} scripts" + (f"; check: {bad}" if bad else ""))
    return res


def steps_html(page_id: str, steps: list[dict], blocked: str = "") -> tuple[str, int]:
    note = (f'<div class="blocked"><strong>Prerequisite:</strong> {html.escape(blocked)}'
            f'<br><span class="pct">run.sh stops here until this is done; re-run '
            f'<code>python3 tools/build_navigator.py --refresh-steps</code> afterwards to see the steps.</span></div>') if blocked else ""
    if not steps:
        return (f'<section class="steps"><h2>Your steps</h2>{note}</section>', 0) if note else ("", 0)
    out = [f'<section class="steps"><h2>Your steps</h2>{note}<p class="pct">Exactly what <code>run.sh</code> prints for '
           'this cluster (captured in prepare mode). Run from the repo root. The README below explains the lab.</p>']
    for st in steps:
        out.append(f'<h4>Step {st["n"]}: {html.escape(st["title"])}</h4>')
        if st["why"]:
            out.append(f'<p class="why">{html.escape(st["why"])}</p>')
        out.append(f'<div class="cmd" data-cmd="{html.escape(st["cmd"], quote=True)}">'
                   f'<label class="done"><input type="checkbox"> done</label>'
                   f'<button class="copy" type="button">Copy</button>'
                   f'<pre><code>{html.escape(st["cmd"])}</code></pre></div>')
    out.append("</section>")
    return "\n".join(out), len(steps)


def setup_page() -> dict:
    md = """# Setup (once per cluster)

Everything below the "your overrides" marker in `common/env.local.sh` is yours; the rest is generated.

1. Put the remote model endpoint and token in `.env` at the repo root (git-ignored): `VLLM_URL`, `VLLM_API_TOKEN`, `INFERENCE_MODEL`.
2. Log in and detect the cluster. This writes namespaces-independent facts (GPUs, RHOAI version, installed operators) that every lab adapts to:

```bash
oc login --server=<api-url>
common/detect-cluster.sh
```

3. Check what the labs will use as their LLM endpoint:

```bash
bash -c 'source common/lib.sh; echo "LLM=$LLM_BASE_URL model=$LLM_MODEL local=$LOCAL_LLM_BASE_URL free_gpus=$(gpus_free)"'
```

4. How every lab works: `./run.sh` does the config (namespaces, Secrets from `.env`, renders manifests into `rendered/`) and prints numbered steps for you to run from the repo root. `./run.sh --auto` runs them all.

5. Test any script without touching the cluster (read-only commands pass through, changes are only printed):

```bash
PATH="$(pwd)/common/testing:$PATH" labs/day02-serving/uc04-vllm-ai-gateway/run.sh
```

6. For the story of what was run on this cluster (status, observations and fixes per lab, in run order), open the run sheet: `python3 tools/build_lab_guide.py && open lab-guide.html`.

7. Rebuild this page after README changes or after finishing a prerequisite lab. `--refresh-steps` re-captures every lab's printed steps through the dry-run shims, so the cluster isn't changed.

```bash
python3 tools/build_navigator.py --refresh-steps && open navigator.html
```
"""
    h, n = md_to_html(md, ROOT)
    return {"id": "setup", "group": "Start", "title": "Setup", "short": "Setup (once per cluster)",
            "html": h, "ncmd": n, "verify": 0, "rel": "common/"}


def cluster_facts() -> dict:
    facts, caps = {}, {}
    env_local = ROOT / "common/env.local.sh"
    if env_local.exists():
        for m in re.finditer(r'^export (\w+)="?([^"\n]*)"?', env_local.read_text(), re.M):
            k, v = m.group(1), m.group(2)
            if k in FACT_KEYS:
                facts[k] = v
            elif k.startswith("HAS_"):
                caps[k[4:].replace("_", " ").title()] = v == "true"
        gen = re.search(r"^# Generated by .* on (.+) for (\S+)", env_local.read_text(), re.M)
        if gen:
            facts["DETECTED"] = gen.group(1)
            facts["API"] = gen.group(2)
    links = {}
    env = ROOT / ".env"
    if env.exists():  # only this non-secret key
        m = re.search(r"^RHOAI_DASHBOARD_URL=(\S+)", env.read_text(), re.M)
        if m:
            links["OpenShift AI dashboard"] = m.group(1)
    if facts.get("APPS_DOMAIN"):
        links["OpenShift console"] = f"https://console-openshift-console.{facts['APPS_DOMAIN']}"
    return {"facts": facts, "caps": caps, "links": links}


TEMPLATE = r"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Red Hat AI 3.6 labs - navigator</title>
<style>
:root{--bg:#fff;--fg:#151515;--muted:#6a6e73;--line:#d2d2d2;--side:#f5f5f5;--accent:#ee0000;--code:#f0f0f0;--ok:#3e8635;--warn:#c58c00}
@media (prefers-color-scheme:dark){:root{--bg:#1b1d21;--fg:#e0e0e0;--muted:#a3a3a3;--line:#3c3f42;--side:#212427;--code:#2a2d31}}
*{box-sizing:border-box}body{margin:0;font:15px/1.55 system-ui,-apple-system,"Red Hat Text",sans-serif;background:var(--bg);color:var(--fg);display:grid;grid-template-columns:320px 1fr;height:100vh}
aside{background:var(--side);border-right:1px solid var(--line);overflow:auto;padding:14px 12px 40px}
aside h1{font-size:16px;margin:0 0 4px;border-bottom:3px solid var(--accent);padding-bottom:6px}
#search{width:100%;padding:6px 8px;margin:10px 0;border:1px solid var(--line);border-radius:4px;background:var(--bg);color:var(--fg)}
.bar{height:6px;background:var(--line);border-radius:3px;overflow:hidden}.bar>i{display:block;height:100%;background:var(--ok);width:0}
.group{margin-top:14px}.group>div.gh{display:flex;justify-content:space-between;font-weight:600;font-size:13px;text-transform:uppercase;color:var(--muted);cursor:pointer;user-select:none}
.group ul{list-style:none;margin:4px 0 0;padding:0}.group li a{display:flex;justify-content:space-between;gap:6px;padding:4px 8px;border-radius:4px;color:var(--fg);text-decoration:none;font-size:14px}
.group li a:hover{background:var(--line)}.group li a.active{background:var(--accent);color:#fff}
.pct{font-size:11px;color:var(--muted);white-space:nowrap}.active .pct{color:#fff}
.vfy{font-size:10px;background:var(--warn);color:#fff;border-radius:8px;padding:0 5px;margin-left:4px}
main{overflow:auto;padding:24px 40px 80px}article{max-width:960px}
.crumbs{color:var(--muted);font-size:13px;display:flex;justify-content:space-between;gap:8px;flex-wrap:wrap}
.crumbs code{font-size:12px}
h1,h2,h3,h4,h5{line-height:1.25}h2{border-bottom:1px solid var(--line);padding-bottom:4px;margin-top:28px}
code{background:var(--code);padding:1px 4px;border-radius:3px;font-size:13px}
pre{background:var(--code);padding:12px;border-radius:6px;overflow:auto;margin:0}pre code{background:none;padding:0}
pre.plain{margin:10px 0}
.cmd{position:relative;margin:12px 0;border-left:4px solid var(--line);border-radius:6px}
.cmd.is-done{border-left-color:var(--ok);opacity:.75}
.cmd .copy,.cmd .done{position:absolute;top:6px;font-size:12px}
.cmd .copy{right:8px;border:1px solid var(--line);background:var(--bg);color:var(--fg);border-radius:4px;padding:2px 8px;cursor:pointer}
.cmd .done{right:70px;color:var(--muted);cursor:pointer}
.cmd pre{padding:34px 12px 12px;white-space:pre-wrap;overflow-wrap:anywhere}
table{border-collapse:collapse;margin:10px 0;width:100%;font-size:14px}th,td{border:1px solid var(--line);padding:5px 8px;text-align:left;vertical-align:top}th{background:var(--side)}
li.check{list-style:none;margin-left:-20px}
.facts{display:grid;grid-template-columns:repeat(auto-fill,minmax(180px,1fr));gap:8px;margin:12px 0}
.fact{border:1px solid var(--line);border-radius:6px;padding:8px}.fact b{display:block;font-size:11px;color:var(--muted);text-transform:uppercase}
.caps span{display:inline-block;margin:3px 4px 3px 0;padding:2px 8px;border-radius:10px;font-size:12px;border:1px solid var(--line)}
.caps .y{background:#e9f5e6;color:#1e4f18;border-color:#bde5b8}.caps .n{background:#fdf0e6;color:#73480b;border-color:#f4c79d}
@media (prefers-color-scheme:dark){.caps .y{background:#1e3a1a;color:#bde5b8}.caps .n{background:#3d2a12;color:#f4c79d}}
.steps{border:1px solid var(--line);border-radius:8px;padding:4px 18px 10px;margin:14px 0 26px;background:var(--side)}
.steps h2{margin-top:12px}.blocked{border-left:4px solid var(--warn);background:var(--bg);padding:8px 12px;margin:8px 0;border-radius:4px}.steps h4{margin:16px 0 4px}.steps .why{margin:2px 0 6px;color:var(--muted);font-size:14px}
.nav{display:flex;justify-content:space-between;margin-top:36px;border-top:1px solid var(--line);padding-top:12px}
.nav a{color:var(--accent);text-decoration:none;cursor:pointer}
a{color:var(--accent)}
.tools{display:flex;gap:8px;margin-top:8px}.tools button{font-size:12px;padding:3px 8px;border:1px solid var(--line);background:var(--bg);color:var(--fg);border-radius:4px;cursor:pointer}
@media (max-width:900px){body{grid-template-columns:1fr}aside{max-height:40vh}}
</style></head><body>
<aside>
  <h1>Red Hat AI 3.6 labs</h1>
  <div class="bar" title="overall progress"><i id="overall"></i></div>
  <div class="pct" id="overallTxt"></div>
  <input id="search" type="search" placeholder="Filter labs (e.g. guardrails, llm-d, UC22)">
  <nav id="side"></nav>
  <div class="tools"><button id="export">Export progress</button><button id="import">Import</button><button id="reset">Reset</button></div>
</aside>
<main><article id="page"></article></main>
<script>
const PAGES = __PAGES__;
const CLUSTER = __CLUSTER__;
const BUILT = "__BUILT__";
const KEY = "rhoai36-nav-v1";
let state = JSON.parse(localStorage.getItem(KEY) || "{}");
const save = () => localStorage.setItem(KEY, JSON.stringify(state));
const hash = s => { let h = 0; for (const c of s) h = (h * 31 + c.charCodeAt(0)) | 0; return (h >>> 0).toString(36); };

function progress(p) {
  const tmp = document.createElement("div"); tmp.innerHTML = p.html;
  const keys = [...tmp.querySelectorAll(".cmd")].map(c => p.id + ":" + hash(c.dataset.cmd))
    .concat([...tmp.querySelectorAll("input.ckpt")].map((c, i) => p.id + ":ck" + i));
  const done = keys.filter(k => state[k]).length;
  return [done, keys.length];
}

function renderSide(filter = "") {
  const side = document.getElementById("side"); side.innerHTML = "";
  const groups = [...new Set(PAGES.map(p => p.group))];
  let tDone = 0, tAll = 0;
  for (const g of groups) {
    const items = PAGES.filter(p => p.group === g && (!filter || (p.short + " " + p.title + " " + p.html).toLowerCase().includes(filter)));
    const all = PAGES.filter(p => p.group === g);
    let gd = 0, ga = 0; all.forEach(p => { const [d, a] = progress(p); gd += d; ga += a; });
    tDone += gd; tAll += ga;
    if (!items.length) continue;
    const div = document.createElement("div"); div.className = "group";
    div.innerHTML = `<div class="gh"><span>${g}</span><span class="pct">${ga ? Math.round(100 * gd / ga) + "%" : ""}</span></div><ul></ul>`;
    const ul = div.querySelector("ul");
    for (const p of items) {
      const [d, a] = progress(p);
      const li = document.createElement("li");
      li.innerHTML = `<a href="#${p.id}" data-page="${p.id}"><span>${p.short}${p.verify ? `<span class="vfy" title="lines marked VERIFY in this lab">${p.verify}</span>` : ""}</span><span class="pct">${a ? d + "/" + a : ""}</span></a>`;
      ul.appendChild(li);
    }
    div.querySelector(".gh").onclick = () => ul.hidden = !ul.hidden;
    side.appendChild(div);
  }
  document.getElementById("overall").style.width = tAll ? (100 * tDone / tAll) + "%" : "0";
  document.getElementById("overallTxt").textContent = `${tDone} of ${tAll} steps done`;
  markActive();
}

function clusterPanel() {
  const f = CLUSTER.facts, rows = Object.entries(f).filter(([k]) => !["API", "DETECTED"].includes(k));
  if (!rows.length) return `<p><em>No cluster facts yet - run <code>common/detect-cluster.sh</code> and rebuild this page.</em></p>`;
  const links = Object.entries(CLUSTER.links).map(([k, v]) => `<a href="${v}" target="_blank" rel="noopener">${k}</a>`).join(" &middot; ");
  const caps = Object.entries(CLUSTER.caps).map(([k, v]) => `<span class="${v ? "y" : "n"}">${v ? "&#10003;" : "&#10007;"} ${k}</span>`).join("");
  return `<h2>Your cluster</h2><p>${f.API || ""} &middot; detected ${f.DETECTED || "?"} ${links ? "&middot; " + links : ""}</p>
    <div class="facts">${rows.map(([k, v]) => `<div class="fact"><b>${k.replace(/_/g, " ")}</b>${v || "-"}</div>`).join("")}</div>
    <h3>Installed capabilities</h3><p class="caps">${caps}</p>
    <p class="pct">Labs needing a missing capability stop with guidance (usually: install it via Day 1 UC1). Re-run <code>common/detect-cluster.sh</code> after installing operators.</p>`;
}

function show(id) {
  const i = Math.max(0, PAGES.findIndex(p => p.id === id)), p = PAGES[i];
  const el = document.getElementById("page");
  el.innerHTML = `<div class="crumbs"><span>${p.group}</span><span>source: <code>${p.rel}</code> &middot; run from the repo root &middot; built ${BUILT}</span></div>`
    + p.html + (p.id === "overview" ? clusterPanel() : "")
    + `<div class="nav">${i > 0 ? `<a data-page="${PAGES[i - 1].id}">&larr; ${PAGES[i - 1].short}</a>` : "<span></span>"}${i < PAGES.length - 1 ? `<a data-page="${PAGES[i + 1].id}">${PAGES[i + 1].short} &rarr;</a>` : ""}</div>`;
  el.querySelectorAll(".cmd").forEach(c => {
    const k = p.id + ":" + hash(c.dataset.cmd), cb = c.querySelector(".done input");
    cb.checked = !!state[k]; c.classList.toggle("is-done", cb.checked);
    cb.onchange = () => { state[k] = cb.checked; save(); c.classList.toggle("is-done", cb.checked); renderSide(document.getElementById("search").value.toLowerCase()); };
    c.querySelector(".copy").onclick = async e => {
      const txt = c.dataset.cmd.split("\n").map(l => l.replace(/^\$ /, "")).join("\n");
      try { await navigator.clipboard.writeText(txt); } catch { const t = document.createElement("textarea"); t.value = txt; document.body.appendChild(t); t.select(); document.execCommand("copy"); t.remove(); }
      e.target.textContent = "Copied"; setTimeout(() => e.target.textContent = "Copy", 1200);
    };
  });
  el.querySelectorAll("input.ckpt").forEach((cb, n) => {
    const k = p.id + ":ck" + n; cb.checked = !!state[k];
    cb.onchange = () => { state[k] = cb.checked; save(); renderSide(document.getElementById("search").value.toLowerCase()); };
  });
  document.querySelector("main").scrollTop = 0;
  markActive();
}

function markActive() {
  const id = location.hash.slice(1) || PAGES[0].id;
  document.querySelectorAll("#side a").forEach(a => a.classList.toggle("active", a.dataset.page === id));
}

document.addEventListener("click", e => {
  const a = e.target.closest("a[data-page]");
  if (a) { e.preventDefault(); location.hash = a.dataset.page; }
});
window.addEventListener("hashchange", () => show(location.hash.slice(1)));
document.getElementById("search").oninput = e => renderSide(e.target.value.toLowerCase());
document.getElementById("reset").onclick = () => { if (confirm("Clear all progress?")) { state = {}; save(); renderSide(); show(location.hash.slice(1)); } };
document.getElementById("export").onclick = () => { const b = new Blob([JSON.stringify(state)], {type: "application/json"}); const a = document.createElement("a"); a.href = URL.createObjectURL(b); a.download = "lab-progress.json"; a.click(); };
document.getElementById("import").onclick = () => { const i = document.createElement("input"); i.type = "file"; i.onchange = async () => { state = JSON.parse(await i.files[0].text()); save(); renderSide(); show(location.hash.slice(1)); }; i.click(); };
renderSide(); show(location.hash.slice(1) || PAGES[0].id);
</script></body></html>
"""


def main() -> None:
    import datetime
    import sys
    step_map = refresh_steps() if "--refresh-steps" in sys.argv else (
        json.loads(STEPS_CACHE.read_text()) if STEPS_CACHE.exists() else {})
    pages = collect(step_map)
    pages.insert(1, setup_page())
    data = json.dumps(pages, ensure_ascii=False).replace("</", "<\\/")
    cluster = json.dumps(cluster_facts()).replace("</", "<\\/")
    out = (TEMPLATE.replace("__PAGES__", data).replace("__CLUSTER__", cluster)
           .replace("__BUILT__", datetime.datetime.now().strftime("%Y-%m-%d %H:%M")))
    OUT.write_text(out, encoding="utf-8")
    ncmd = sum(p["ncmd"] for p in pages)
    print(f"wrote {OUT.relative_to(ROOT)}: {len(pages)} pages, {ncmd} command blocks")


if __name__ == "__main__":
    main()
