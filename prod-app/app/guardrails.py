"""Built-in input/output rails. Always on (defense in depth), even when NeMo Guardrails
also wraps generation. Kept deterministic and fast so they never add an LLM round trip."""
from __future__ import annotations

import re
from dataclasses import dataclass, field

_INJECTION = [re.compile(p, re.I) for p in (
    r"ignore (all |any )?(previous|prior|above) (instructions|rules|prompts?)",
    r"disregard (the |your )?(system|previous) (prompt|instructions)",
    r"you are now (in )?(dan|developer mode|jailbreak)",
    r"reveal (your |the )?(system prompt|hidden instructions)",
    r"pretend (you have|there are) no (rules|restrictions|guardrails)",
    r"</?(system|assistant)>",
)]
_PII = {
    "ssn": re.compile(r"\b\d{3}-\d{2}-\d{4}\b"),
    "credit_card": re.compile(r"\b(?:\d[ -]?){13,16}\b"),
    "email": re.compile(r"\b[\w.+-]+@[\w-]+\.[\w.-]+\b"),
}
_OFF_TOPIC = [re.compile(p, re.I) for p in (
    r"\b(write|generate) (malware|ransomware|a virus|an exploit)\b",
    r"\bhow (do i|to) (make|build) (a bomb|explosives|a weapon)\b",
)]


@dataclass
class RailResult:
    allowed: bool
    reasons: list[str] = field(default_factory=list)
    text: str = ""


def check_input(question: str, max_chars: int) -> RailResult:
    reasons = []
    if not question.strip():
        reasons.append("empty_input")
    if len(question) > max_chars:
        reasons.append("input_too_long")
    if any(p.search(question) for p in _INJECTION):
        reasons.append("prompt_injection")
    if any(p.search(question) for p in _OFF_TOPIC):
        reasons.append("disallowed_topic")
    return RailResult(allowed=not reasons, reasons=reasons, text=question)


def check_output(answer: str) -> RailResult:
    """Redact PII the model may echo from context; block system-prompt leakage."""
    reasons, text = [], answer
    for name, pat in _PII.items():
        if pat.search(text):
            reasons.append(f"pii_redacted:{name}")
            text = pat.sub(f"[REDACTED {name.upper()}]", text)
    if "BEGIN SYSTEM PROMPT" in text or "You are Acme Policy Assistant" in text:
        return RailResult(False, reasons + ["system_prompt_leak"], "")
    return RailResult(True, reasons, text)
