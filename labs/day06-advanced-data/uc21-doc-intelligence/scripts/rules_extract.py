#!/usr/bin/env python3
"""Baselines: template/regex extraction on text from (a) Tesseract OCR of rasterised pages, or
(b) the PDF text layer. This is the "basic OCR" comparison point.

  python rules_extract.py --source ocr     # needs tesseract + poppler binaries (pdf2image, pytesseract)
  python rules_extract.py --source text    # pypdf text layer
"""
import argparse
import json
from pathlib import Path

import _path
import invoice_schema as sch
import ragkit as rk

INV = rk.DATA_DIR / "invoices" / "out"


def page_text(pdf: Path, source: str) -> str:
    if source == "ocr":
        import pytesseract
        from pdf2image import convert_from_path
        return "\n".join(pytesseract.image_to_string(img, config="--psm 6") for img in convert_from_path(str(pdf), dpi=200))
    from pypdf import PdfReader
    return "\n".join(p.extract_text() or "" for p in PdfReader(str(pdf)).pages)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--source", choices=["ocr", "text"], default="ocr")
    ap.add_argument("--invoices", default=str(INV))
    ap.add_argument("--limit", type=int)
    a = ap.parse_args()
    gt = [json.loads(x) for x in open(Path(a.invoices) / "ground_truth.jsonl")][: a.limit]
    out = _path.RESULTS / f"pred_{a.source}_rules.jsonl"
    with open(out, "w") as f:
        for g in gt:
            pred = sch.rule_extract(page_text(Path(a.invoices) / g["file"], a.source))
            pred["file"] = g["file"]
            f.write(json.dumps(pred) + "\n")
    print(f"{len(gt)} invoices -> {out}")


if __name__ == "__main__":
    main()
