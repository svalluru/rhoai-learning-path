#!/usr/bin/env python3
"""Batch summarisation over a directory of text files against an OpenAI-compatible endpoint.

Batch parameters:
  --concurrency  max in-flight requests (keep <= sum of vLLM --max-num-seqs across replicas)
  --timeout      per-request timeout in seconds
  --retries      attempts per document with exponential backoff + jitter (on timeouts, 429, 5xx)
Resumable: documents already present in results.jsonl are skipped.
Outputs <output>/results.jsonl (one line per doc) and <output>/summary.json (throughput, latency, errors).
"""
import argparse
import asyncio
import json
import os
import statistics
import time
from pathlib import Path

from openai import APIConnectionError, APIStatusError, APITimeoutError, AsyncOpenAI, RateLimitError
from tenacity import AsyncRetrying, retry_if_exception, stop_after_attempt, wait_random_exponential

PROMPT = ("Summarise the following document in at most 3 sentences, then give a one-word category "
          "(incident, change, ticket, meeting) on a final line as 'Category: <word>'.\n\n{doc}")


def retryable(e: BaseException) -> bool:
    if isinstance(e, (APITimeoutError, APIConnectionError, RateLimitError)):
        return True
    return isinstance(e, APIStatusError) and e.status_code >= 500


async def process(client, model, path: Path, args, sem, out_f, stats) -> None:
    async with sem:
        t0 = time.perf_counter()
        attempts = 0
        rec = {"doc": path.name}
        try:
            async for attempt in AsyncRetrying(stop=stop_after_attempt(args.retries),
                                               wait=wait_random_exponential(multiplier=1, max=30),
                                               retry=retry_if_exception(retryable), reraise=True):
                with attempt:
                    attempts += 1
                    r = await client.chat.completions.create(
                        model=model, max_tokens=args.max_tokens, temperature=0,
                        messages=[{"role": "user", "content": PROMPT.format(doc=path.read_text()[:12000])}],
                        extra_headers=args.headers)
            rec |= {"ok": True, "summary": r.choices[0].message.content,
                    "prompt_tokens": r.usage.prompt_tokens, "completion_tokens": r.usage.completion_tokens}
        except Exception as e:  # noqa: BLE001 - record and continue the batch
            rec |= {"ok": False, "error": f"{type(e).__name__}: {str(e)[:200]}"}
        rec |= {"latency_s": round(time.perf_counter() - t0, 3), "attempts": attempts}
        stats.append(rec)
        out_f.write(json.dumps(rec) + "\n")
        out_f.flush()
        if len(stats) % 25 == 0:
            print(f"{len(stats)} done ({sum(1 for s in stats if not s['ok'])} errors)", flush=True)


async def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--input", required=True)
    ap.add_argument("--output", required=True)
    ap.add_argument("--concurrency", type=int, default=32)
    ap.add_argument("--timeout", type=float, default=120)
    ap.add_argument("--retries", type=int, default=4)
    ap.add_argument("--max-tokens", type=int, default=160)
    ap.add_argument("--limit", type=int, default=0, help="process only the first N docs")
    ap.add_argument("--header", action="append", default=[], help="extra header k=v (e.g. priority objective)")
    args = ap.parse_args()
    args.headers = dict(h.split("=", 1) for h in args.header)

    out = Path(args.output)
    out.mkdir(parents=True, exist_ok=True)
    res_path = out / "results.jsonl"
    done = set()
    if res_path.exists():
        done = {json.loads(line)["doc"] for line in res_path.read_text().splitlines()
                if line.strip() and json.loads(line).get("ok")}
    docs = sorted(Path(args.input).glob("*.txt"))
    if args.limit:
        docs = docs[: args.limit]
    todo = [d for d in docs if d.name not in done]
    print(f"{len(docs)} docs, {len(done)} already done, {len(todo)} to process, concurrency={args.concurrency}")

    client = AsyncOpenAI(base_url=os.environ["LLM_BASE_URL"], api_key=os.environ.get("LLM_API_KEY", "x"),
                         timeout=args.timeout, max_retries=0)
    model = os.environ.get("LLM_MODEL", "")
    sem = asyncio.Semaphore(args.concurrency)
    stats: list[dict] = []
    t0 = time.perf_counter()
    with res_path.open("a") as f:
        await asyncio.gather(*(process(client, model, d, args, sem, f, stats) for d in todo))
    wall = time.perf_counter() - t0

    oks = [s for s in stats if s["ok"]]
    lat = sorted(s["latency_s"] for s in oks) or [0]
    summary = {
        "docs": len(todo), "ok": len(oks), "errors": len(stats) - len(oks),
        "retried_docs": sum(1 for s in stats if s["attempts"] > 1),
        "wall_s": round(wall, 1), "docs_per_min": round(len(oks) / wall * 60, 1) if wall else 0,
        "completion_tokens_per_s": round(sum(s["completion_tokens"] for s in oks) / wall, 1) if wall else 0,
        "latency_p50_s": lat[len(lat) // 2], "latency_p95_s": lat[int(len(lat) * 0.95) - 1 if len(lat) > 1 else 0],
        "latency_mean_s": round(statistics.mean(lat), 3),
        "concurrency": args.concurrency, "timeout_s": args.timeout, "retries": args.retries,
    }
    (out / "summary.json").write_text(json.dumps(summary, indent=2))
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    asyncio.run(main())
