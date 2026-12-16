#!/usr/bin/env python3
"""UC33: compare base vs LoRA adapter on the held-out domain set.

Scores per answer: ROUGE-L F1 vs the reference, key-fact recall (numbers / codes / names from the
reference that appear in the answer) and optionally an LLM-judge 1-5 score (--judge-model).
Both models are served by the same vLLM (adapter selected via the "model" field).
"""
from __future__ import annotations

import argparse
import json
import os
import re
import statistics
import time
from pathlib import Path

from openai import OpenAI


def lcs(a: list[str], b: list[str]) -> int:
    prev = [0] * (len(b) + 1)
    for x in a:
        cur = [0]
        for j, y in enumerate(b):
            cur.append(prev[j] + 1 if x == y else max(prev[j + 1], cur[j]))
        prev = cur
    return prev[-1]


def rouge_l(pred: str, ref: str) -> float:
    p, r = pred.lower().split(), ref.lower().split()
    if not p or not r:
        return 0.0
    l = lcs(p, r)
    if l == 0:
        return 0.0
    prec, rec = l / len(p), l / len(r)
    return 2 * prec * rec / (prec + rec)


def key_facts(ref: str) -> set[str]:
    toks = re.findall(r"[A-Z]{2,}[\w-]*|\d[\d:.\-]*\w*|[a-z]+[-.][a-z0-9./-]+|acme\.io/[\w-]+", ref)
    return {t.lower().strip(".,") for t in toks}


def fact_recall(pred: str, ref: str) -> float:
    facts = key_facts(ref)
    return sum(f in pred.lower() for f in facts) / len(facts) if facts else 1.0


def judge(client, model, q, ref, pred) -> int | None:
    msg = (f"Question: {q}\nReference answer: {ref}\nCandidate answer: {pred}\n"
           "Score the candidate 1-5 for factual agreement with the reference. Reply with one digit.")
    r = client.chat.completions.create(model=model, temperature=0, max_tokens=2,
                                       messages=[{"role": "user", "content": msg}])
    m = re.search(r"[1-5]", r.choices[0].message.content or "")
    return int(m.group()) if m else None


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--base-url", default=os.environ.get("LORA_BASE_URL", os.environ.get("LLM_BASE_URL")))
    ap.add_argument("--api-key", default=os.environ.get("LLM_API_KEY", "none"))
    ap.add_argument("--base-model", default=os.environ.get("SMALL_MODEL_NAME", "granite-3-1-2b-instruct"))
    ap.add_argument("--adapter", default=os.environ.get("ADAPTER_NAME", "acme-it"))
    ap.add_argument("--eval", default=str(Path(__file__).resolve().parent.parent / "data" / "eval.jsonl"))
    ap.add_argument("--judge-model", default=None, help="e.g. the 8B model name on --judge-url")
    ap.add_argument("--judge-url", default=os.environ.get("LLM_BASE_URL"))
    ap.add_argument("--out", default="results/uc33-lora-compare")
    a = ap.parse_args()

    client = OpenAI(base_url=a.base_url, api_key=a.api_key)
    jclient = OpenAI(base_url=a.judge_url, api_key=a.api_key) if a.judge_model else None
    rows = [json.loads(l) for l in Path(a.eval).read_text().splitlines() if l.strip()]
    per = {a.base_model: [], a.adapter: []}
    for ex in rows:
        msgs, ref = ex["messages"][:-1], ex["messages"][-1]["content"]
        for model in per:
            t0 = time.perf_counter()
            r = client.chat.completions.create(model=model, messages=msgs, temperature=0, max_tokens=200)
            pred = r.choices[0].message.content or ""
            rec = {"split": ex.get("split"), "q": msgs[-1]["content"], "pred": pred,
                   "rougeL": rouge_l(pred, ref), "fact_recall": fact_recall(pred, ref),
                   "latency_s": time.perf_counter() - t0}
            if jclient:
                rec["judge"] = judge(jclient, a.judge_model, msgs[-1]["content"], ref, pred)
            per[model].append(rec)

    def agg(recs, key, split=None):
        vals = [r[key] for r in recs if r.get(key) is not None and (split is None or r["split"] == split)]
        return round(statistics.mean(vals), 3) if vals else None

    md = ["# UC33 base vs LoRA adapter", "",
          "| model | split | ROUGE-L | key-fact recall | judge (1-5) | mean latency s |", "|---|---|---|---|---|---|"]
    for model, recs in per.items():
        for split in ("unseen-phrasing", "unseen-fact", None):
            md.append(f"| {model} | {split or 'all'} | {agg(recs, 'rougeL', split)} | {agg(recs, 'fact_recall', split)} "
                      f"| {agg(recs, 'judge', split)} | {agg(recs, 'latency_s', split)} |")
    md += ["", "Expect a large gain on *unseen-phrasing* (facts learned in training) and roughly no change "
               "on *unseen-fact* (the adapter cannot know facts it never saw; watch for confident hallucination)."]
    out = Path(a.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.with_suffix(".json").write_text(json.dumps(per, indent=2))
    out.with_suffix(".md").write_text("\n".join(md) + "\n")
    print("\n".join(md))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
