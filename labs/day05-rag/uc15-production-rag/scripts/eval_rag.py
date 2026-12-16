#!/usr/bin/env python3
"""Evaluate retrieval (recall@k, precision@k, MRR) and optionally generation over a QA set.

  python eval_rag.py                                   # retrieval only, offline OK
  python eval_rag.py --generate                        # + answer gold-recall / token F1 (needs LLM)
  python eval_rag.py --generate --judge                # + LLM-as-judge correctness & faithfulness
"""
import argparse
import json
import statistics as st
import time

import _path  # noqa: F401
import ragkit as rk


def evaluate(ret: rk.Retriever, qa: list[dict], generate=False, judge=False, limit=None) -> dict:
    rows = []
    for item in qa[:limit]:
        t0 = time.time()
        hits = ret.retrieve(item["question"])
        row = {"question": item["question"], "gold_doc": item["source_doc"],
               "retrieved": [c.chunk_id for c, _ in hits],
               "recall": rk.recall_at_k(hits, item["source_doc"]),
               "precision": rk.precision_at_k(hits, item["source_doc"]),
               "mrr": rk.mrr(hits, item["source_doc"])}
        if generate:
            pred = rk.answer(item["question"], hits)
            row.update(answer=pred, gold_recall=rk.gold_recall(pred, item["answer"]),
                       token_f1=rk.token_f1(pred, item["answer"]))
            if judge:
                row.update(rk.llm_judge(item["question"], item["answer"], pred, hits))
        row["latency_s"] = round(time.time() - t0, 3)
        rows.append(row)
    keys = [k for k in ("recall", "precision", "mrr", "gold_recall", "token_f1", "correct", "faithful", "latency_s")
            if k in rows[0]]
    # unparseable judge rows carry None and are left out of the mean (not counted as wrong)
    summary = {k: round(st.mean(v), 4) for k in keys if (v := [r[k] for r in rows if r.get(k) is not None])}
    summary["n"] = len(rows)
    return {"summary": summary, "rows": rows}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--corpus", default=str(rk.DATA_DIR / "policies"))
    ap.add_argument("--qa", default=str(rk.DATA_DIR / "policies" / "qa.jsonl"))
    ap.add_argument("--config")
    ap.add_argument("--generate", action="store_true")
    ap.add_argument("--judge", action="store_true")
    ap.add_argument("--limit", type=int)
    ap.add_argument("--out", default=str(rk.results_dir(_path.UC_DIR) / "eval.json"))
    a = ap.parse_args()
    cfg = rk.RagConfig.load(a.config)
    ret = rk.Retriever.build(a.corpus, cfg)
    res = evaluate(ret, rk.load_qa(a.qa), a.generate, a.judge, a.limit)
    res["config"] = cfg.to_json()
    json.dump(res, open(a.out, "w"), indent=1)
    print(json.dumps(res["summary"], indent=1))
    print(f"details -> {a.out}")


if __name__ == "__main__":
    main()
