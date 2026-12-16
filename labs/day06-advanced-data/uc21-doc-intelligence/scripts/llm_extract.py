#!/usr/bin/env python3
"""Layout-aware document intelligence: docling converts each PDF to Markdown (tables preserved),
then the LLM fills a JSON schema (vLLM structured outputs via response_format=json_schema).

Text source (first available, override with --text-source):
  docling-serve   DOCLING_URL=http://docling-serve.<ns>.svc:5001   (manifests/01-docling-serve.yaml)
  docling         local `pip install docling`
  text            pypdf text layer (no layout) - for comparison

  python llm_extract.py --text-source docling-serve
"""
import argparse
import json
import os
import re
from pathlib import Path

import _path
import httpx
import invoice_schema as sch
import ragkit as rk

INV = rk.DATA_DIR / "invoices" / "out"
PROMPT = ("Extract the invoice fields from this document. Dates must be YYYY-MM-DD. Amounts are numbers without "
          "currency symbols or thousands separators. po_number is null if absent or N/A. Include every line item.")


def to_markdown(pdf: Path, source: str) -> str:
    if source == "docling-serve":
        # UC21 deploys docling-serve v1.43: /v1/convert/file confirmed in the live test (30/30 PDFs). Check <url>/docs
        # if you pin another version; older builds used /v1alpha/convert/file (set DOCLING_CONVERT_PATH).
        url = os.environ["DOCLING_URL"].rstrip("/") + os.environ.get("DOCLING_CONVERT_PATH", "/v1/convert/file")
        with open(pdf, "rb") as fh:
            r = httpx.post(url, files={"files": (pdf.name, fh, "application/pdf")},
                           data={"to_formats": "md", "do_ocr": "false"}, timeout=300)
        r.raise_for_status()
        return r.json()["document"]["md_content"]
    if source == "docling":
        from docling.document_converter import DocumentConverter
        return DocumentConverter().convert(str(pdf)).document.export_to_markdown()
    from pypdf import PdfReader
    return "\n".join(p.extract_text() or "" for p in PdfReader(str(pdf)).pages)


def extract(cli, text: str, structured: bool) -> dict:
    kwargs = {"response_format": {"type": "json_schema", "json_schema": {"name": "invoice", "schema": sch.JSON_SCHEMA}}} \
        if structured else {}
    txt = rk.chat(cli, rk.llm_model(), temperature=0, max_tokens=2500, **kwargs,
                  messages=[{"role": "system", "content": PROMPT}, {"role": "user", "content": text[:24000]}]) or "{}"
    m = re.search(r"\{.*\}", txt, re.S)
    return json.loads(m.group(0)) if m else {}


def main():
    ap = argparse.ArgumentParser()
    default_src = "docling-serve" if os.environ.get("DOCLING_URL") else "docling"
    ap.add_argument("--text-source", choices=["docling-serve", "docling", "text"], default=default_src)
    ap.add_argument("--no-structured", action="store_true", help="disable json_schema response_format")
    ap.add_argument("--invoices", default=str(INV))
    ap.add_argument("--limit", type=int)
    a = ap.parse_args()
    cli = rk.llm_client()
    gt = [json.loads(x) for x in open(Path(a.invoices) / "ground_truth.jsonl")][: a.limit]
    out = _path.RESULTS / f"pred_{a.text_source}_llm.jsonl"
    with open(out, "w") as f:
        for g in gt:
            try:
                pred = extract(cli, to_markdown(Path(a.invoices) / g["file"], a.text_source), not a.no_structured)
            except Exception as e:  # noqa: BLE001 - keep going, score as a miss
                pred = {"error": str(e)[:200]}
            pred["file"] = g["file"]
            f.write(json.dumps(pred) + "\n")
            print(f"{g['file']}: {'error' if 'error' in pred else 'ok'}")
    print(f"-> {out}")


if __name__ == "__main__":
    main()
