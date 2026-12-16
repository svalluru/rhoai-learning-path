"""Deterministic tool-call policy: allowlist + JSON-schema args + deny patterns + result scanning.

Usable three ways: imported by actions.py (NeMo rail), imported by an agent before executing a
tool, or from the CLI:  python tool_policy.py '{"name":"get_ticket","arguments":{"ticket_id":"INC000123"}}'
"""
from __future__ import annotations

import json
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path

import jsonschema
import yaml

POLICY_PATH = Path(__file__).with_name("tool_policy.yaml")


@dataclass
class Verdict:
    allowed: bool
    reasons: list[str] = field(default_factory=list)
    requires_approval: bool = False


class ToolPolicy:
    def __init__(self, path: Path = POLICY_PATH):
        cfg = yaml.safe_load(Path(path).read_text())
        self.tools = cfg.get("tools", {})
        self.deny_args = [re.compile(p) for p in cfg.get("deny_arg_patterns", [])]
        self.deny_results = [re.compile(p) for p in cfg.get("result_deny_patterns", [])]
        self.max_result_chars = int(cfg.get("max_result_chars", 20000))

    def check_call(self, name: str, arguments: dict | str) -> Verdict:
        if isinstance(arguments, str):
            try:
                arguments = json.loads(arguments or "{}")
            except json.JSONDecodeError:
                return Verdict(False, ["arguments are not valid JSON"])
        spec = self.tools.get(name)
        if spec is None:
            return Verdict(False, [f"tool '{name}' is not on the allowlist"])
        reasons: list[str] = []
        try:
            jsonschema.validate(arguments, spec.get("args_schema", {"type": "object"}))
        except jsonschema.ValidationError as e:
            reasons.append(f"schema: {e.message}")
        for s in _strings(arguments):
            for p in self.deny_args:
                if p.search(s):
                    reasons.append(f"deny pattern {p.pattern!r} in argument")
        return Verdict(not reasons, reasons, bool(spec.get("requires_approval")))

    def check_result(self, text: str) -> Verdict:
        reasons = []
        if len(text) > self.max_result_chars:
            reasons.append(f"result too large ({len(text)} chars)")
        for p in self.deny_results:
            if p.search(text):
                reasons.append(f"result matches {p.pattern!r}")
        return Verdict(not reasons, reasons)


def _strings(obj):
    if isinstance(obj, str):
        yield obj
    elif isinstance(obj, dict):
        for v in obj.values():
            yield from _strings(v)
    elif isinstance(obj, list):
        for v in obj:
            yield from _strings(v)


if __name__ == "__main__":
    call = json.loads(sys.argv[1])
    v = ToolPolicy().check_call(call["name"], call.get("arguments", {}))
    print(json.dumps(v.__dict__, indent=2))
    sys.exit(0 if v.allowed else 1)
