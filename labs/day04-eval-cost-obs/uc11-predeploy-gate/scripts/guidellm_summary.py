#!/usr/bin/env python3
"""Summarise a guidellm v0.3.x JSON report (from `oc logs job/guidellm-benchmark`) as a table.

    oc logs job/guidellm-benchmark -n ai-eval | python guidellm_summary.py
"""
import json
import sys

text = sys.stdin.read()
start = text.find('{\n')
if start < 0:
    sys.exit("no JSON report found in the input (did the job finish?)")
report, _ = json.JSONDecoder().raw_decode(text[start:])


def stat(metrics, key, field="median"):
    try:
        return metrics[key]["successful"][field]
    except (KeyError, TypeError):
        return float("nan")


print(f"{'strategy':<14}{'req/s':>8}{'conc':>7}{'TTFT p50 ms':>13}{'TTFT p95 ms':>13}{'ITL p50 ms':>12}{'out tok/s':>11}{'ok/err':>9}")
for b in report["benchmarks"]:
    m, s = b["metrics"], b["args"]["strategy"]
    name = s["type_"] + (f"@{s['rate']:.2f}" if isinstance(s.get("rate"), (int, float)) else "")
    p95 = m["time_to_first_token_ms"]["successful"].get("percentiles", {}).get("p95", float("nan"))
    rm = b["run_stats"]["requests_made"]
    print(f"{name:<14}{stat(m, 'requests_per_second', 'mean'):>8.2f}{stat(m, 'request_concurrency', 'mean'):>7.1f}"
          f"{stat(m, 'time_to_first_token_ms'):>13.0f}{p95:>13.0f}{stat(m, 'inter_token_latency_ms'):>12.1f}"
          f"{stat(m, 'output_tokens_per_second', 'mean'):>11.1f}{rm['successful']:>5}/{rm['errored']}")
print("\nRead it: the highest req/s row whose TTFT p95 still meets your SLA is the sustainable rate.")
