"""Run a task locally (in-process) or against a deployed supervisor API.

  python -m supervisor.cli "task text"                 # in-process, uses LLM_BASE_URL
  python -m supervisor.cli --api http://host:8080 "..."  # remote
"""
import argparse
import json
import os
import sys
import urllib.request
from pathlib import Path

DEFAULT_TASK = (
    "A team of 4 employees is travelling for 3 nights to a customer site. Using our internal travel and "
    "expense policies, find the nightly hotel cap and the daily meal allowance, compute the maximum "
    "reimbursable total for the whole team, and write a short summary for the manager with citations.")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("task", nargs="?", default=DEFAULT_TASK)
    ap.add_argument("--api", help="base URL of a deployed supervisor (omit to run in-process)")
    ap.add_argument("--out", default="results/uc22-last-run.json")
    args = ap.parse_args()

    if args.api:
        req = urllib.request.Request(args.api.rstrip("/") + "/v1/tasks", method="POST",
                                     data=json.dumps({"task": args.task}).encode(),
                                     headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=600) as r:
            result = json.load(r)
    else:
        from .graph import run_task
        from .tracing import setup_tracing
        setup_tracing("agent-supervisor-cli")
        result = run_task(args.task)

    Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    Path(args.out).write_text(json.dumps(result, indent=2))
    print(f"\nTask: {result['task']}\n")
    for i, s in enumerate(result["steps"], 1):
        print(f"  {i}. {s['agent']:<10} {s['latency_ms']:>6} ms  tools={len(s['tool_calls'])}  :: {s['instruction'][:90]}")
    print(f"\nAgents used: {sorted({s['agent'] for s in result['steps']})}  "
          f"turns={result['supervisor_turns']}  total={result['latency_ms']} ms\n")
    print("Answer:\n" + result["answer"])
    print(f"\nFull trace written to {args.out}")
    if os.getenv("OTEL_EXPORTER_OTLP_ENDPOINT"):
        from opentelemetry import trace
        getattr(trace.get_tracer_provider(), "force_flush", lambda: None)()
    return 0


if __name__ == "__main__":
    sys.exit(main())
