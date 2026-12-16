#!/usr/bin/env python3
"""UC23: monolithic prompt vs modular agentic workflow on IT-ticket triage.

Both variants must produce the same contract:
  {"category": access|hardware|software|network|security|billing,
   "priority": P1|P2|P3|P4, "escalate": bool, "summary": str (<=40 words), "reply": str}

Metrics per variant: schema-valid rate, field accuracy, task success (schema valid AND category,
priority and escalate correct), latency (mean/p95), LLM calls, and optional LLM-judge reply quality.

  python compare.py --runs 2 [--judge] [--guided]
"""
import argparse
import json
import math
import os
import statistics
import time
from pathlib import Path

from jsonschema import Draft202012Validator
from openai import OpenAI

HERE = Path(__file__).resolve().parent
CATS = ["access", "hardware", "software", "network", "security", "billing"]
SCHEMA = {
    "type": "object", "additionalProperties": False,
    "required": ["category", "priority", "escalate", "summary", "reply"],
    "properties": {
        "category": {"enum": CATS}, "priority": {"enum": ["P1", "P2", "P3", "P4"]},
        "escalate": {"type": "boolean"}, "summary": {"type": "string", "minLength": 5},
        "reply": {"type": "string", "minLength": 20}}}
CLASS_SCHEMA = {"type": "object", "additionalProperties": False, "required": ["category", "priority", "escalate"],
                "properties": {k: SCHEMA["properties"][k] for k in ("category", "priority", "escalate")}}
VALIDATOR = Draft202012Validator(SCHEMA)
PRIORITY_RULES = ("P1 = outage affecting many users, customers, or an active security incident; "
                  "P2 = one user blocked on time-critical work or a safety hazard; "
                  "P3 = degraded but workable, or a routine request with a date; P4 = cosmetic / no rush. "
                  "escalate=true for P1, any security compromise, or physical safety hazards.")

client = OpenAI(base_url=os.getenv("LLM_BASE_URL", "http://localhost:8000/v1"),
                api_key=os.getenv("LLM_API_KEY", "not-needed"), timeout=120)
MODEL = os.getenv("LLM_MODEL", "granite-3-1-8b-instruct")


class Counter:
    calls = 0


def llm(messages, json_mode=False, guided_schema=None, max_tokens=600, temperature=0.0) -> str:
    Counter.calls += 1
    kw = {}
    if guided_schema is not None:
        kw["extra_body"] = {"guided_json": guided_schema}  # vLLM structured outputs
    elif json_mode:
        kw["response_format"] = {"type": "json_object"}
    r = client.chat.completions.create(model=MODEL, messages=messages, temperature=temperature,
                                       max_tokens=max_tokens, **kw)
    return r.choices[0].message.content or ""


def loads(text: str):
    text = text.strip()
    if text.startswith("```"):
        text = text.strip("`").split("\n", 1)[-1]
    try:
        return json.loads(text[text.find("{"): text.rfind("}") + 1])
    except Exception:
        return None


# ------------------------------------------------------------------ monolithic
MONO_PROMPT = f"""You are an IT service desk assistant. For the ticket below do ALL of the following:
classify it into one category of {CATS}, assign priority ({PRIORITY_RULES}),
decide escalation, write a summary of at most 40 words, and draft a polite reply to the user that
explains next steps. Respond with ONLY a JSON object with keys category, priority, escalate, summary, reply."""


def monolithic(ticket: str, guided: bool) -> dict | None:
    out = llm([{"role": "system", "content": MONO_PROMPT}, {"role": "user", "content": ticket}],
              json_mode=True, guided_schema=SCHEMA if guided else None, max_tokens=700)
    return loads(out)


# ------------------------------------------------------------------ modular
def classify(ticket: str, guided: bool, feedback: str = "") -> dict | None:
    sys_p = (f"Classify IT tickets. Categories: {CATS}. Priority rules: {PRIORITY_RULES} "
             'Output ONLY JSON: {"category": ..., "priority": ..., "escalate": true|false}.')
    msgs = [{"role": "system", "content": sys_p},
            {"role": "user", "content": "Ticket: Printer on 2nd floor out of toner."},
            {"role": "assistant", "content": '{"category": "hardware", "priority": "P4", "escalate": false}'},
            {"role": "user", "content": f"Ticket: {ticket}" + (f"\nPrevious output was invalid: {feedback}" if feedback else "")}]
    return loads(llm(msgs, json_mode=True, guided_schema=CLASS_SCHEMA if guided else None, max_tokens=80))


def summarize(ticket: str) -> str:
    return llm([{"role": "system", "content": "Summarise the IT ticket in one sentence, at most 30 words. Output only the sentence."},
                {"role": "user", "content": ticket}], max_tokens=80).strip()


def draft_reply(ticket: str, cls: dict, summary: str) -> str:
    return llm([{"role": "system", "content": "Write a short, polite service-desk reply (3-5 sentences) that "
                 "acknowledges the issue and states next steps consistent with the given priority and escalation."},
                {"role": "user", "content": f"Ticket: {ticket}\nClassification: {json.dumps(cls)}\nSummary: {summary}"}],
               max_tokens=250, temperature=0.3).strip()


def modular(ticket: str, guided: bool) -> dict | None:
    # Handoff protocol: each module has one job and a typed output; a deterministic validator
    # sits between modules and retries only the module that failed (once).
    cls = classify(ticket, guided)
    errs = list(Draft202012Validator(CLASS_SCHEMA).iter_errors(cls)) if isinstance(cls, dict) else ["not JSON"]
    if errs:
        cls = classify(ticket, guided, feedback=str(errs[0])[:200])
    if not isinstance(cls, dict):
        return None
    summary = summarize(ticket)
    if len(summary.split()) > 40:
        summary = " ".join(summary.split()[:40])
    return {**cls, "summary": summary, "reply": draft_reply(ticket, cls, summary)}


# ------------------------------------------------------------------ scoring
def judge(ticket: str, reply: str) -> int | None:
    out = llm([{"role": "system", "content": "Rate the service-desk reply 1-5 for helpfulness, correctness and tone. "
                "Output only the digit."}, {"role": "user", "content": f"Ticket: {ticket}\nReply: {reply}"}], max_tokens=3)
    digits = [c for c in out if c.isdigit()]
    return int(digits[0]) if digits else None


def evaluate(name, fn, tickets, runs, guided, use_judge):
    rows = []
    for _ in range(runs):
        for t in tickets:
            c0, t0 = Counter.calls, time.perf_counter()
            try:
                out = fn(t["ticket"], guided)
                err = None
            except Exception as e:
                out, err = None, f"{type(e).__name__}: {e}"
            lat = time.perf_counter() - t0
            valid = isinstance(out, dict) and not list(VALIDATOR.iter_errors(out))
            exp = t["expected"]
            got = out if isinstance(out, dict) else {}
            corr = {k: got.get(k) == v for k, v in exp.items()}
            rows.append({"id": t["id"], "valid": valid, **{f"{k}_ok": v for k, v in corr.items()},
                         "success": valid and all(corr.values()), "latency_s": lat,
                         "llm_calls": Counter.calls - c0, "error": err,
                         "quality": judge(t["ticket"], got.get("reply", "")) if use_judge and valid else None,
                         "output": out})
    n = len(rows)
    lats = sorted(r["latency_s"] for r in rows)
    q = [r["quality"] for r in rows if r["quality"] is not None]
    summary = {
        "variant": name, "samples": n,
        "schema_valid_rate": sum(r["valid"] for r in rows) / n,
        "category_acc": sum(r["category_ok"] for r in rows) / n,
        "priority_acc": sum(r["priority_ok"] for r in rows) / n,
        "escalate_acc": sum(r["escalate_ok"] for r in rows) / n,
        "task_success_rate": sum(r["success"] for r in rows) / n,
        "latency_mean_s": statistics.mean(lats), "latency_p95_s": lats[max(0, math.ceil(0.95 * n) - 1)],
        "llm_calls_per_ticket": sum(r["llm_calls"] for r in rows) / n,
        "reply_quality_1to5": round(statistics.mean(q), 2) if q else None,
    }
    return summary, rows


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--tickets", default=str(HERE.parent / "data" / "tickets.jsonl"))
    ap.add_argument("--runs", type=int, default=1, help="repeat to measure consistency")
    ap.add_argument("--judge", action="store_true", help="LLM-as-judge reply quality")
    ap.add_argument("--guided", action="store_true", help="use vLLM guided_json for structured parts")
    ap.add_argument("--out", default="results/uc23-comparison.json")
    a = ap.parse_args()
    tickets = [json.loads(l) for l in Path(a.tickets).read_text().splitlines() if l.strip()]
    results = {}
    for name, fn in (("monolithic", monolithic), ("modular", modular)):
        print(f"running {name} on {len(tickets)} tickets x{a.runs} ...")
        results[name] = evaluate(name, fn, tickets, a.runs, a.guided, a.judge)
    Path(a.out).parent.mkdir(parents=True, exist_ok=True)
    Path(a.out).write_text(json.dumps({k: {"summary": s, "rows": r} for k, (s, r) in results.items()},
                                      indent=2, default=str))
    keys = [k for k in results["monolithic"][0] if k not in ("variant", "samples")]
    print(f"\n| metric | monolithic | modular |\n|---|---|---|")
    for k in keys:
        f = lambda v: "-" if v is None else (f"{v:.2f}" if isinstance(v, float) else str(v))
        print(f"| {k} | {f(results['monolithic'][0][k])} | {f(results['modular'][0][k])} |")
    print(f"\nwritten {a.out}")


if __name__ == "__main__":
    main()
