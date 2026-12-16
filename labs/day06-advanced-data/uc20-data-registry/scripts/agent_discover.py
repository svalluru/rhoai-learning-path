#!/usr/bin/env python3
"""Agent discovery: an LLM agent uses the registry API as tools to decide WHICH data to use for a
task, checking purpose, schema, maturity and classification before recommending access.

  python agent_discover.py "I'm building a customer-facing chatbot about expense rules. What data can I use?"
"""
import argparse
import json

import _path
import ragkit as rk
from registry_client import get_registry

SYSTEM = """You help engineers and agents find the right data assets. Use the tools to search the data registry
and inspect candidates. Recommend assets only if their purpose fits the task, their maturity is adequate
(production for customer-facing use; validated acceptable for internal tools; never experimental for production),
and their classification is compatible (Confidential/Restricted data must not be exposed to customers).
Answer with: recommended assets (name, why, how to access), rejected candidates (why), and gaps."""

TOOLS = [
    {"type": "function", "function": {"name": "search_data_registry", "description": "Search registered data assets.",
     "parameters": {"type": "object", "properties": {"query": {"type": "string"},
                    "type": {"type": "string", "enum": ["document-collection", "vector-store", "dataset",
                             "evaluation-dataset", "knowledge-graph", "rag-pattern"]},
                    "min_maturity": {"type": "string", "enum": ["experimental", "validated", "production"]}},
                    "required": ["query"]}}},
    {"type": "function", "function": {"name": "get_data_asset", "description": "Get full metadata (schema, location, custom properties) of one asset.",
     "parameters": {"type": "object", "properties": {"name": {"type": "string"}}, "required": ["name"]}}},
]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("task")
    ap.add_argument("--backend", choices=["local", "rest"], default="local")
    ap.add_argument("--index", default=str(_path.RESULTS / "registry.json"))
    a = ap.parse_args()
    reg = get_registry(a.backend, a.index)
    cli = rk.llm_client()
    msgs = [{"role": "system", "content": SYSTEM}, {"role": "user", "content": a.task}]
    names = {t["function"]["name"] for t in TOOLS}
    for step in range(8):
        m = cli.chat.completions.create(model=rk.llm_model(), temperature=0, max_tokens=900, messages=msgs,
                                        tools=TOOLS, tool_choice="auto").choices[0].message
        calls = [(t.id, t.function.name, t.function.arguments or "{}") for t in (m.tool_calls or [])]
        content = m.content or ""
        if not calls:
            # llama-scout-17b sometimes writes the call as text ("[search_data_registry(...)]")
            # instead of using the tool channel (live test); execute it as a real call.
            recovered = rk.recover_text_tool_calls(content, names)
            if not recovered:
                print(content)
                return
            calls = [(f"text_{step}_{i}", n, json.dumps(a)) for i, (n, a) in enumerate(recovered)]
            content = ""
        msgs.append({"role": "assistant", "content": content, "tool_calls": [
            {"id": cid, "type": "function", "function": {"name": n, "arguments": a}} for cid, n, a in calls]})
        for cid, n, raw in calls:
            args = json.loads(raw or "{}")
            try:
                res = (reg.search(args.get("query", ""), args.get("type"), args.get("min_maturity"))
                       if n == "search_data_registry" else reg.get(args["name"]))
            except Exception as e:  # noqa: BLE001 - surface tool errors to the model
                res = {"error": str(e)}
            print(f"  -> {n}({args}) : {len(res) if isinstance(res, list) else 1} result(s)")
            msgs.append({"role": "tool", "tool_call_id": cid, "content": json.dumps(res, default=str)[:6000]})
    print("step limit reached")


if __name__ == "__main__":
    main()
