#!/usr/bin/env python3
"""Show tier quotas working: send long-output requests with a free and a premium key until 429.

Usage: quota_test.py --free-key sk-... --premium-key sk-...
Writes results/quota-test.json.
"""
import argparse
import json
import os
import time
from pathlib import Path

import httpx

OUT = Path(__file__).resolve().parent.parent / "results"


def run(base: str, model: str, key: str, max_requests: int) -> dict:
    tokens = 0
    for i in range(1, max_requests + 1):
        r = httpx.post(f"{base}/chat/completions", headers={"Authorization": f"Bearer {key}"},
                       json={"model": model, "max_tokens": 400,
                             "messages": [{"role": "user", "content": "Write 300 words about GPUs."}]},
                       timeout=180, verify=os.environ.get("SSL_VERIFY", "true").lower() != "false")
        if r.status_code == 429:
            return {"requests_ok": i - 1, "tokens_before_429": tokens, "hit_limit": True}
        r.raise_for_status()
        tokens += r.json()["usage"]["total_tokens"]
        time.sleep(0.2)
    return {"requests_ok": max_requests, "tokens_before_429": tokens, "hit_limit": False}


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--base-url", default=os.environ.get("LLM_BASE_URL"))
    ap.add_argument("--model", default=os.environ.get("LLM_MODEL"))
    ap.add_argument("--free-key", required=True)
    ap.add_argument("--premium-key", required=True)
    ap.add_argument("--max-requests", type=int, default=60)
    a = ap.parse_args()
    res = {"free": run(a.base_url, a.model, a.free_key, a.max_requests),
           "premium": run(a.base_url, a.model, a.premium_key, a.max_requests)}
    OUT.mkdir(exist_ok=True)
    (OUT / "quota-test.json").write_text(json.dumps(res, indent=2))
    print(json.dumps(res, indent=2))
    if not res["free"]["hit_limit"]:
        raise SystemExit("free tier never hit its quota - check the TokenRateLimitPolicy status")


if __name__ == "__main__":
    main()
