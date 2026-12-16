#!/usr/bin/env python3
"""Render LMEvalJob + GuideLLM Job manifests from gallery.yaml x models.yaml (multi-doc YAML to stdout).

  python render_jobs.py --namespace ai-eval --run-id 202612151200 | oc apply -f -
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
from collections import defaultdict
from pathlib import Path
from string import Template

import yaml

UC = Path(__file__).resolve().parent.parent


def k8s_name(*parts: str, maxlen: int = 63) -> str:
    s = re.sub(r"[^a-z0-9-]+", "-", "-".join(parts).lower()).strip("-")
    if len(s) > maxlen:
        s = s[: maxlen - 9].rstrip("-") + "-" + hashlib.sha1(s.encode()).hexdigest()[:8]
    return s


def _customise(m: dict, doc: str) -> str:
    """Per-model additions the string template can't express: API key from a Secret, gen budget."""
    job = yaml.safe_load(doc)
    if m.get("api_key_secret"):
        env = job["spec"].setdefault("pod", {}).setdefault("container", {}).setdefault("env", [])
        env.append({"name": "OPENAI_API_KEY",
                    "valueFrom": {"secretKeyRef": {"name": m["api_key_secret"], "key": "LLM_API_KEY"}}})
    if m.get("max_gen_toks"):
        job["spec"]["genArgs"] = [{"name": "max_gen_toks", "value": str(m["max_gen_toks"])}]
    return yaml.safe_dump(job, sort_keys=False)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--gallery", default=str(UC / "gallery" / "gallery.yaml"))
    ap.add_argument("--models", default=str(UC / "gallery" / "models.yaml"))
    ap.add_argument("--namespace", default=os.environ.get("NS_EVAL", "ai-eval"))
    ap.add_argument("--run-id", required=True)
    ap.add_argument("--pillars", default="", help="comma list to restrict (default: all)")
    ap.add_argument("--limit", default=None, help="override samples per task")
    a = ap.parse_args()

    gallery = yaml.safe_load(Path(a.gallery).read_text())
    models = yaml.safe_load(os.path.expandvars(Path(a.models).read_text()))["models"]
    lm_tpl = Template((UC / "manifests" / "lmevaljob.tmpl.yaml").read_text())
    gl_tpl = Template((UC / "manifests" / "guidellm-job.tmpl.yaml").read_text())
    d = gallery.get("defaults", {})
    want = {p for p in a.pillars.split(",") if p}
    docs = []
    for m in models:
        label = k8s_name(m["name"])[:63]
        for pillar, spec in gallery["pillars"].items():
            if want and pillar not in want:
                continue
            if "guidellm" in spec:
                if m.get("remote"):
                    continue  # never load-test a shared external endpoint; efficiency = your own GPUs
                g = spec["guidellm"]
                docs.append(gl_tpl.substitute(
                    job_name=k8s_name("eff", m["name"], a.run_id), namespace=a.namespace,
                    model_label=label, run_id=a.run_id, model_name=m["name"],
                    base_url_root=m["base_url"].removesuffix("/v1"), tokenizer=m["tokenizer"],
                    profile=g["profile"], max_seconds=g["max_seconds"], data=g["data"]))
                continue
            groups = defaultdict(list)  # LMEvalJob numFewShot is per job -> group tasks by it
            for t in spec["tasks"]:
                if m.get("logprobs", True) is False and not t.get("generative"):
                    continue  # loglikelihood task on a backend without logprobs
                groups[int(t.get("num_fewshot", d.get("num_fewshot", 0)))].append(t["task"])
            for fs, tasks in groups.items():
                docs.append(_customise(m, lm_tpl.substitute(
                    job_name=k8s_name(pillar[:4], m["name"], f"fs{fs}", a.run_id), namespace=a.namespace,
                    model_label=label, pillar=pillar, run_id=a.run_id,
                    batch_size=d.get("batch_size", "1"), limit=a.limit or d.get("limit", ""),
                    num_fewshot=fs, task_names=json.dumps(tasks), model_name=m["name"],
                    base_url=m["base_url"], tokenizer=m["tokenizer"])))
    # strip template comment headers for cleanliness
    print("\n---\n".join(doc.strip() for doc in docs))


if __name__ == "__main__":
    main()
