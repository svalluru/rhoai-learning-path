#!/usr/bin/env python3
"""Simulate user feedback on the deployed retriever, to bootstrap the self-improving loop.

For each training question (and paraphrased variants) we run the CURRENT retriever and record what
a user would do: thumbs-up when the top source is right; otherwise thumbs-down plus a click on the
correct source (the 'clicked_doc' signal a UI would log). In production this file comes from the
app's feedback endpoint (the prod-app logs the same schema).

Split: even-indexed QA items feed feedback (train); odd-indexed items stay held out for evaluation.

Record schema: {ts, query, retrieved_docs[], clicked_doc, rating (+1/-1), pattern}
"""
import argparse
import json
import os
import random
import time

import _path  # noqa: F401
import ragkit as rk

TEMPLATES = ["{q}", "quick question: {q}", "{q} Please answer briefly.", "Per company policy, {q_lower}",
             "can you tell me {q_lower}"]


def paraphrases(q: str, n: int, use_llm: bool) -> list[str]:
    if use_llm and os.environ.get("LLM_BASE_URL"):
        text = rk.chat(rk.llm_client(), rk.llm_model(), temperature=0.7, max_tokens=300,
                       messages=[{"role": "user", "content": f"Write {n} different paraphrases of this question, "
                                                             f"one per line, no numbering:\n{q}"}])
        lines = [x.strip("-• ").strip() for x in text.splitlines() if x.strip()]
        return [q] + lines[:n]
    rng = random.Random(q)
    return [t.format(q=q, q_lower=q[0].lower() + q[1:]) for t in rng.sample(TEMPLATES, k=min(n + 1, len(TEMPLATES)))]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--corpus", default=str(rk.DATA_DIR / "policies"))
    ap.add_argument("--qa", default=str(rk.DATA_DIR / "policies" / "qa.jsonl"))
    ap.add_argument("--pattern", help="current production pattern.json")
    ap.add_argument("--variants", type=int, default=3)
    ap.add_argument("--llm-paraphrase", action="store_true")
    ap.add_argument("--out", default=str(rk.results_dir(_path.UC_DIR) / "feedback.jsonl"))
    a = ap.parse_args()

    cfg = rk.RagConfig.load(a.pattern)
    ret = rk.Retriever.build(a.corpus, cfg)
    train = rk.load_qa(a.qa)[0::2]
    n_up = n = 0
    with open(a.out, "w") as f:
        for item in train:
            for q in paraphrases(item["question"], a.variants, a.llm_paraphrase):
                hits = ret.retrieve(q)
                docs = [c.doc_id for c, _ in hits]
                up = docs[0] == item["source_doc"]
                f.write(json.dumps({"ts": time.time(), "query": q, "retrieved_docs": docs,
                                    "clicked_doc": item["source_doc"], "rating": 1 if up else -1,
                                    "pattern": cfg.to_json()}) + "\n")
                n += 1
                n_up += up
    print(f"{n} feedback events ({n_up} thumbs-up, {n - n_up} thumbs-down) -> {a.out}")


if __name__ == "__main__":
    main()
