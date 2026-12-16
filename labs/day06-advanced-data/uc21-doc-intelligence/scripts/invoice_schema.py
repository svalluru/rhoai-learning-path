"""Invoice field schema, rule-based extractor, normalisation and comparison (shared by UC21 scripts)."""
from __future__ import annotations

import re
from datetime import datetime

HEADER_FIELDS = ["invoice_number", "invoice_date", "due_date", "vendor_name", "customer_name", "po_number",
                 "currency", "subtotal", "tax", "total"]

JSON_SCHEMA = {
    "type": "object",
    "properties": {
        "invoice_number": {"type": "string"}, "invoice_date": {"type": "string", "description": "YYYY-MM-DD"},
        "due_date": {"type": "string", "description": "YYYY-MM-DD"}, "vendor_name": {"type": "string"},
        "customer_name": {"type": "string"}, "po_number": {"type": ["string", "null"]},
        "currency": {"type": "string", "enum": ["USD", "EUR", "GBP"]},
        "subtotal": {"type": "number"}, "tax": {"type": "number"}, "total": {"type": "number"},
        "line_items": {"type": "array", "items": {"type": "object", "properties": {
            "description": {"type": "string"}, "quantity": {"type": "number"},
            "unit_price": {"type": "number"}, "amount": {"type": "number"}},
            "required": ["description", "quantity", "unit_price", "amount"]}},
    },
    "required": HEADER_FIELDS + ["line_items"],
}

_DATE_FORMATS = ["%Y-%m-%d", "%d/%m/%Y", "%b %d, %Y", "%B %d, %Y", "%m/%d/%Y", "%d %b %Y"]
_DATE_RE = r"(\d{4}-\d{2}-\d{2}|\d{2}/\d{2}/\d{4}|[A-Z][a-z]{2} \d{1,2}, \d{4})"
_MONEY = r"(?:USD|EUR|GBP|\$)?\s?([\d,]+\.\d{2})"


def norm_date(s) -> str | None:
    if not s:
        return None
    s = str(s).strip()
    for f in _DATE_FORMATS:
        try:
            return datetime.strptime(s, f).date().isoformat()
        except ValueError:
            continue
    return s


def to_num(s):
    if s is None:
        return None
    try:
        return round(float(str(s).replace(",", "").replace("$", "").strip()), 2)
    except ValueError:
        return None


def norm_str(s) -> str:
    return re.sub(r"[^a-z0-9]", "", str(s or "").lower())


def field_equal(name: str, pred, gold) -> bool:
    if name in ("invoice_date", "due_date"):
        return norm_date(pred) == norm_date(gold)
    if name in ("subtotal", "tax", "total"):
        p = to_num(pred)
        return p is not None and gold is not None and abs(p - gold) < 0.011
    if name == "po_number":
        none_like = lambda v: v in (None, "", "N/A", "n/a", "null")  # noqa: E731
        return (none_like(pred) and none_like(gold)) or norm_str(pred) == norm_str(gold)
    return norm_str(pred) == norm_str(gold)


def line_items_f1(pred: list, gold: list) -> float:
    if not pred and not gold:
        return 1.0
    unmatched = list(gold)
    tp = 0
    for p in pred or []:
        for g in unmatched:
            if abs((to_num(p.get("amount")) or -1) - g["amount"]) < 0.011 and \
                    norm_str(g["description"])[:12] in norm_str(p.get("description")):
                tp += 1
                unmatched.remove(g)
                break
    prec, rec = tp / max(1, len(pred or [])), tp / max(1, len(gold))
    return 2 * prec * rec / (prec + rec) if tp else 0.0


def rule_extract(text: str) -> dict:
    """Regex/heuristic extraction - what template-based OCR pipelines do."""
    t = text.replace(" ", " ")
    out = {k: None for k in HEADER_FIELDS}
    m = re.search(r"INV-\d{8}", t)
    out["invoice_number"] = m.group(0) if m else None
    m = re.search(r"(?:Invoice Date|Issued|Date)\W{0,3}" + _DATE_RE, t)
    out["invoice_date"] = norm_date(m.group(1)) if m else None
    m = re.search(r"(?:Due Date|Payable by|Due)\W{0,3}" + _DATE_RE, t)
    out["due_date"] = norm_date(m.group(1)) if m else None
    if not out["invoice_date"]:  # statement layout: dates in a table row
        ds = re.findall(_DATE_RE, t)
        if len(ds) >= 2:
            out["invoice_date"], out["due_date"] = norm_date(ds[0]), norm_date(ds[1])
    m = re.search(r"(?:PO Number|Ref|Customer PO)\W{0,3}(PO-\d{6}|N/A)", t)
    if m:
        out["po_number"] = None if m.group(1) == "N/A" else m.group(1)
    else:
        m = re.search(r"PO-\d{6}", t)
        out["po_number"] = m.group(0) if m else None
    m = re.search(r"\b(USD|EUR|GBP)\b", t)
    out["currency"] = m.group(1) if m else ("USD" if "$" in t else None)
    for field, pat in (("subtotal", r"(?:Subtotal|Charges before tax)\W{0,3}" + _MONEY),
                       ("tax", r"Tax(?: \(\d+%\))?\W{0,3}" + _MONEY + r"|tax at \d+%:\s?" + _MONEY),
                       ("total", r"(?:Total due|Amount due)[^\d]{0,12}([\d,]+\.\d{2})")):
        m = re.search(pat, t, re.I)
        if m:
            out[field] = to_num(next(g for g in m.groups() if g))
    if out["total"] is None:  # statement summary row: last money value on the INV line
        m = re.search(r"INV-\d{8}.*?([\d,]+\.\d{2})\s*$", t, re.M)
        out["total"] = to_num(m.group(1)) if m else None
    m = re.search(r"(?:Bill To:?|Customer:)\s*\n?\s*([^\n]+)", t)
    out["customer_name"] = m.group(1).strip() if m else None
    if out["customer_name"]:
        out["customer_name"] = re.split(r"\s{2,}|Ref:", out["customer_name"])[0].strip()
    lines = [x.strip() for x in t.splitlines() if x.strip()]
    vendor = None
    for x in lines[:6]:
        if re.search(r"(Ltd|LLP|Co|Inc|Services|Group|Management|Telecom|Mail|Supply)\b", x) and "Bill To" not in x:
            vendor = re.sub(r"\s*-\s*Statement of Charges|Tax invoice.*", "", x).strip()
            break
    out["vendor_name"] = vendor
    items = []
    for x in lines:
        m = re.match(r"^(.+?)\s+(\d+)\s+(?:USD |EUR |GBP |\$)?([\d,]+\.\d{2})\s+(?:USD |EUR |GBP |\$)?([\d,]+\.\d{2})$", x)
        if m and not x.lower().startswith(("subtotal", "total")):
            items.append({"description": m.group(1), "quantity": float(m.group(2)),
                          "unit_price": to_num(m.group(3)), "amount": to_num(m.group(4))})
    out["line_items"] = items
    return out
