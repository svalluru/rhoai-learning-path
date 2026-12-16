#!/usr/bin/env python3
"""Evaluate the compliance assistant.

Metrics:
  retrieval precision@k / recall@k / MRR   against each question's gold rule document
  answer accuracy                           gold-recall of key figures, plus LLM judge (--judge)
  citation validity                         share of answers whose cited [n] includes a gold-doc chunk
  abstention                                out-of-scope questions must be declined

  python evaluate.py --retrieval-only       # offline
  python evaluate.py --judge                # full evaluation (needs LLM_BASE_URL)
"""
import argparse
import json
import re
import statistics as st

import _path  # noqa: F401
import ragkit as rk
from assistant import Assistant

OUT_OF_SCOPE = [
    "What is the capital requirement for crypto exchanges in Arvenia?",
    "Which football club does the AFSA chair support?",
    "What are the AFSA rules on mortgage interest rate caps?",
]
DECLINE = re.compile(r"cannot find|not (?:contain|covered|in the)|don't know|do not know|no information", re.I)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--corpus", default=str(rk.DATA_DIR / "regulations"))
    ap.add_argument("--qa", default=str(rk.DATA_DIR / "regulations" / "qa.jsonl"))
    ap.add_argument("--pattern")
    ap.add_argument("--retrieval-only", action="store_true")
    ap.add_argument("--judge", action="store_true")
    ap.add_argument("--out", default=str(rk.results_dir(_path.UC_DIR) / "compliance_eval.json"))
    a = ap.parse_args()

    asst = Assistant(a.corpus, a.pattern)
    rows = []
    for item in rk.load_qa(a.qa):
        gold = item["source_doc"]
        hits = asst.retriever.retrieve(item["question"])
        row = {"question": item["question"], "gold_doc": gold,
               "precision": rk.precision_at_k(hits, gold), "recall": rk.recall_at_k(hits, gold),
               "mrr": rk.mrr(hits, gold)}
        if not a.retrieval_only:
            text, _ = asst.ask(item["question"])
            cited = {int(n) for n in re.findall(r"\[(\d+)\]", text) if 0 < int(n) <= len(hits)}
            row.update(answer=text, gold_recall=rk.gold_recall(text, item["answer"]),
                       cites_gold=float(any(hits[n - 1][0].doc_id == gold for n in cited)),
                       has_citation=float(bool(cited)))
            if a.judge:
                row.update(rk.llm_judge(item["question"], item["answer"], text, hits))
        rows.append(row)
    keys = [k for k in ("precision", "recall", "mrr", "gold_recall", "has_citation", "cites_gold", "correct",
                        "faithful") if k in rows[0]]
    summary = {k: round(st.mean(r[k] for r in rows), 4) for k in keys}
    if not a.retrieval_only:
        declines = [bool(DECLINE.search(asst.ask(q)[0])) for q in OUT_OF_SCOPE]
        summary["abstention_rate"] = round(sum(declines) / len(declines), 4)
    summary["n"] = len(rows)
    summary["pattern"] = asst.cfg.to_json()
    json.dump({"summary": summary, "rows": rows}, open(a.out, "w"), indent=1)
    print(json.dumps(summary, indent=1))


if __name__ == "__main__":
    main()
