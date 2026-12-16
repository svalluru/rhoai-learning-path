"""evalkit - helpers shared by the Day 4 labs: OpenAI-compatible client, streaming latency probe,
concurrent load runner, percentiles, Prometheus/Thanos query client."""
from __future__ import annotations

import json
import os
import re
import statistics as st
import subprocess
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[3]
DATA_DIR = REPO_ROOT / "data"


# Where a script points. "remote" = the MaaS endpoint from .env (LLM_* / REMOTE_*, default);
# "local" = the model you serve on this cluster (UC4), reached from the laptop through
# `oc port-forward -n ai-models deploy/<model>-predictor 18080:8080` (LOCAL_LLM_URL overrides).
LOCAL_PF_URL = "http://localhost:18080/v1"


def target_config(target: str | None = None) -> tuple[str, str, str]:
    """(base_url, api_key, model) for target 'remote' | 'local' (default: LLM_TARGET env or remote)."""
    target = target or os.environ.get("LLM_TARGET", "remote")
    if target == "local":
        return (os.environ.get("LOCAL_LLM_URL", LOCAL_PF_URL), "none",
                os.environ.get("LOCAL_LLM_MODEL") or os.environ.get("MODEL_NAME", "granite-3-1-8b-instruct"))
    base = os.environ.get("LLM_BASE_URL")
    if not base:
        raise SystemExit("LLM_BASE_URL is not set: run `set -a; source common/env.sh; set +a` (it reads .env)")
    return base, os.environ.get("LLM_API_KEY", "none"), model_name()


def client(base_url: str | None = None, api_key: str | None = None, target: str | None = None):
    import httpx
    from openai import OpenAI
    if base_url is None:
        base_url, key, _ = target_config(target)
        api_key = api_key or key
    verify = os.environ.get("SSL_VERIFY", "true").lower() != "false"
    return OpenAI(base_url=base_url, api_key=api_key or os.environ.get("LLM_API_KEY", "none"), timeout=300,
                  http_client=httpx.Client(verify=verify, timeout=300))


def model_name(target: str | None = None) -> str:
    if (target or os.environ.get("LLM_TARGET", "remote")) == "local":
        return os.environ.get("LOCAL_LLM_MODEL") or os.environ.get("MODEL_NAME", "granite-3-1-8b-instruct")
    return os.environ.get("LLM_MODEL") or os.environ.get("MODEL_NAME", "granite-3-1-8b-instruct")


# ----------------------------------------------------------------------------- reasoning models
_THINK = re.compile(r"<think>.*?</think>", re.S)


def is_reasoning(model: str) -> bool:
    """deepseek-r1 style models think first (reasoning_content) and only then answer."""
    rm = os.environ.get("REMOTE_REASONING_MODEL", "deepseek-r1-distill-qwen-14b")
    return model == rm or "-r1" in model.lower() or "reason" in model.lower()


def max_tokens_for(model: str, wanted: int) -> int:
    """Reasoning models spend 500-3000 tokens thinking before the answer; give them room."""
    return max(wanted, int(os.environ.get("REASONING_MAX_TOKENS", "3072"))) if is_reasoning(model) else wanted


def chat_text(resp) -> str:
    """Final answer text from a chat completion: drops <think> blocks; ignores reasoning_content."""
    msg = resp.choices[0].message
    return _THINK.sub("", msg.content or "").strip()


def pct(xs: list[float], p: float) -> float:
    if not xs:
        return float("nan")
    xs = sorted(xs)
    k = (len(xs) - 1) * p / 100
    lo, hi = int(k), min(int(k) + 1, len(xs) - 1)
    return xs[lo] + (xs[hi] - xs[lo]) * (k - lo)


@dataclass
class Sample:
    ok: bool
    ttft_s: float = 0.0
    e2e_s: float = 0.0
    output_tokens: int = 0
    itl_ms: float = 0.0
    error: str = ""


def stream_once(cli, model: str, prompt: str, max_tokens: int = 128) -> Sample:
    """One streaming chat completion; measures time-to-first-token, inter-token latency, e2e."""
    t0 = time.perf_counter()
    first = None
    n = 0
    usage_tokens = None
    try:
        stream = cli.chat.completions.create(model=model, stream=True, max_tokens=max_tokens_for(model, max_tokens),
                                             temperature=0,
                                             messages=[{"role": "user", "content": prompt}],
                                             stream_options={"include_usage": True})
        for ev in stream:
            if ev.usage:
                usage_tokens = ev.usage.completion_tokens
            d = ev.choices[0].delta if ev.choices else None
            # Count reasoning tokens too: for a reasoning model "first token" is the first thought.
            if d and (d.content or getattr(d, "reasoning_content", None) or getattr(d, "reasoning", None)):
                if first is None:
                    first = time.perf_counter()
                n += 1
        end = time.perf_counter()
        toks = usage_tokens or n
        ttft = (first or end) - t0
        itl = ((end - (first or end)) / max(1, toks - 1)) * 1000
        return Sample(True, ttft, end - t0, toks, itl)
    except Exception as e:  # noqa: BLE001 - record and continue under load
        return Sample(False, e2e_s=time.perf_counter() - t0, error=str(e)[:200])


def run_load(prompts: list[str], concurrency: int, max_tokens: int = 128, cli=None, model: str | None = None) -> dict:
    cli = cli or client()
    model = model or model_name()
    t0 = time.perf_counter()
    with ThreadPoolExecutor(max_workers=concurrency) as ex:
        samples = list(ex.map(lambda p: stream_once(cli, model, p, max_tokens), prompts))
    wall = time.perf_counter() - t0
    ok = [s for s in samples if s.ok]
    return {
        "concurrency": concurrency, "requests": len(samples), "errors": len(samples) - len(ok),
        "error_rate": round((len(samples) - len(ok)) / max(1, len(samples)), 4),
        "ttft_p50_s": round(pct([s.ttft_s for s in ok], 50), 4),
        "ttft_p95_s": round(pct([s.ttft_s for s in ok], 95), 4),
        "itl_p50_ms": round(pct([s.itl_ms for s in ok], 50), 2),
        "itl_p95_ms": round(pct([s.itl_ms for s in ok], 95), 2),
        "e2e_p95_s": round(pct([s.e2e_s for s in ok], 95), 4),
        "output_tokens_per_s": round(sum(s.output_tokens for s in ok) / wall, 2),
        "requests_per_s": round(len(ok) / wall, 3),
        "wall_s": round(wall, 2),
        "sample_errors": list({s.error for s in samples if not s.ok})[:3],
    }


def write_json(path: str | Path, obj) -> None:
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    Path(path).write_text(json.dumps(obj, indent=1, default=lambda o: asdict(o)))


# ----------------------------------------------------------------------------- Prometheus
class Thanos:
    """Query the OpenShift monitoring Thanos Querier (platform + user workload metrics).
    URL: THANOS_URL or the thanos-querier route; token: THANOS_TOKEN or `oc whoami -t`.
    The user needs cluster-monitoring-view (or namespace monitoring-rules-view + tenancy port)."""

    def __init__(self, url: str | None = None, token: str | None = None):
        import httpx
        self.url = url or os.environ.get("THANOS_URL") or "https://" + _sh(
            "oc", "get", "route", "thanos-querier", "-n", "openshift-monitoring", "-o", "jsonpath={.spec.host}")
        self.token = token or os.environ.get("THANOS_TOKEN") or _sh("oc", "whoami", "-t")
        self.http = httpx.Client(verify=os.environ.get("THANOS_VERIFY_TLS", "false") == "true", timeout=60,
                                 headers={"Authorization": f"Bearer {self.token}"})

    def query(self, q: str, at: float | None = None) -> list[dict]:
        params = {"query": q}
        if at:
            params["time"] = str(at)
        r = self.http.get(f"{self.url}/api/v1/query", params=params)
        r.raise_for_status()
        return r.json()["data"]["result"]

    def scalar(self, q: str, at: float | None = None) -> float:
        res = self.query(q, at)
        return float(res[0]["value"][1]) if res else 0.0


def _sh(*cmd) -> str:
    return subprocess.check_output(cmd, text=True).strip()


def mean(xs):
    return st.mean(xs) if xs else 0.0
