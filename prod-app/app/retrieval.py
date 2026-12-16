"""Retrievers: a dependency-free BM25 index (dev / small corpora) and pgvector (production)."""
from __future__ import annotations

import logging
import math
import re
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

import httpx

log = logging.getLogger(__name__)
_TOKEN = re.compile(r"[a-z0-9]+")
_STOP = set("a an and are as at be by for from has have how i in is it its of on or that the this to was what when where which who will with you your do does can my we our".split())


@dataclass
class Chunk:
    doc: str
    chunk_id: int
    text: str
    score: float = 0.0


def tokenize(text: str) -> list[str]:
    return [t for t in _TOKEN.findall(text.lower()) if t not in _STOP]


def chunk_text(text: str, size: int, overlap: int) -> list[str]:
    """Split on paragraphs, then pack paragraphs into ~size-char chunks with overlap."""
    paras = [p.strip() for p in re.split(r"\n\s*\n", text) if p.strip()]
    chunks, cur = [], ""
    for p in paras:
        if cur and len(cur) + len(p) + 2 > size:
            chunks.append(cur)
            cur = cur[-overlap:] if overlap else ""
        cur = f"{cur}\n\n{p}" if cur else p
        while len(cur) > size * 1.5:  # very long paragraph
            chunks.append(cur[:size])
            cur = cur[size - overlap:]
    if cur:
        chunks.append(cur)
    return chunks


def load_corpus(docs_dir: str, size: int, overlap: int) -> list[Chunk]:
    out: list[Chunk] = []
    for path in sorted(Path(docs_dir).glob("*.md")):
        for i, c in enumerate(chunk_text(path.read_text(encoding="utf-8"), size, overlap)):
            out.append(Chunk(doc=path.name, chunk_id=i, text=c))
    return out


class Retriever(Protocol):
    async def search(self, query: str, k: int) -> list[Chunk]: ...
    async def ready(self) -> bool: ...


class BM25Retriever:
    def __init__(self, chunks: list[Chunk], k1: float = 1.5, b: float = 0.75):
        self.chunks = chunks
        self.k1, self.b = k1, b
        self.tfs = [Counter(tokenize(c.text)) for c in chunks]
        self.lens = [sum(tf.values()) for tf in self.tfs]
        self.avg = (sum(self.lens) / len(self.lens)) if self.lens else 0.0
        df: Counter[str] = Counter()
        for tf in self.tfs:
            df.update(tf.keys())
        n = len(chunks)
        self.idf = {t: math.log(1 + (n - d + 0.5) / (d + 0.5)) for t, d in df.items()}
        log.info("BM25 index built: %d chunks", n)

    async def search(self, query: str, k: int) -> list[Chunk]:
        q = tokenize(query)
        scored = []
        for i, tf in enumerate(self.tfs):
            s = 0.0
            for t in q:
                if t in tf:
                    f = tf[t]
                    s += self.idf[t] * f * (self.k1 + 1) / (f + self.k1 * (1 - self.b + self.b * self.lens[i] / self.avg))
            if s > 0:
                scored.append((s, i))
        scored.sort(reverse=True)
        return [Chunk(**{**self.chunks[i].__dict__, "score": s}) for s, i in scored[:k]]

    async def ready(self) -> bool:
        return bool(self.chunks)


class Embedder:
    def __init__(self, base_url: str, api_key: str, model: str, timeout: float = 30.0):
        self.model = model
        self.client = httpx.AsyncClient(base_url=base_url, timeout=timeout,
                                        headers={"Authorization": f"Bearer {api_key}"})

    async def embed(self, texts: list[str]) -> list[list[float]]:
        r = await self.client.post("/embeddings", json={"model": self.model, "input": texts})
        r.raise_for_status()
        return [d["embedding"] for d in sorted(r.json()["data"], key=lambda d: d["index"])]


class PgVectorRetriever:
    """Expects table `policy_chunks(doc text, chunk_id int, text text, embedding vector)`; see app/ingest.py."""

    def __init__(self, dsn: str, embedder: Embedder):
        from psycopg_pool import AsyncConnectionPool

        self.embedder = embedder
        self.pool = AsyncConnectionPool(dsn, min_size=1, max_size=10, open=False)

    async def open(self) -> None:
        await self.pool.open()

    async def search(self, query: str, k: int) -> list[Chunk]:
        [vec] = await self.embedder.embed([query])
        literal = "[" + ",".join(f"{x:.6f}" for x in vec) + "]"
        from psycopg import errors as pg_errors
        try:
            async with self.pool.connection() as conn:
                rows = await (await conn.execute(
                    "SELECT doc, chunk_id, text, 1 - (embedding <=> %s::vector) AS score "
                    "FROM policy_chunks ORDER BY embedding <=> %s::vector LIMIT %s",
                    (literal, literal, k))).fetchall()
        except pg_errors.UndefinedTable:
            # Ingest (Helm post-install hook) has not run yet: answer "not found" instead of failing.
            log.warning("policy_chunks does not exist yet (ingest pending)")
            return []
        return [Chunk(doc=r[0], chunk_id=r[1], text=r[2], score=float(r[3])) for r in rows]

    async def ready(self) -> bool:
        # Database reachable is enough for readiness: the ingest Job is a Helm post-install hook and
        # only runs after the Deployment is Ready, so requiring the table here would deadlock --wait.
        try:
            async with self.pool.connection(timeout=3) as conn:
                await conn.execute("SELECT 1")
            return True
        except Exception as e:  # noqa: BLE001
            log.warning("pgvector not ready: %s", e)
            return False
