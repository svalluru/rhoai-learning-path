#!/usr/bin/env python3
"""Show priority queuing on shared GPUs.

A low-priority "batch analytics" tier floods the pool with long generations (--low-concurrency in flight
at all times) while a high-priority "interactive" tier sends short requests at --high-rate req/s.
Each tier tags its requests with an objective header. Run once with --no-headers (FCFS) and once with
headers (flow control) and compare.

Writes results/priority-<mode>.json and prints per-tier p50/p95 latency, TTFT and error counts.
"""
import argparse
import asyncio
import json
import os
import time
from pathlib import Path

from openai import AsyncOpenAI
from tabulate import tabulate

OUT = Path(__file__).resolve().parent.parent / "results"
HEADER = os.environ.get("OBJECTIVE_HEADER", "x-gateway-inference-objective")


def pct(xs, p):
    xs = sorted(xs)
    return round(xs[min(len(xs) - 1, int(p / 100 * len(xs)))], 3) if xs else None


async def call(client, model, prompt, max_tokens, headers, sink, tier):
    t0 = time.perf_counter()
    ttft = None
    try:
        stream = await client.chat.completions.create(
            model=model, max_tokens=max_tokens, stream=True, extra_headers=headers,
            messages=[{"role": "user", "content": prompt}])
        async for ch in stream:
            if ttft is None and ch.choices and ch.choices[0].delta.content:
                ttft = time.perf_counter() - t0
        sink.append({"tier": tier, "ok": True, "ttft": ttft or 0, "lat": time.perf_counter() - t0})
    except Exception as e:  # noqa: BLE001
        sink.append({"tier": tier, "ok": False, "err": type(e).__name__, "lat": time.perf_counter() - t0})


async def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--duration", type=int, default=180)
    ap.add_argument("--high-rate", type=float, default=1.0)
    ap.add_argument("--low-concurrency", type=int, default=96)
    ap.add_argument("--no-headers", action="store_true", help="FCFS baseline")
    a = ap.parse_args()
    mode = "fcfs" if a.no_headers else "priority"
    client = AsyncOpenAI(base_url=os.environ["LLM_BASE_URL"], api_key=os.environ.get("LLM_API_KEY", "x"),
                         timeout=180, max_retries=0)
    model = os.environ.get("LLM_MODEL", "")
    hi_h = {} if a.no_headers else {HEADER: "interactive"}
    lo_h = {} if a.no_headers else {HEADER: "batch"}
    res: list[dict] = []
    stop = time.time() + a.duration

    async def low_worker():
        while time.time() < stop:
            await call(client, model, "Write a detailed 600-word analysis of quarterly sales trends.",
                       700, lo_h, res, "low")

    async def high_driver():
        tasks = []
        await asyncio.sleep(15)  # let the flood saturate first
        while time.time() < stop:
            tasks.append(asyncio.create_task(
                call(client, model, "What is 2+2? Answer briefly.", 16, hi_h, res, "high")))
            await asyncio.sleep(1 / a.high_rate)
        await asyncio.gather(*tasks)

    async def progress():
        # The run is silent otherwise for ~3.5 min (duration + the last slow batch calls): show it's alive.
        t0 = time.time()
        while time.time() < stop:
            await asyncio.sleep(15)
            done = {t: sum(1 for r in res if r["tier"] == t) for t in ("high", "low")}
            errs = sum(1 for r in res if not r["ok"])
            print(f"  {int(time.time() - t0):>4}s  done: high={done['high']} low={done['low']} errors={errs}", flush=True)
        print("  load finished; waiting for in-flight batch requests to complete (up to a few minutes)...", flush=True)

    print(f"{mode}: {a.low_concurrency} batch clients + {a.high_rate}/s interactive for {a.duration}s "
          f"(interactive starts after 15 s). Progress every 15 s; results table at the end.", flush=True)
    await asyncio.gather(progress(), high_driver(), *(low_worker() for _ in range(a.low_concurrency)))

    rows = []
    for tier in ("high", "low"):
        t = [r for r in res if r["tier"] == tier]
        ok = [r for r in t if r["ok"]]
        rows.append({"mode": mode, "tier": tier, "requests": len(t), "errors": len(t) - len(ok),
                     "ttft_p50_s": pct([r["ttft"] for r in ok], 50), "ttft_p95_s": pct([r["ttft"] for r in ok], 95),
                     "lat_p50_s": pct([r["lat"] for r in ok], 50), "lat_p95_s": pct([r["lat"] for r in ok], 95)})
    print(tabulate(rows, headers="keys"))
    OUT.mkdir(exist_ok=True)
    (OUT / f"priority-{mode}.json").write_text(json.dumps(rows, indent=2))


if __name__ == "__main__":
    asyncio.run(main())
