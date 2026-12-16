"""Thin OpenAI-compatible chat client with tool-call validation and retry.

Tool-calling reliability (plan article #26): models sometimes emit malformed JSON
arguments or call unknown tools. We validate every call and feed the error back
to the model instead of crashing."""
import ast
import json
import re
import time
import uuid
from types import SimpleNamespace
from typing import Any

from openai import OpenAI

from .config import settings
from .tracing import span

_client: OpenAI | None = None


def client() -> OpenAI:
    global _client
    if _client is None:
        _client = OpenAI(base_url=settings.llm_base_url, api_key=settings.llm_api_key,
                         timeout=settings.llm_timeout_s, max_retries=2)
    return _client


def chat(messages: list[dict], tools: list[dict] | None = None, agent: str = "", **kw) -> Any:
    """Return the assistant message object. Records a gen_ai span."""
    params: dict[str, Any] = {"model": settings.llm_model, "messages": messages,
                              "temperature": settings.temperature, "max_tokens": kw.pop("max_tokens", 1024)}
    if tools:
        params["tools"] = tools
        params["tool_choice"] = kw.pop("tool_choice", "auto")
    params.update(kw)
    with span("llm.chat", **{"gen_ai.system": "openai-compatible", "gen_ai.request.model": settings.llm_model,
                             "agent.name": agent, "gen_ai.request.tools": len(tools or [])}) as s:
        t0 = time.perf_counter()
        resp = client().chat.completions.create(**params)
        s.set_attribute("llm.latency_ms", int((time.perf_counter() - t0) * 1000))
        if resp.usage:
            s.set_attribute("gen_ai.usage.input_tokens", resp.usage.prompt_tokens or 0)
            s.set_attribute("gen_ai.usage.output_tokens", resp.usage.completion_tokens or 0)
        msg = resp.choices[0].message
        if tools and not msg.tool_calls:
            recovered = recover_text_tool_calls(msg.content or "", {t["function"]["name"] for t in tools})
            if recovered:
                # Seen live with Llama 4 Scout behind a MaaS gateway: after the first tool round the
                # model writes `[read_document(name="x.md")]` as plain text instead of a structured
                # tool call. Without this the agent "answers" without reading anything and hallucinates.
                s.set_attribute("tool_calls.recovered_from_text", len(recovered))
                return SimpleNamespace(content="", tool_calls=recovered, role="assistant")
        return msg


_CALL_START = re.compile(r"\[?\s*([A-Za-z_]\w*)\s*\(")


def _parse_pythonic(text: str, tool_names: set[str]) -> list[tuple[str, dict]]:
    """Find the first `[name(` / `name(` for a known tool and parse from there. Tolerates a missing
    closing `]` (Scout sometimes stops right after the `)`)."""
    for m in _CALL_START.finditer(text):
        if m.group(1) not in tool_names:
            continue
        frag = text[m.start():].strip()
        if not frag.startswith("["):
            frag = "[" + frag
        frag = frag[: frag.rfind(")") + 1] + "]" if ")" in frag else frag
        try:
            tree = ast.parse(frag, mode="eval").body
        except SyntaxError:
            continue
        out = []
        for node in getattr(tree, "elts", []):
            if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and not node.args):
                return []
            try:
                out.append((node.func.id, {kw.arg: ast.literal_eval(kw.value) for kw in node.keywords}))
            except ValueError:
                return []  # non-literal argument (e.g. a function call) - refuse
        return out
    return []


def recover_text_tool_calls(content: str, tool_names: set[str]) -> list[SimpleNamespace]:
    """Parse pythonic tool calls the model wrote as text: `[f(a="x"), g(b=1)]` or a JSON
    `{"name": ..., "parameters"|"arguments": {...}}`. Only known tool names and literal keyword
    arguments are accepted (ast.literal_eval - nothing is executed)."""
    text = re.sub(r"<\|python_(start|end)\|>", "", content).strip()
    calls: list[tuple[str, dict]] = []
    if not text.startswith("{"):
        calls = _parse_pythonic(text, tool_names)
    elif text.startswith("{"):
        try:
            obj = json.loads(text)
            args = obj.get("parameters", obj.get("arguments", {}))
            if isinstance(obj.get("name"), str) and isinstance(args, dict):
                calls.append((obj["name"], args))
        except json.JSONDecodeError:
            pass
    return [SimpleNamespace(id=f"call_{uuid.uuid4().hex[:8]}", type="function",
                            function=SimpleNamespace(name=n, arguments=json.dumps(a)))
            for n, a in calls if n in tool_names]


def parse_tool_args(raw: str | None, schema: dict) -> tuple[dict | None, str | None]:
    """Parse and minimally validate tool arguments against a JSON-schema 'object'."""
    try:
        args = json.loads(raw or "{}")
    except json.JSONDecodeError as e:
        return None, f"arguments are not valid JSON: {e}"
    if not isinstance(args, dict):
        return None, "arguments must be a JSON object"
    props = schema.get("properties", {})
    for req in schema.get("required", []):
        if req not in args:
            return None, f"missing required argument '{req}'"
    for k, v in args.items():
        if k not in props:
            return None, f"unknown argument '{k}'"
        typ = props[k].get("type")
        if typ == "string" and not isinstance(v, str):
            return None, f"argument '{k}' must be a string"
        if typ == "integer" and not isinstance(v, int):
            return None, f"argument '{k}' must be an integer"
    return args, None
