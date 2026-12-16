import asyncio

from app.retrieval import BM25Retriever, chunk_text, load_corpus
from tests.conftest import FIXTURES


def test_chunking_respects_size():
    text = "\n\n".join(["word " * 50] * 10)
    chunks = chunk_text(text, 400, 50)
    assert len(chunks) > 1 and all(len(c) <= 600 for c in chunks)


def test_bm25_finds_relevant_doc():
    r = BM25Retriever(load_corpus(str(FIXTURES), 800, 100))
    hits = asyncio.run(r.search("how much is the daily meal allowance when travelling", 2))
    assert hits and hits[0].doc == "expenses.md"
