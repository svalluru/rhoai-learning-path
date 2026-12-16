#!/usr/bin/env bash
# UC21 - Document intelligence: OCR baseline vs docling + LLM structured output (vs GroundX, optional).
#   ./run.sh          prepare (invoices, docling-serve manifest) and print the walkthrough
#   ./run.sh --auto   run it unattended
# The remote model does structured extraction (json_schema response_format, verified with Scout). No GPU.
source "$(cd "$(dirname "$0")/../../.." && pwd)/common/lib.sh"
UC="$(cd "$(dirname "$0")" && pwd)"
source "$UC/../lib/steps.sh"
lab_mode "$@"
require_login
cd "$REPO_ROOT"
ensure_ns "$NS_DATA"
py_env
pip install -q pypdf
R="$(rel "$(render_dir "$UC/manifests")")"
S="$(rel "$UC/scripts")"
export DOCLING_URL=http://localhost:15001

step_sh "Load the lab environment in your shell" "Venv + LLM_* + docling-serve through the port-forward." \
  "source .venv/bin/activate; set -a; source .env; source common/env.sh; set +a; export DOCLING_URL=http://localhost:15001"
step "Generate 30 invoices with ground truth" \
  "Three layouts (classic table, modern, multi-section statement) as PDFs in data/invoices/out/ (git-ignored) + ground_truth.jsonl." \
  python data/invoices/generate_invoices.py --count "${INVOICE_COUNT:-30}"
step "Deploy docling-serve (CPU)" "Layout-aware PDF -> Markdown conversion as a service (tables stay tables)." \
  oc apply -f "$R/01-docling-serve.yaml"
watch_step "Wait for docling-serve" "First start downloads layout models (2-5 min)." \
  "oc get pods -n $NS_DATA -l app=docling-serve -w" "oc rollout status deploy/docling-serve -n $NS_DATA --timeout=10s" 900
pf_step "Port-forward docling-serve" "llm_extract.py posts PDFs to localhost:15001." "$NS_DATA" docling-serve 15001:5001
if command -v tesseract >/dev/null && command -v pdftoppm >/dev/null; then
  step "Baseline 1: Tesseract OCR + regex rules" "What 'basic OCR' gets you: watch vendor names and line items break on the statement layout." \
    python "$S/rules_extract.py" --source ocr
else
  warn "tesseract/poppler not installed (brew install tesseract poppler): the OCR baseline step is omitted"
fi
step "Baseline 2: PDF text layer + regex rules" "No OCR errors, but rules are brittle across layouts." \
  python "$S/rules_extract.py" --source text
step "Document intelligence: docling-serve Markdown + LLM with a JSON schema" \
  "The model must return the invoice schema (response_format json_schema); compare with --no-structured to see why schema enforcement matters." \
  python "$S/llm_extract.py" --text-source docling-serve
if [[ -n "${GROUNDX_API_KEY:-}" ]]; then
  step "GroundX + LLM (commercial)" "Uses GROUNDX_API_KEY; see README." python "$S/groundx_extract.py"
fi
step "Score every method against ground truth" "Field accuracy, line-item F1, fully-correct documents, and accuracy by layout (results/scores.md)." \
  python "$S/score.py"
