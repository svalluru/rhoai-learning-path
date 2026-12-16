#!/usr/bin/env python3
"""Async load test with an SLO verdict.

  python load_test.py --url https://<route> --concurrency 20 --duration 120 --p95-slo 8
"""
import argparse
import asyncio
import json
import os
import random
import statistics
import sys
import time
from pathlib import Path

import httpx

QUESTIONS = [
    "How many PTO days do full-time employees accrue?",
    "What is the daily meal limit when travelling?",
    "Can I work remotely from another country?",
    "How do I report a security incident?",
    "Which data is classified as confidential?",
    "What is the approval process for a new vendor?",
    "Are gifts from clients allowed?",
    "What class of airfare can I book for long flights?",
]


async def worker(client, url, deadline, lat, errors, headers):
    while time.monotonic() < deadline:
        t0 = time.perf_counter()
        try:
            r = await client.post(f"{url}/v1/ask", json={"question": random.choice(QUESTIONS)}, headers=headers)
            (lat if r.status_code == 200 else errors).append(time.perf_counter() - t0 if r.status_code == 200 else r.status_code)
        except httpx.HTTPError as e:
            errors.append(type(e).__name__)


async def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", required=True)
    ap.add_argument("--concurrency", type=int, default=10)
    ap.add_argument("--duration", type=int, default=60)
    ap.add_argument("--p95-slo", type=float, default=8.0)
    ap.add_argument("--max-error-ratio", type=float, default=0.05)
    ap.add_argument("--out", default="results/load-test.json")
    a = ap.parse_args()
    headers = {"Authorization": f"Bearer {os.environ['CLIENT_KEY']}"} if os.getenv("CLIENT_KEY") else {}
    lat, errors = [], []
    deadline = time.monotonic() + a.duration
    async with httpx.AsyncClient(verify=False, timeout=120) as c:
        await asyncio.gather(*(worker(c, a.url.rstrip("/"), deadline, lat, errors, headers) for _ in range(a.concurrency)))
    total = len(lat) + len(errors)
    q = statistics.quantiles(lat, n=100) if len(lat) > 1 else [lat[0] if lat else 0] * 99
    res = {"requests": total, "rps": round(total / a.duration, 2), "error_ratio": round(len(errors) / max(total, 1), 4),
           "p50_s": round(q[49], 3), "p95_s": round(q[94], 3), "p99_s": round(q[98], 3),
           "errors_sample": [str(e) for e in errors[:10]]}
    res["pass"] = res["p95_s"] <= a.p95_slo and res["error_ratio"] <= a.max_error_ratio
    Path(a.out).parent.mkdir(parents=True, exist_ok=True)
    Path(a.out).write_text(json.dumps(res, indent=2))
    print(json.dumps(res, indent=2))
    sys.exit(0 if res["pass"] else 1)


if __name__ == "__main__":
    asyncio.run(main())
