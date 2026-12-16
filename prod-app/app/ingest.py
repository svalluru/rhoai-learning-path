"""Ingest policy markdown into pgvector. Runs as a Helm post-install/upgrade Job.

    python -m app.ingest --docs data/policies
"""
from __future__ import annotations

import argparse
import asyncio
import logging

import psycopg

from .config import get_settings
from .retrieval import Embedder, load_corpus

log = logging.getLogger("ingest")


async def main() -> None:
    s = get_settings()
    ap = argparse.ArgumentParser()
    ap.add_argument("--docs", default=s.docs_dir)
    ap.add_argument("--batch", type=int, default=32)
    args = ap.parse_args()

    chunks = load_corpus(args.docs, s.chunk_size, s.chunk_overlap)
    if not chunks:
        raise SystemExit(f"no *.md docs found in {args.docs}")
    emb = Embedder(s.embed_base_url, s.embed_api_key, s.embed_model)
    vectors: list[list[float]] = []
    for i in range(0, len(chunks), args.batch):
        vectors += await emb.embed([c.text for c in chunks[i:i + args.batch]])
    dim = len(vectors[0])
    log.info("embedded %d chunks (dim=%d)", len(chunks), dim)

    with psycopg.connect(s.pg_dsn, autocommit=True) as conn:
        conn.execute("CREATE EXTENSION IF NOT EXISTS vector")
        # Rebuild atomically so readers never see a half-loaded table.
        conn.execute(f"CREATE TABLE IF NOT EXISTS policy_chunks_new (doc text, chunk_id int, text text, embedding vector({dim}))")
        conn.execute("TRUNCATE policy_chunks_new")
        with conn.cursor() as cur:
            cur.executemany(
                "INSERT INTO policy_chunks_new VALUES (%s, %s, %s, %s::vector)",
                [(c.doc, c.chunk_id, c.text, "[" + ",".join(map(str, v)) + "]") for c, v in zip(chunks, vectors)])
        conn.execute("CREATE INDEX IF NOT EXISTS policy_chunks_new_hnsw ON policy_chunks_new USING hnsw (embedding vector_cosine_ops)")
        with conn.transaction():
            conn.execute("DROP TABLE IF EXISTS policy_chunks")
            conn.execute("ALTER TABLE policy_chunks_new RENAME TO policy_chunks")
            conn.execute("ALTER INDEX policy_chunks_new_hnsw RENAME TO policy_chunks_hnsw")
    log.info("ingest complete: %d chunks from %s", len(chunks), args.docs)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    asyncio.run(main())
