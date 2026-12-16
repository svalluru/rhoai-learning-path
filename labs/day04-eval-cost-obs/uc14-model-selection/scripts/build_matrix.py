#!/usr/bin/env python3
"""Turn results/model_eval.json into a weighted decision matrix (results/model_matrix.md)."""
import argparse
import json

import _path
import yaml


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--models", default=str(_path.UC_DIR / "models.yaml"))
    ap.add_argument("--results", default=str(_path.RESULTS / "model_eval.json"))
    ap.add_argument("--out", default=str(_path.RESULTS / "model_matrix.md"))
    a = ap.parse_args()
    cfg = yaml.safe_load(open(a.models))
    w, req = cfg["weights"], cfg["requirements"]
    rows = json.load(open(a.results))
    if not rows:
        raise SystemExit("no results; run evaluate_models.py first")
    fastest = min(r["latency_p50_s"] for r in rows) or 1e-3
    cheapest = min(r["cost_per_1k_tokens"] for r in rows) or 1e-6
    for r in rows:
        r["latency_norm"] = fastest / max(r["latency_p50_s"], 1e-3)
        r["cost_norm"] = cheapest / max(r["cost_per_1k_tokens"], 1e-9)
        r["score"] = round(w["tool_selection"] * r["tool_selection"] + w["tool_arguments"] * r["tool_arguments"]
                           + w["reasoning"] * r["reasoning"] + w["latency"] * r["latency_norm"]
                           + w["cost"] * r["cost_norm"], 4)
        why = []
        if r["tool_selection"] < req["min_tool_selection"]:
            why.append(f"tool selection < {req['min_tool_selection']}")
        if r["context_window"] < req["min_context_window"]:
            why.append(f"context < {req['min_context_window']}")
        if r["latency_p95_s"] > req["max_p95_latency_s"]:
            why.append(f"p95 latency > {req['max_p95_latency_s']}s")
        r["disqualified"] = "; ".join(why)
    rows.sort(key=lambda r: (bool(r["disqualified"]), -r["score"]))
    md = ["# Model selection matrix - agentic workload", "",
          "Weights: " + ", ".join(f"{k} {v:.0%}" for k, v in w.items()), "",
          "| Model | Tool selection | Tool args | Valid JSON | Reasoning | p50 / p95 latency (s) | USD/1K tok | Context | Score | Status |",
          "|---|---:|---:|---:|---:|---:|---:|---:|---:|---|"]
    for r in rows:
        md.append(f"| {r['name']} (`{r['model']}`) | {r['tool_selection']:.0%} | {r['tool_arguments']:.0%} | "
                  f"{r['valid_json']:.0%} | {r['reasoning']:.0%} | {r['latency_p50_s']} / {r['latency_p95_s']} | "
                  f"{r['cost_per_1k_tokens']:.4f} | {r['context_window'] // 1024}K | **{r['score']}** | "
                  f"{'DISQUALIFIED: ' + r['disqualified'] if r['disqualified'] else 'eligible'} |")
    winner = next((r for r in rows if not r["disqualified"]), None)
    md += ["", "## Recommendation", "",
           (f"Use **{winner['name']}** for the Day 7 supervisor/sub-agents (highest weighted score among eligible "
            f"models). Consider a cheaper eligible model for simple sub-agents (e.g. summarisation) and keep the "
            f"strongest tool-caller for the supervisor.") if winner else
           "No candidate meets the hard requirements. Revisit prompts/tool schemas or add a larger model.",
           "", "## Failure analysis (tool calling)", ""]
    for r in rows:
        bad = [d for d in r.get("detail", []) if not d.get("selection") or not d.get("arguments")]
        md.append(f"- **{r['name']}**: {len(bad)} imperfect cases" + "".join(
            f"\n  - `{d['prompt'][:60]}` expected `{d.get('expected')}` got `{d.get('got')}` {d.get('args', '')}"
            for d in bad[:5]))
    open(a.out, "w").write("\n".join(md) + "\n")
    print("\n".join(md))


if __name__ == "__main__":
    main()
