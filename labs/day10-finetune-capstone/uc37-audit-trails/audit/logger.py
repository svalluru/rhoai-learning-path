"""Structured, tamper-evident audit events for AI agents.

Every event answers the four Fullsend questions:
  what          -> what the agent did (action_type, name, parameters)
  why           -> why it did it (reason, plan step, policy refs)
  data_accessed -> which data it touched (resource, classification, record count)
  outcome       -> what happened (status, summary, latency, side effects)

Events are JSON lines written to stdout (collected by OpenShift Logging -> LokiStack) and/or a file.
Each logger keeps a SHA-256 hash chain (chain.id = pod/host + pid) so deletions or edits are detectable.
OpenTelemetry trace/span ids are attached automatically when a span is active (links audit <-> UC36 traces).
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import socket
import sys
import threading
import time
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from typing import IO, Any, Iterable

SCHEMA_VERSION = "1.0"
GENESIS = "0" * 64
_REDACTIONS = [
    (re.compile(r"(?i)(bearer\s+)[A-Za-z0-9._~+/=-]{8,}"), r"\1[REDACTED]"),
    (re.compile(r"(?i)\b(password|passwd|secret|api[_-]?key|token)(\s*[:=]\s*)\S+"), r"\1\2[REDACTED]"),
    (re.compile(r"AKIA[0-9A-Z]{16}"), "[REDACTED_AWS_KEY]"),
    (re.compile(r"ghp_[A-Za-z0-9]{36}"), "[REDACTED_GH_TOKEN]"),
    (re.compile(r"\b\d{3}-\d{2}-\d{4}\b"), "[REDACTED_SSN]"),
    (re.compile(r"\b(?:\d[ -]?){13,16}\b"), "[REDACTED_PAN]"),
]
_SENSITIVE_KEYS = re.compile(r"(?i)password|secret|token|api[_-]?key|authorization")


def redact(value: Any) -> Any:
    if isinstance(value, str):
        for pat, rep in _REDACTIONS:
            value = pat.sub(rep, value)
        return value
    if isinstance(value, dict):
        return {k: ("[REDACTED]" if _SENSITIVE_KEYS.search(str(k)) else redact(v)) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [redact(v) for v in value]
    return value


def _otel_ids() -> tuple[str | None, str | None]:
    try:
        from opentelemetry import trace
        ctx = trace.get_current_span().get_span_context()
        if ctx and ctx.is_valid:
            return format(ctx.trace_id, "032x"), format(ctx.span_id, "016x")
    except Exception:  # noqa: BLE001 - OTel is optional
        pass
    return None, None


def _canonical(ev: dict) -> bytes:
    body = {k: v for k, v in ev.items() if k != "chain"}
    body["chain"] = {k: v for k, v in ev["chain"].items() if k != "hash"}
    return json.dumps(body, sort_keys=True, separators=(",", ":"), default=str).encode()


class AuditEvent:
    """Mutable builder used inside AuditLogger.action(...)."""

    def __init__(self, logger: "AuditLogger", action_type: str, name: str, reason: str, **kw):
        self.logger = logger
        self.started = time.perf_counter()
        self.data: list[dict] = []
        self.side_effects: list[str] = []
        self.status, self.summary, self.error = "success", None, None
        self.fields = dict(action_type=action_type, name=name, reason=reason, **kw)
        self.event_id = str(uuid.uuid4())

    def accessed(self, resource: str, classification: str = "internal", kind: str = "", record_count: int | None = None,
                 access: str = "read") -> "AuditEvent":
        self.data.append({"resource": resource, "kind": kind, "classification": classification,
                          "record_count": record_count, "access": access})
        return self

    def side_effect(self, description: str) -> "AuditEvent":
        self.side_effects.append(description)
        return self

    def success(self, summary: str | None = None) -> None:
        self.status, self.summary = "success", summary

    def denied(self, summary: str) -> None:
        self.status, self.summary = "denied", summary

    def blocked(self, summary: str) -> None:
        self.status, self.summary = "blocked", summary

    def fail(self, error: str) -> None:
        self.status, self.error = "error", error


class AuditLogger:
    def __init__(self, agent: str, service_account: str | None = None, model: str | None = None,
                 stream: IO[str] | None = sys.stdout, path: str | None = None):
        self.agent = agent
        self.service_account = service_account or os.environ.get("AUDIT_SERVICE_ACCOUNT")
        self.model = model
        self.stream = stream
        self.path = path or os.environ.get("AUDIT_LOG_PATH")
        self.chain_id = f"{os.environ.get('HOSTNAME', socket.gethostname())}-{os.getpid()}"
        self._seq, self._prev = 0, GENESIS
        self._lock = threading.Lock()

    def emit(self, *, action_type: str, name: str, reason: str, session_id: str, status: str = "success",
             summary: str | None = None, error: str | None = None, latency_ms: float | None = None,
             parameters: dict | None = None, input_summary: str | None = None,
             data_accessed: Iterable[dict] = (), side_effects: Iterable[str] = (), on_behalf_of: str | None = None,
             request_id: str | None = None, parent_event_id: str | None = None, plan_step: str | None = None,
             policy_refs: Iterable[str] = (), agent: str | None = None, model: str | None = None,
             event_id: str | None = None) -> dict:
        trace_id, span_id = _otel_ids()
        with self._lock:
            self._seq += 1
            ev = {
                "schema_version": SCHEMA_VERSION, "event_type": "agent.audit",
                "event_id": event_id or str(uuid.uuid4()),
                "timestamp": datetime.now(timezone.utc).isoformat(timespec="milliseconds"),
                "chain": {"id": self.chain_id, "seq": self._seq, "prev_hash": self._prev},
                "correlation": {"session_id": session_id, "request_id": request_id, "trace_id": trace_id,
                                "span_id": span_id, "parent_event_id": parent_event_id},
                "actor": {"agent": agent or self.agent, "service_account": self.service_account,
                          "on_behalf_of": on_behalf_of, "model": model or self.model},
                "what": {"action_type": action_type, "name": name, "input_summary": redact(input_summary),
                         "parameters": redact(parameters or {})},
                "why": {"reason": redact(reason), "plan_step": plan_step, "policy_refs": list(policy_refs)},
                "data_accessed": list(data_accessed),
                "outcome": {"status": status, "summary": redact(summary), "error": redact(error),
                            "latency_ms": None if latency_ms is None else round(latency_ms, 2),
                            "side_effects": list(side_effects)},
            }
            ev["chain"]["hash"] = hashlib.sha256(self._prev.encode() + _canonical(ev)).hexdigest()
            self._prev = ev["chain"]["hash"]
            line = json.dumps(ev, default=str)
            if self.stream is not None:
                self.stream.write(line + "\n")
                self.stream.flush()
            if self.path:
                with open(self.path, "a", encoding="utf-8") as f:
                    f.write(line + "\n")
        return ev

    @contextmanager
    def action(self, action_type: str, name: str, *, reason: str, session_id: str, **kw):
        """Audit a block of work; latency and exceptions are captured automatically."""
        ev = AuditEvent(self, action_type, name, reason)
        try:
            yield ev
        except Exception as e:  # noqa: BLE001
            ev.fail(f"{type(e).__name__}: {e}")
            raise
        finally:
            self.emit(action_type=action_type, name=name, reason=reason, session_id=session_id,
                      status=ev.status, summary=ev.summary, error=ev.error,
                      latency_ms=(time.perf_counter() - ev.started) * 1000, data_accessed=ev.data,
                      side_effects=ev.side_effects, event_id=ev.event_id, **kw)


def verify_chain(events: Iterable[dict]) -> dict[str, list[str]]:
    """Return {chain_id: [problems]} - empty lists mean intact chains."""
    problems: dict[str, list[str]] = {}
    by_chain: dict[str, list[dict]] = {}
    for e in events:
        by_chain.setdefault(e["chain"]["id"], []).append(e)
    for cid, evs in by_chain.items():
        evs.sort(key=lambda e: e["chain"]["seq"])
        probs, prev, expect = [], None, evs[0]["chain"]["seq"]
        for e in evs:
            c = e["chain"]
            if c["seq"] != expect:
                probs.append(f"gap: expected seq {expect}, got {c['seq']}")
            if prev is not None and c["prev_hash"] != prev:
                probs.append(f"seq {c['seq']}: prev_hash does not match previous event")
            if hashlib.sha256(c["prev_hash"].encode() + _canonical(e)).hexdigest() != c["hash"]:
                probs.append(f"seq {c['seq']}: content hash mismatch (event modified)")
            prev, expect = c["hash"], c["seq"] + 1
        problems[cid] = probs
    return problems
