#!/usr/bin/env python3
"""Latency/throughput check for the gate: streaming requests at the SLA concurrency.

  python latency_probe.py --concurrency 8 --requests 64 --max-tokens 128
Writes results/latency.json (TTFT p50/p95, ITL p50/p95, tokens/s, error rate).
"""
import argparse
import json
import random

import _path
import evalkit as ek

import os
DEFAULT_TARGET = os.environ.get("LLM_TARGET", "remote")

TOPICS = ["PTO carryover rules", "expense approval thresholds", "incident severity levels", "vendor tiering",
          "data classification", "remote work security", "hotel rate limits", "gift policy", "MFA requirements"]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--concurrency", type=int, default=8)
    ap.add_argument("--requests", type=int, default=64)
    ap.add_argument("--max-tokens", type=int, default=128)
    ap.add_argument("--prompt-words", type=int, default=300, help="approximate input length")
    ap.add_argument("--target", choices=["remote", "local"], default=DEFAULT_TARGET,
                    help="remote = MaaS endpoint from .env; local = UC4 model via port-forward :18080")
    ap.add_argument("--out", default=str(_path.RESULTS / "latency.json"))
    a = ap.parse_args()
    rng = random.Random(0)
    filler = ("Acme Financial is a regulated firm with policies on security, travel, expenses and HR. " * 40).split()
    prompts = [f"{' '.join(filler[: a.prompt_words])}\n\nIn 3 sentences, explain typical {rng.choice(TOPICS)}."
               for _ in range(a.requests)]
    cli, model = ek.client(target=a.target), ek.model_name(a.target)
    ek.stream_once(cli, model, "warm up", 4)  # warm-up
    res = ek.run_load(prompts, a.concurrency, a.max_tokens, cli, model)
    res["model"], res["target"] = model, a.target
    ek.write_json(a.out, res)
    print(json.dumps(res, indent=1))


if __name__ == "__main__":
    main()
