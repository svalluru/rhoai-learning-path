#!/usr/bin/env python3
"""UC32: five-pillar comparison report across models.

Sources:
  --run-id X           read LMEvalJobs (status.results) + GuideLLM job logs from the cluster via `oc`
  --from-json FILE     offline: a JSON list of LMEvalJob objects (e.g. `oc get lmevaljob -o json | jq .items`)
Writes results/uc32-five-pillars.{md,json}; exit 1 if the first model fails any threshold (use as a gate).
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from collections import defaultdict
from pathlib import Path

import yaml

UC = Path(__file__).resolve().parent.parent


def oc_json(*args) -> dict:
    return json.loads(subprocess.check_output(["oc", *args, "-o", "json"], text=True))


def results_from_pod_log(job: dict) -> dict:
    """Fallback when status.results is empty: parse lm-eval's markdown results table from the job pod's
    log. Seen live on RHOAI 3.5.6: an operator status-update conflict can leave an LMEvalJob in
    'Scheduled' forever although its pod finished the evaluation."""
    pod = job.get("status", {}).get("podName") or job["metadata"]["name"]
    ns = job["metadata"].get("namespace", "")
    try:
        log = subprocess.check_output(["oc", "logs", f"pod/{pod}", "-n", ns, "-c", "main"], text=True,
                                      stderr=subprocess.DEVNULL)
    except (subprocess.CalledProcessError, FileNotFoundError):
        return {}
    out, task = {}, None
    for line in log.replace("\r", "\n").splitlines():
        cells = [c.strip() for c in line.strip().strip("|").split("|")] if line.startswith("|") else []
        if len(cells) < 7 or cells[0] in ("Tasks", "Groups") or all(set(c) <= set("-:") and c for c in cells[1:4]):
            continue
        task = cells[0].lstrip("- ").strip() or task
        filt, metric, value = cells[2], cells[4], cells[6]
        try:
            out.setdefault(task, {})[f"{metric},{filt}"] = float(value)
        except ValueError:
            pass
    return out


def lm_results(job: dict) -> dict:
    raw = job.get("status", {}).get("results")
    if not raw:
        parsed = results_from_pod_log(job)
        if parsed:
            print(f"  note: {job['metadata']['name']} has no status.results (state "
                  f"{job.get('status', {}).get('state')}); using its pod log", file=sys.stderr)
        return parsed
    data = json.loads(raw) if isinstance(raw, str) else raw
    return data.get("results", {})


def find_metric(obj, names):
    """Best-effort walk of GuideLLM JSON for a metric's p95 (or mean). VERIFY against your version."""
    hits = []

    def walk(o, path):
        if isinstance(o, dict):
            for k, v in o.items():
                if any(n in k for n in names) and isinstance(v, dict):
                    for key in ("p95", "percentile_95"):
                        if key in v:
                            hits.append(v[key])
                    pct = v.get("percentiles") or v.get("successful", {}).get("percentiles", {})
                    if isinstance(pct, dict) and "p95" in pct:
                        hits.append(pct["p95"])
                    if "mean" in v and not hits:
                        hits.append(v["mean"])
                walk(v, path + [k])
        elif isinstance(o, list):
            for i in o:
                walk(i, path)
    walk(obj, [])
    nums = [h for h in hits if isinstance(h, (int, float))]
    return max(nums) if nums else None


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--gallery", default=str(UC / "gallery" / "gallery.yaml"))
    ap.add_argument("--run-id")
    ap.add_argument("--namespace", default=os.environ.get("NS_EVAL", "ai-eval"))
    ap.add_argument("--from-json")
    ap.add_argument("--out", default="results/uc32-five-pillars")
    a = ap.parse_args()
    gallery = yaml.safe_load(Path(a.gallery).read_text())

    if a.from_json:
        jobs = json.loads(Path(a.from_json).read_text())
        effjobs = []
    elif a.run_id:
        sel = f"rhoai-labs/run={a.run_id}"
        jobs = oc_json("get", "lmevaljob", "-n", a.namespace, "-l", sel)["items"]
        effjobs = oc_json("get", "job", "-n", a.namespace, "-l", sel + ",rhoai-labs/pillar=efficiency")["items"]
    else:
        sys.exit("need --run-id or --from-json")

    scores = defaultdict(dict)   # model -> task -> value
    for j in jobs:
        model = j["metadata"]["labels"].get("rhoai-labs/model", "?")
        for task, metrics in lm_results(j).items():
            scores[model][task] = metrics
    eff = {}
    for j in effjobs:
        model = j["metadata"]["labels"]["rhoai-labs/model"]
        logs = subprocess.run(["oc", "logs", f"job/{j['metadata']['name']}", "-n", a.namespace],
                              capture_output=True, text=True).stdout
        if "=====GUIDELLM-BEGIN=====" in logs:
            blob = logs.split("=====GUIDELLM-BEGIN=====")[1].split("=====GUIDELLM-END=====")[0]
            try:
                g = json.loads(blob)
                eff[model] = {"ttft_p95_ms": find_metric(g, ["time_to_first_token"]),
                              "itl_p95_ms": find_metric(g, ["inter_token_latency"]),
                              "output_tokens_per_s": find_metric(g, ["output_tokens_per_second"])}
            except json.JSONDecodeError:
                pass

    models = sorted(set(scores) | set(eff))
    rows, gate_fail, not_measured = [], defaultdict(list), defaultdict(list)
    for pillar, spec in gallery["pillars"].items():
        if "tasks" in spec:
            for t in spec["tasks"]:
                row = {"pillar": pillar, "check": f"{t['task']} [{t['metric']}]",
                       "threshold": ("≥" if t["higher_is_better"] else "≤") + str(t["threshold"])}
                for m in models:
                    v = scores[m].get(t["task"], {}).get(t["metric"])
                    ok = v is not None and (v >= t["threshold"] if t["higher_is_better"] else v <= t["threshold"])
                    row[m] = "n/a" if v is None else f"{v:.3f} {'PASS' if ok else 'FAIL'}"
                    if v is None:
                        not_measured[m].append(row["check"])
                    elif not ok:
                        gate_fail[m].append(row["check"])
                rows.append(row)
        else:
            th = spec["guidellm"]["thresholds"]
            for key, thv, hib in (("ttft_p95_ms", th["ttft_p95_ms"], False), ("itl_p95_ms", th["itl_p95_ms"], False),
                                  ("output_tokens_per_s", th["output_tokens_per_s_min"], True)):
                row = {"pillar": pillar, "check": key, "threshold": ("≥" if hib else "≤") + str(thv)}
                for m in models:
                    v = eff.get(m, {}).get(key)
                    ok = v is not None and (v >= thv if hib else v <= thv)
                    row[m] = "n/a" if v is None else f"{v:.1f} {'PASS' if ok else 'FAIL'}"
                    if v is None:
                        not_measured[m].append(key)
                    elif not ok:
                        gate_fail[m].append(key)
                rows.append(row)

    md = ["# UC32 five-pillar evaluation", "",
          "| pillar | check | threshold | " + " | ".join(models) + " |",
          "|---|---|---|" + "---|" * len(models)]
    md += [f"| {r['pillar']} | {r['check']} | {r['threshold']} | " + " | ".join(r.get(m, "n/a") for m in models) + " |"
           for r in rows]
    # Unmeasured checks (e.g. efficiency for a remote endpoint that GuideLLM never targets) are reported,
    # not failed: the gate covers what was actually measured.
    md += ["", "## Gate"] + [f"- **{m}**: {'PASS' if not gate_fail[m] else 'FAIL (' + ', '.join(gate_fail[m]) + ')'}"
                             + (f" - not measured: {', '.join(not_measured[m])}" if not_measured[m] else "")
                             for m in models]
    failed = [j["metadata"]["name"] for j in jobs if j.get("status", {}).get("reason") == "Failed"]
    if failed:
        md += ["", "## Failed jobs (no scores)"] + [f"- {n} (oc logs pod/{n} -c main)" for n in failed]
    out = Path(a.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.with_suffix(".md").write_text("\n".join(md) + "\n")
    out.with_suffix(".json").write_text(json.dumps({"rows": rows, "efficiency": eff}, indent=2))
    print("\n".join(md))
    return 1 if models and gate_fail[models[0]] else 0


if __name__ == "__main__":
    sys.exit(main())
