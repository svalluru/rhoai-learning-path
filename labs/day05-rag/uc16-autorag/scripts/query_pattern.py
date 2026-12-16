#!/usr/bin/env python3
"""Query a platform AutoRAG pattern through the Responses API with the file_search tool.

Values come from the pattern's "View Code" tab in the OpenShift AI dashboard:
  AUTORAG_BASE_URL   OGX/Llama Stack endpoint (without /v1)
  AUTORAG_API_KEY    API key
  VECTOR_STORE_ID    vs_... id of the pattern's indexed vector store
  AUTORAG_MODEL      generation model id used by the pattern (defaults to LLM_MODEL)
"""
import argparse
import os

from openai import OpenAI


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("question")
    ap.add_argument("--max-results", type=int, default=5)
    a = ap.parse_args()
    for v in ("AUTORAG_BASE_URL", "VECTOR_STORE_ID"):
        if not os.environ.get(v):
            raise SystemExit(f"{v} is not set (copy it from the AutoRAG pattern's View Code tab)")
    client = OpenAI(base_url=os.environ["AUTORAG_BASE_URL"].rstrip("/") + "/v1",
                    api_key=os.environ.get("AUTORAG_API_KEY", "none"))
    resp = client.responses.create(
        model=os.environ.get("AUTORAG_MODEL") or os.environ.get("LLM_MODEL", ""),
        input=a.question,
        tools=[{"type": "file_search", "vector_store_ids": [os.environ["VECTOR_STORE_ID"]],
                "max_num_results": a.max_results}],
        include=["file_search_call.results"])
    for item in resp.output:
        if item.type == "file_search_call":
            for i, r in enumerate(item.results or [], 1):
                print(f"[{i}] score={getattr(r, 'score', 0):.3f} {getattr(r, 'filename', '')}: "
                      f"{(getattr(r, 'text', '') or '')[:100]}...")
    print("\n" + resp.output_text)


if __name__ == "__main__":
    main()
