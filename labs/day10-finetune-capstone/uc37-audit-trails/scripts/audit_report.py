#!/usr/bin/env python3
"""UC37: audit report - answers the four Fullsend questions per session, verifies hash chains, and
profiles the secured pipeline (time per stage: guardrails vs retrieval vs policy vs LLM vs tools).

Inputs (pick one):
  --file results/uc37-audit.jsonl [--file ...]
  --oc-logs ai-agents/job/audit-demo                 (namespace/resource for `oc logs`)
  --loki https://<lokistack-gateway-route>/api/logs/v1/application --token $(oc whoami -t) \
         --query '{kubernetes_namespace_name="ai-agents"} |= `"event_type": "agent.audit"`'
"""
from __future__ import annotations

import argparse
import json
import math
import statistics
import subprocess
import sys
import time
from collections import Counter, defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from audit import verify_chain  # noqa: E402


def parse_lines(lines):
    for line in lines:
        line = line.strip()
        i = line.find("{")
        if i < 0:
            continue
        try:
            d = json.loads(line[i:])
        except json.JSONDecodeError:
            continue
        if isinstance(d, dict) and "message" in d and isinstance(d["message"], str) and "agent.audit" in d["message"]:
            try:
                d = json.loads(d["message"])   # OpenShift Logging wraps the app line in "message"
            except json.JSONDecodeError:
                continue
        if d.get("event_type") == "agent.audit":
            yield d


def from_loki(url: str, token: str, query: str, hours: int, insecure: bool):
    import httpx
    end = time.time_ns()
    r = httpx.get(f"{url.rstrip('/')}/loki/api/v1/query_range", headers={"Authorization": f"Bearer {token}"},
                  params={"query": query, "start": end - hours * 3600 * 10**9, "end": end, "limit": 5000,
                          "direction": "forward"}, verify=not insecure, timeout=60)
    r.raise_for_status()
    for stream in r.json()["data"]["result"]:
        for _, line in stream["values"]:
            yield line


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--file", action="append")
    ap.add_argument("--oc-logs")
    ap.add_argument("--loki")
    ap.add_argument("--token")
    ap.add_argument("--query", default='{kubernetes_namespace_name=~"ai-agents|ai-prod"} |= `agent.audit`')
    ap.add_argument("--hours", type=int, default=24)
    ap.add_argument("--insecure", action="store_true")
    ap.add_argument("--out", default="results/uc37-audit-report.md")
    a = ap.parse_args()

    if a.file:
        lines = [l for f in a.file for l in Path(f).read_text().splitlines()]
    elif a.oc_logs:
        ns, res = a.oc_logs.split("/", 1)
        lines = subprocess.check_output(["oc", "logs", "-n", ns, res], text=True).splitlines()
    elif a.loki:
        lines = list(from_loki(a.loki, a.token, a.query, a.hours, a.insecure))
    else:
        sys.exit("need --file, --oc-logs or --loki")
    events = list(parse_lines(lines))
    if not events:
        sys.exit("no audit events found")

    md = [f"# UC37 agent audit report ({len(events)} events)", ""]
    chains = verify_chain(events)
    md += ["## Integrity (hash chains)", ""]
    md += [f"- `{cid}`: {'intact' if not p else 'TAMPERED/INCOMPLETE: ' + '; '.join(p)}" for cid, p in chains.items()]

    sessions = defaultdict(list)
    for e in events:
        sessions[e["correlation"]["session_id"]].append(e)
    md += ["", "## Sessions: the four questions", ""]
    for sid, evs in sessions.items():
        evs.sort(key=lambda e: e["timestamp"])
        user = next((e["actor"].get("on_behalf_of") for e in evs if e["actor"].get("on_behalf_of")), "?")
        final = evs[-1]["outcome"]["status"]
        md += [f"### {sid}  (user: {user}, final: {final})", "",
               "| # | agent | 1. what | 2. why | 3. data accessed | 4. outcome | ms |", "|---|---|---|---|---|---|---|"]
        for i, e in enumerate(evs, 1):
            data = ", ".join(f"{d['resource']} [{d['classification']}]" for d in e["data_accessed"]) or "-"
            o = e["outcome"]
            md.append(f"| {i} | {e['actor']['agent']} | {e['what']['action_type']}: {e['what']['name']} | "
                      f"{e['why']['reason']} | {data} | {o['status']}: {o.get('summary') or o.get('error') or ''} | "
                      f"{o.get('latency_ms') or ''} |")
        md.append("")

    md += ["## Pipeline profile (time per stage)", "", "| stage | count | p50 ms | p95 ms | total ms | share |",
           "|---|---|---|---|---|---|"]
    lat = defaultdict(list)
    for e in events:
        if e["outcome"].get("latency_ms") is not None:
            lat[e["what"]["action_type"]].append(e["outcome"]["latency_ms"])
    grand = sum(sum(v) for v in lat.values()) or 1
    for stage, v in sorted(lat.items(), key=lambda kv: -sum(kv[1])):
        v.sort()
        md.append(f"| {stage} | {len(v)} | {statistics.median(v):.0f} | {v[max(0, math.ceil(len(v) * .95) - 1)]:.0f} | "
                  f"{sum(v):.0f} | {100 * sum(v) / grand:.0f}% |")
    sec = sum(sum(lat[s]) for s in ("guardrail_check", "policy_decision"))
    md += ["", f"Security overhead (guardrails + policy): **{100 * sec / grand:.0f}%** of audited time.", ""]

    status = Counter(e["outcome"]["status"] for e in events)
    cls = Counter(d["classification"] for e in events for d in e["data_accessed"])
    md += ["## Controls", "", f"- outcomes: {dict(status)}",
           f"- data accessed by classification: {dict(cls)}",
           f"- denied/blocked actions: " + "; ".join(f"{e['actor']['agent']} {e['what']['name']} ({e['outcome'].get('summary')})"
                                                   for e in events if e["outcome"]["status"] in ("denied", "blocked"))]
    if cls.get("restricted"):
        md.append("- **ALERT: restricted data was accessed - review required**")
    Path(a.out).parent.mkdir(parents=True, exist_ok=True)
    Path(a.out).write_text("\n".join(md) + "\n")
    print("\n".join(md))
    return 1 if any(chains.values()) else 0


if __name__ == "__main__":
    sys.exit(main())
