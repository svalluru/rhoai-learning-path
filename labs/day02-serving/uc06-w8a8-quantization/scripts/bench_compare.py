#!/usr/bin/env python3
"""Compare two (or more) OpenAI-compatible endpoints on latency, throughput and answer quality.

Per endpoint, using identical prompts:
  * TTFT (time to first token) and end-to-end latency, p50/p95, from streaming responses
  * output tokens/sec per request, and aggregate tokens/sec at --concurrency
  * exact-match accuracy on prompts that have an expected answer
  * optional GPU memory in use (DCGM_FI_DEV_FB_USED) via Thanos if --thanos-url and --pod-regex given

Endpoints are given as name=base_url[,model] , e.g.
  --endpoint fp16=http://localhost:8001/v1,granite-3-1-8b-instruct --endpoint w8a8=http://localhost:8002/v1,granite-3-1-8b-instruct-w8a8
Writes results/compare-<ts>.json and .md (side-by-side outputs for manual quality review).
"""
import argparse
import asyncio
import json
import os
import statistics
import time
from datetime import datetime
from pathlib import Path

import httpx
from openai import AsyncOpenAI
from tabulate import tabulate

HERE = Path(__file__).resolve().parent.parent
DEFAULT_PROMPTS = HERE / "data" / "quality_prompts.jsonl"


def pct(xs: list[float], p: float) -> float:
    if not xs:
        return float("nan")
    xs = sorted(xs)
    k = min(len(xs) - 1, max(0, round(p / 100 * (len(xs) - 1))))
    return xs[k]


async def one(client: AsyncOpenAI, model: str, prompt: str, max_tokens: int) -> dict:
    t0 = time.perf_counter()
    ttft = None
    text = []
    usage = None
    stream = await client.chat.completions.create(
        model=model, messages=[{"role": "user", "content": prompt}], max_tokens=max_tokens,
        temperature=0, stream=True, stream_options={"include_usage": True})
    async for chunk in stream:
        if chunk.usage:
            usage = chunk.usage
        if chunk.choices and chunk.choices[0].delta.content:
            if ttft is None:
                ttft = time.perf_counter() - t0
            text.append(chunk.choices[0].delta.content)
    total = time.perf_counter() - t0
    out_tokens = usage.completion_tokens if usage else max(1, len("".join(text)) // 4)
    gen_time = max(1e-6, total - (ttft or 0))
    return {"ttft": ttft or total, "latency": total, "out_tokens": out_tokens,
            "tps": out_tokens / gen_time, "text": "".join(text)}


async def bench(name: str, base: str, model: str, prompts: list[dict], conc: int, repeats: int,
                max_tokens: int, api_key: str) -> dict:
    client = AsyncOpenAI(base_url=base, api_key=api_key, timeout=300,
                         http_client=httpx.AsyncClient(verify=os.environ.get("SSL_VERIFY", "true") != "false"))
    sem = asyncio.Semaphore(conc)
    work = [p for _ in range(repeats) for p in prompts]

    async def guarded(p: dict) -> dict:
        async with sem:
            r = await one(client, model, p["prompt"], max_tokens)
            return r | {"id": p["id"], "expect": p.get("expect", "")}

    # warm-up
    await one(client, model, "hello", 8)
    t0 = time.perf_counter()
    res = await asyncio.gather(*(guarded(p) for p in work))
    wall = time.perf_counter() - t0
    scored = [r for r in res if r["expect"]]
    correct = sum(1 for r in scored if r["expect"].lower() in r["text"].strip().lower()[: len(r["expect"]) + 20])
    return {
        "endpoint": name, "model": model, "requests": len(res),
        "ttft_p50_ms": round(pct([r["ttft"] for r in res], 50) * 1000, 1),
        "ttft_p95_ms": round(pct([r["ttft"] for r in res], 95) * 1000, 1),
        "latency_p50_s": round(pct([r["latency"] for r in res], 50), 2),
        "latency_p95_s": round(pct([r["latency"] for r in res], 95), 2),
        "tps_per_req_mean": round(statistics.mean(r["tps"] for r in res), 1),
        "tps_aggregate": round(sum(r["out_tokens"] for r in res) / wall, 1),
        "accuracy": round(correct / len(scored), 3) if scored else None,
        "outputs": {r["id"]: r["text"] for r in res[: len(prompts)]},
    }


def gpu_mem(thanos: str, pod_regex: str) -> float | None:
    import subprocess
    token = subprocess.run(["oc", "whoami", "-t"], capture_output=True, text=True).stdout.strip()
    q = f'max(DCGM_FI_DEV_FB_USED{{exported_pod=~"{pod_regex}"}})'
    r = httpx.get(f"{thanos}/api/v1/query", params={"query": q},
                  headers={"Authorization": f"Bearer {token}"}, verify=False, timeout=30)
    data = r.json()["data"]["result"]
    return float(data[0]["value"][1]) if data else None


async def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--endpoint", action="append", required=True, help="name=base_url[,model]")
    ap.add_argument("--prompts", default=str(DEFAULT_PROMPTS))
    ap.add_argument("--concurrency", type=int, default=8)
    ap.add_argument("--repeats", type=int, default=3)
    ap.add_argument("--max-tokens", type=int, default=256)
    ap.add_argument("--thanos-url", default=os.environ.get("THANOS_URL"))
    ap.add_argument("--pod-regex", action="append", default=[],
                    help="per endpoint, same order: regex of the predictor pod for GPU memory lookup")
    ap.add_argument("--tag", default="compare")
    ap.add_argument("--out-dir", default=str(HERE / "results"))
    a = ap.parse_args()
    prompts = [json.loads(line) for line in Path(a.prompts).read_text().splitlines() if line.strip()]
    api_key = os.environ.get("LLM_API_KEY", "not-needed")

    results = []
    for i, spec in enumerate(a.endpoint):
        name, rest = spec.split("=", 1)
        base, _, model = rest.partition(",")
        model = model or os.environ.get("LLM_MODEL", "")
        print(f"benchmarking {name} ({model}) ...")
        r = await bench(name, base, model, prompts, a.concurrency, a.repeats, a.max_tokens, api_key)
        if a.thanos_url and i < len(a.pod_regex):
            r["gpu_mem_mib"] = gpu_mem(a.thanos_url, a.pod_regex[i])
        results.append(r)

    cols = [k for k in results[0] if k != "outputs"]
    print(tabulate([[r.get(c) for c in cols] for r in results], headers=cols))

    out = Path(a.out_dir)
    out.mkdir(parents=True, exist_ok=True)
    ts = f"{datetime.now():%Y%m%d-%H%M%S}"
    (out / f"{a.tag}-{ts}.json").write_text(json.dumps(results, indent=2))
    md = [f"# {a.tag} {ts}", "", tabulate([[r.get(c) for c in cols] for r in results], headers=cols,
                                          tablefmt="github"), ""]
    for p in prompts:
        md += [f"## {p['id']}", f"> {p['prompt']}", ""]
        for r in results:
            md += [f"**{r['endpoint']}**:", "", r["outputs"].get(p["id"], "").strip(), ""]
    (out / f"{a.tag}-{ts}.md").write_text("\n".join(md))
    print(f"wrote {out}/{a.tag}-{ts}.json and .md")


if __name__ == "__main__":
    asyncio.run(main())
