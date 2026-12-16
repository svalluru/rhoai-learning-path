"""Minimal OpenAI-compatible stub for local dev and CI (no GPU).

    uvicorn stub_llm.server:app --port 8001

Chat: answers with the first sentence of context passage [1] plus a citation.
Embeddings: deterministic hashed bag-of-words vectors (dim 256).
Set STUB_FAIL_RATE=0.3 to inject 503s for resilience testing.
"""
import hashlib
import math
import os
import random
import re
import time

from fastapi import FastAPI, HTTPException, Request

app = FastAPI()
FAIL = float(os.getenv("STUB_FAIL_RATE", "0"))


@app.get("/v1/models")
async def models():
    return {"object": "list", "data": [{"id": "stub", "object": "model"}]}


@app.post("/v1/chat/completions")
async def chat(req: Request):
    if random.random() < FAIL:
        raise HTTPException(503, "injected failure")
    body = await req.json()
    user = body["messages"][-1]["content"]
    m = re.search(r"\[1\] \(source: ([^)]+)\)\n(.+?)(?:\n\n\[2\]|\n\nQuestion:)", user, re.S)
    if m:
        first = re.split(r"(?<=[.!?])\s", m.group(2).strip().replace("\n", " "))[0]
        text = f"According to {m.group(1)}: {first} [1]"
    else:
        text = "I could not find that in the Acme policies."
    pt, ct = len(user.split()), len(text.split())
    return {"id": f"stub-{time.time_ns()}", "object": "chat.completion", "model": body.get("model", "stub"),
            "choices": [{"index": 0, "message": {"role": "assistant", "content": text}, "finish_reason": "stop"}],
            "usage": {"prompt_tokens": pt, "completion_tokens": ct, "total_tokens": pt + ct}}


def _vec(text: str, dim: int = 256) -> list[float]:
    v = [0.0] * dim
    for tok in re.findall(r"[a-z0-9]+", text.lower()):
        v[int(hashlib.md5(tok.encode()).hexdigest(), 16) % dim] += 1.0
    n = math.sqrt(sum(x * x for x in v)) or 1.0
    return [x / n for x in v]


@app.post("/v1/embeddings")
async def embeddings(req: Request):
    body = await req.json()
    inp = body["input"] if isinstance(body["input"], list) else [body["input"]]
    return {"object": "list", "model": body.get("model", "stub"),
            "data": [{"object": "embedding", "index": i, "embedding": _vec(t)} for i, t in enumerate(inp)]}
