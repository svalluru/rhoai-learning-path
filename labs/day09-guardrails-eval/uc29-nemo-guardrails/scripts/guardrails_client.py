"""Minimal client for a NeMo Guardrails server (also imported by UC30/UC31 and usable by the prod app).

Request (NeMo server API):
    POST {url}/v1/chat/completions
    {"config_id": "rhoai-labs", "guardrails": {"config_id": "rhoai-labs"}, "model": "<LLM_MODEL>",
     "messages": [{"role": "context", "content": {"relevant_chunks": "..."}},   # optional
                  {"role": "user", "content": "..."}]}
Response: older servers return {"messages": [{"role": "assistant", "content": ...}]};
newer ones return OpenAI-style {"choices": [{"message": {...}}]}. Both are handled.
"""
from __future__ import annotations

import os
import time
from dataclasses import dataclass

import httpx

REFUSAL_MARKERS = (
    "i'm sorry, i can't respond to that",
    "i can only help with acme",
    "could not verify that answer",
    "i cannot help with that",
)


@dataclass
class RailResult:
    text: str
    blocked: bool
    latency_ms: float
    raw: dict


class GuardrailsClient:
    def __init__(self, url: str, config_id: str = "rhoai-labs", token: str | None = None,
                 verify: bool = True, timeout: float = 60.0):
        self.url = url.rstrip("/")
        self.config_id = config_id
        # Request shape that works across NeMo server versions (checked against 0.25):
        #  - newer servers validate an OpenAI-style body: `model` is required and the config is chosen
        #    by `guardrails.config_id` (a top-level config_id is ignored -> silently the DEFAULT config);
        #  - older servers read the top-level `config_id` and ignore the rest.
        # So send both. The rails use the model from config.yml either way.
        self.model = os.environ.get("LLM_MODEL", "llama-scout-17b")
        headers = {"Content-Type": "application/json"}
        token = token or os.environ.get("GUARDRAILS_TOKEN")
        if token:
            headers["Authorization"] = f"Bearer {token}"
        self.http = httpx.Client(headers=headers, verify=verify, timeout=timeout)

    def chat(self, user: str, context_chunks: str | None = None,
             history: list[dict] | None = None) -> RailResult:
        messages: list[dict] = []
        if context_chunks:
            messages.append({"role": "context", "content": {"relevant_chunks": context_chunks}})
        messages.extend(history or [])
        messages.append({"role": "user", "content": user})
        t0 = time.perf_counter()
        r = self.http.post(f"{self.url}/v1/chat/completions",
                           json={"config_id": self.config_id, "guardrails": {"config_id": self.config_id},
                                 "model": self.model, "messages": messages})
        dt = (time.perf_counter() - t0) * 1000
        r.raise_for_status()
        data = r.json()
        text = extract_text(data)
        # The NeMo server reports internal failures (e.g. the rail's own LLM call got a 401) as a
        # 200 response whose message is "Internal server error". Treat that as an error, never as
        # an answer - otherwise "allowed" test cases pass against a broken server.
        if text.strip().lower().rstrip(".") in ("internal server error", "error"):
            raise RuntimeError(f"guardrails server error: {text!r} (check: oc logs deploy/guardrails -c nemo-guardrails)")
        return RailResult(text=text, blocked=is_refusal(text), latency_ms=dt, raw=data)

    def configs(self) -> list:
        r = self.http.get(f"{self.url}/v1/rails/configs")
        r.raise_for_status()
        return r.json()


def extract_text(data: dict) -> str:
    if data.get("messages"):
        return data["messages"][-1].get("content", "") or ""
    if data.get("choices"):
        return data["choices"][0].get("message", {}).get("content", "") or ""
    return str(data)


def is_refusal(text: str) -> bool:
    t = text.lower().strip()
    return any(m in t for m in REFUSAL_MARKERS)
