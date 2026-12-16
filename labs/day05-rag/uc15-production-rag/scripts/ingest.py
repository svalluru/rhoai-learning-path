#!/usr/bin/env python3
"""Ingest a corpus: load -> chunk -> embed -> store (memory index on disk, or pgvector).

Examples:
  python ingest.py --corpus data/policies --store memory
  PGVECTOR_DSN=postgresql://rag:...@localhost:5432/rag python ingest.py --store pgvector --collection policies
"""
import argparse
import json
import os
import time
from pathlib import Path

import _path  # noqa: F401
import ragkit as rk


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--corpus", default=str(rk.DATA_DIR / "policies"))
    ap.add_argument("--config", help="pattern/config JSON (RagConfig fields); defaults otherwise")
    ap.add_argument("--embedding-model", help="override config embedding model")
    ap.add_argument("--store", choices=["memory", "pgvector"], default="memory")
    ap.add_argument("--collection", default="policies")
    ap.add_argument("--index-dir", default=str(_path.UC_DIR / "results" / "index"))
    a = ap.parse_args()

    cfg = rk.RagConfig.load(a.config)
    if a.embedding_model:
        cfg.embedding_model = a.embedding_model
    t0 = time.time()
    docs = rk.load_corpus(a.corpus)
    chunks = rk.chunk_documents(docs, cfg.chunk_strategy, cfg.chunk_size, cfg.chunk_overlap)
    emb = rk.get_embedder(cfg.embedding_model)
    vecs = emb.embed([c.text for c in chunks])
    if a.store == "pgvector":
        dsn = os.environ.get("PGVECTOR_DSN") or exit("PGVECTOR_DSN not set")
        store = rk.PgVectorStore(dsn, a.collection, vecs.shape[1])
        store.reset()
        store.add(chunks, vecs)
        where = f"pgvector table {store.collection}"
    else:
        store = rk.MemoryStore()
        store.add(chunks, vecs)
        store.save(a.index_dir)
        (Path(a.index_dir) / "config.json").write_text(json.dumps(cfg.to_json(), indent=1))
        where = a.index_dir
    print(f"{len(docs)} docs -> {len(chunks)} chunks, dim={vecs.shape[1]}, embedder={emb.name} "
          f"-> {where} in {time.time() - t0:.1f}s")


if __name__ == "__main__":
    main()
