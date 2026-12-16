#!/usr/bin/env python3
"""Answer-quality gate over data/policies/qa.jsonl: retrieval hit rate (expected source doc
cited) and keyword overlap with the reference answer. Run before promoting a new model,
prompt, or chunking change.

  python quality_gate.py --url https://<route> --min-hit-rate 0.8
"""
import argparse
import json
import os
import re
import sys
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[2]


def tokens(s: str) -> set[str]:
    return {t for t in re.findall(r"[a-z0-9]+", s.lower()) if len(t) > 2}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", required=True)
    ap.add_argument("--qa", default=str(ROOT / "data/policies/qa.jsonl"))
    ap.add_argument("--min-hit-rate", type=float, default=0.8)
    ap.add_argument("--min-overlap", type=float, default=0.3)
    ap.add_argument("--out", default="results/quality-gate.json")
    a = ap.parse_args()
    headers = {"Authorization": f"Bearer {os.environ['CLIENT_KEY']}"} if os.getenv("CLIENT_KEY") else {}
    rows = [json.loads(line) for line in Path(a.qa).read_text().splitlines() if line.strip()]
    hits, overlaps, details = 0, [], []
    with httpx.Client(verify=False, timeout=200, headers=headers) as c:
        errors = 0
        for row in rows:
            try:
                resp = c.post(f"{a.url.rstrip('/')}/v1/ask", json={"question": row["question"]})
                r = resp.json() if resp.status_code == 200 else {"answer": f"HTTP {resp.status_code}"}
                errors += resp.status_code != 200
            except httpx.HTTPError as e:  # one bad request must not hide the other results
                r, errors = {"answer": f"error: {type(e).__name__}"}, errors + 1
            cited = {x["doc"] for x in r.get("citations", [])}
            hit = Path(row["source_doc"]).name in cited
            ref = tokens(row["answer"])
            ov = len(ref & tokens(r.get("answer", ""))) / max(len(ref), 1)
            hits += hit
            overlaps.append(ov)
            details.append({"q": row["question"], "hit": hit, "overlap": round(ov, 2), "answer": r.get("answer", "")[:200]})
    res = {"n": len(rows), "errors": errors, "hit_rate": round(hits / len(rows), 3),
           "mean_overlap": round(sum(overlaps) / len(rows), 3)}
    res["pass"] = res["hit_rate"] >= a.min_hit_rate and res["mean_overlap"] >= a.min_overlap
    Path(a.out).parent.mkdir(parents=True, exist_ok=True)
    Path(a.out).write_text(json.dumps({**res, "details": details}, indent=2))
    print(json.dumps(res, indent=2))
    sys.exit(0 if res["pass"] else 1)


if __name__ == "__main__":
    main()
