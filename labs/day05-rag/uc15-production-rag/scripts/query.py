#!/usr/bin/env python3
"""Ask a question against the RAG index and print a cited answer.

  python query.py "How many PTO days can I carry over?"
  python query.py --store pgvector --collection policies "..."
  python query.py --retrieve-only "..."      # no LLM needed
"""
import argparse
import os
from pathlib import Path

import _path  # noqa: F401
import ragkit as rk


def build_retriever(a) -> rk.Retriever:
    if a.store == "pgvector":
        cfg = rk.RagConfig.load(a.config)
        emb = rk.get_embedder(cfg.embedding_model)
        dim = emb.embed(["probe"]).shape[1]
        store = rk.PgVectorStore(os.environ["PGVECTOR_DSN"], a.collection, dim)
        return rk.Retriever(store.all_chunks(), cfg, emb, store)
    idx = Path(a.index_dir)
    if idx.exists():
        cfg = rk.RagConfig.load(a.config or idx / "config.json")
        store = rk.MemoryStore.load(idx)
        return rk.Retriever(store.chunks, cfg, rk.get_embedder(cfg.embedding_model), store)
    return rk.Retriever.build(a.corpus, rk.RagConfig.load(a.config))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("question")
    ap.add_argument("--store", choices=["memory", "pgvector"], default="memory")
    ap.add_argument("--collection", default="policies")
    ap.add_argument("--corpus", default=str(rk.DATA_DIR / "policies"))
    ap.add_argument("--config")
    ap.add_argument("--index-dir", default=str(_path.UC_DIR / "results" / "index"))
    ap.add_argument("--top-k", type=int)
    ap.add_argument("--retrieve-only", action="store_true")
    a = ap.parse_args()

    ret = build_retriever(a)
    hits = ret.retrieve(a.question, a.top_k)
    print("Retrieved:")
    for i, (c, s) in enumerate(hits, 1):
        print(f"  [{i}] {s:.3f} {c.chunk_id}  {c.text[:90]}...")
    if not a.retrieve_only:
        print("\nAnswer:\n" + rk.answer(a.question, hits))


if __name__ == "__main__":
    main()
