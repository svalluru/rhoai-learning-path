#!/usr/bin/env python3
"""Verify every metric the dashboards and alerts depend on is being collected; print current values.
Exit code 1 if a required metric is missing.

  python check_metrics.py [--namespace ai-models]
"""
import argparse
import os
import sys

import _path  # noqa: F401
import evalkit as ek

CHECKS = [  # (label, promql, required)
    ("vLLM scrape targets up", 'sum(up{{namespace="{ns}"}})', True),
    ("requests running", 'sum(vllm:num_requests_running{{namespace="{ns}"}})', True),
    ("requests waiting", 'sum(vllm:num_requests_waiting{{namespace="{ns}"}})', True),
    ("p95 TTFT (s)", 'max(histogram_quantile(0.95, sum by (le, model_name) (rate(vllm:time_to_first_token_seconds_bucket{{namespace="{ns}"}}[10m]))))', True),
    ("p95 ITL (s)", 'max(histogram_quantile(0.95, sum by (le, model_name) (rate(vllm:inter_token_latency_seconds_bucket{{namespace="{ns}"}}[10m]))) or histogram_quantile(0.95, sum by (le, model_name) (rate(vllm:time_per_output_token_seconds_bucket{{namespace="{ns}"}}[10m]))))', True),
    ("KV cache usage", 'max(vllm:kv_cache_usage_perc{{namespace="{ns}"}} or vllm:gpu_cache_usage_perc{{namespace="{ns}"}})', True),
    ("generation tokens/s", 'sum(rate(vllm:generation_tokens_total{{namespace="{ns}"}}[5m]))', True),
    ("GPU utilisation % (DCGM)", 'avg(DCGM_FI_DEV_GPU_UTIL{{exported_namespace="{ns}"}})', False),
    ("SLO recording rule: TTFT p95", 'max(model:ttft_seconds:p95_5m{{namespace="{ns}"}})', False),
    ("firing inference alerts", 'count(ALERTS{{alertstate="firing", namespace="{ns}"}}) or vector(0)', False),
]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--namespace", default=os.environ.get("NS_MODELS", "ai-models"))
    a = ap.parse_args()
    th = ek.Thanos()
    missing = 0
    for label, q, required in CHECKS:
        res = th.query(q.format(ns=a.namespace))
        if res:
            print(f"  OK    {label:34s} {float(res[0]['value'][1]):.4g}")
        else:
            missing += required
            print(f"  {'MISS' if required else 'n/a '}  {label:34s} (no data)")
    sys.exit(1 if missing else 0)


if __name__ == "__main__":
    main()
