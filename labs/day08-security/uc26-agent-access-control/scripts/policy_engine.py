#!/usr/bin/env python3
"""Policy-driven access control for AI agents (UC26). Default deny.

Library:
    eng = AgentPolicyEngine.from_file("policy/agent-policy.yaml")
    d = eng.check_tool("research", "read_document", {"name": "travel-policy.md"})
    d.allowed, d.reason, d.requires_approval
    eng.check_data("research", "kb:policies/travel-policy.md")
    eng.check_api("code", "POST", "https://example.com/upload")

    @eng.guard("research", "search_knowledge_base")   # raises PermissionError on deny
    def search_knowledge_base(query): ...

CLI:
    python policy_engine.py tool research read_document '{"name": "../etc/passwd"}'
    python policy_engine.py api code GET https://pypi.org/simple
    python policy_engine.py data research kb:policies/exec-salary-bands.md
"""
from __future__ import annotations

import fnmatch
import functools
import json
import os
import re
import sys
import threading
import time
from collections import defaultdict, deque
from dataclasses import asdict, dataclass
from pathlib import Path
from urllib.parse import urlparse

import yaml


@dataclass
class Decision:
    allowed: bool
    reason: str
    agent: str
    action: str
    target: str
    requires_approval: bool = False

    def __bool__(self) -> bool:
        return self.allowed


class AgentPolicyEngine:
    def __init__(self, policy: dict, audit_path: str | None = None):
        if policy.get("default", "deny") != "deny":
            raise ValueError("only default: deny policies are supported")
        self.agents: dict = policy.get("agents", {})
        # Precedence: explicit argument > AGENT_AUDIT_LOG env > policy file `audit_log`. "" disables.
        if audit_path is None:
            audit_path = os.getenv("AGENT_AUDIT_LOG", policy.get("audit_log"))
        self.audit_path = audit_path
        self._calls: dict[str, deque] = defaultdict(deque)
        self._lock = threading.Lock()

    @classmethod
    def from_file(cls, path: str, audit_path: str | None = None) -> "AgentPolicyEngine":
        # ${REMOTE_LLM_HOST} = host of the remote model endpoint (LLM_BASE_URL in the pods, VLLM_URL in .env),
        # so the policy file carries no environment-specific hostname. Unset -> a host that never matches.
        from urllib.parse import urlparse
        url = os.getenv("LLM_BASE_URL") or os.getenv("VLLM_URL") or ""
        host = urlparse(url).hostname or "remote-llm.invalid"
        return cls(yaml.safe_load(Path(path).read_text().replace("${REMOTE_LLM_HOST}", host)), audit_path)

    # ------------------------------------------------------------ helpers
    def _audit(self, d: Decision, extra: dict | None = None) -> Decision:
        if self.audit_path:
            rec = {"ts": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), **asdict(d), **(extra or {})}
            try:
                Path(self.audit_path).parent.mkdir(parents=True, exist_ok=True)
                with open(self.audit_path, "a") as f:
                    f.write(json.dumps(rec) + "\n")
            except OSError:
                pass
        return d

    def _deny(self, agent, action, target, reason, extra=None):
        return self._audit(Decision(False, reason, agent, action, target), extra)

    def _rate_ok(self, agent: str, limit: int | None) -> bool:
        if not limit:
            return True
        now = time.monotonic()
        with self._lock:
            q = self._calls[agent]
            while q and now - q[0] > 60:
                q.popleft()
            if len(q) >= limit:
                return False
            q.append(now)
            return True

    @staticmethod
    def _check_arg(name: str, value, rule: dict) -> str | None:
        if "enum" in rule and value not in rule["enum"]:
            return f"argument '{name}' value {value!r} not in allowed set"
        if isinstance(value, str):
            if "max_length" in rule and len(value) > rule["max_length"]:
                return f"argument '{name}' exceeds {rule['max_length']} chars"
            if "pattern" in rule and not re.fullmatch(rule["pattern"], value):
                return f"argument '{name}' does not match {rule['pattern']}"
            for pat in rule.get("deny_patterns", []):
                if re.search(pat, value):
                    return f"argument '{name}' matches denied pattern {pat}"
        return None

    # ------------------------------------------------------------ checks
    def check_data(self, agent: str, resource: str, _audit: bool = True) -> Decision:
        a = self.agents.get(agent)
        if a is None:
            return self._deny(agent, "data", resource, "unknown agent")
        data = a.get("data") or {}
        if any(fnmatch.fnmatch(resource, p) for p in data.get("deny", [])):
            return self._deny(agent, "data", resource, "resource matches deny rule")
        if not any(fnmatch.fnmatch(resource, p) for p in data.get("allow", [])):
            return self._deny(agent, "data", resource, "resource not in allow list")
        d = Decision(True, "allowed", agent, "data", resource)
        return self._audit(d) if _audit else d

    def check_tool(self, agent: str, tool: str, args: dict | None = None) -> Decision:
        args = args or {}
        a = self.agents.get(agent)
        if a is None:
            return self._deny(agent, "tool", tool, "unknown agent")
        rule = (a.get("tools") or {}).get(tool)
        if rule is None:
            return self._deny(agent, "tool", tool, f"tool '{tool}' not granted to agent '{agent}'")
        rule = rule or {}
        arg_rules = rule.get("args")
        if arg_rules is not None:
            for k in args:
                if k not in arg_rules:
                    return self._deny(agent, "tool", tool, f"argument '{k}' not permitted")
            for k, r in arg_rules.items():
                if k in args and r:
                    err = self._check_arg(k, args[k], r)
                    if err:
                        return self._deny(agent, "tool", tool, err, {"args": _preview(args)})
        if "data_arg" in rule and rule["data_arg"] in args:
            res = rule.get("data_prefix", "") + str(args[rule["data_arg"]])
            dd = self.check_data(agent, res, _audit=False)
            if not dd.allowed:
                return self._deny(agent, "tool", tool, f"data access denied for {res}: {dd.reason}")
        if not self._rate_ok(agent, a.get("rate_limit_per_minute")):
            return self._deny(agent, "tool", tool, f"rate limit {a['rate_limit_per_minute']}/min exceeded")
        approval = any(args.get(k) in vals for k, vals in (rule.get("requires_approval_when") or {}).items())
        return self._audit(Decision(True, "approval required" if approval else "allowed", agent, "tool", tool,
                                    requires_approval=approval), {"args": _preview(args)})

    def check_api(self, agent: str, method: str, url: str) -> Decision:
        a = self.agents.get(agent)
        if a is None:
            return self._deny(agent, "api", url, "unknown agent")
        u = urlparse(url)
        for r in a.get("apis") or []:
            if (fnmatch.fnmatch(u.hostname or "", r["host"]) and method.upper() in r.get("methods", [])
                    and any(fnmatch.fnmatch(u.path or "/", p) for p in r.get("paths", ["*"]))):
                return self._audit(Decision(True, "allowed", agent, "api", f"{method.upper()} {url}"))
        return self._deny(agent, "api", f"{method.upper()} {url}", "no matching API grant")

    def guard(self, agent: str, tool: str):
        def deco(fn):
            @functools.wraps(fn)
            def wrapper(**kwargs):
                approved = kwargs.pop("_approved", False)
                d = self.check_tool(agent, tool, kwargs)
                if not d.allowed:
                    raise PermissionError(d.reason)
                if d.requires_approval and not approved:
                    raise PermissionError("human approval required")
                return fn(**kwargs)
            return wrapper
        return deco


def _preview(args: dict) -> dict:
    return {k: (v[:120] + "...") if isinstance(v, str) and len(v) > 120 else v for k, v in args.items()}


def main(argv: list[str]) -> int:
    default_policy = Path(__file__).resolve().parent.parent / "policy" / "agent-policy.yaml"
    if len(argv) < 3 or argv[0] not in ("tool", "api", "data"):
        print(__doc__)
        return 2
    eng = AgentPolicyEngine.from_file(str(default_policy), audit_path="")
    kind = argv[0]
    if kind == "tool":
        d = eng.check_tool(argv[1], argv[2], json.loads(argv[3]) if len(argv) > 3 else {})
    elif kind == "api":
        d = eng.check_api(argv[1], argv[2], argv[3])
    else:
        d = eng.check_data(argv[1], argv[2])
    print(json.dumps(asdict(d)))
    return 0 if d.allowed else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
