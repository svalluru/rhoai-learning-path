#!/usr/bin/env python3
"""ZenML pipeline: feedback -> re-tune retrieval -> evaluate against held-out QA -> promote if better.

Steps:
  load_feedback       read feedback events (JSONL from the app or simulate_feedback.py)
  tune_retrieval      grid-search hybrid_alpha/top_k on the feedback queries and learn per-document
                      boosts from click-through (docs users click while ranked low get a boost; docs
                      shown first but rejected get a small penalty)
  evaluate_patterns   score baseline vs candidate on the HELD-OUT QA items (odd indices)
  promote             write the candidate to the promoted pattern path only if it beats the baseline
                      by at least --min-gain recall/MRR; ZenML tracks every artifact and run

  python self_improving_pipeline.py                 # runs under ZenML (local or `zenml login <server>`)
  python self_improving_pipeline.py --no-zenml      # same steps as plain functions
"""
import argparse
import itertools
import json
import statistics as st
from collections import Counter
from pathlib import Path

import _path  # noqa: F401
import ragkit as rk

UC = Path(__file__).resolve().parents[1]
DEFAULTS = {
    "corpus": str(rk.DATA_DIR / "policies"),
    "qa": str(rk.DATA_DIR / "policies" / "qa.jsonl"),
    "feedback": str(UC / "results" / "feedback.jsonl"),
    "baseline": str(UC / "current_pattern.json"),
    "promoted": str(UC / "results" / "promoted_pattern.json"),
}


def load_feedback(path: str) -> list[dict]:
    rows = [json.loads(line) for line in open(path) if line.strip()]
    if not rows:
        raise ValueError(f"no feedback in {path}")
    return rows


def _score(ret: rk.Retriever, items: list[tuple[str, str]]) -> dict:
    hits = [ret.retrieve(q) for q, _ in items]
    return {"recall": st.mean(rk.recall_at_k(h, d) for h, (_, d) in zip(hits, items)),
            "mrr": st.mean(rk.mrr(h, d) for h, (_, d) in zip(hits, items)),
            "top1": st.mean(float(h[0][0].doc_id == d) for h, (_, d) in zip(hits, items))}


def tune_retrieval(feedback: list[dict], baseline_path: str, corpus: str) -> dict:
    base = rk.RagConfig.load(baseline_path)
    # Click-through learning: boost docs users clicked that were not ranked first.
    clicked_low = Counter(f["clicked_doc"] for f in feedback if f["rating"] < 0)
    rejected_top = Counter(f["retrieved_docs"][0] for f in feedback
                           if f["rating"] < 0 and f["retrieved_docs"][0] != f["clicked_doc"])
    total = len(feedback)
    boosts = {d: round(0.5 * c / total, 4) for d, c in clicked_low.items()}
    for d, c in rejected_top.items():
        boosts[d] = round(boosts.get(d, 0.0) - 0.25 * c / total, 4)

    train = [(f["query"], f["clicked_doc"]) for f in feedback]
    docs = rk.load_corpus(corpus)
    chunks = rk.chunk_documents(docs, base.chunk_strategy, base.chunk_size, base.chunk_overlap)
    emb = rk.get_embedder(base.embedding_model)
    store = rk.MemoryStore()
    store.add(chunks, emb.embed([c.text for c in chunks]))
    best, best_score = None, -1.0
    grid = []
    for mode in sorted({base.retrieval, "hybrid"}):
        alphas = [0.2, 0.35, 0.5, 0.65, 0.8] if mode == "hybrid" else [base.hybrid_alpha]
        grid += [(mode, al, k, ub) for al, k, ub in itertools.product(alphas, sorted({base.top_k, 3, 4, 5}),
                                                                     [False, True])]
    for mode, alpha, k, use_boost in grid:
        cfg = rk.RagConfig(**{**base.to_json(), "retrieval": mode, "hybrid_alpha": alpha, "top_k": k,
                              "doc_boosts": boosts if use_boost else {}})
        s = _score(rk.Retriever(chunks, cfg, emb, store), train)
        val = 0.5 * s["top1"] + 0.3 * s["mrr"] + 0.2 * s["recall"] - 0.01 * k
        if val > best_score:
            best, best_score = cfg, val
    return {"config": best.to_json(), "train_score": round(best_score, 4), "feedback_events": total}


def evaluate_patterns(candidate: dict, baseline_path: str, corpus: str, qa_path: str) -> dict:
    holdout = [(q["question"], q["source_doc"]) for q in rk.load_qa(qa_path)[1::2]]
    out = {}
    for name, cfg in (("baseline", rk.RagConfig.load(baseline_path)),
                      ("candidate", rk.RagConfig.load(None) if not candidate else
                       rk.RagConfig(**candidate["config"]))):
        out[name] = {k: round(v, 4) for k, v in _score(rk.Retriever.build(corpus, cfg), holdout).items()}
    out["holdout_n"] = len(holdout)
    return out


def promote(candidate: dict, evaluation: dict, promoted_path: str, min_gain: float) -> dict:
    b, c = evaluation["baseline"], evaluation["candidate"]
    gain = (c["mrr"] - b["mrr"]) + (c["recall"] - b["recall"])
    decision = {"promoted": gain >= min_gain and c["recall"] >= b["recall"], "gain": round(gain, 4),
                "evaluation": evaluation}
    if decision["promoted"]:
        Path(promoted_path).parent.mkdir(parents=True, exist_ok=True)
        Path(promoted_path).write_text(json.dumps({"name": "self-improved", "config": candidate["config"],
                                                   "scores": c}, indent=1))
        decision["path"] = promoted_path
    return decision


def run_plain(a) -> dict:
    fb = load_feedback(a.feedback)
    cand = tune_retrieval(fb, a.baseline, a.corpus)
    ev = evaluate_patterns(cand, a.baseline, a.corpus, a.qa)
    return promote(cand, ev, a.promoted, a.min_gain)


def run_zenml(a):
    from zenml import pipeline, step

    s_load = step(load_feedback)
    s_tune = step(tune_retrieval)
    s_eval = step(evaluate_patterns)
    s_promote = step(promote)

    @pipeline(name="self_improving_rag", enable_cache=False)
    def self_improving_rag(feedback: str, baseline: str, corpus: str, qa: str, promoted: str, min_gain: float):
        fb = s_load(feedback)
        cand = s_tune(fb, baseline, corpus)
        ev = s_eval(cand, baseline, corpus, qa)
        s_promote(cand, ev, promoted, min_gain)

    run = self_improving_rag(a.feedback, a.baseline, a.corpus, a.qa, a.promoted, a.min_gain)
    print(f"ZenML run: {getattr(run, 'name', run)}  (zenml pipeline runs list)")


def main():
    ap = argparse.ArgumentParser()
    for k, v in DEFAULTS.items():
        ap.add_argument(f"--{k}", default=v)
    ap.add_argument("--min-gain", type=float, default=0.01)
    ap.add_argument("--no-zenml", action="store_true")
    a = ap.parse_args()
    if a.no_zenml:
        print(json.dumps(run_plain(a), indent=1))
    else:
        run_zenml(a)


if __name__ == "__main__":
    main()
