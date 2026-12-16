#!/usr/bin/env python3
"""End-to-end checks for client -> AI Gateway -> vLLM.

1. no key        -> expect 401
2. bad key       -> expect 401/403
3. valid key     -> expect 200 + completion
4. burst         -> expect some 429s once the per-user request limit is exceeded
Writes results/gateway-test.json and exits non-zero on failure.
"""
import argparse
import concurrent.futures as cf
import json
import os
import time
from pathlib import Path

import httpx

OUT = Path(__file__).resolve().parent.parent / "results"


def chat(base: str, model: str, key: str | None, prompt: str = "Say hello in five words.") -> httpx.Response:
    headers = {"Authorization": f"Bearer {key}"} if key else {}
    return httpx.post(
        f"{base}/chat/completions",
        headers=headers,
        json={"model": model, "messages": [{"role": "user", "content": prompt}], "max_tokens": 32},
        timeout=120,
        verify=os.environ.get("SSL_VERIFY", "true").lower() != "false",
    )


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--base-url", default=os.environ.get("LLM_BASE_URL"), help="https://<gateway>/<model>/v1")
    ap.add_argument("--model", default=os.environ.get("LLM_MODEL"))
    ap.add_argument("--api-key", default=os.environ.get("LLM_API_KEY"))
    ap.add_argument("--burst", type=int, default=0, help="requests for the 429 test (0 = limit+20)")
    ap.add_argument("--limit", type=int, default=int(os.environ.get("REQUESTS_PER_MINUTE", "30")))
    a = ap.parse_args()
    results: dict = {}
    failures = []

    r = chat(a.base_url, a.model, None)
    results["no_key"] = r.status_code
    if r.status_code != 401:
        failures.append(f"no key returned {r.status_code}, expected 401")

    r = chat(a.base_url, a.model, "sk-invalid")
    results["bad_key"] = r.status_code
    if r.status_code not in (401, 403):
        failures.append(f"bad key returned {r.status_code}")

    t = time.time()
    r = chat(a.base_url, a.model, a.api_key)
    results["valid_key"] = {"status": r.status_code, "latency_s": round(time.time() - t, 3)}
    if r.status_code == 200:
        results["valid_key"]["reply"] = r.json()["choices"][0]["message"]["content"]
        results["valid_key"]["usage"] = r.json().get("usage")
    else:
        failures.append(f"valid key returned {r.status_code}: {r.text[:200]}")

    n = a.burst or a.limit + 20
    with cf.ThreadPoolExecutor(max_workers=16) as ex:
        codes = list(ex.map(lambda _: chat(a.base_url, a.model, a.api_key, "hi").status_code, range(n)))
    results["burst"] = {str(c): codes.count(c) for c in sorted(set(codes))}
    if 429 not in codes:
        failures.append(f"no 429 after {n} requests (limit {a.limit}/min)")

    results["failures"] = failures
    OUT.mkdir(exist_ok=True)
    (OUT / "gateway-test.json").write_text(json.dumps(results, indent=2))
    print(json.dumps(results, indent=2))
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
