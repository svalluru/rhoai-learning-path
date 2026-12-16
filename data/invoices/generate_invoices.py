#!/usr/bin/env python3
"""Generate synthetic invoice PDFs with varied layouts plus ground-truth JSON.

Layouts:
  classic   - header block, single line-item table, totals box
  modern    - two-column header (vendor right), shaded table, notes, remit-to block
  statement - account statement style: summary table first, line items second,
              and a second page when there are many items

Output (default ./out):
  out/pdf/INV-xxxx.pdf
  out/ground_truth.jsonl   one JSON object per invoice (see FIELDS below)

Usage: python generate_invoices.py --count 40 --seed 7 --out out
"""
import argparse
import json
import random
from datetime import date, timedelta
from pathlib import Path

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4, LETTER
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import (PageBreak, Paragraph, SimpleDocTemplate, Spacer,
                                Table, TableStyle)

FIELDS = ["invoice_number", "invoice_date", "due_date", "vendor_name", "customer_name",
          "po_number", "currency", "subtotal", "tax_rate", "tax", "total", "line_items"]

VENDORS = ["Corvid Data Systems Ltd", "Bluefin Office Supply Co", "Northwind Cloud Services",
           "Harbor Facilities Management", "Pinecrest Legal LLP", "Atlas Courier Group",
           "Quantum Print & Mail", "Silverline Telecom", "Ironbridge Security Services"]
CUSTOMERS = ["Acme Financial - Accounts Payable", "Halcyon Bank Ltd", "Lumen Payments Ltd",
             "Halcyon Insurance Ltd"]
ITEMS = [("Core banking support - monthly", 1500, 9000), ("Cloud compute hours (vCPU-h)", 0.04, 0.12),
         ("Object storage (GB-month)", 0.02, 0.05), ("Toner cartridge, black", 45, 95),
         ("A4 paper, case of 10 reams", 38, 60), ("On-site security guard (hour)", 28, 45),
         ("Courier delivery, same day", 22, 80), ("Legal advisory (hour)", 220, 480),
         ("Fiber circuit 1 Gbps - monthly", 900, 2400), ("Janitorial services - monthly", 1800, 5200),
         ("Laptop docking station", 140, 260), ("Statement printing (per 1,000)", 85, 140)]
CURRENCIES = [("USD", "$"), ("EUR", "EUR "), ("GBP", "GBP ")]
TAX_RATES = [0.0, 0.05, 0.08, 0.2]


def money(sym, v):
    return f"{sym}{v:,.2f}"


def make_invoice(rng: random.Random, idx: int) -> dict:
    inv_date = date(2026, 1, 1) + timedelta(days=rng.randint(0, 300))
    terms = rng.choice([15, 30, 45, 60])
    cur, sym = rng.choice(CURRENCIES)
    lines = []
    for _ in range(rng.randint(2, 18)):
        desc, lo, hi = rng.choice(ITEMS)
        qty = rng.choice([1, 1, 2, 3, 5, 10, 25, 120, 500]) if hi < 1 else rng.choice([1, 1, 2, 3, 4, 8, 12])
        price = round(rng.uniform(lo, hi), 2)
        lines.append({"description": desc, "quantity": qty, "unit_price": price,
                      "amount": round(qty * price, 2)})
    subtotal = round(sum(li["amount"] for li in lines), 2)
    rate = rng.choice(TAX_RATES)
    tax = round(subtotal * rate, 2)
    return {
        "invoice_number": f"INV-{2026}{idx:04d}",
        "invoice_date": inv_date.isoformat(),
        "due_date": (inv_date + timedelta(days=terms)).isoformat(),
        "vendor_name": rng.choice(VENDORS),
        "customer_name": rng.choice(CUSTOMERS),
        "po_number": f"PO-{rng.randint(100000, 999999)}" if rng.random() > 0.2 else None,
        "currency": cur,
        "subtotal": subtotal,
        "tax_rate": rate,
        "tax": tax,
        "total": round(subtotal + tax, 2),
        "line_items": lines,
        "_symbol": sym,
        "_terms": terms,
    }


def fmt_date(d: str, style: int) -> str:
    y, m, dd = d.split("-")
    months = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
    return [d, f"{dd}/{m}/{y}", f"{months[int(m) - 1]} {int(dd)}, {y}"][style]


def build_pdf(inv: dict, path: Path, layout: str, rng: random.Random):
    ss = getSampleStyleSheet()
    sym = inv["_symbol"]
    ds = rng.randint(0, 2)  # date style varies to stress extraction
    page = rng.choice([A4, LETTER])
    doc = SimpleDocTemplate(str(path), pagesize=page, leftMargin=18 * mm, rightMargin=18 * mm,
                            topMargin=15 * mm, bottomMargin=15 * mm,
                            title=inv["invoice_number"], author=inv["vendor_name"])
    story = []
    item_rows = [["Description", "Qty", "Unit price", "Amount"]] + [
        [li["description"], str(li["quantity"]), money(sym, li["unit_price"]), money(sym, li["amount"])]
        for li in inv["line_items"]]
    totals = [["Subtotal", money(sym, inv["subtotal"])],
              [f"Tax ({inv['tax_rate'] * 100:.0f}%)", money(sym, inv["tax"])],
              ["Total due", money(sym, inv["total"])]]
    po = inv["po_number"] or "N/A"

    if layout == "classic":
        story += [Paragraph(f"<b>{inv['vendor_name']}</b>", ss["Title"]),
                  Paragraph("INVOICE", ss["Heading2"]),
                  Paragraph(f"Invoice No: {inv['invoice_number']}<br/>Invoice Date: {fmt_date(inv['invoice_date'], ds)}"
                            f"<br/>Due Date: {fmt_date(inv['due_date'], ds)}<br/>PO Number: {po}", ss["Normal"]),
                  Spacer(1, 6 * mm),
                  Paragraph(f"<b>Bill To:</b> {inv['customer_name']}", ss["Normal"]), Spacer(1, 6 * mm)]
        t = Table(item_rows, colWidths=[90 * mm, 15 * mm, 30 * mm, 35 * mm])
        t.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), 0.5, colors.grey),
                               ("BACKGROUND", (0, 0), (-1, 0), colors.lightgrey),
                               ("ALIGN", (1, 1), (-1, -1), "RIGHT")]))
        story += [t, Spacer(1, 5 * mm)]
        tt = Table(totals, colWidths=[40 * mm, 35 * mm], hAlign="RIGHT")
        tt.setStyle(TableStyle([("BOX", (0, 0), (-1, -1), 1, colors.black),
                                ("FONTNAME", (0, 2), (-1, 2), "Helvetica-Bold")]))
        story += [tt, Spacer(1, 6 * mm),
                  Paragraph(f"Currency: {inv['currency']}. Payment terms: Net {inv['_terms']}.", ss["Italic"])]

    elif layout == "modern":
        hdr = Table([[Paragraph(f"<b>Bill To</b><br/>{inv['customer_name']}<br/>Ref: {po}", ss["Normal"]),
                      Paragraph(f"<b>{inv['vendor_name']}</b><br/>Tax invoice<br/>#{inv['invoice_number']}", ss["Normal"])]],
                    colWidths=[85 * mm, 85 * mm])
        hdr.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP"), ("ALIGN", (1, 0), (1, 0), "RIGHT")]))
        meta = Table([["Issued", fmt_date(inv["invoice_date"], ds), "Payable by", fmt_date(inv["due_date"], ds),
                       "Currency", inv["currency"]]])
        meta.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, -1), colors.whitesmoke),
                                  ("FONTSIZE", (0, 0), (-1, -1), 8)]))
        t = Table(item_rows, colWidths=[85 * mm, 15 * mm, 32 * mm, 38 * mm], repeatRows=1)
        t.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#1f3a5f")),
                               ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                               ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#eef2f7")]),
                               ("ALIGN", (1, 1), (-1, -1), "RIGHT")]))
        tt = Table(totals, colWidths=[45 * mm, 38 * mm], hAlign="RIGHT")
        tt.setStyle(TableStyle([("LINEABOVE", (0, 2), (-1, 2), 1, colors.black),
                                ("FONTNAME", (0, 2), (-1, 2), "Helvetica-Bold")]))
        story += [hdr, Spacer(1, 4 * mm), meta, Spacer(1, 6 * mm), t, Spacer(1, 4 * mm), tt, Spacer(1, 8 * mm),
                  Paragraph("Notes: Please quote the invoice number on your remittance. "
                            "Late payments may incur interest of 1.5% per month.", ss["Normal"]),
                  Paragraph(f"Remit to: {inv['vendor_name']}, Account 00{rng.randint(1000000, 9999999)}", ss["Normal"])]

    else:  # statement
        story += [Paragraph(f"{inv['vendor_name']} - Statement of Charges", ss["Heading1"]),
                  Paragraph(f"Customer: {inv['customer_name']}", ss["Normal"])]
        summ = Table([["Document", "Date", "Due", "Customer PO", "Amount due"],
                      [inv["invoice_number"], fmt_date(inv["invoice_date"], ds), fmt_date(inv["due_date"], ds),
                       po, f"{inv['currency']} {inv['total']:,.2f}"]])
        summ.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), 0.25, colors.black),
                                  ("BACKGROUND", (0, 0), (-1, 0), colors.beige)]))
        story += [Spacer(1, 4 * mm), summ, Spacer(1, 6 * mm),
                  Paragraph(f"Charges before tax: {money(sym, inv['subtotal'])}; "
                            f"tax at {inv['tax_rate'] * 100:.0f}%: {money(sym, inv['tax'])}.", ss["Normal"])]
        if len(inv["line_items"]) > 10:
            story.append(PageBreak())
        story += [Paragraph("Itemised charges", ss["Heading3"])]
        t = Table(item_rows, colWidths=[90 * mm, 15 * mm, 30 * mm, 35 * mm], repeatRows=1)
        t.setStyle(TableStyle([("LINEBELOW", (0, 0), (-1, 0), 1, colors.black),
                               ("ALIGN", (1, 1), (-1, -1), "RIGHT"), ("FONTSIZE", (0, 0), (-1, -1), 8)]))
        story.append(t)

    doc.build(story)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--count", type=int, default=40)
    ap.add_argument("--seed", type=int, default=7)
    ap.add_argument("--out", default=str(Path(__file__).parent / "out"))
    a = ap.parse_args()
    rng = random.Random(a.seed)
    out = Path(a.out)
    (out / "pdf").mkdir(parents=True, exist_ok=True)
    layouts = ["classic", "modern", "statement"]
    with open(out / "ground_truth.jsonl", "w") as gt:
        for i in range(1, a.count + 1):
            inv = make_invoice(rng, i)
            layout = layouts[i % 3]
            build_pdf(inv, out / "pdf" / f"{inv['invoice_number']}.pdf", layout, rng)
            rec = {k: inv[k] for k in FIELDS}
            rec["file"] = f"pdf/{inv['invoice_number']}.pdf"
            rec["layout"] = layout
            gt.write(json.dumps(rec) + "\n")
    print(f"wrote {a.count} invoices to {out}")


if __name__ == "__main__":
    main()
