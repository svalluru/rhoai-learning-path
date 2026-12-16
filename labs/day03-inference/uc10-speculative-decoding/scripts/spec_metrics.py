#!/usr/bin/env python3
"""Read vLLM speculative-decoding counters from a predictor's /metrics and report acceptance.

  acceptance_rate      = accepted draft tokens / proposed draft tokens
  mean_accept_length   = 1 + accepted / number of draft rounds  (tokens emitted per target forward pass)

Usage: spec_metrics.py --metrics-url http://localhost:8002/metrics [--name eagle3]
VERIFY: metric names are those of the vLLM V1 engine (vllm:spec_decode_*); older images differ.
"""
import argparse
import json
import re
from pathlib import Path

import httpx

OUT = Path(__file__).resolve().parent.parent / "results"
NAMES = {
    "accepted": "vllm:spec_decode_num_accepted_tokens_total",
    "draft_tokens": "vllm:spec_decode_num_draft_tokens_total",
    "drafts": "vllm:spec_decode_num_drafts_total",
}


def scrape(url: str) -> dict[str, float]:
    text = httpx.get(url, timeout=10).text
    vals = {}
    for key, metric in NAMES.items():
        total = 0.0
        for m in re.finditer(rf"^{re.escape(metric)}(?:{{[^}}]*}})?\s+([0-9.eE+-]+)$", text, re.M):
            total += float(m.group(1))
        vals[key] = total
    return vals


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--metrics-url", required=True)
    ap.add_argument("--name", default="spec")
    a = ap.parse_args()
    v = scrape(a.metrics_url)
    res = {"name": a.name, **v,
           "acceptance_rate": round(v["accepted"] / v["draft_tokens"], 3) if v["draft_tokens"] else None,
           "mean_accept_length": round(1 + v["accepted"] / v["drafts"], 2) if v["drafts"] else None}
    OUT.mkdir(exist_ok=True)
    (OUT / f"spec-metrics-{a.name}.json").write_text(json.dumps(res, indent=2))
    print(json.dumps(res, indent=2))


if __name__ == "__main__":
    main()
