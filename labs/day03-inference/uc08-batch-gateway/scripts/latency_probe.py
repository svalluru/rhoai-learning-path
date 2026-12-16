#!/usr/bin/env python3
"""Interactive-latency probe: sends short chat requests at a fixed rate and records TTFT / latency.

Run it alone (baseline), then while a batch job runs without priority headers (unprotected), then while
the batch runs with the low-priority objective (protected). Compare with --report.

  latency_probe.py --phase baseline --duration 120
  latency_probe.py --phase unprotected --duration 120
  latency_probe.py --phase protected --duration 120 --header x-gateway-inference-objective=interactive
  latency_probe.py --report
"""
import argparse
import asyncio
import json
import os
import time
from pathlib import Path

from openai import AsyncOpenAI
from tabulate import tabulate

OUT = Path(__file__).resolve().parent.parent / "results" / "latency"


def pct(xs, p):
    xs = sorted(xs)
    return xs[min(len(xs) - 1, int(p / 100 * len(xs)))] if xs else None


async def probe(client, model, headers) -> dict:
    t0 = time.perf_counter()
    ttft = None
    try:
        stream = await client.chat.completions.create(
            model=model, max_tokens=48, stream=True, extra_headers=headers,
            messages=[{"role": "user", "content": "In one sentence, what is a GPU?"}])
        async for ch in stream:
            if ttft is None and ch.choices and ch.choices[0].delta.content:
                ttft = time.perf_counter() - t0
        return {"ok": True, "ttft": ttft, "latency": time.perf_counter() - t0}
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "error": type(e).__name__, "latency": time.perf_counter() - t0}


async def run(a) -> None:
    client = AsyncOpenAI(base_url=os.environ["LLM_BASE_URL"], api_key=os.environ.get("LLM_API_KEY", "x"),
                         timeout=60, max_retries=0)
    headers = dict(h.split("=", 1) for h in a.header)
    tasks = []
    end = time.time() + a.duration
    while time.time() < end:
        tasks.append(asyncio.create_task(probe(client, os.environ.get("LLM_MODEL", ""), headers)))
        await asyncio.sleep(1 / a.rate)
    res = await asyncio.gather(*tasks)
    ok = [r for r in res if r["ok"]]
    summary = {
        "phase": a.phase, "requests": len(res), "errors": len(res) - len(ok),
        "ttft_p50_ms": round(pct([r["ttft"] for r in ok if r["ttft"]], 50) * 1000) if ok else None,
        "ttft_p95_ms": round(pct([r["ttft"] for r in ok if r["ttft"]], 95) * 1000) if ok else None,
        "latency_p95_s": round(pct([r["latency"] for r in ok], 95), 2) if ok else None,
    }
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / f"{a.phase}.json").write_text(json.dumps(summary, indent=2))
    print(json.dumps(summary, indent=2))


def report() -> None:
    rows = [json.loads(p.read_text()) for p in sorted(OUT.glob("*.json"))]
    order = {"baseline": 0, "unprotected": 1, "protected": 2}
    rows.sort(key=lambda r: order.get(r["phase"], 9))
    print(tabulate(rows, headers="keys"))
    (OUT / "report.md").write_text(tabulate(rows, headers="keys", tablefmt="github") + "\n")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--phase", default="baseline")
    ap.add_argument("--duration", type=int, default=120)
    ap.add_argument("--rate", type=float, default=2.0, help="interactive requests per second")
    ap.add_argument("--header", action="append", default=[])
    ap.add_argument("--report", action="store_true")
    a = ap.parse_args()
    if a.report:
        report()
    else:
        asyncio.run(run(a))


if __name__ == "__main__":
    main()
