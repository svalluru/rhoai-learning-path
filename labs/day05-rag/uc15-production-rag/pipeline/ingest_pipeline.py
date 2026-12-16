#!/usr/bin/env python3
"""Kubeflow Pipelines v2 ingestion pipeline: git -> (docling for PDFs) -> chunk -> embed -> pgvector.

Compile:  python pipeline/ingest_pipeline.py            # writes pipeline/ingest_pipeline.yaml
Submit:   python scripts/submit_pipeline.py              # uploads + runs on the DSPA

Each component is self-contained (KFP serialises the function source), so nothing here imports ragkit.
The pgvector DSN comes from the `pgvector` Secret via kfp-kubernetes.
"""
from pathlib import Path

from kfp import compiler, dsl, kubernetes

BASE_IMAGE = "registry.access.redhat.com/ubi9/python-311:latest"


@dsl.component(base_image=BASE_IMAGE)
def fetch_corpus(git_url: str, git_ref: str, subdir: str, corpus: dsl.Output[dsl.Artifact]):
    import shutil, subprocess, tempfile, os
    tmp = tempfile.mkdtemp()
    subprocess.run(["git", "clone", "--depth", "1", "--branch", git_ref, git_url, tmp], check=True)
    src = os.path.join(tmp, subdir)
    shutil.copytree(src, corpus.path)
    files = [f for f in os.listdir(corpus.path) if f.lower().endswith((".md", ".txt", ".pdf"))]
    corpus.metadata["files"] = len(files)
    print(f"fetched {len(files)} files from {git_url}@{git_ref}/{subdir}")


@dsl.component(base_image=BASE_IMAGE, packages_to_install=["docling==2.*"])
def convert_pdfs(corpus: dsl.Input[dsl.Artifact], converted: dsl.Output[dsl.Artifact]):
    """Docling turns PDFs into markdown, keeping tables and layout. Markdown/text files pass through."""
    import os, shutil
    from docling.document_converter import DocumentConverter
    os.makedirs(converted.path, exist_ok=True)
    conv = DocumentConverter()
    for f in sorted(os.listdir(corpus.path)):
        src = os.path.join(corpus.path, f)
        if f.lower().endswith(".pdf"):
            md = conv.convert(src).document.export_to_markdown()
            open(os.path.join(converted.path, f[:-4] + ".md"), "w").write(md)
        elif f.lower().endswith((".md", ".txt")):
            shutil.copy(src, converted.path)


@dsl.component(base_image=BASE_IMAGE)
def chunk_corpus(corpus: dsl.Input[dsl.Artifact], strategy: str, chunk_size: int, chunk_overlap: int,
                 chunks: dsl.Output[dsl.Artifact]):
    import json, os, re
    out = []
    for f in sorted(os.listdir(corpus.path)):
        if not f.lower().endswith((".md", ".txt")) or f.lower() == "readme.md":
            continue
        text = open(os.path.join(corpus.path, f), encoding="utf-8").read()
        if strategy == "markdown":
            parts = re.split(r"(?m)^(#{1,4} .*)$", text)
            sections = [("", parts[0])] + [(parts[i].lstrip("# ").strip(), parts[i] + "\n" + parts[i + 1])
                                           for i in range(1, len(parts) - 1, 2)]
        else:
            sections = [("", text)]
        n = 0
        step = max(1, chunk_size - chunk_overlap)
        for sec, body in sections:
            words = body.split()
            for s in range(0, len(words), step):
                win = words[s:s + chunk_size]
                if not win:
                    break
                out.append({"id": f"{f}#{n}", "doc_id": f, "section": sec, "text": " ".join(win)})
                n += 1
                if s + chunk_size >= len(words):
                    break
    os.makedirs(os.path.dirname(chunks.path), exist_ok=True)
    with open(chunks.path, "w") as fh:
        for c in out:
            fh.write(json.dumps(c) + "\n")
    chunks.metadata["chunks"] = len(out)
    print(f"{len(out)} chunks")


@dsl.component(base_image=BASE_IMAGE, packages_to_install=["httpx==0.*", "psycopg[binary]==3.*"])
def embed_and_index(chunks: dsl.Input[dsl.Artifact], embedding_model: str, embedding_base_url: str,
                    collection: str, reset: bool) -> int:
    """Embeds with the in-cluster OpenAI-compatible endpoint (UC15's granite-embedding), the same one
    the query side uses - vectors from different embedders are not comparable. Blank URL = local
    sentence-transformers (installed on demand)."""
    import json, math, os, re, subprocess, sys
    import psycopg
    rows = [json.loads(line) for line in open(chunks.path)]
    texts = [r["text"] for r in rows]
    if embedding_base_url:
        import httpx
        vecs = []
        for i in range(0, len(texts), 32):
            r = httpx.post(embedding_base_url.rstrip("/") + "/embeddings", timeout=120,
                           json={"model": embedding_model, "input": texts[i:i + 32]})
            r.raise_for_status()
            for d in sorted(r.json()["data"], key=lambda d: d["index"]):
                n = math.sqrt(sum(x * x for x in d["embedding"])) or 1.0
                vecs.append([x / n for x in d["embedding"]])
    else:
        subprocess.check_call([sys.executable, "-m", "pip", "install", "-q", "sentence-transformers==3.*"])
        from sentence_transformers import SentenceTransformer
        vecs = SentenceTransformer(embedding_model).encode(texts, normalize_embeddings=True, batch_size=32).tolist()
    table = re.sub(r"[^a-z0-9_]", "_", collection.lower())
    dim = len(vecs[0])
    with psycopg.connect(os.environ["PGVECTOR_DSN"], autocommit=True) as conn, conn.cursor() as cur:
        cur.execute("CREATE EXTENSION IF NOT EXISTS vector")
        cur.execute(f"CREATE TABLE IF NOT EXISTS {table} (id text PRIMARY KEY, doc_id text, section text, "
                    f"text text, meta jsonb, embedding vector({dim}))")
        if reset:
            cur.execute(f"TRUNCATE {table}")
        for r, v in zip(rows, vecs):
            cur.execute(f"INSERT INTO {table} VALUES (%s,%s,%s,%s,%s,%s::vector) ON CONFLICT (id) DO UPDATE "
                        f"SET text=EXCLUDED.text, embedding=EXCLUDED.embedding",
                        (r["id"], r["doc_id"], r["section"], r["text"],
                         json.dumps({"embedding_model": embedding_model}),
                         "[" + ",".join(f"{x:.6f}" for x in v) + "]"))
        cur.execute(f"CREATE INDEX IF NOT EXISTS {table}_hnsw ON {table} USING hnsw (embedding vector_cosine_ops)")
    print(f"indexed {len(rows)} chunks into {table}")
    return len(rows)


@dsl.pipeline(name="rag-ingestion", description="Ingest a document corpus into pgvector for RAG")
def rag_ingestion(git_url: str = "https://github.com/CHANGE-ME/rhoai-prod-app.git",
                  git_ref: str = "main",
                  subdir: str = "data/policies",
                  use_docling: bool = False,
                  chunk_strategy: str = "markdown",
                  chunk_size: int = 200,
                  chunk_overlap: int = 40,
                  embedding_model: str = "granite-embedding-125m-english",
                  embedding_base_url: str = "http://granite-embedding-predictor.ai-models.svc.cluster.local:8080/v1",
                  collection: str = "policies",
                  reset: bool = True):
    fetched = fetch_corpus(git_url=git_url, git_ref=git_ref, subdir=subdir).set_caching_options(False)

    def index(corpus_output):
        ch = chunk_corpus(corpus=corpus_output, strategy=chunk_strategy, chunk_size=chunk_size,
                          chunk_overlap=chunk_overlap)
        emb = embed_and_index(chunks=ch.outputs["chunks"], embedding_model=embedding_model,
                              embedding_base_url=embedding_base_url, collection=collection, reset=reset)
        emb.set_memory_limit("4G").set_cpu_limit("2")
        kubernetes.use_secret_as_env(emb, secret_name="pgvector", secret_key_to_env={"PGVECTOR_DSN": "PGVECTOR_DSN"})

    with dsl.If(use_docling == True):  # noqa: E712  (KFP condition syntax)
        conv = convert_pdfs(corpus=fetched.outputs["corpus"]).set_memory_limit("8G")
        index(conv.outputs["converted"])
    with dsl.Else():
        index(fetched.outputs["corpus"])


if __name__ == "__main__":
    out = Path(__file__).with_suffix(".yaml")
    compiler.Compiler().compile(rag_ingestion, str(out))
    print(f"compiled {out}")
