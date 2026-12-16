#!/usr/bin/env python3
"""UC36: fetch a trace from Tempo and summarise it: span tree, self-time bottlenecks, critical path, errors.

  trace_summary.py --tempo http://localhost:3200 --service agent-supervisor        # latest trace
  trace_summary.py --tempo http://localhost:3200 --trace-id <hex>
  trace_summary.py --file data/sample_trace.json                                  # offline
Handles Tempo v1 (/api/traces -> {"batches": [...]}) and v2 (/api/v2/traces -> {"trace": {"resourceSpans": [...]}}).
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from collections import defaultdict
from pathlib import Path

import httpx


def load_spans(doc: dict) -> list[dict]:
    doc = doc.get("trace", doc)
    batches = doc.get("batches") or doc.get("resourceSpans") or []
    spans = []
    for b in batches:
        svc = next((a["value"].get("stringValue") for a in b.get("resource", {}).get("attributes", [])
                    if a["key"] == "service.name"), "?")
        for ss in b.get("scopeSpans") or b.get("instrumentationLibrarySpans") or []:
            for s in ss.get("spans", []):
                attrs = {a["key"]: next(iter(a["value"].values()), None) for a in s.get("attributes", [])}
                status = s.get("status", {}).get("code")
                spans.append({
                    "id": s["spanId"], "parent": s.get("parentSpanId") or None, "name": s["name"],
                    "service": svc, "start": int(s["startTimeUnixNano"]), "end": int(s["endTimeUnixNano"]),
                    "error": status in (2, "STATUS_CODE_ERROR"), "attrs": attrs})
    for s in spans:
        s["dur_ms"] = (s["end"] - s["start"]) / 1e6
    return spans


def summarise(spans: list[dict]) -> dict:
    by_id = {s["id"]: s for s in spans}
    kids = defaultdict(list)
    roots = []
    for s in spans:
        (kids[s["parent"]] if s["parent"] in by_id else roots).append(s)
    for v in kids.values():
        v.sort(key=lambda x: x["start"])

    def self_time(s):  # duration minus union of children intervals
        iv = sorted((c["start"], c["end"]) for c in kids[s["id"]])
        covered, cur_s, cur_e = 0, None, None
        for a, b in iv:
            if cur_e is None or a > cur_e:
                if cur_e is not None:
                    covered += cur_e - cur_s
                cur_s, cur_e = a, b
            else:
                cur_e = max(cur_e, b)
        if cur_e is not None:
            covered += cur_e - cur_s
        return max(0.0, (s["end"] - s["start"] - covered) / 1e6)

    lines = []

    def walk(s, depth):
        flag = "  [ERROR]" if s["error"] else ""
        extra = " ".join(f"{k}={s['attrs'][k]}" for k in ("agent.name", "tool.name", "gen_ai.request.model")
                         if k in s["attrs"])
        lines.append(f"{'  ' * depth}{s['name']:<{40 - 2 * depth}} {s['dur_ms']:9.1f} ms  {s['service']} {extra}{flag}")
        for c in kids[s["id"]]:
            walk(c, depth + 1)

    for r in sorted(roots, key=lambda x: x["start"]):
        walk(r, 0)

    agg = defaultdict(lambda: {"count": 0, "self_ms": 0.0, "total_ms": 0.0})
    for s in spans:
        key = s["name"]
        agg[key]["count"] += 1
        agg[key]["self_ms"] += self_time(s)
        agg[key]["total_ms"] += s["dur_ms"]

    path, node = [], max(roots, key=lambda x: x["dur_ms"]) if roots else None
    while node:  # critical path: follow the child that ends last
        path.append(f"{node['name']} ({node['dur_ms']:.0f} ms)")
        node = max(kids[node["id"]], key=lambda c: c["end"]) if kids[node["id"]] else None

    total = max((r["dur_ms"] for r in roots), default=0)
    return {"tree": lines, "total_ms": total, "spans": len(spans),
            "errors": [s["name"] for s in spans if s["error"]],
            "bottlenecks": sorted(({"name": k, **v} for k, v in agg.items()), key=lambda x: -x["self_ms"])[:8],
            "critical_path": path}


def fetch(tempo: str, service: str | None, trace_id: str | None, root: str = "") -> dict:
    c = httpx.Client(base_url=tempo.rstrip("/"), timeout=30)
    if not trace_id:
        end = int(time.time())
        r = c.get("/api/search", params={"tags": f"service.name={service}", "limit": 200,
                                          "start": end - 3600, "end": end})
        r.raise_for_status()
        traces = r.json().get("traces", [])
        # Skip health/readiness probes: keep traces whose root span matches --root.
        if root:
            traces = [t for t in traces if root in (t.get("rootTraceName") or "")]
        if not traces:
            sys.exit(f"no traces for service {service} with root '{root}' in the last hour")
        trace_id = max(traces, key=lambda t: int(t.get("startTimeUnixNano", 0)))["traceID"]
    print(f"trace {trace_id}")
    r = c.get(f"/api/v2/traces/{trace_id}")
    if r.status_code == 404:
        r = c.get(f"/api/traces/{trace_id}")
    r.raise_for_status()
    return r.json()


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--tempo", default="http://localhost:3200")
    ap.add_argument("--service", default="agent-supervisor")
    ap.add_argument("--trace-id")
    ap.add_argument("--root", default="POST /v1/tasks",
                    help="root span name to look for (skips /healthz, /readyz probe traces); '' = any")
    ap.add_argument("--file")
    ap.add_argument("--out", default="results/uc36-trace-summary.md")
    a = ap.parse_args()
    doc = json.loads(Path(a.file).read_text()) if a.file else fetch(a.tempo, a.service, a.trace_id, a.root)
    s = summarise(load_spans(doc))
    md = [f"# Trace summary: {s['spans']} spans, {s['total_ms']:.0f} ms end-to-end", "", "```", *s["tree"], "```", "",
          "## Bottlenecks (self time)", "", "| span | count | self ms | % of trace |", "|---|---|---|---|"]
    md += [f"| {b['name']} | {b['count']} | {b['self_ms']:.0f} | {100 * b['self_ms'] / max(s['total_ms'], 1):.0f}% |"
           for b in s["bottlenecks"]]
    md += ["", "## Critical path", "", " -> ".join(s["critical_path"]), "",
           "## Errors", "", ", ".join(s["errors"]) or "none"]
    Path(a.out).parent.mkdir(parents=True, exist_ok=True)
    Path(a.out).write_text("\n".join(md) + "\n")
    print("\n".join(md))
    return 0


if __name__ == "__main__":
    sys.exit(main())
