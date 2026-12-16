#!/usr/bin/env python3
"""Convert a {question, answer, source_doc} JSONL QA set into the AutoRAG evaluation format:

  [{"question": ..., "correct_answers": [...], "correct_answer_document_ids": [...]}]

This is the format used by the Red Hat AutoRAG compliance demo (fed-aura-autorag-demo/docs/eval-dataset.json).
"""
import argparse
import json
from pathlib import Path


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("qa_jsonl")
    ap.add_argument("out_json")
    a = ap.parse_args()
    rows = [json.loads(line) for line in open(a.qa_jsonl) if line.strip()]
    out = [{"question": r["question"], "correct_answers": [r["answer"]],
            "correct_answer_document_ids": [r["source_doc"]]} for r in rows]
    Path(a.out_json).write_text(json.dumps(out, indent=2))
    print(f"wrote {len(out)} items -> {a.out_json}")


if __name__ == "__main__":
    main()
