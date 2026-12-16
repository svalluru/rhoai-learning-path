# UC21 — Document Intelligence: Beyond OCR (GroundX and docling)

**Goal:** extract structured data from complex billing documents (tables, two-column headers, multi-page statements, mixed date formats) and quantify the gain over basic OCR plus templates.

## Methods compared
| Method | Script | How it works |
|---|---|---|
| `ocr_rules` | `rules_extract.py --source ocr` | Tesseract OCR of rasterised pages, then regex/template rules (the "basic OCR" baseline) |
| `text_rules` | `rules_extract.py --source text` | PDF text layer, then the same rules (isolates OCR noise from template brittleness) |
| `docling-serve_llm` | `llm_extract.py` | docling (layout plus table structure to Markdown), then LLM with a JSON-schema structured output |
| `groundx_llm` (optional) | `groundx_extract.py` | GroundX ingest (layout-aware semantic objects) and retrieval, then LLM schema filling |

Dataset: `data/invoices/generate_invoices.py` writes N invoices in three layouts with up to 18 line items, plus `ground_truth.jsonl`.

Verified on the remote Scout: `json_schema` structured output works, giving 100% field accuracy on a 2-invoice smoke test. docling-serve is pinned to the CPU image `docling-serve-cpu:v1.43.0` because this lab needs no GPU.

## GroundX
GroundX by EyeLevel is a commercial document-understanding platform. It is available as SaaS or deployable on OpenShift with its Helm charts, and is the subject of the "98% billing accuracy" article. It is optional here: set `GROUNDX_API_KEY` (and `GROUNDX_BASE_URL` for a self-hosted API) to include it. The SDK calls are marked VERIFY in the script. Without GroundX, the docling+LLM path shows the same principle: parse layout first, then extract with a model constrained to a schema.

## Walkthrough
`./run.sh` does the plumbing (namespace `ai-data`, rendered manifests, venv + pypdf) and prints these steps for you to run; `./run.sh --auto` runs them unattended. Run the commands from the repo root, in one shell.

1. **Load the lab environment in your shell**
   Venv + LLM_* + docling-serve through the port-forward.
   ```bash
   source .venv/bin/activate; set -a; source .env; source common/env.sh; set +a; export DOCLING_URL=http://localhost:15001
   ```
2. **Generate 30 invoices with ground truth**
   Three layouts (classic table, modern, multi-section statement) as PDFs in data/invoices/out/ (git-ignored) + ground_truth.jsonl.
   ```bash
   python data/invoices/generate_invoices.py --count 30
   ```
3. **Deploy docling-serve (CPU)**
   Layout-aware PDF -> Markdown conversion as a service (tables stay tables).
   ```bash
   oc apply -f labs/day06-advanced-data/uc21-doc-intelligence/rendered/01-docling-serve.yaml
   ```
4. **Wait for docling-serve**
   First start downloads layout models (2-5 min).
   ```bash
   oc get pods -n ai-data -l app=docling-serve -w
   ```
5. **Port-forward docling-serve (separate terminal, leave running)**
   llm_extract.py posts PDFs to localhost:15001.
   ```bash
   oc port-forward -n ai-data svc/docling-serve 15001:5001
   ```
6. **Baseline 1: Tesseract OCR + regex rules**
   What 'basic OCR' gets you: watch vendor names and line items break on the statement layout.
   ```bash
   python labs/day06-advanced-data/uc21-doc-intelligence/scripts/rules_extract.py --source ocr
   ```
7. **Baseline 2: PDF text layer + regex rules**
   No OCR errors, but rules are brittle across layouts.
   ```bash
   python labs/day06-advanced-data/uc21-doc-intelligence/scripts/rules_extract.py --source text
   ```
8. **Document intelligence: docling-serve Markdown + LLM with a JSON schema**
   The model must return the invoice schema (response_format json_schema); compare with --no-structured to see why schema enforcement matters.
   ```bash
   python labs/day06-advanced-data/uc21-doc-intelligence/scripts/llm_extract.py --text-source docling-serve
   ```
9. **Score every method against ground truth**
   Field accuracy, line-item F1, fully-correct documents, and accuracy by layout (results/scores.md).
   ```bash
   python labs/day06-advanced-data/uc21-doc-intelligence/scripts/score.py
   ```

## Scoring (`results/scores.md`)
- Field accuracy across 10 header fields. Dates are normalised to ISO and amounts compared to the cent.
- Line-item F1, matching items by amount and description.
- Docs 100% correct: the share of invoices with every header field right. This is the number that matters for straight-through processing; compare it with the article's 98%.
- A breakdown by layout shows where templates break, typically the statement and modern layouts.

<!-- ui-walkthrough:start -->
## UI walkthrough

Follow these in the browser to see what the lab built. Replace `${APPS_DOMAIN}` with your cluster's apps domain (`common/detect-cluster.sh` writes it to `common/env.local.sh`); the generated `lab-guide.html` shows the links resolved.

1. **OpenShift console:** Console -> ai-data -> Deployment docling-serve. _(checked in the browser on the lab cluster)_
   - Open: `https://console-openshift-console.${APPS_DOMAIN}/k8s/ns/ai-data/deployments/docling-serve`
   - What this step does: docling-serve converts PDFs (tables, layouts) into structured text for extraction.
   - Look for: 1/1 pods Running (CPU image docling-serve-cpu).
   - Expect: Running.
2. **Terminal (repo root):** Generate invoices and score extraction methods.
   - What this step does: Compares extraction methods on invoices with known answers, so you can see the accuracy gain.
   - Input:

     ```bash
     Run the steps from labs/day06-advanced-data/uc21-doc-intelligence/README.md
     ```

   - Expect: LLM extraction 96.7% field accuracy (66.7% documents fully right) vs regex rules 94.0% / 40%.

<!-- ui-walkthrough:end -->

## Checkpoint
- [x] Document intelligence pipeline extracts structured data from complex layouts
- [x] You understand when to use standard RAG vs. GraphRAG vs. document extraction (see the Day 6 README)
