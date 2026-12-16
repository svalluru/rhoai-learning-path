#!/usr/bin/env python3
"""Answer "what did AI cost this quarter?" by model, team, workload type and consumer namespace.

Modes:
  --live   query Thanos Querier (needs `oc login`; retention limits how far back you can go)
  --demo   synthesise a quarter of usage from the cost model (no cluster) to see the report shape

  python cost_report.py --live --range 7d
  python cost_report.py --demo
Outputs results/cost_report.md and results/cost_by_model.csv.
"""
import argparse
import csv
import random
import time
from collections import defaultdict

import _path
import evalkit as ek
import yaml

RANGE_S = {"h": 3600, "d": 86400, "w": 604800}


def parse_range(r: str) -> int:
    return int(r[:-1]) * RANGE_S[r[-1]]


def live_usage(rng: str, price: float) -> list[dict]:
    th = ek.Thanos()
    gpu_h = th.query(f'sum by (namespace) (sum_over_time(ai:gpu_allocated:sum[{rng}:5m])) / 12')
    if not gpu_h:  # recording rules not yet in place: fall back to raw kube-state-metrics
        gpu_h = th.query('sum by (namespace) (sum_over_time((kube_pod_container_resource_requests'
                         '{resource="nvidia_com_gpu"} * on (namespace,pod) group_left() '
                         f'(kube_pod_status_phase{{phase="Running"}} == 1))[{rng}:5m])) / 12')
    toks = th.query(f'sum by (namespace, model_name) (increase(vllm:prompt_tokens_total[{rng}]) '
                    f'+ increase(vllm:generation_tokens_total[{rng}]))')
    reqs = th.query(f'sum by (namespace, model_name) (increase(vllm:request_success_total[{rng}]))')
    gpu = {r["metric"].get("namespace", "?"): float(r["value"][1]) for r in gpu_h}
    req = {(r["metric"].get("namespace"), r["metric"].get("model_name")): float(r["value"][1]) for r in reqs}
    tok_by_ns = defaultdict(float)
    for r in toks:
        tok_by_ns[r["metric"].get("namespace")] += float(r["value"][1])
    rows = []
    for r in toks:
        ns, model = r["metric"].get("namespace", "?"), r["metric"].get("model_name", "?")
        t = float(r["value"][1])
        share = t / tok_by_ns[ns] if tok_by_ns[ns] else 0
        rows.append({"namespace": ns, "model": model, "tokens": t, "requests": req.get((ns, model), 0),
                     "gpu_hours": gpu.get(ns, 0) * share})  # split a namespace's GPU-hours by token share
    for ns, h in gpu.items():  # GPUs allocated with no token traffic (training, idle servers)
        if ns not in tok_by_ns:
            rows.append({"namespace": ns, "model": "(no inference traffic)", "tokens": 0, "requests": 0, "gpu_hours": h})
    for r in rows:
        r["cost_usd"] = r["gpu_hours"] * price
    return rows


def demo_usage(cm: dict, days: int = 91) -> list[dict]:
    rnd = random.Random(42)
    price = cm["gpu_hourly_usd"]
    fleet = [("ai-models", "granite-3-1-8b-instruct", 2, "nvidia-l40s", 18e6),
             ("ai-models", "granite-3-1-8b-instruct-w8a8", 1, "nvidia-l4", 14e6),
             ("ai-agents", "granite-3-1-8b-instruct", 1, "nvidia-l40s", 9e6),
             ("ai-prod", "granite-3-1-8b-instruct", 2, "nvidia-l40s", 22e6),
             ("batch-jobs", "granite-3-1-2b-instruct", 1, "nvidia-a10g", 40e6),
             ("ai-training", "(no inference traffic)", 4, "nvidia-a100-80gb", 0),
             ("ai-eval", "granite-3-1-8b-instruct", 1, "nvidia-l4", 3e6)]
    rows = []
    for ns, model, gpus, gtype, tok_day in fleet:
        hours = gpus * 24 * days * (0.35 if ns == "ai-training" else rnd.uniform(0.85, 1.0))
        toks = tok_day * days * rnd.uniform(0.8, 1.2)
        rows.append({"namespace": ns, "model": model, "gpu_type": gtype, "tokens": toks,
                     "requests": toks / rnd.uniform(600, 1400), "gpu_hours": hours,
                     "cost_usd": hours * price.get(gtype, price["default"])})
    return rows


def group(rows, key):
    out = defaultdict(lambda: {"cost_usd": 0.0, "gpu_hours": 0.0, "tokens": 0.0, "requests": 0.0})
    for r in rows:
        for k in out[key(r)]:
            out[key(r)][k] += r.get(k, 0)
    return sorted(out.items(), key=lambda kv: -kv[1]["cost_usd"])


def table(title, groups, total):
    lines = [f"## {title}", "", "| | Cost (USD) | Share | GPU-hours | Tokens (M) | USD / 1K tokens | USD / request |",
             "|---|---:|---:|---:|---:|---:|---:|"]
    for k, v in groups:
        per_k = f'{v["cost_usd"] / (v["tokens"] / 1000):.4f}' if v["tokens"] else "-"
        per_r = f'{v["cost_usd"] / v["requests"]:.5f}' if v["requests"] else "-"
        lines.append(f"| {k} | {v['cost_usd']:,.2f} | {v['cost_usd'] / total:.0%} | {v['gpu_hours']:,.2f} | "
                     f"{v['tokens'] / 1e6:,.1f} | {per_k} | {per_r} |")
    return "\n".join(lines) + "\n"


def main():
    ap = argparse.ArgumentParser()
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--live", action="store_true")
    g.add_argument("--demo", action="store_true")
    ap.add_argument("--range", default="7d", help="lookback for --live, e.g. 24h, 7d, 13w")
    ap.add_argument("--cost-model", default=str(_path.UC_DIR / "cost-model.yaml"))
    a = ap.parse_args()
    cm = yaml.safe_load(open(a.cost_model))
    rows = live_usage(a.range, cm["gpu_hourly_usd"]["default"]) if a.live else demo_usage(cm)
    period = a.range if a.live else "91d (demo)"
    for r in rows:
        meta = cm["namespaces"].get(r["namespace"], {})
        r["team"] = meta.get("team", "unallocated")
        r["workload"] = meta.get("workload", "unallocated")
    total = sum(r["cost_usd"] for r in rows) or 1.0
    days = parse_range(a.range) / 86400 if a.live else 91
    md = [f"# AI cost report - period {period}", "",
          f"Generated {time.strftime('%Y-%m-%d %H:%M')}. **Total: USD {total:,.2f}** "
          f"(run-rate USD {total / days * 91:,.2f} per quarter). GPU-hours: "
          f"{sum(r['gpu_hours'] for r in rows):,.2f}. Tokens: {sum(r['tokens'] for r in rows) / 1e9:,.2f} B.", "",
          table("By model", group(rows, lambda r: r["model"]), total),
          table("By workload type", group(rows, lambda r: r["workload"]), total),
          table("By team", group(rows, lambda r: r["team"]), total),
          table("By consumer namespace", group(rows, lambda r: r["namespace"]), total)]
    out = _path.RESULTS
    out.mkdir(exist_ok=True)
    (out / "cost_report.md").write_text("\n".join(md))
    with open(out / "cost_by_model.csv", "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(dict.fromkeys(k for r in rows for k in r)))
        w.writeheader()
        w.writerows(rows)
    print("\n".join(md))


if __name__ == "__main__":
    main()
