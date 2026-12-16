#!/usr/bin/env python3
"""Compliance assistant over the (fictional) AFSA regulatory corpus, with citations.

Modes:
  local    ragkit retrieval with the best pattern from UC16 (results/pattern.json), else defaults
  autorag  platform AutoRAG pattern via the Responses API + file_search (AUTORAG_* env, see UC16)

  python assistant.py "How fast must we report a major incident?"
  python assistant.py --interactive
"""
import argparse
import os
from pathlib import Path

import _path  # noqa: F401
import ragkit as rk

COMPLIANCE_PROMPT = (
    "You are a compliance assistant for a regulated financial firm. Answer ONLY from the provided regulatory "
    "context. For every requirement, quote the deadline, threshold or percentage exactly and cite the source as "
    "[n] (rule and article where visible). If the context does not answer the question, reply exactly: "
    "'I cannot find this in the regulatory corpus.' Never give legal advice beyond the text.")

DEFAULT_PATTERN = Path(__file__).resolve().parents[2] / "uc16-autorag" / "results" / "pattern.json"


class Assistant:
    def __init__(self, corpus: str, pattern: str | None):
        cfg = rk.RagConfig.load(pattern or DEFAULT_PATTERN)
        self.cfg = cfg
        self.retriever = rk.Retriever.build(corpus, cfg)

    def ask(self, q: str) -> tuple[str, list]:
        hits = self.retriever.retrieve(q)
        return rk.answer(q, hits, system_prompt=COMPLIANCE_PROMPT), hits


def ask_autorag(q: str) -> str:
    from openai import OpenAI
    client = OpenAI(base_url=os.environ["AUTORAG_BASE_URL"].rstrip("/") + "/v1",
                    api_key=os.environ.get("AUTORAG_API_KEY", "none"))
    resp = client.responses.create(model=os.environ.get("AUTORAG_MODEL") or rk.llm_model(),
                                   instructions=COMPLIANCE_PROMPT, input=q,
                                   tools=[{"type": "file_search", "vector_store_ids": [os.environ["VECTOR_STORE_ID"]]}])
    return resp.output_text


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("question", nargs="?")
    ap.add_argument("--corpus", default=str(rk.DATA_DIR / "regulations"))
    ap.add_argument("--pattern", help="pattern.json from UC16 (default: UC16 results if present)")
    ap.add_argument("--mode", choices=["local", "autorag"], default="local")
    ap.add_argument("--interactive", action="store_true")
    a = ap.parse_args()
    asst = Assistant(a.corpus, a.pattern) if a.mode == "local" else None
    questions = iter(lambda: input("\ncompliance> ").strip(), "") if a.interactive else [a.question]
    for q in questions:
        if not q:
            raise SystemExit("ask a question or use --interactive")
        if asst:
            text, hits = asst.ask(q)
            print(text)
            print("\nSources:")
            for i, (c, _) in enumerate(hits, 1):
                print(f"  [{i}] {c.doc_id} - {c.section or c.meta.get('title', '')}")
        else:
            print(ask_autorag(q))


if __name__ == "__main__":
    main()
