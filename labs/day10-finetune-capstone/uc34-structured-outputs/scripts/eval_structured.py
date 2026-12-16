#!/usr/bin/env python3
"""UC34: structured-output accuracy and cost, small fine-tuned vs large general model.

Each --target is  label|base_url|model|mode|gpus
  mode = plain   : instructions + schema in the system prompt only
         guided  : plus vLLM structured decoding (response_format json_schema) -> always parseable
Metrics: JSON parse rate, schema-valid rate, exact-record accuracy, per-field accuracy,
mean latency, completion tokens, and estimated $ per 1k requests
(= latency_s * gpus * GPU_HOURLY_COST_USD / 3600 * 1000, single-stream; an upper bound, since
batching amortises GPU time across concurrent requests).

Example:
  eval_structured.py \
    --target "2b-base|$URL_2B|granite-3-1-2b-instruct|plain|1" \
    --target "2b-lora|$URL_2B|acme-incident|plain|1" \
    --target "8b-base|$URL_8B|granite-3-1-8b-instruct|plain|1" \
    --target "8b-guided|$URL_8B|granite-3-1-8b-instruct|guided|1"
"""
from __future__ import annotations

import argparse
import json
import os
import re
import statistics
import time
from pathlib import Path

import jsonschema

UC = Path(__file__).resolve().parent.parent
SCHEMA = json.loads((UC / "data" / "incident_schema.json").read_text())
FIELDS = ["service", "severity", "component", "customer_impact", "suggested_action", "ticket_priority"]


def parse_json(text: str):
    text = text.strip()
    m = re.search(r"\{.*\}", text, re.S)  # tolerate ```json fences / prose
    try:
        return json.loads(m.group() if m else text)
    except (json.JSONDecodeError, AttributeError):
        return None


def score(pred_text: str, label: dict) -> dict:
    obj = parse_json(pred_text)
    res = {"parsed": obj is not None, "schema_valid": False, "exact": False,
           "fields": {f: False for f in FIELDS}}
    if obj is None:
        return res
    try:
        jsonschema.validate(obj, SCHEMA)
        res["schema_valid"] = True
    except jsonschema.ValidationError:
        pass
    if isinstance(obj, dict):
        res["fields"] = {f: obj.get(f) == label[f] for f in FIELDS}
        res["exact"] = all(res["fields"].values())
    return res


def run_target(spec: str, rows, api_key: str, gpu_cost: float, limit: int | None):
    from openai import OpenAI
    label, url, model, mode, gpus = spec.split("|")
    client = OpenAI(base_url=url, api_key=api_key)
    recs = []
    for r in rows[:limit]:
        kwargs = {}
        if mode == "guided":
            kwargs["response_format"] = {"type": "json_schema",
                                         "json_schema": {"name": "IncidentTriage", "schema": SCHEMA, "strict": True}}
        t0 = time.perf_counter()
        out = client.chat.completions.create(model=model, messages=r["messages"][:-1], temperature=0,
                                             max_tokens=256, **kwargs)
        dt = time.perf_counter() - t0
        s = score(out.choices[0].message.content or "", r["label"])
        s.update(latency_s=dt, completion_tokens=getattr(out.usage, "completion_tokens", None))
        recs.append(s)
    n = len(recs)
    lat = statistics.mean(x["latency_s"] for x in recs)
    return {
        "target": label, "model": model, "mode": mode, "n": n,
        "parse_rate": round(sum(x["parsed"] for x in recs) / n, 3),
        "schema_valid_rate": round(sum(x["schema_valid"] for x in recs) / n, 3),
        "exact_accuracy": round(sum(x["exact"] for x in recs) / n, 3),
        "field_accuracy": {f: round(sum(x["fields"][f] for x in recs) / n, 3) for f in FIELDS},
        "mean_latency_s": round(lat, 3),
        "mean_completion_tokens": round(statistics.mean(x["completion_tokens"] or 0 for x in recs), 1),
        "usd_per_1k_requests": round(lat * int(gpus) * gpu_cost / 3600 * 1000, 3),
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--target", action="append", required=True, help="label|base_url|model|mode|gpus")
    ap.add_argument("--eval", default=str(UC / "data" / "eval.jsonl"))
    ap.add_argument("--limit", type=int, default=None)
    ap.add_argument("--api-key", default=os.environ.get("LLM_API_KEY", "none"))
    ap.add_argument("--gpu-hourly-cost", type=float, default=float(os.environ.get("GPU_HOURLY_COST_USD", "2.5")))
    ap.add_argument("--out", default="results/uc34-structured")
    a = ap.parse_args()
    rows = [json.loads(l) for l in Path(a.eval).read_text().splitlines() if l.strip()]
    results = [run_target(t, rows, a.api_key, a.gpu_hourly_cost, a.limit) for t in a.target]
    md = ["# UC34 structured outputs: small fine-tuned vs large general", "",
          "| target | mode | parse | schema-valid | exact record | mean latency s | $/1k req (upper bound) |",
          "|---|---|---|---|---|---|---|"]
    md += [f"| {r['target']} | {r['mode']} | {r['parse_rate']} | {r['schema_valid_rate']} | {r['exact_accuracy']} "
           f"| {r['mean_latency_s']} | {r['usd_per_1k_requests']} |" for r in results]
    md += ["", "## Field accuracy", "", "| target | " + " | ".join(FIELDS) + " |", "|---|" + "---|" * len(FIELDS)]
    md += [f"| {r['target']} | " + " | ".join(str(r["field_accuracy"][f]) for f in FIELDS) + " |" for r in results]
    out = Path(a.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.with_suffix(".json").write_text(json.dumps(results, indent=2))
    out.with_suffix(".md").write_text("\n".join(md) + "\n")
    print("\n".join(md))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
