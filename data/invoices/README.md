# Synthetic invoices (UC21 document intelligence)

`generate_invoices.py` creates invoice PDFs in three layouts (classic, modern two-column, multi-page statement), with varied date formats, currencies, tax rates and up to 18 line items. It also writes `out/ground_truth.jsonl` with the exact field values. The output is deterministic for a given `--seed` and is git-ignored.

```bash
pip install reportlab
python data/invoices/generate_invoices.py --count 40 --seed 7
```

Ground-truth record fields: `invoice_number, invoice_date (ISO), due_date (ISO), vendor_name, customer_name, po_number (nullable), currency, subtotal, tax_rate, tax, total, line_items[{description, quantity, unit_price, amount}], file, layout`.
