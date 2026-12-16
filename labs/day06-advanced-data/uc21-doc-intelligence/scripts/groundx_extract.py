#!/usr/bin/env python3
"""OPTIONAL: GroundX (EyeLevel) document understanding -> LLM field extraction.

GroundX parses complex layouts (tables, multi-column, multi-page) into semantic objects and
retrieves them; the LLM then fills the invoice schema from GroundX's retrieved content. GroundX is
commercial: use the SaaS API (GROUNDX_API_KEY) or the on-prem OpenShift deployment
(GROUNDX_BASE_URL for the self-hosted API).

VERIFY: SDK call names below follow the `groundx` Python SDK (pip install groundx) as documented by
EyeLevel; check them against the SDK version you install.

  GROUNDX_API_KEY=... python groundx_extract.py [--bucket-id N]
"""
import argparse
import json
import os
import time
from pathlib import Path

import _path
import ragkit as rk
from llm_extract import extract

INV = rk.DATA_DIR / "invoices" / "out"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--bucket-id", type=int, help="reuse an existing bucket (skip ingest)")
    ap.add_argument("--invoices", default=str(INV))
    ap.add_argument("--limit", type=int)
    a = ap.parse_args()
    if not os.environ.get("GROUNDX_API_KEY"):
        raise SystemExit("GROUNDX_API_KEY not set - GroundX path is optional; skip it or get a key from EyeLevel")
    from groundx import Document, GroundX  # VERIFY
    kw = {"api_key": os.environ["GROUNDX_API_KEY"]}
    if os.environ.get("GROUNDX_BASE_URL"):
        kw["base_url"] = os.environ["GROUNDX_BASE_URL"]
    gx = GroundX(**kw)
    gt = [json.loads(x) for x in open(Path(a.invoices) / "ground_truth.jsonl")][: a.limit]
    bucket = a.bucket_id
    if not bucket:
        bucket = gx.buckets.create(name=f"uc21-invoices-{int(time.time())}").bucket.bucket_id
        gx.ingest(documents=[Document(bucket_id=bucket, file_name=Path(g["file"]).name,
                                      file_path=str(Path(a.invoices) / g["file"]), file_type="pdf",
                                      search_data={"invoice_file": g["file"]}) for g in gt], wait_for_complete=True)
        print(f"ingested {len(gt)} files into bucket {bucket}")
    cli = rk.llm_client()
    out = _path.RESULTS / "pred_groundx_llm.jsonl"
    with open(out, "w") as f:
        for g in gt:
            res = gx.search.content(id=bucket, query=f"invoice {Path(g['file']).stem} header totals line items",
                                    n=10, filter={"invoice_file": g["file"]})
            pred = extract(cli, res.search.text or "", structured=True)
            pred["file"] = g["file"]
            f.write(json.dumps(pred) + "\n")
    print(f"-> {out}")


if __name__ == "__main__":
    main()
