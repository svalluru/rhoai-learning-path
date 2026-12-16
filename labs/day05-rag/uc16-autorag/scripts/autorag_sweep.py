#!/usr/bin/env python3
"""Local AutoRAG-style optimisation: sweep RAG hyper-parameters, score each pattern on the
labelled QA set, print a leaderboard, and write the winner as pattern.json.

This reproduces what the platform's AutoRAG (KFP + ai4rag) does, so you can see the mechanics
and run it where the Tech Preview UI is not enabled. Two stages:
  1. retrieval sweep (cheap, no LLM): chunking x size x overlap x embedding x retrieval x top_k,
     scored by recall@k and MRR on the gold source document
  2. generation stage (optional, --generate N): the top N patterns answer every question; scored by
     gold-recall of key facts and, with --judge, LLM-judged correctness and faithfulness

  python autorag_sweep.py                                  # offline, hash embedder
  python autorag_sweep.py --embeddings hash,ibm-granite/granite-embedding-125m-english,sentence-transformers/all-MiniLM-L6-v2
  python autorag_sweep.py --generate 3 --judge             # needs LLM_BASE_URL
"""
import argparse
import csv
import itertools
import json
import statistics as st
import time
from pathlib import Path

import _path  # noqa: F401
import ragkit as rk


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--corpus", default=str(rk.DATA_DIR / "policies"))
    ap.add_argument("--qa", default=str(rk.DATA_DIR / "policies" / "qa.jsonl"))
    ap.add_argument("--embeddings", default="hash", help="comma-separated embedder names")
    ap.add_argument("--strategies", default="fixed,markdown")
    ap.add_argument("--sizes", default="100,200,400")
    ap.add_argument("--overlaps", default="0,40")
    ap.add_argument("--retrievals", default="dense,bm25,hybrid")
    ap.add_argument("--top-ks", default="3,5")
    ap.add_argument("--generate", type=int, default=0, help="run generation for the top N patterns")
    ap.add_argument("--judge", action="store_true")
    ap.add_argument("--out-dir", default=str(rk.results_dir(_path.UC_DIR)))
    a = ap.parse_args()

    docs = rk.load_corpus(a.corpus)
    qa = rk.load_qa(a.qa)
    embedders = {n: rk.get_embedder(n) for n in a.embeddings.split(",")}
    rows = []
    t0 = time.time()
    for emb_name, strat, size, ov in itertools.product(embedders, a.strategies.split(","),
                                                       map(int, a.sizes.split(",")), map(int, a.overlaps.split(","))):
        if ov >= size:
            continue
        chunks = rk.chunk_documents(docs, strat, size, ov)
        emb = embedders[emb_name]
        store = rk.MemoryStore()
        store.add(chunks, emb.embed([c.text for c in chunks]))  # embed once per chunking
        for retrieval, k in itertools.product(a.retrievals.split(","), map(int, a.top_ks.split(","))):
            cfg = rk.RagConfig(chunk_strategy=strat, chunk_size=size, chunk_overlap=ov,
                               embedding_model=emb_name, retrieval=retrieval, top_k=k)
            ret = rk.Retriever(chunks, cfg, emb, store)
            hits = [ret.retrieve(q["question"]) for q in qa]
            rec = st.mean(rk.recall_at_k(h, q["source_doc"]) for h, q in zip(hits, qa))
            m = st.mean(rk.mrr(h, q["source_doc"]) for h, q in zip(hits, qa))
            ctx_words = st.mean(sum(len(c.text.split()) for c, _ in h) for h in hits)
            # Retrieval score: reward recall and rank, lightly penalise large contexts (cost/latency).
            score = 0.6 * rec + 0.4 * m - 0.00005 * ctx_words
            rows.append({**cfg.to_json(), "chunks": len(chunks), "recall": round(rec, 4), "mrr": round(m, 4),
                         "ctx_words": round(ctx_words), "retrieval_score": round(score, 4)})
    rows.sort(key=lambda r: -r["retrieval_score"])
    print(f"stage 1: {len(rows)} patterns in {time.time() - t0:.1f}s")

    if a.generate:
        for r in rows[:a.generate]:
            cfg = rk.RagConfig(**{k: r[k] for k in rk.RagConfig.__dataclass_fields__ if k in r})
            ret = rk.Retriever.build(a.corpus, cfg, embedders[cfg.embedding_model])
            gr, corr, faith = [], [], []
            for q in qa:
                hits = ret.retrieve(q["question"])
                pred = rk.answer(q["question"], hits)
                gr.append(rk.gold_recall(pred, q["answer"]))
                if a.judge:
                    j = rk.llm_judge(q["question"], q["answer"], pred, hits)
                    corr.append(j["correct"]); faith.append(j["faithful"])
            r["answer_gold_recall"] = round(st.mean(gr), 4)
            if a.judge:
                r["judge_correct"] = round(st.mean(corr), 4)
                r["judge_faithful"] = round(st.mean(faith), 4)
            r["final_score"] = round(0.3 * r["retrieval_score"] + 0.7 * (
                st.mean([r.get("judge_faithful", r["answer_gold_recall"]), r.get("judge_correct", r["answer_gold_recall"])])), 4)
        top = sorted(rows[:a.generate], key=lambda r: -r["final_score"])
        rows = top + rows[a.generate:]

    out = Path(a.out_dir)
    out.mkdir(parents=True, exist_ok=True)
    with open(out / "leaderboard.csv", "w", newline="") as f:
        fields = list(dict.fromkeys(k for r in rows for k in r))
        w = csv.DictWriter(f, fieldnames=fields)
        w.writeheader()
        w.writerows(rows)
    best = rows[0]
    pattern = {"name": "autorag-local-best", "corpus": a.corpus, "qa": a.qa,
               "config": {k: best[k] for k in rk.RagConfig.__dataclass_fields__ if k in best},
               "scores": {k: best[k] for k in best if k not in rk.RagConfig.__dataclass_fields__}}
    (out / "pattern.json").write_text(json.dumps(pattern, indent=1))

    hdr = ["chunk_strategy", "chunk_size", "chunk_overlap", "embedding_model", "retrieval", "top_k", "recall", "mrr",
           "ctx_words", "retrieval_score"] + [k for k in ("answer_gold_recall", "judge_correct", "judge_faithful",
                                                          "final_score") if k in best]
    print(" | ".join(hdr))
    for r in rows[:10]:
        print(" | ".join(str(r.get(h, "")) for h in hdr))
    print(f"\nleaderboard -> {out / 'leaderboard.csv'}\nwinner      -> {out / 'pattern.json'}")


if __name__ == "__main__":
    main()
