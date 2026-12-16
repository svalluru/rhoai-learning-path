"""Tools available to the sub-agents. Each tool = (OpenAI tool schema, python callable).

The research agent searches the policy knowledge base (data/policies/*.md),
the code agent executes short Python snippets in a constrained subprocess,
and the summarizer can check its own length budget."""
import math
import os
import re
import subprocess
import sys
import tempfile
from collections import Counter
from pathlib import Path
from typing import Callable

from .config import settings
from .tracing import span

_WORD = re.compile(r"[a-z0-9]+")


def _tokens(text: str) -> list[str]:
    return _WORD.findall(text.lower())


class KnowledgeBase:
    """Tiny BM25 index over markdown files, split into ~paragraph chunks."""

    def __init__(self, root: str):
        self.chunks: list[tuple[str, str]] = []  # (doc_name, text)
        p = Path(root)
        if p.is_dir():
            for f in sorted(p.glob("**/*.md")) + sorted(p.glob("**/*.txt")):
                text = f.read_text(errors="ignore")
                for para in re.split(r"\n\s*\n", text):
                    if len(para.strip()) > 40:
                        self.chunks.append((f.name, para.strip()))
        self.docs = sorted({d for d, _ in self.chunks})
        self._tf = [Counter(_tokens(t)) for _, t in self.chunks]
        self._len = [sum(c.values()) for c in self._tf]
        self._avg = (sum(self._len) / len(self._len)) if self._len else 1.0
        df: Counter = Counter()
        for c in self._tf:
            df.update(c.keys())
        n = max(len(self.chunks), 1)
        self._idf = {t: math.log(1 + (n - d + 0.5) / (d + 0.5)) for t, d in df.items()}

    def search(self, query: str, k: int = 4) -> list[dict]:
        q = _tokens(query)
        scores = []
        for i, tf in enumerate(self._tf):
            s = 0.0
            for t in q:
                if t in tf:
                    f = tf[t]
                    s += self._idf.get(t, 0) * f * 2.2 / (f + 1.2 * (0.25 + 0.75 * self._len[i] / self._avg))
            if s > 0:
                scores.append((s, i))
        scores.sort(reverse=True)
        return [{"doc": self.chunks[i][0], "score": round(s, 3), "text": self.chunks[i][1][:800]}
                for s, i in scores[:k]]

    def read(self, doc: str) -> str:
        parts = [t for d, t in self.chunks if d == doc]
        return "\n\n".join(parts)[:4000] if parts else f"document '{doc}' not found; available: {self.docs}"


_kb: KnowledgeBase | None = None


def kb() -> KnowledgeBase:
    global _kb
    if _kb is None:
        _kb = KnowledgeBase(settings.knowledge_dir)
    return _kb


# ---------------------------------------------------------------- tool impls
def search_knowledge_base(query: str, top_k: int = 4) -> str:
    hits = kb().search(query, k=max(1, min(top_k, 8)))
    if not hits:
        return f"no results for '{query}'. Known documents: {kb().docs}"
    return "\n---\n".join(f"[{h['doc']}] (score {h['score']})\n{h['text']}" for h in hits)


def read_document(name: str) -> str:
    return kb().read(name)


def run_python(code: str) -> str:
    """Execute Python in an isolated interpreter (-I), no inherited env, temp cwd, CPU/mem limits.
    This is defence in depth only; UC25 adds kernel/network containment around the pod."""
    env = {"PATH": "/usr/bin:/bin", "PYTHONDONTWRITEBYTECODE": "1"}

    def _limits():  # pragma: no cover - runs in child
        try:
            import resource
            resource.setrlimit(resource.RLIMIT_CPU, (settings.code_timeout_s, settings.code_timeout_s))
            resource.setrlimit(resource.RLIMIT_AS, (512 * 1024 * 1024, 512 * 1024 * 1024))
            resource.setrlimit(resource.RLIMIT_NPROC, (64, 64))
        except Exception:
            pass

    with tempfile.TemporaryDirectory() as d:
        try:
            out = subprocess.run([sys.executable, "-I", "-c", code], cwd=d, env=env, capture_output=True,
                                 text=True, timeout=settings.code_timeout_s,
                                 preexec_fn=_limits if os.name == "posix" else None)
        except subprocess.TimeoutExpired:
            return f"error: execution exceeded {settings.code_timeout_s}s"
    res = (out.stdout or "")[-3000:]
    if out.returncode != 0:
        res += f"\n[exit {out.returncode}] {(out.stderr or '')[-1500:]}"
    return res or "(no output; use print())"


def count_words(text: str) -> str:
    return str(len(text.split()))


def _fn(name: str, desc: str, props: dict, required: list[str]) -> dict:
    return {"type": "function", "function": {"name": name, "description": desc,
                                             "parameters": {"type": "object", "properties": props,
                                                            "required": required}}}


TOOLS: dict[str, tuple[dict, Callable[..., str]]] = {
    "search_knowledge_base": (_fn("search_knowledge_base", "Keyword search over internal policy documents.",
                                  {"query": {"type": "string"}, "top_k": {"type": "integer"}}, ["query"]),
                              search_knowledge_base),
    "read_document": (_fn("read_document", "Read a full policy document by file name (e.g. travel-policy.md).",
                          {"name": {"type": "string"}}, ["name"]), read_document),
    "run_python": (_fn("run_python", "Execute a short Python 3 script and return stdout. Use print().",
                       {"code": {"type": "string"}}, ["code"]), run_python),
    "count_words": (_fn("count_words", "Count words in a draft to respect a length limit.",
                        {"text": {"type": "string"}}, ["text"]), count_words),
}

AGENT_TOOLS = {
    "research": ["search_knowledge_base", "read_document"],
    "code": ["run_python"],
    "summarizer": ["count_words"],
}


# ---------------------------------------------------------------- policy hook (UC26)
_policy = None


def _policy_engine():
    global _policy
    if _policy is None and settings.agent_policy_file:
        try:
            from policy_engine import AgentPolicyEngine  # type: ignore
        except ImportError:
            root = Path(__file__).resolve().parents[3]
            sys.path.insert(0, str(root / "day08-security" / "uc26-agent-access-control" / "scripts"))
            from policy_engine import AgentPolicyEngine  # type: ignore
        _policy = AgentPolicyEngine.from_file(settings.agent_policy_file)
    return _policy


def invoke_tool(agent: str, name: str, args: dict) -> str:
    with span(f"tool.{name}", **{"agent.name": agent, "tool.name": name}) as s:
        eng = _policy_engine()
        if eng is not None:
            decision = eng.check_tool(agent, name, args)
            s.set_attribute("policy.allowed", decision.allowed)
            if not decision.allowed:
                return f"DENIED by policy: {decision.reason}"
        if name not in AGENT_TOOLS.get(agent, []):
            return f"error: tool '{name}' is not available to the {agent} agent"
        result = TOOLS[name][1](**args)
        s.set_attribute("tool.result_chars", len(result))
        return result
