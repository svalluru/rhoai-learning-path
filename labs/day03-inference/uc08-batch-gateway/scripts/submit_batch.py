#!/usr/bin/env python3
"""Submit an offline job to the Batch Gateway using the OpenAI Batch API (/v1/files + /v1/batches).

Steps: build a JSONL of chat requests from the corpus -> upload (purpose=batch) -> create batch ->
poll until terminal -> download output/error files -> write results/batch-<id>/ with a summary.

VERIFY: the 3.6 Batch Gateway is expected to be OpenAI-Batch-API compatible. Confirm the base URL, auth
header and supported completion_window in the 3.6 docs; set BATCH_GATEWAY_URL accordingly.
"""
import argparse
import json
import os
import time
from pathlib import Path

from openai import OpenAI

HERE = Path(__file__).resolve().parent.parent
PROMPT = "Summarise this document in at most 3 sentences.\n\n{doc}"


def build_jsonl(docs: list[Path], model: str, path: Path, max_tokens: int) -> None:
    with path.open("w") as f:
        for d in docs:
            f.write(json.dumps({
                "custom_id": d.stem, "method": "POST", "url": "/v1/chat/completions",
                "body": {"model": model, "max_tokens": max_tokens, "temperature": 0,
                         "messages": [{"role": "user", "content": PROMPT.format(doc=d.read_text()[:12000])}]},
            }) + "\n")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--input", default=str(HERE.parents[2] / "data" / "batch-corpus" / "docs"))
    ap.add_argument("--limit", type=int, default=500)
    ap.add_argument("--max-tokens", type=int, default=160)
    ap.add_argument("--window", default="24h")
    ap.add_argument("--poll", type=int, default=15)
    ap.add_argument("--base-url", default=os.environ.get("BATCH_GATEWAY_URL"))
    ap.add_argument("--model", default=os.environ.get("LLM_MODEL"))
    a = ap.parse_args()
    if not a.base_url:
        raise SystemExit("set BATCH_GATEWAY_URL (or --base-url) to the Batch Gateway's /v1 base URL")

    client = OpenAI(base_url=a.base_url, api_key=os.environ.get("LLM_API_KEY", "x"))
    docs = sorted(Path(a.input).glob("*.txt"))[: a.limit]
    if not docs:
        raise SystemExit(f"no docs in {a.input}; run data/batch-corpus/generate_corpus.py")
    req = HERE / "results" / "batch-input.jsonl"
    req.parent.mkdir(exist_ok=True)
    build_jsonl(docs, a.model, req, a.max_tokens)

    up = client.files.create(file=req.open("rb"), purpose="batch")
    batch = client.batches.create(input_file_id=up.id, endpoint="/v1/chat/completions",
                                  completion_window=a.window, metadata={"lab": "uc08"})
    print(f"batch {batch.id} submitted with {len(docs)} requests")
    t0 = time.time()
    while batch.status not in ("completed", "failed", "expired", "cancelled"):
        time.sleep(a.poll)
        batch = client.batches.retrieve(batch.id)
        rc = batch.request_counts
        print(f"[{time.time() - t0:6.0f}s] {batch.status} "
              f"{rc.completed if rc else '?'}/{rc.total if rc else '?'} failed={rc.failed if rc else '?'}")

    out = HERE / "results" / f"batch-{batch.id}"
    out.mkdir(parents=True, exist_ok=True)
    if batch.output_file_id:
        (out / "output.jsonl").write_bytes(client.files.content(batch.output_file_id).read())
    if batch.error_file_id:
        (out / "errors.jsonl").write_bytes(client.files.content(batch.error_file_id).read())
    summary = {"id": batch.id, "status": batch.status, "requests": len(docs),
               "counts": batch.request_counts.model_dump() if batch.request_counts else None,
               "wall_s": round(time.time() - t0, 1)}
    (out / "summary.json").write_text(json.dumps(summary, indent=2))
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
