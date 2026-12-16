#!/usr/bin/env python3
"""Write the `## UI walkthrough` section of each UC README from docs/walkthroughs.yaml.

    python3 tools/render_walkthroughs.py          # update READMEs (idempotent)
    python3 tools/render_walkthroughs.py --check  # exit 1 if any README is out of date
    python3 tools/render_walkthroughs.py uc4      # only these UCs

The section sits between <!-- ui-walkthrough:start --> and <!-- ui-walkthrough:end --> markers, so
re-running replaces it. URLs keep their ${APPS_DOMAIN}-style placeholders: no cluster hostnames in git.
Verification status comes from results/ui-verify.json when present (written by tools/ui-verify).
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "docs/walkthroughs.yaml"
VERIFY = ROOT / "results/ui-verify.json"
START, END = "<!-- ui-walkthrough:start -->", "<!-- ui-walkthrough:end -->"
WHERE = {"console": "OpenShift console", "dashboard": "OpenShift AI dashboard", "grafana": "Grafana",
         "jaeger": "Jaeger UI (Tempo)", "app": "Policy Assistant app", "neo4j": "Neo4j browser",
         "zenml": "ZenML UI", "terminal": "Terminal (repo root)"}


def readme_for(uc: str) -> Path | None:
    n = int(uc[2:])
    hits = sorted((ROOT / "labs").glob(f"day*/uc{n:02d}-*/README.md"))
    return hits[0] if hits else None


def render(uc: str, steps: list[dict], verified: dict) -> str:
    vres = {r["n"]: r for r in verified.get(uc, [])}
    out = [START, "## UI walkthrough", "",
           "Follow these in the browser to see what the lab built. Replace `${APPS_DOMAIN}` with your "
           "cluster's apps domain (`common/detect-cluster.sh` writes it to `common/env.local.sh`); the "
           "generated `lab-guide.html` shows the links resolved.", ""]
    for i, st in enumerate(steps, 1):
        where = WHERE.get(st.get("where", ""), st.get("where", ""))
        v = vres.get(i, {})
        badge = {"pass": " _(checked in the browser on the lab cluster)_"}.get(v.get("status"), "")
        out.append(f"{i}. **{where}:** {st.get('do', '').strip()}{badge}")
        if st.get("url"):
            out.append(f"   - Open: `{st['url']}`")
        if st.get("why"):
            out.append(f"   - What this step does: {st['why'].strip()}")
        if st.get("look_for"):
            out.append(f"   - Look for: {st['look_for'].strip()}")
        if st.get("input"):
            inp = st["input"].strip()
            if st.get("where") == "terminal" or len(inp) > 90:
                out += ["   - Input:", "", "     ```bash" if st.get("where") == "terminal" else "     ```",
                        *[f"     {ln}" for ln in inp.splitlines()], "     ```", ""]
            else:
                out.append(f"   - Try: {inp}")
        if st.get("expect"):
            out.append(f"   - Expect: {st['expect'].strip()}")
    out += ["", END]
    return "\n".join(out)


def place(text: str, section: str) -> str:
    if START in text and END in text:
        return re.sub(re.escape(START) + r".*?" + re.escape(END), lambda _: section, text, flags=re.S)
    m = re.search(r"^## (Checkpoint|Day \d+ Checkpoint)\b", text, re.M)
    if m:
        return text[:m.start()] + section + "\n\n" + text[m.start():]
    return text.rstrip("\n") + "\n\n" + section + "\n"


def main() -> int:
    data = yaml.safe_load(SRC.read_text())
    verified = json.loads(VERIFY.read_text()) if VERIFY.exists() else {}
    only = {a.lower() for a in sys.argv[1:] if not a.startswith("--")}
    stale, written = [], 0
    for uc, entry in data.items():
        if only and uc not in only:
            continue
        readme = readme_for(uc)
        if not readme:
            print(f"no README for {uc}", file=sys.stderr)
            continue
        old = readme.read_text(encoding="utf-8")
        new = place(old, render(uc, entry.get("steps", []), verified))
        if new != old:
            stale.append(str(readme.relative_to(ROOT)))
            if "--check" not in sys.argv:
                readme.write_text(new, encoding="utf-8")
                written += 1
    if "--check" in sys.argv:
        print("\n".join(stale) or "all READMEs up to date")
        return 1 if stale else 0
    print(f"updated {written} README(s)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
