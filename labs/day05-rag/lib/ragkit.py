"""ragkit - small, dependency-light RAG toolkit shared by the Day 5/6 labs.

Pieces:
  load_corpus()        read .md/.txt (and .pdf via docling if installed)
  chunk_documents()    fixed word windows or markdown-section aware chunking
  get_embedder()       OpenAI-compatible endpoint | sentence-transformers | hashing fallback
  MemoryStore/PgVectorStore   dense vector stores with the same interface
  BM25                 lexical scorer for hybrid retrieval
  Retriever            dense / bm25 / hybrid (+ optional per-doc boosts)
  answer()             grounded generation with [n] citations via any OpenAI-compatible LLM
  metrics              recall@k, MRR, precision@k, token F1, LLM-as-judge

Environment variables (all optional):
  LLM_BASE_URL, LLM_API_KEY, LLM_MODEL       chat model (OpenAI-compatible, e.g. vLLM)
  EMBEDDING_BASE_URL, EMBEDDING_API_KEY      embeddings endpoint (OpenAI-compatible /v1/embeddings).
                                             UC15 deploys granite-embedding in-cluster; from the laptop use
                                             `oc port-forward -n ai-models deploy/granite-embedding-predictor 18081:8080`
                                             and EMBEDDING_BASE_URL=http://localhost:18081/v1
  EMBEDDING_MODEL                            model name for the endpoint (granite-embedding-125m-english)
                                             or a sentence-transformers id, or 'hash' (offline)
  The remote MaaS key cannot call embedding models, so embeddings never go to LLM_BASE_URL.
  PGVECTOR_DSN                               postgresql://user:pass@host:5432/db
The "hash" embedder needs only numpy, so every lab runs offline for smoke tests,
with much lower retrieval quality than a real embedding model.
"""
from __future__ import annotations

import ast
import hashlib
import json
import math
import os
import re
from collections import Counter
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Iterable

import numpy as np

REPO_ROOT = Path(__file__).resolve().parents[3]
DATA_DIR = REPO_ROOT / "data"

_TOKEN_RE = re.compile(r"[A-Za-z0-9]+(?:[.,][0-9]+)*")
_STOP = set("a an the of to in on for and or is are was were be by with as at from that this it its "
            "what which who how when where why do does can may must our your their".split())


def tokenize(text: str) -> list[str]:
    return [t.lower() for t in _TOKEN_RE.findall(text)]


# --------------------------------------------------------------------------- corpus
@dataclass
class Document:
    doc_id: str
    text: str
    meta: dict = field(default_factory=dict)


@dataclass
class Chunk:
    chunk_id: str
    doc_id: str
    text: str
    section: str = ""
    meta: dict = field(default_factory=dict)


def load_corpus(path: str | Path, exts: Iterable[str] = (".md", ".txt", ".pdf")) -> list[Document]:
    path = Path(path)
    files = [path] if path.is_file() else sorted(p for p in path.rglob("*") if p.suffix.lower() in exts)
    docs = []
    for f in files:
        if f.name.lower() == "readme.md":
            continue
        if f.suffix.lower() == ".pdf":
            text = pdf_to_markdown(f)
        else:
            text = f.read_text(encoding="utf-8")
        docs.append(Document(doc_id=f.name, text=text, meta={"path": str(f)}))
    if not docs:
        raise SystemExit(f"no documents found under {path}")
    return docs


def pdf_to_markdown(path: Path) -> str:
    """Docling preserves tables and reading order; fall back to pypdf's text layer."""
    try:
        from docling.document_converter import DocumentConverter  # type: ignore
        return DocumentConverter().convert(str(path)).document.export_to_markdown()
    except ImportError:
        from pypdf import PdfReader  # type: ignore
        return "\n\n".join(p.extract_text() or "" for p in PdfReader(str(path)).pages)


# --------------------------------------------------------------------------- chunking
def _windows(words: list[str], size: int, overlap: int) -> list[list[str]]:
    if size <= 0:
        raise ValueError("chunk size must be > 0")
    step = max(1, size - overlap)
    out = []
    for start in range(0, max(1, len(words)), step):
        win = words[start:start + size]
        if win:
            out.append(win)
        if start + size >= len(words):
            break
    return out


def chunk_documents(docs: list[Document], strategy: str = "markdown", size: int = 200,
                    overlap: int = 40) -> list[Chunk]:
    """strategy: 'fixed' = word windows over the whole doc;
    'markdown' = split on headings first (keeps tables with their section), then window
    long sections. Sizes are in words (roughly 1.3 tokens per word)."""
    chunks: list[Chunk] = []
    for d in docs:
        if strategy == "fixed":
            sections = [("", d.text)]
        elif strategy == "markdown":
            parts = re.split(r"(?m)^(#{1,4} .*)$", d.text)
            sections, current = [], ""
            pre = parts[0].strip()
            if pre:
                sections.append(("", pre))
            for i in range(1, len(parts), 2):
                current = parts[i].lstrip("# ").strip()
                body = parts[i + 1].strip() if i + 1 < len(parts) else ""
                if body:
                    sections.append((current, f"{parts[i].strip()}\n{body}"))
        else:
            raise ValueError(f"unknown chunking strategy {strategy}")
        title = d.text.strip().splitlines()[0].lstrip("# ").strip() if d.text.strip() else d.doc_id
        n = 0
        for sec, body in sections:
            for win in _windows(body.split(), size, overlap):
                text = " ".join(win)
                if strategy == "markdown" and sec and not text.startswith("#"):
                    text = f"[{sec}] {text}"
                chunks.append(Chunk(chunk_id=f"{d.doc_id}#{n}", doc_id=d.doc_id, text=text,
                                    section=sec, meta={"title": title}))
                n += 1
    return chunks


# --------------------------------------------------------------------------- embeddings
class HashEmbedder:
    """Signed feature hashing of unigrams+bigrams. Offline, deterministic, low quality."""
    name = "hash-1024"

    def __init__(self, dim: int = 1024):
        self.dim = dim

    def embed(self, texts: list[str]) -> np.ndarray:
        out = np.zeros((len(texts), self.dim), dtype=np.float32)
        for i, t in enumerate(texts):
            toks = [w for w in tokenize(t) if w not in _STOP]
            feats = toks + [f"{a}_{b}" for a, b in zip(toks, toks[1:])]
            for f in feats:
                h = int(hashlib.md5(f.encode()).hexdigest(), 16)
                out[i, h % self.dim] += 1.0 if (h >> 64) & 1 else -1.0
        n = np.linalg.norm(out, axis=1, keepdims=True)
        return out / np.where(n == 0, 1, n)


class STEmbedder:
    def __init__(self, model: str):
        from sentence_transformers import SentenceTransformer  # type: ignore
        self.name = model
        self.model = SentenceTransformer(model)

    def embed(self, texts: list[str]) -> np.ndarray:
        return np.asarray(self.model.encode(texts, normalize_embeddings=True, batch_size=32), dtype=np.float32)


class OpenAIEmbedder:
    def __init__(self, model: str, base_url: str, api_key: str):
        from openai import OpenAI
        self.name = model
        self.client = OpenAI(base_url=base_url, api_key=api_key or "none")

    def embed(self, texts: list[str]) -> np.ndarray:
        vecs = []
        for i in range(0, len(texts), 64):
            # granite-embedding-125m has a 512-token context: vLLM returns 400 for longer chunks
            # (e.g. the sweep's 400-word chunks). truncate_prompt_tokens makes vLLM cut them instead.
            resp = self.client.embeddings.create(
                model=self.name, input=texts[i:i + 64],
                extra_body={"truncate_prompt_tokens": int(os.environ.get("EMBED_TRUNCATE_TOKENS", "512"))})
            vecs.extend(d.embedding for d in resp.data)
        arr = np.asarray(vecs, dtype=np.float32)
        return arr / np.linalg.norm(arr, axis=1, keepdims=True)


def get_embedder(name: str | None = None):
    """name: 'hash' | sentence-transformers id | endpoint model (when EMBEDDING_BASE_URL is set).
    Default: EMBEDDING_MODEL env, else 'hash'."""
    name = name or os.environ.get("EMBEDDING_MODEL") or "hash"
    if name.startswith("hash"):
        return HashEmbedder()
    if os.environ.get("EMBEDDING_BASE_URL"):
        return OpenAIEmbedder(name, os.environ["EMBEDDING_BASE_URL"], os.environ.get("EMBEDDING_API_KEY", ""))
    try:
        return STEmbedder(name)
    except ImportError:
        print(f"[ragkit] sentence-transformers not installed; using hash embedder instead of {name}")
        return HashEmbedder()


# --------------------------------------------------------------------------- stores
class MemoryStore:
    def __init__(self):
        self.chunks: list[Chunk] = []
        self.vecs: np.ndarray | None = None

    def add(self, chunks: list[Chunk], vecs: np.ndarray):
        self.chunks.extend(chunks)
        self.vecs = vecs if self.vecs is None else np.vstack([self.vecs, vecs])

    def search(self, qvec: np.ndarray, k: int) -> list[tuple[Chunk, float]]:
        if self.vecs is None:
            return []
        sims = self.vecs @ qvec
        idx = np.argsort(-sims)[:k]
        return [(self.chunks[i], float(sims[i])) for i in idx]

    def all_chunks(self) -> list[Chunk]:
        return self.chunks

    def save(self, path: str | Path):
        path = Path(path)
        path.mkdir(parents=True, exist_ok=True)
        np.save(path / "vectors.npy", self.vecs)
        with open(path / "chunks.jsonl", "w") as f:
            for c in self.chunks:
                f.write(json.dumps(asdict(c)) + "\n")

    @classmethod
    def load(cls, path: str | Path) -> "MemoryStore":
        path = Path(path)
        s = cls()
        s.vecs = np.load(path / "vectors.npy")
        s.chunks = [Chunk(**json.loads(line)) for line in open(path / "chunks.jsonl")]
        return s


class PgVectorStore:
    """pgvector-backed store. Table per collection: id, doc_id, section, text, meta, embedding."""

    def __init__(self, dsn: str, collection: str, dim: int):
        import psycopg  # type: ignore
        self.collection = re.sub(r"[^a-z0-9_]", "_", collection.lower())
        self.dim = dim
        self.conn = psycopg.connect(dsn, autocommit=True)
        with self.conn.cursor() as cur:
            cur.execute("CREATE EXTENSION IF NOT EXISTS vector")
            cur.execute(f"""CREATE TABLE IF NOT EXISTS {self.collection} (
                id text PRIMARY KEY, doc_id text, section text, text text, meta jsonb,
                embedding vector({dim}))""")

    def reset(self):
        with self.conn.cursor() as cur:
            cur.execute(f"TRUNCATE {self.collection}")

    def add(self, chunks: list[Chunk], vecs: np.ndarray):
        with self.conn.cursor() as cur:
            for c, v in zip(chunks, vecs):
                cur.execute(
                    f"""INSERT INTO {self.collection} (id, doc_id, section, text, meta, embedding)
                        VALUES (%s,%s,%s,%s,%s,%s::vector)
                        ON CONFLICT (id) DO UPDATE SET text=EXCLUDED.text, embedding=EXCLUDED.embedding,
                        meta=EXCLUDED.meta, section=EXCLUDED.section""",
                    (c.chunk_id, c.doc_id, c.section, c.text, json.dumps(c.meta), _vec_literal(v)))
        with self.conn.cursor() as cur:
            # HNSW index for cosine distance; idempotent.
            cur.execute(f"CREATE INDEX IF NOT EXISTS {self.collection}_hnsw ON {self.collection} "
                        f"USING hnsw (embedding vector_cosine_ops)")

    def search(self, qvec: np.ndarray, k: int) -> list[tuple[Chunk, float]]:
        with self.conn.cursor() as cur:
            cur.execute(f"""SELECT id, doc_id, section, text, meta, 1 - (embedding <=> %s::vector)
                            FROM {self.collection} ORDER BY embedding <=> %s::vector LIMIT %s""",
                        (_vec_literal(qvec), _vec_literal(qvec), k))
            return [(Chunk(r[0], r[1], r[3], r[2], r[4] or {}), float(r[5])) for r in cur.fetchall()]

    def all_chunks(self) -> list[Chunk]:
        with self.conn.cursor() as cur:
            cur.execute(f"SELECT id, doc_id, section, text, meta FROM {self.collection}")
            return [Chunk(r[0], r[1], r[3], r[2], r[4] or {}) for r in cur.fetchall()]


def _vec_literal(v: np.ndarray) -> str:
    return "[" + ",".join(f"{x:.6f}" for x in v.tolist()) + "]"


# --------------------------------------------------------------------------- lexical
class BM25:
    def __init__(self, texts: list[str], k1: float = 1.5, b: float = 0.75):
        self.docs = [[t for t in tokenize(x) if t not in _STOP] for x in texts]
        self.k1, self.b = k1, b
        self.avgdl = sum(map(len, self.docs)) / max(1, len(self.docs))
        df = Counter(t for d in self.docs for t in set(d))
        n = len(self.docs)
        self.idf = {t: math.log(1 + (n - c + 0.5) / (c + 0.5)) for t, c in df.items()}
        self.tf = [Counter(d) for d in self.docs]

    def scores(self, query: str) -> np.ndarray:
        q = [t for t in tokenize(query) if t not in _STOP]
        out = np.zeros(len(self.docs), dtype=np.float32)
        for i, (tf, d) in enumerate(zip(self.tf, self.docs)):
            denom_base = self.k1 * (1 - self.b + self.b * len(d) / self.avgdl)
            out[i] = sum(self.idf.get(t, 0) * tf[t] * (self.k1 + 1) / (tf[t] + denom_base) for t in q if t in tf)
        return out


# --------------------------------------------------------------------------- retrieval
@dataclass
class RagConfig:
    chunk_strategy: str = "markdown"
    chunk_size: int = 200
    chunk_overlap: int = 40
    # Default follows EMBEDDING_MODEL (set by the walkthrough's env step) so ingest, query and eval
    # use the same embedder; a literal "hash" default made query.py embed at 1024 dims against a
    # 768-dim pgvector index ("different vector dimensions"). Found in the live test.
    embedding_model: str = field(default_factory=lambda: os.environ.get("EMBEDDING_MODEL") or "hash")
    retrieval: str = "hybrid"      # dense | bm25 | hybrid
    hybrid_alpha: float = 0.5      # weight on dense score in hybrid
    top_k: int = 4
    doc_boosts: dict = field(default_factory=dict)  # learned by UC18 feedback loop

    @classmethod
    def load(cls, path: str | Path | None) -> "RagConfig":
        if path and Path(path).exists():
            data = json.loads(Path(path).read_text())
            data = data.get("config", data)
            return cls(**{k: v for k, v in data.items() if k in cls.__dataclass_fields__})
        return cls()

    def to_json(self) -> dict:
        return asdict(self)


class Retriever:
    def __init__(self, chunks: list[Chunk], cfg: RagConfig, embedder=None, store=None):
        self.cfg = cfg
        self.embedder = embedder or get_embedder(cfg.embedding_model)
        self.chunks = chunks
        if store is None:
            store = MemoryStore()
            store.add(chunks, self.embedder.embed([c.text for c in chunks]))
        self.store = store
        self.index = {c.chunk_id: i for i, c in enumerate(self.chunks)}
        self.bm25 = BM25([c.text for c in self.chunks]) if cfg.retrieval != "dense" else None

    @classmethod
    def build(cls, corpus_dir: str | Path, cfg: RagConfig, embedder=None) -> "Retriever":
        docs = load_corpus(corpus_dir)
        return cls(chunk_documents(docs, cfg.chunk_strategy, cfg.chunk_size, cfg.chunk_overlap), cfg, embedder)

    def retrieve(self, query: str, k: int | None = None) -> list[tuple[Chunk, float]]:
        k = k or self.cfg.top_k
        n = len(self.chunks)
        scores = np.zeros(n, dtype=np.float32)
        if self.cfg.retrieval in ("dense", "hybrid"):
            q = self.embedder.embed([query])[0]
            dense = np.full(n, -1.0, dtype=np.float32)
            for c, s in self.store.search(q, min(n, max(k * 10, 50))):
                if c.chunk_id in self.index:
                    dense[self.index[c.chunk_id]] = s
            scores += (self.cfg.hybrid_alpha if self.cfg.retrieval == "hybrid" else 1.0) * _minmax(dense)
        if self.cfg.retrieval in ("bm25", "hybrid"):
            lex = self.bm25.scores(query)
            scores += ((1 - self.cfg.hybrid_alpha) if self.cfg.retrieval == "hybrid" else 1.0) * _minmax(lex)
        if self.cfg.doc_boosts:
            scores += np.array([self.cfg.doc_boosts.get(c.doc_id, 0.0) for c in self.chunks], dtype=np.float32)
        idx = np.argsort(-scores)[:k]
        return [(self.chunks[i], float(scores[i])) for i in idx]


def _minmax(x: np.ndarray) -> np.ndarray:
    lo, hi = float(x.min()), float(x.max())
    return np.zeros_like(x) if hi - lo < 1e-9 else (x - lo) / (hi - lo)


# --------------------------------------------------------------------------- generation
SYSTEM_PROMPT = ("You are a careful assistant that answers ONLY from the provided context. "
                 "Cite sources inline as [n] using the context numbers. If the context does not contain "
                 "the answer, say you don't know. Be concise and include exact figures.")


def _verify() -> bool:
    return os.environ.get("SSL_VERIFY", "true").lower() != "false"


def llm_client():
    import httpx
    from openai import OpenAI
    base = os.environ.get("LLM_BASE_URL")
    if not base:
        raise SystemExit("LLM_BASE_URL is not set: run `set -a; source common/env.sh; set +a` (it reads .env)")
    return OpenAI(base_url=base, api_key=os.environ.get("LLM_API_KEY", "none"), timeout=300,
                  http_client=httpx.Client(verify=_verify(), timeout=300))


def llm_model() -> str:
    return os.environ.get("LLM_MODEL") or os.environ.get("MODEL_NAME", "granite-3-1-8b-instruct")


_THINK = re.compile(r"<think>.*?</think>", re.S)


def is_reasoning(model: str) -> bool:
    rm = os.environ.get("REMOTE_REASONING_MODEL", "deepseek-r1-distill-qwen-14b")
    return model == rm or "-r1" in model.lower()


def chat(client, model: str, messages: list[dict], max_tokens: int, **kw) -> str:
    """One chat completion -> final answer text. Handles reasoning models (more tokens, strip <think>)."""
    if is_reasoning(model):
        max_tokens = max(max_tokens, int(os.environ.get("REASONING_MAX_TOKENS", "3072")))
    resp = client.chat.completions.create(model=model, messages=messages, max_tokens=max_tokens, **kw)
    return _THINK.sub("", resp.choices[0].message.content or "").strip()


_CALL_START = re.compile(r"\[?\s*([A-Za-z_]\w*)\s*\(")


def recover_text_tool_calls(content: str, tool_names: set[str]) -> list[tuple[str, dict]]:
    """Tool calls the model wrote as text instead of via the tool-calling channel (llama-scout-17b
    does this: `[get_relationships(entity="X", direction="in")]`, sometimes without the closing `]`,
    or a JSON {"name":..., "parameters":{...}}). Only known tool names with literal keyword arguments
    are accepted (ast.literal_eval - nothing is executed). Same approach as UC22's supervisor."""
    text = re.sub(r"<\|python_(start|end)\|>", "", content or "").strip()
    if text.startswith("{"):
        try:
            obj = json.loads(text)
            args = obj.get("parameters", obj.get("arguments", {}))
            if obj.get("name") in tool_names and isinstance(args, dict):
                return [(obj["name"], args)]
        except json.JSONDecodeError:
            return []
        return []
    for m in _CALL_START.finditer(text):
        if m.group(1) not in tool_names:
            continue
        frag = text[m.start():].strip()
        frag = frag if frag.startswith("[") else "[" + frag
        frag = frag[: frag.rfind(")") + 1] + "]" if ")" in frag else frag
        try:
            tree = ast.parse(frag, mode="eval").body
        except SyntaxError:
            continue
        out = []
        for node in getattr(tree, "elts", []):
            if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and not node.args
                    and node.func.id in tool_names):
                return []
            try:
                out.append((node.func.id, {kw.arg: ast.literal_eval(kw.value) for kw in node.keywords}))
            except ValueError:
                return []
        return out
    return []


def format_context(hits: list[tuple[Chunk, float]]) -> str:
    return "\n\n".join(f"[{i}] (source: {c.doc_id}{' - ' + c.section if c.section else ''})\n{c.text}"
                       for i, (c, _) in enumerate(hits, 1))


def answer(question: str, hits: list[tuple[Chunk, float]], client=None, model: str | None = None,
           max_tokens: int = 400, system_prompt: str = SYSTEM_PROMPT) -> str:
    client = client or llm_client()
    return chat(client, model or llm_model(), temperature=0, max_tokens=max_tokens,
                messages=[{"role": "system", "content": system_prompt},
                          {"role": "user", "content": f"Context:\n{format_context(hits)}\n\nQuestion: {question}"}])


# --------------------------------------------------------------------------- metrics
def load_qa(path: str | Path) -> list[dict]:
    return [json.loads(line) for line in open(path) if line.strip()]


def recall_at_k(hits: list[tuple[Chunk, float]], gold_doc: str) -> float:
    return 1.0 if any(c.doc_id == gold_doc for c, _ in hits) else 0.0


def precision_at_k(hits: list[tuple[Chunk, float]], gold_doc: str) -> float:
    return sum(c.doc_id == gold_doc for c, _ in hits) / max(1, len(hits))


def mrr(hits: list[tuple[Chunk, float]], gold_doc: str) -> float:
    for i, (c, _) in enumerate(hits, 1):
        if c.doc_id == gold_doc:
            return 1.0 / i
    return 0.0


def token_f1(pred: str, gold: str) -> float:
    p = [t for t in tokenize(pred) if t not in _STOP]
    g = [t for t in tokenize(gold) if t not in _STOP]
    common = Counter(p) & Counter(g)
    same = sum(common.values())
    if not p or not g or same == 0:
        return 0.0
    prec, rec = same / len(p), same / len(g)
    return 2 * prec * rec / (prec + rec)


def gold_recall(pred: str, gold: str) -> float:
    """Share of the gold answer's numbers/key tokens that appear in the prediction.
    Robust to verbose but correct answers."""
    g = {t for t in tokenize(gold) if t not in _STOP}
    p = set(tokenize(pred))
    nums = {t for t in g if any(ch.isdigit() for ch in t)}
    target = nums or g
    return len(target & p) / max(1, len(target))


JUDGE_PROMPT = """You grade answers from a retrieval-augmented assistant.
Question: {q}
Reference answer: {gold}
Retrieved context:
{ctx}
Assistant answer: {pred}

Return JSON only: {{"correct": 0 or 1, "faithful": 0 or 1, "reason": "<at most 15 words>"}}
- correct = 1 if the answer agrees with the reference on all key facts and figures.
- faithful = 1 if every claim in the answer is supported by the retrieved context."""


def llm_judge(question: str, gold: str, pred: str, hits, client=None, model: str | None = None) -> dict:
    client = client or llm_client()
    # max_tokens was 150: Scout's verbose "reason" got truncated, the JSON never closed and every
    # such row silently scored 0 (correct answers judged wrong). 400 tokens + a word limit fixes it;
    # parse failures are flagged (judge_error) so they can be spotted in the rows.
    txt = chat(client, os.environ.get("JUDGE_MODEL") or model or llm_model(), temperature=0, max_tokens=400,
               messages=[{"role": "user", "content": JUDGE_PROMPT.format(q=question, gold=gold, pred=pred,
                                                                         ctx=format_context(hits)[:6000])}])
    m = re.search(r"\{.*\}", txt, re.S)
    try:
        d = json.loads(m.group(0)) if m else None
        if not d:
            raise ValueError("no JSON object")
        return {"correct": int(d.get("correct", 0)), "faithful": int(d.get("faithful", 0)),
                "reason": d.get("reason", "")}
    except (json.JSONDecodeError, ValueError):
        return {"correct": 0, "faithful": 0, "judge_error": True, "reason": f"unparseable judge output: {txt[:80]}"}


def results_dir(uc_dir: Path) -> Path:
    d = uc_dir / "results"
    d.mkdir(exist_ok=True)
    return d
