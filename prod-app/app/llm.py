"""OpenAI-compatible chat client with retries, timeouts and a circuit breaker."""
from __future__ import annotations

import asyncio
import logging
import random
import re
import time
from dataclasses import dataclass

import httpx

log = logging.getLogger(__name__)


class LLMUnavailable(Exception):
    pass


@dataclass
class Completion:
    text: str
    prompt_tokens: int
    completion_tokens: int
    model: str


_BACKEND_ERROR_TEXTS = {"internal server error", "internal error", "i'm sorry, an internal error has occurred"}
_THINK = re.compile(r"<think>.*?(</think>|$)", re.S)


def extract_text(data: dict) -> str:
    """vLLM / gateways return OpenAI `choices`; the NeMo Guardrails server may return `messages`.
    Reasoning models (e.g. DeepSeek-R1 distills) put their chain of thought in `reasoning_content`
    or inline <think> tags; only the final answer is returned, never the reasoning."""
    if data.get("choices"):
        text = (data["choices"][0].get("message") or {}).get("content") or ""
    elif data.get("messages"):
        text = data["messages"][-1].get("content") or ""
    else:
        raise ValueError("unrecognised chat completion response")
    return _THINK.sub("", text).strip()


class CircuitBreaker:
    def __init__(self, failures: int, reset_s: float):
        self.max_failures, self.reset_s = failures, reset_s
        self.failures, self.opened_at = 0, 0.0

    @property
    def open(self) -> bool:
        if self.failures < self.max_failures:
            return False
        if time.monotonic() - self.opened_at > self.reset_s:  # half-open: allow a probe
            self.failures = self.max_failures - 1
            return False
        return True

    def record(self, ok: bool) -> None:
        if ok:
            self.failures = 0
        else:
            self.failures += 1
            if self.failures >= self.max_failures:
                self.opened_at = time.monotonic()


class ChatClient:
    def __init__(self, base_url: str, api_key: str, model: str, timeout: float,
                 max_retries: int, breaker: CircuitBreaker, extra_body: dict | None = None,
                 token_file: str = "", ca_file: str = "", extra_headers: dict | None = None,
                 ready_path: str = "/models"):
        self.model, self.max_retries, self.breaker = model, max_retries, breaker
        self.extra_body = extra_body or {}
        self.api_key, self.token_file = api_key, token_file
        self.extra_headers = extra_headers or {}
        self.ready_path = ready_path
        self.client = httpx.AsyncClient(base_url=base_url.rstrip("/"), timeout=timeout,
                                        verify=ca_file or True)

    def _headers(self) -> dict:
        # Projected SA tokens rotate; re-read the file on every call (it is tiny and cached by the OS).
        if self.token_file:
            with open(self.token_file, encoding="utf-8") as f:
                return {**self.extra_headers, "Authorization": f"Bearer {f.read().strip()}"}
        return {**self.extra_headers, "Authorization": f"Bearer {self.api_key}"}

    async def chat(self, messages: list[dict], max_tokens: int, temperature: float) -> Completion:
        if self.breaker.open:
            raise LLMUnavailable("circuit open")
        body = {"model": self.model, "messages": messages, "max_tokens": max_tokens,
                "temperature": temperature, **self.extra_body}
        last: Exception | None = None
        for attempt in range(self.max_retries + 1):
            try:
                r = await self.client.post("/chat/completions", json=body, headers=self._headers())
                if r.status_code in (429, 502, 503, 504):
                    raise httpx.HTTPStatusError(f"retryable {r.status_code}", request=r.request, response=r)
                r.raise_for_status()
                data = r.json()
                usage = data.get("usage") or {}
                self.breaker.record(True)
                text = extract_text(data)
                if text.strip().lower().rstrip(".") in _BACKEND_ERROR_TEXTS:
                    # NeMo Guardrails returns internal failures as HTTP 200 with this text (seen live).
                    raise httpx.HTTPStatusError(f"backend error text: {text!r}", request=r.request,
                                                response=httpx.Response(502, request=r.request))
                return Completion(text=text,
                                  prompt_tokens=usage.get("prompt_tokens", 0),
                                  completion_tokens=usage.get("completion_tokens", 0),
                                  model=data.get("model", self.model))
            except (httpx.TransportError, httpx.HTTPStatusError) as e:
                last = e
                status = getattr(getattr(e, "response", None), "status_code", None)
                if status and status < 500 and status != 429:
                    break  # client error: don't retry
                if attempt < self.max_retries:
                    await asyncio.sleep(min(4.0, 0.5 * 2 ** attempt) + random.random() * 0.2)
        self.breaker.record(False)
        log.error("LLM call failed: %s", last)
        raise LLMUnavailable(str(last))

    async def ready(self) -> bool:
        try:
            r = await self.client.get(self.ready_path, timeout=5.0, headers=self._headers())
            return r.status_code < 500
        except httpx.HTTPError:
            return False
