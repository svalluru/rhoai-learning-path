#!/usr/bin/env python3
"""Generate staged load so dashboards fill in and SLO alerts can be observed firing.

Phases (concurrency x duration): baseline 2 -> busy 16 -> overload 64 -> cool-down 2.
  python load_gen.py --phase-seconds 120
"""
import argparse
import json
import time

import _path  # noqa: F401
import evalkit as ek

# The dashboards read vLLM's Prometheus metrics, which only exist for models served on this cluster.
DEFAULT_TARGET = "local"

PROMPT = ("You are a helpful assistant. Write a detailed, step-by-step explanation of how a bank should run an "
          "incident response for a ransomware attack, including roles, timelines and communication. " * 4)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--phases", default="2,16,64,2", help="comma-separated concurrency per phase")
    ap.add_argument("--phase-seconds", type=int, default=120)
    ap.add_argument("--max-tokens", type=int, default=256)
    ap.add_argument("--target", choices=["remote", "local"], default=DEFAULT_TARGET,
                    help="remote = MaaS endpoint from .env; local = UC4 model via port-forward :18080")
    a = ap.parse_args()
    cli, model = ek.client(target=a.target), ek.model_name(a.target)
    for c in map(int, a.phases.split(",")):
        end = time.time() + a.phase_seconds
        print(f"phase concurrency={c} for {a.phase_seconds}s")
        while time.time() < end:
            res = ek.run_load([PROMPT] * c * 2, c, a.max_tokens, cli, model)
            print(json.dumps({k: res[k] for k in ("concurrency", "ttft_p95_s", "itl_p95_ms", "output_tokens_per_s",
                                                  "error_rate")}))


if __name__ == "__main__":
    main()
