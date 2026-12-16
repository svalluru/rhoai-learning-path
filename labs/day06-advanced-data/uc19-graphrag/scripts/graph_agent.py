#!/usr/bin/env python3
"""Agentic GraphRAG: a tool-calling agent that reasons over the knowledge graph (and can fall back to
flat text search) to answer relationship questions.

  python graph_agent.py "Which directors are connected to companies paid by the group?"
  python graph_agent.py --backend neo4j "..."            # Neo4j instead of the in-memory graph
  python graph_agent.py --tools-demo                      # run the graph tools without an LLM
"""
import argparse
import json
import re

import _path
import ragkit as rk
from graphstore import load_graph

SYSTEM = """You are a financial-disclosure analyst. Answer questions about companies, people, ownership,
directorships and related-party payments using the tools. Strategy:
1. Resolve entity names with search_entities.
2. Explore relationships hop by hop (get_relationships, find_paths); use effective_ownership for indirect stakes.
3. Use search_text only for facts not in the graph.
Cite the source document for each fact (relations carry a 'doc' field). Be precise with figures."""

TOOLS = [
    {"type": "function", "function": {"name": "search_entities", "description": "Find companies or people by (partial) name.",
     "parameters": {"type": "object", "properties": {"query": {"type": "string"},
                    "entity_type": {"type": "string", "enum": ["Company", "Person"]}}, "required": ["query"]}}},
    {"type": "function", "function": {"name": "get_relationships", "description": "List relationships of an entity. relation is one of OWNS, DIRECTOR_OF, OFFICER_OF, PARTNER_OF, FAMILY_OF, AUDITS, PAYS, LENDS_TO. Edges point Person->Company for DIRECTOR_OF/OFFICER_OF and payer->payee for PAYS: direction 'out' = the entity is the source (a person's directorships, what a company pays), 'in' = the entity is the target (a company's directors, who pays it). Default both.",
     "parameters": {"type": "object", "properties": {"entity": {"type": "string"}, "relation": {"type": "string"},
                    "direction": {"type": "string", "enum": ["in", "out", "both"]}}, "required": ["entity"]}}},
    {"type": "function", "function": {"name": "find_paths", "description": "Find connection paths (up to max_hops) between two entities.",
     "parameters": {"type": "object", "properties": {"source": {"type": "string"}, "target": {"type": "string"},
                    "max_hops": {"type": "integer"}}, "required": ["source", "target"]}}},
    {"type": "function", "function": {"name": "effective_ownership", "description": "Effective (direct + indirect) ownership percentage of owner in company.",
     "parameters": {"type": "object", "properties": {"owner": {"type": "string"}, "company": {"type": "string"}},
                    "required": ["owner", "company"]}}},
    {"type": "function", "function": {"name": "search_text", "description": "Full-text search over the disclosure documents.",
     "parameters": {"type": "object", "properties": {"query": {"type": "string"}}, "required": ["query"]}}},
]


class GraphAgent:
    def __init__(self, backend: str, graph_path: str, max_steps: int = 14):   # 3-hop questions need ~10 calls
        self.g = load_graph(backend, graph_path)
        self.text = rk.Retriever.build(rk.DATA_DIR / "financial", rk.RagConfig(top_k=3))
        self.max_steps = max_steps
        self.tools = list(TOOLS)
        if backend == "neo4j":
            self.tools.append({"type": "function", "function": {"name": "cypher", "description":
                               "Run a READ-ONLY Cypher query. Nodes: (:Entity:Company|Person {id,name}).",
                               "parameters": {"type": "object", "properties": {"query": {"type": "string"}},
                                              "required": ["query"]}}})

    def call(self, name: str, args: dict):
        if name == "search_text":
            return [{"doc": c.doc_id, "text": c.text[:500]} for c, _ in self.text.retrieve(args["query"])]
        res = getattr(self.g, name)(**args)
        if name == "get_relationships" and not res and args.get("direction") in ("in", "out"):
            # Tool results should steer the model: an empty directional query is usually the wrong direction.
            both = self.g.get_relationships(**{**args, "direction": "both"})
            if both:
                return {"note": f"no '{args['direction']}' edges for this query; these are the edges in both "
                                f"directions - check which end the entity is on", "results": both}
        return res

    def ask(self, question: str, verbose=False) -> tuple[str, list]:
        cli, trace, nudges = rk.llm_client(), [], 0
        msgs = [{"role": "system", "content": SYSTEM}, {"role": "user", "content": question}]
        names = [t["function"]["name"] for t in self.tools]
        textual_call = re.compile(r"\b(" + "|".join(map(re.escape, names)) + r")\s*\(")
        seen: dict[str, int] = {}
        for step in range(self.max_steps):
            r = cli.chat.completions.create(model=rk.llm_model(), temperature=0, max_tokens=800,
                                            messages=msgs, tools=self.tools, tool_choice="auto")
            m = r.choices[0].message
            calls = [(t.id, t.function.name, t.function.arguments or "{}") for t in (m.tool_calls or [])]
            if not calls:
                content = (m.content or "").strip()
                # Last-mile reliability (live test): llama-scout-17b often writes the call as text,
                # e.g. "[get_relationships(entity=..., direction=\"in\")]". Execute it as a real call.
                recovered = rk.recover_text_tool_calls(content, set(names))
                if recovered:
                    calls = [(f"text_{step}_{i}", n, json.dumps(a)) for i, (n, a) in enumerate(recovered)]
                    trace.append({"tool": "<recovered-text-call>", "args": content[:120], "result_items": len(calls)})
                    content = ""
                else:
                    announced = content.endswith(":") or bool(re.search(
                        r"\b(let's|let me|next, i will|we need to)\b[^.]*$", content[-200:], re.I))
                    if (textual_call.search(content) or announced) and nudges < 2:
                        nudges += 1
                        trace.append({"tool": "<nudge>", "args": content[:120], "result_items": 0})
                        msgs += [{"role": "assistant", "content": content},
                                 {"role": "user", "content": "Continue: make the tool calls you described through the "
                                                             "tool-calling interface (not as text), and give the final "
                                                             "answer only when you have the facts."}]
                        continue
                    return content, trace
            else:
                content = m.content or ""
            msgs.append({"role": "assistant", "content": content, "tool_calls": [
                {"id": cid, "type": "function", "function": {"name": n, "arguments": a}} for cid, n, a in calls]})
            for cid, n, a in calls:
                key = f"{n}:{json.dumps(json.loads(a or '{}'), sort_keys=True)}" if a else n
                seen[key] = seen.get(key, 0) + 1
                try:
                    res = self.call(n, json.loads(a or "{}"))
                except Exception as e:  # noqa: BLE001 - surface tool errors to the model
                    res = {"error": str(e)}
                if seen[key] > 1:
                    # Live test: the model re-issued identical calls in a loop. Say so in the result.
                    res = {"note": "You already made this exact call; the result is unchanged. Use the facts you "
                                   "have: follow the edges to the other entities (e.g. subsidiaries), use cypher, "
                                   "or give the final answer.", "results": res}
                trace.append({"tool": n, "args": a, "result_items": len(res) if isinstance(res, list) else 1})
                if verbose:
                    print(f"  -> {n}({a}) = {json.dumps(res, default=str)[:200]}")
                msgs.append({"role": "tool", "tool_call_id": cid, "content": json.dumps(res, default=str)[:6000]})
        return "Stopped: step limit reached.", trace


def tools_demo(graph_path: str):
    g = load_graph("memory", graph_path)
    print(json.dumps(g.effective_ownership("Halcyon Group Holdings", "Lumen Payments"), indent=1))
    print(json.dumps(g.get_relationships("Tomas Lindqvist"), indent=1))
    for p in g.find_paths("Daniel Reyes", "Halcyon Bank Ltd", 3):
        print(" | ".join(f"{x['source']} -{x['relation']}-> {x['target']}" for x in p))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("question", nargs="?")
    ap.add_argument("--backend", choices=["memory", "neo4j"], default="memory")
    ap.add_argument("--graph", default=str(rk.DATA_DIR / "financial" / "graph_seed.json"),
                    help="graph JSON for the memory backend (seed or results/graph_extracted.json)")
    ap.add_argument("--tools-demo", action="store_true")
    a = ap.parse_args()
    if a.tools_demo:
        return tools_demo(a.graph)
    answer, trace = GraphAgent(a.backend, a.graph).ask(a.question, verbose=True)
    print(f"\n{answer}\n\n({len(trace)} tool calls)")


if __name__ == "__main__":
    main()
