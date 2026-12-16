#!/usr/bin/env python3
"""Evaluate results/*.json against gate.yaml; write results/gate_report.md; exit 1 on FAIL.

Missing result files make their checks SKIPPED (a required check that is skipped fails the gate
unless --allow-missing).
"""
import argparse
import json
import sys
from datetime import datetime, timezone

import _path
from pathlib import Path
import yaml

SOURCES = {"accuracy": "accuracy.json", "latency": "latency.json", "lmeval": "lmeval.json"}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", default=str(_path.UC_DIR / "gate.yaml"))
    ap.add_argument("--results", default=str(_path.RESULTS))
    ap.add_argument("--allow-missing", action="store_true")
    a = ap.parse_args()
    cfg = yaml.safe_load(open(a.config))
    rows, failed = [], False
    for section, checks in cfg.items():
        path = Path(a.results) / SOURCES[section]
        data = json.loads(path.read_text()) if path.exists() else None
        for metric, rule in checks.items():
            val = None if data is None else data.get(metric)
            if val is None:
                status = "SKIPPED"
                if rule.get("required") and not a.allow_missing:
                    status, failed = "FAIL (missing)", True
            else:
                ok = ("min" not in rule or val >= rule["min"]) and ("max" not in rule or val <= rule["max"])
                status = "PASS" if ok else ("FAIL" if rule.get("required") else "WARN")
                failed |= status == "FAIL"
            bound = f">= {rule['min']}" if "min" in rule else f"<= {rule['max']}"
            rows.append((section, metric, "-" if val is None else val, bound,
                         "yes" if rule.get("required") else "no", status))
    verdict = "FAIL" if failed else "PASS"
    model = next((json.loads((Path(a.results) / f).read_text()).get("model")
                  for f in SOURCES.values() if (Path(a.results) / f).exists()), "unknown")
    lines = [f"# Pre-deployment gate: **{verdict}**", "",
             f"Model: `{model}`  |  Generated: {datetime.now(timezone.utc).isoformat(timespec='seconds')}", "",
             "| Section | Metric | Value | Threshold | Required | Status |", "|---|---|---|---|---|---|"]
    lines += [f"| {s} | {m} | {v} | {b} | {r} | {st} |" for s, m, v, b, r, st in rows]
    report = "\n".join(lines) + "\n"
    (Path(a.results) / "gate_report.md").write_text(report)
    print(report)
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
