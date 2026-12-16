#!/usr/bin/env python3
"""Score every results/pred_*.jsonl against ground truth: per-field accuracy, line-item F1,
document-level 'all header fields correct' rate. Writes results/scores.md.
"""
import argparse
import json
from collections import defaultdict
from pathlib import Path

import _path
import invoice_schema as sch
import ragkit as rk


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--invoices", default=str(rk.DATA_DIR / "invoices" / "out"))
    a = ap.parse_args()
    gt = {g["file"]: g for g in map(json.loads, open(Path(a.invoices) / "ground_truth.jsonl"))}
    preds = sorted(_path.RESULTS.glob("pred_*.jsonl"))
    if not preds:
        raise SystemExit("no results/pred_*.jsonl yet - run an extractor first")
    table, layout_rows = [], []
    for pf in preds:
        rows = [json.loads(x) for x in open(pf)]
        field_ok, doc_ok, li, by_layout = defaultdict(int), 0, [], defaultdict(list)
        for p in rows:
            g = gt[p["file"]]
            oks = {f: sch.field_equal(f, p.get(f), g[f]) for f in sch.HEADER_FIELDS}
            for f, ok in oks.items():
                field_ok[f] += ok
            doc_ok += all(oks.values())
            li.append(sch.line_items_f1(p.get("line_items") or [], g["line_items"]))
            by_layout[g["layout"]].append(sum(oks.values()) / len(oks))
        n = len(rows)
        method = pf.stem.replace("pred_", "")
        field_acc = sum(field_ok.values()) / (n * len(sch.HEADER_FIELDS))
        table.append((method, n, field_acc, sum(li) / n, doc_ok / n, {f: field_ok[f] / n for f in sch.HEADER_FIELDS}))
        layout_rows.append((method, {k: sum(v) / len(v) for k, v in by_layout.items()}))
    md = ["# UC21 extraction accuracy", "", "| Method | Docs | Field accuracy | Line-item F1 | Docs 100% correct |",
          "|---|---:|---:|---:|---:|"]
    md += [f"| {m} | {n} | {fa:.1%} | {lf:.1%} | {dc:.1%} |" for m, n, fa, lf, dc, _ in table]
    md += ["", "## Per-field accuracy", "", "| Method | " + " | ".join(sch.HEADER_FIELDS) + " |",
           "|---|" + "---:|" * len(sch.HEADER_FIELDS)]
    md += [f"| {m} | " + " | ".join(f"{pf[f]:.0%}" for f in sch.HEADER_FIELDS) + " |" for m, *_, pf in table]
    md += ["", "## Field accuracy by layout", "", "| Method | classic | modern | statement |", "|---|---:|---:|---:|"]
    md += [f"| {m} | " + " | ".join(f"{d[k]:.0%}" if k in d else "-" for k in ("classic", "modern", "statement")) + " |"
           for m, d in layout_rows]
    (_path.RESULTS / "scores.md").write_text("\n".join(md) + "\n")
    print("\n".join(md))


if __name__ == "__main__":
    main()
