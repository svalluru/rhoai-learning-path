#!/usr/bin/env python3
"""Flat RAG vs agentic GraphRAG on relationship questions (data/financial/graph_qa.jsonl).

Metrics per approach: entity coverage (expected entities named in the answer), gold-recall of
figures, and LLM-judged correctness (--judge). Results split by number of hops.
"""
import argparse
import json
import statistics as st
from collections import defaultdict

import _path
import ragkit as rk
from graph_agent import GraphAgent


def coverage(answer: str, ids: list, names: dict) -> float:
    a = answer.lower()
    return sum(names[i].lower().split(" ")[0] in a or names[i].lower() in a for i in ids) / max(1, len(ids))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--qa", default=str(rk.DATA_DIR / "financial" / "graph_qa.jsonl"))
    ap.add_argument("--backend", default="memory")
    ap.add_argument("--graph", default=str(rk.DATA_DIR / "financial" / "graph_seed.json"))
    ap.add_argument("--judge", action="store_true")
    a = ap.parse_args()
    seed = json.loads((rk.DATA_DIR / "financial" / "graph_seed.json").read_text())
    names = {e["id"]: e["name"] for e in seed["entities"]}
    flat = rk.Retriever.build(rk.DATA_DIR / "financial", rk.RagConfig(top_k=4))
    agent = GraphAgent(a.backend, a.graph)
    rows = []
    for q in rk.load_qa(a.qa):
        hits = flat.retrieve(q["question"])
        fa = rk.answer(q["question"], hits)
        ga, trace = agent.ask(q["question"])
        row = {"question": q["question"], "hops": q["hops"], "flat_answer": fa, "graph_answer": ga,
               "graph_tool_calls": len(trace),
               "flat_coverage": coverage(fa, q["entities"], names), "graph_coverage": coverage(ga, q["entities"], names),
               "flat_gold_recall": rk.gold_recall(fa, q["answer"]), "graph_gold_recall": rk.gold_recall(ga, q["answer"])}
        if a.judge:
            row["flat_correct"] = rk.llm_judge(q["question"], q["answer"], fa, hits)["correct"]
            row["graph_correct"] = rk.llm_judge(q["question"], q["answer"], ga, [])["correct"]
        rows.append(row)
        print(f"[{q['hops']} hop] flat cov={row['flat_coverage']:.2f} graph cov={row['graph_coverage']:.2f}  {q['question'][:60]}")
    by_hops = defaultdict(list)
    for r in rows:
        by_hops[r["hops"]].append(r)
    metrics = [k for k in rows[0] if k.startswith(("flat_", "graph_")) and k not in ("flat_answer", "graph_answer")]
    summary = {f"hops={h}": {m: round(st.mean(r[m] for r in rs), 3) for m in metrics} for h, rs in sorted(by_hops.items())}
    summary["all"] = {m: round(st.mean(r[m] for r in rows), 3) for m in metrics}
    json.dump({"summary": summary, "rows": rows}, open(_path.RESULTS / "flat_vs_graph.json", "w"), indent=1)
    print(json.dumps(summary, indent=1))


if __name__ == "__main__":
    main()
