"""Prometheus metrics, OpenTelemetry tracing, JSON logging and the audit trail."""
from __future__ import annotations

import json
import logging
import sys
import time
from contextlib import contextmanager

from prometheus_client import Counter, Histogram

REQUESTS = Counter("pa_requests_total", "Ask requests", ["route", "outcome"])
LATENCY = Histogram("pa_request_latency_seconds", "End-to-end ask latency", ["route"],
                    buckets=(0.1, 0.25, 0.5, 1, 2, 4, 8, 16, 32, 64))
STAGE = Histogram("pa_stage_latency_seconds", "Per-stage latency", ["stage"],
                  buckets=(0.005, 0.01, 0.05, 0.1, 0.25, 0.5, 1, 2, 4, 8, 16, 32))
TOKENS = Counter("pa_llm_tokens_total", "LLM tokens", ["kind", "model"])
GUARDRAIL_BLOCKS = Counter("pa_guardrail_events_total", "Guardrail events", ["stage", "reason"])
FEEDBACK = Counter("pa_feedback_total", "User feedback events", ["rating"])
LLM_ERRORS = Counter("pa_llm_errors_total", "LLM backend failures")

_tracer = None


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        out = {"ts": self.formatTime(record, "%Y-%m-%dT%H:%M:%S%z"), "level": record.levelname,
               "logger": record.name, "msg": record.getMessage()}
        if hasattr(record, "audit"):
            out["audit"] = record.audit
        if record.exc_info:
            out["exc"] = self.formatException(record.exc_info)
        return json.dumps(out, default=str)


def setup_logging(level: str) -> None:
    h = logging.StreamHandler(sys.stdout)
    h.setFormatter(JsonFormatter())
    logging.basicConfig(level=level, handlers=[h], force=True)
    logging.getLogger("httpx").setLevel(logging.WARNING)  # per-request lines are noise; metrics cover it


def setup_tracing(app, service_name: str, endpoint: str) -> None:
    global _tracer
    from opentelemetry import trace
    if endpoint:
        from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
        from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor
        from opentelemetry.instrumentation.httpx import HTTPXClientInstrumentor
        from opentelemetry.sdk.resources import Resource
        from opentelemetry.sdk.trace import TracerProvider
        from opentelemetry.sdk.trace.export import BatchSpanProcessor

        provider = TracerProvider(resource=Resource.create({"service.name": service_name}))
        provider.add_span_processor(BatchSpanProcessor(OTLPSpanExporter(endpoint=f"{endpoint.rstrip('/')}/v1/traces")))
        trace.set_tracer_provider(provider)
        FastAPIInstrumentor.instrument_app(app, excluded_urls="healthz,readyz,metrics")
        HTTPXClientInstrumentor().instrument()  # propagates traceparent to gateway/vLLM/guardrails
    _tracer = trace.get_tracer(service_name)


@contextmanager
def stage(name: str, **attrs):
    """Time a pipeline stage as both a histogram sample and a child span."""
    from opentelemetry import trace
    tracer = _tracer or trace.get_tracer("policy-assistant")
    t0 = time.perf_counter()
    with tracer.start_as_current_span(name) as span:
        for k, v in attrs.items():
            span.set_attribute(k, v)
        try:
            yield span
        finally:
            STAGE.labels(name).observe(time.perf_counter() - t0)


def current_trace_id() -> str:
    from opentelemetry import trace
    ctx = trace.get_current_span().get_span_context()
    return format(ctx.trace_id, "032x") if ctx.is_valid else ""


_audit = logging.getLogger("audit")


def audit(*, request_id: str, actor: str, action: str, reason: str, data_accessed: list[str],
          outcome: str, **extra) -> None:
    """One record per request answering the four audit questions:
    what did it do (action), why (reason), what data (data_accessed), what happened (outcome)."""
    _audit.info("audit", extra={"audit": {
        "request_id": request_id, "trace_id": current_trace_id(), "actor": actor,
        "what": action, "why": reason, "data_accessed": data_accessed, "outcome": outcome, **extra}})
