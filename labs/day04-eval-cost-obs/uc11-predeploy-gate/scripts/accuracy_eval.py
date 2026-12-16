#!/usr/bin/env python3
"""Accuracy check for the gate: zero-shot classification of support messages, scored by macro F1.

  python accuracy_eval.py [--data data/eval/classification.jsonl] [--limit N]
Writes results/accuracy.json.
"""
import argparse
import json
import re
from collections import Counter
from concurrent.futures import ThreadPoolExecutor

import _path
import evalkit as ek

import os
DEFAULT_TARGET = os.environ.get("LLM_TARGET", "remote")


def f1_report(gold: list[str], pred: list[str], labels: list[str]) -> dict:
    per = {}
    for lab in labels:
        tp = sum(g == lab and p == lab for g, p in zip(gold, pred))
        fp = sum(g != lab and p == lab for g, p in zip(gold, pred))
        fn = sum(g == lab and p != lab for g, p in zip(gold, pred))
        prec = tp / (tp + fp) if tp + fp else 0.0
        rec = tp / (tp + fn) if tp + fn else 0.0
        per[lab] = {"precision": round(prec, 4), "recall": round(rec, 4),
                    "f1": round(2 * prec * rec / (prec + rec), 4) if prec + rec else 0.0, "support": tp + fn}
    # Macro-average over labels that occur (in gold or predictions); absent labels have no F1.
    seen = [lab for lab in labels if per[lab]["support"] or any(p == lab for p in pred)]
    return {"macro_f1": round(sum(per[lab]["f1"] for lab in seen) / max(1, len(seen)), 4),
            "accuracy": round(sum(g == p for g, p in zip(gold, pred)) / len(gold), 4), "per_label": per}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", default=str(ek.DATA_DIR / "eval" / "classification.jsonl"))
    ap.add_argument("--labels", default=str(ek.DATA_DIR / "eval" / "classification_labels.json"))
    ap.add_argument("--limit", type=int)
    ap.add_argument("--concurrency", type=int, default=8)
    ap.add_argument("--target", choices=["remote", "local"], default=DEFAULT_TARGET,
                    help="remote = MaaS endpoint from .env; local = UC4 model via port-forward :18080")
    ap.add_argument("--out", default=str(_path.RESULTS / "accuracy.json"))
    a = ap.parse_args()
    spec = json.load(open(a.labels))
    rows = [json.loads(line) for line in open(a.data)][: a.limit]
    labels = spec["labels"]
    system = (spec["task"] + "\nCategories:\n" + "\n".join(f"- {k}: {v}" for k, v in spec["label_descriptions"].items())
              + "\nReply with the category name only.")
    cli, model = ek.client(target=a.target), ek.model_name(a.target)

    def classify(text: str) -> str:
        out = cli.chat.completions.create(model=model, temperature=0, max_tokens=ek.max_tokens_for(model, 10),
                                          messages=[{"role": "system", "content": system},
                                                    {"role": "user", "content": text}])
        raw = ek.chat_text(out).lower()
        for lab in labels:  # tolerant parsing: first label mentioned
            if re.search(rf"\b{lab.replace('_', '[ _]')}\b", raw):
                return lab
        return "unparsed"

    with ThreadPoolExecutor(a.concurrency) as ex:
        preds = list(ex.map(classify, [r["text"] for r in rows]))
    gold = [r["label"] for r in rows]
    rep = f1_report(gold, preds, labels)
    rep.update(model=model, n=len(rows), unparsed=Counter(preds)["unparsed"],
               confusions=Counter(f"{g}->{p}" for g, p in zip(gold, preds) if g != p).most_common(5))
    ek.write_json(a.out, rep)
    print(json.dumps({k: rep[k] for k in ("model", "n", "macro_f1", "accuracy", "unparsed")}, indent=1))


if __name__ == "__main__":
    main()
