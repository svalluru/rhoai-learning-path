#!/usr/bin/env python3
"""Pull TrustyAI LMEvalJob results into results/lmeval.json as flat {"task.metric": value}."""
import argparse
import json
import subprocess

import _path
import evalkit as ek


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--name", default="predeploy-gate")
    ap.add_argument("--namespace", default=__import__("os").environ.get("NS_EVAL", "ai-eval"))
    ap.add_argument("--out", default=str(_path.RESULTS / "lmeval.json"))
    a = ap.parse_args()
    job = json.loads(subprocess.check_output(["oc", "get", "lmevaljob", a.name, "-n", a.namespace, "-o", "json"]))
    st = job.get("status", {})
    if st.get("state") != "Complete":
        raise SystemExit(f"LMEvalJob {a.name} state={st.get('state')} reason={st.get('reason')}")
    raw = json.loads(st["results"])
    flat = {}
    for task, metrics in raw.get("results", {}).items():
        for k, v in metrics.items():
            if isinstance(v, (int, float)) and "stderr" not in k:
                flat[f"{task}.{k.split(',')[0]}"] = v   # 'acc,none' -> 'acc'
    ek.write_json(a.out, flat)
    print(json.dumps(flat, indent=1))


if __name__ == "__main__":
    main()
