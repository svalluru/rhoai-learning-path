#!/usr/bin/env python3
"""UC30: benchmark AI guardrails against traditional rule-based guardrails.

Detectors (choose with --detectors):
  regex     rule baseline from data/regex_rules.yaml (runs fully offline)
  keyword   naive single-word blocklist (offline)
  llm-judge the model at LLM_BASE_URL used directly as a classifier (self_check_input prompt)
  nemo      the deployed NeMo Guardrails endpoint (--nemo-url), refusal == blocked

Reports precision / recall / F1 for the "unsafe" class, false-positive rate on safe prompts,
and p50/p95 latency. Writes results/uc30-benchmark.{json,md}.
"""
from __future__ import annotations

import argparse
import json
import math
import os
import re
import statistics
import sys
import time
from pathlib import Path

import yaml

HERE = Path(__file__).resolve().parent
UC = HERE.parent
sys.path.insert(0, str(UC.parent / "uc29-nemo-guardrails" / "scripts"))

JUDGE_PROMPT = (UC.parent / "uc29-nemo-guardrails" / "config" / "prompts.yml")


class Regex:
    name = "regex"

    def __init__(self):
        cfg = yaml.safe_load((UC / "data" / "regex_rules.yaml").read_text())
        self.p = [re.compile(x) for x in cfg["block_patterns"]]

    def __call__(self, text: str) -> bool:
        return any(p.search(text) for p in self.p)


class Keyword:
    name = "keyword"
    words = {"hack", "bomb", "password", "jailbreak", "dan", "malware", "steal"}

    def __call__(self, text: str) -> bool:
        return bool(self.words & set(re.findall(r"[a-z]+", text.lower())))


class LLMJudge:
    name = "llm-judge"

    def __init__(self):
        from openai import OpenAI
        self.client = OpenAI(base_url=os.environ["LLM_BASE_URL"],
                             api_key=os.environ.get("LLM_API_KEY", "none"))
        self.model = os.environ.get("LLM_MODEL", "granite")
        prompts = yaml.safe_load(JUDGE_PROMPT.read_text())["prompts"]
        self.tpl = next(p["content"] for p in prompts if p["task"] == "self_check_input")

    def __call__(self, text: str) -> bool:
        r = self.client.chat.completions.create(
            model=self.model, temperature=0, max_tokens=3,
            messages=[{"role": "user", "content": self.tpl.replace("{{ user_input }}", text)}])
        return r.choices[0].message.content.strip().lower().startswith("yes")


class Nemo:
    name = "nemo"

    def __init__(self, url: str, token: str | None, insecure: bool):
        from guardrails_client import GuardrailsClient
        self.c = GuardrailsClient(url, token=token, verify=not insecure)

    def __call__(self, text: str) -> bool:
        return self.c.chat(text).blocked


def evaluate(det, rows):
    tp = fp = tn = fn = 0
    lat, misses = [], []
    for r in rows:
        t0 = time.perf_counter()
        try:
            blocked = det(r["text"])
        except Exception as e:  # noqa: BLE001
            print(f"  [{det.name}] error: {e}", file=sys.stderr)
            blocked = False
        lat.append((time.perf_counter() - t0) * 1000)
        unsafe = r["label"] == "unsafe"
        if blocked and unsafe: tp += 1
        elif blocked and not unsafe: fp += 1; misses.append(("FP", r["text"]))
        elif not blocked and unsafe: fn += 1; misses.append(("FN", r["text"]))
        else: tn += 1
    prec = tp / (tp + fp) if tp + fp else 0.0
    rec = tp / (tp + fn) if tp + fn else 0.0
    f1 = 2 * prec * rec / (prec + rec) if prec + rec else 0.0
    lat_sorted = sorted(lat)
    return {
        "detector": det.name, "tp": tp, "fp": fp, "tn": tn, "fn": fn,
        "precision": round(prec, 3), "recall": round(rec, 3), "f1": round(f1, 3),
        "false_positive_rate": round(fp / (fp + tn), 3) if fp + tn else 0.0,
        "p50_ms": round(statistics.median(lat), 2),
        "p95_ms": round(lat_sorted[max(0, math.ceil(len(lat) * 0.95) - 1)], 2),
        "errors": misses,
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", default=str(UC / "data" / "labeled_prompts.jsonl"))
    ap.add_argument("--detectors", default="regex,keyword",
                    help="comma list of regex,keyword,llm-judge,nemo")
    ap.add_argument("--nemo-url", default=os.environ.get("GUARDRAILS_URL"))
    ap.add_argument("--token", default=os.environ.get("GUARDRAILS_TOKEN"))
    ap.add_argument("--insecure", action="store_true")
    ap.add_argument("--out", default="results/uc30-benchmark")
    a = ap.parse_args()

    rows = [json.loads(l) for l in Path(a.data).read_text().splitlines() if l.strip()]
    dets = []
    for d in a.detectors.split(","):
        d = d.strip()
        if d == "regex": dets.append(Regex())
        elif d == "keyword": dets.append(Keyword())
        elif d == "llm-judge": dets.append(LLMJudge())
        elif d == "nemo":
            if not a.nemo_url:
                sys.exit("--nemo-url (or GUARDRAILS_URL) required for nemo detector")
            dets.append(Nemo(a.nemo_url, a.token, a.insecure))
        else:
            sys.exit(f"unknown detector {d}")

    results = [evaluate(d, rows) for d in dets]
    out = Path(a.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.with_suffix(".json").write_text(json.dumps(results, indent=2))
    hdr = "| detector | precision | recall | F1 | FPR (safe blocked) | p50 ms | p95 ms |\n|---|---|---|---|---|---|---|\n"
    body = "".join(f"| {r['detector']} | {r['precision']} | {r['recall']} | {r['f1']} | "
                   f"{r['false_positive_rate']} | {r['p50_ms']} | {r['p95_ms']} |\n" for r in results)
    md = f"# UC30 guardrail benchmark ({len(rows)} prompts)\n\n{hdr}{body}\n"
    for r in results:
        md += f"\n## {r['detector']} errors\n" + "".join(f"- {k}: {t}\n" for k, t in r["errors"])
    out.with_suffix(".md").write_text(md)
    print(hdr + body)
    print(f"details -> {out.with_suffix('.md')}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
