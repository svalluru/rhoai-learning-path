#!/usr/bin/env python3
"""Run tool-calling and reasoning evaluations for every candidate in models.yaml.

Tool calling (data/eval/tool_calling.jsonl + tools.json):
  tool_selection  right tool (or correctly no tool) chosen
  tool_arguments  required args present and matching (exact, numeric tolerance, or contains_any)
  valid_json      arguments parse as JSON
Reasoning (data/eval/reasoning.jsonl): exact match after normalisation.

  python evaluate_models.py [--only llama-scout-17b,granite-8b-local] [--limit 6]
Writes results/model_eval.json (per-model metrics + per-case detail).
"""
import argparse
import json
import os
import re
import time

import _path
import evalkit as ek
import yaml


def expand(v):
    return os.path.expandvars(v) if isinstance(v, str) else v


def arg_ok(expected, actual, rule: str | None) -> bool:
    if actual is None:
        return False
    if rule and rule.startswith("contains_any:"):
        return any(t.lower() in str(actual).lower() for t in rule.split(":", 1)[1].split(","))
    if isinstance(expected, (int, float)):
        try:
            return abs(float(actual) - float(expected)) < 1e-6
        except (TypeError, ValueError):
            return False
    return str(actual).strip().lower() == str(expected).strip().lower()


def norm(s: str) -> str:
    """Numbers compare by value (1,565 == 1565.0); otherwise the first word, lower-cased."""
    s = s.strip().lower().replace(",", "").replace("$", "")
    m = re.search(r"-?\d+(?:\.\d+)?", s)
    if m:
        return f"{float(m.group(0)):g}"
    words = re.findall(r"[a-z]+", s)
    return words[0] if words else ""


def probe(base_url: str, api_key: str, model: str) -> tuple[bool, int | None]:
    """Is the endpoint reachable, and what context window does it serve for this model?"""
    import httpx
    try:
        r = httpx.get(base_url.rstrip("/") + "/models", headers={"Authorization": f"Bearer {api_key}"}, timeout=8,
                      verify=os.environ.get("SSL_VERIFY", "true").lower() != "false")
        if r.status_code != 200:
            return False, None
        for m in r.json().get("data", []):
            if m.get("id") == model:
                return True, m.get("max_model_len")
        return True, None
    except httpx.HTTPError:
        return False, None


def eval_model(c: dict, tools: list, cases: list, reasoning: list) -> dict:
    cli = ek.client(expand(c["base_url"]), os.environ.get(c.get("api_key_env", "LLM_API_KEY"), "none"))
    model = expand(c["model"])
    n_cases = c.get("max_cases") or len(cases)
    cases, reasoning = cases[:n_cases], reasoning[:n_cases]
    detail, lat = [], []
    for case in cases:
        t0 = time.perf_counter()
        try:
            r = cli.chat.completions.create(model=model, temperature=0, max_tokens=ek.max_tokens_for(model, 256),
                                            tools=tools, tool_choice="auto",
                                            messages=[{"role": "system", "content": "You are a banking assistant. "
                                                       "Use a tool only when it is needed."},
                                                      {"role": "user", "content": case["prompt"]}])
            lat.append(time.perf_counter() - t0)
            calls = r.choices[0].message.tool_calls or []
            name = calls[0].function.name if calls else None
            try:
                args = json.loads(calls[0].function.arguments) if calls else {}
                valid = True
            except json.JSONDecodeError:
                args, valid = {}, False
            sel = name == case["expected_tool"]
            arg_score = (all(arg_ok(v, args.get(k), case["arg_match"].get(k)) for k, v in case["expected_args"].items())
                         and all(arg_ok(None, args.get(k), rule) for k, rule in case["arg_match"].items()
                                 if k not in case["expected_args"])) if sel else False
            detail.append({"prompt": case["prompt"], "expected": case["expected_tool"], "got": name, "args": args,
                           "selection": sel, "arguments": bool(arg_score), "valid_json": valid})
        except Exception as e:  # noqa: BLE001
            detail.append({"prompt": case["prompt"], "error": str(e)[:200], "selection": False, "arguments": False,
                           "valid_json": False})
    correct = 0
    for item in reasoning:
        try:
            r = cli.chat.completions.create(model=model, temperature=0, max_tokens=ek.max_tokens_for(model, 64), messages=[
                {"role": "system", "content": "Answer with the final answer only, no explanation."},
                {"role": "user", "content": item["question"]}])
            correct += norm(ek.chat_text(r)) == norm(item["answer"])
        except Exception:  # noqa: BLE001
            pass
    n = len(detail)
    return {"name": c["name"], "model": model, "context_window": c["context_window"], "params_b": c.get("params_b"),
            "cost_per_1k_tokens": c["cost_per_1k_tokens"],
            "tool_selection": round(sum(d["selection"] for d in detail) / n, 4),
            "tool_arguments": round(sum(d["arguments"] for d in detail) / n, 4),
            "valid_json": round(sum(d["valid_json"] for d in detail) / n, 4),
            "reasoning": round(correct / max(1, len(reasoning)), 4), "cases": n,
            "latency_p50_s": round(ek.pct(lat, 50), 3), "latency_p95_s": round(ek.pct(lat, 95), 3),
            "errors": sum("error" in d for d in detail), "detail": detail}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--models", default=str(_path.UC_DIR / "models.yaml"))
    ap.add_argument("--only", help="comma-separated candidate names")
    ap.add_argument("--limit", type=int, help="max tool-calling and reasoning cases per model (cheap smoke run)")
    ap.add_argument("--out", default=str(_path.RESULTS / "model_eval.json"))
    a = ap.parse_args()
    cfg = yaml.safe_load(open(a.models))
    tools = json.load(open(ek.DATA_DIR / "eval" / "tools.json"))
    cases = [json.loads(x) for x in open(ek.DATA_DIR / "eval" / "tool_calling.jsonl")]
    reasoning = [json.loads(x) for x in open(ek.DATA_DIR / "eval" / "reasoning.jsonl")]
    if a.limit:
        cases, reasoning = cases[:a.limit], reasoning[:a.limit]
    os.environ.setdefault("LOCAL_LLM_URL", ek.LOCAL_PF_URL)
    os.environ.setdefault("NONE", "none")
    results = []
    for c in cfg["candidates"]:
        if a.only and c["name"] not in a.only.split(","):
            continue
        if "$" in expand(c["base_url"]) or not expand(c["base_url"]):
            print(f"skip {c['name']}: base_url {c['base_url']} not set")
            continue
        reachable, ctx = probe(expand(c["base_url"]), os.environ.get(c.get("api_key_env", "LLM_API_KEY"), "none"),
                               expand(c["model"]))
        if not reachable:
            hint = (" (start: oc port-forward -n ai-models deploy/${MODEL_NAME}-predictor 18080:8080)"
                    if c.get("target") == "local" else "")
            print(f"skip {c['name']}: {expand(c['base_url'])} not reachable{hint}")
            continue
        if ctx:
            c = {**c, "context_window": int(ctx)}
        print(f"evaluating {c['name']} ({expand(c['model'])}, served context {c['context_window']}) ...")
        r = eval_model(c, tools, cases, reasoning)
        print({k: v for k, v in r.items() if k != "detail"})
        results.append(r)
    ek.write_json(a.out, results)
    print(f"-> {a.out}")


if __name__ == "__main__":
    main()
