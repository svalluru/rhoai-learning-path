# UC17 — Compliance Assistant with AutoRAG

**Goal:** a compliance assistant that answers questions about the regulatory corpus with exact figures and checkable citations, and is evaluated on retrieval precision, answer accuracy, citation validity and abstention.

Corpus: `data/regulations/` holds five fictional rules from the "Arvenian Financial Supervisory Authority" (operational resilience, outsourcing, AI model risk, AML, consumer data), plus 21 labelled questions in `qa.jsonl`.

## Walkthrough
`./run.sh` does the plumbing (venv only; no cluster objects) and prints these steps for you to run; `./run.sh --auto` runs them unattended. Run the commands from the repo root, in one shell.

1. **Load the lab environment in your shell**
   Venv + LLM_* (remote model answers and judges).
   ```bash
   source .venv/bin/activate; set -a; source .env; source common/env.sh; set +a
   ```
2. **Skim the corpus**
   5 synthetic regulations from a fictional regulator (AFSA); 21 QA pairs with the source document.
   ```bash
   ls data/regulations && head -c 600 data/regulations/*.md | head -30
   ```
3. **Optimise retrieval for this corpus (AutoRAG-style sweep)**
   Legal text has long numbered sections, so the winner usually differs from the policy corpus. Writes labs/day05-rag/uc17-compliance-assistant/results/pattern.json.
   ```bash
   python labs/day05-rag/uc16-autorag/scripts/autorag_sweep.py --corpus data/regulations --qa data/regulations/qa.jsonl --out-dir labs/day05-rag/uc17-compliance-assistant/results
   ```
4. **Evaluate the assistant (retrieval precision/recall, citations, abstention, judge)**
   Abstention matters for compliance: questions outside the corpus must get 'not found', not a guess. Results in labs/day05-rag/uc17-compliance-assistant/results/compliance_eval.json.
   ```bash
   python labs/day05-rag/uc17-compliance-assistant/scripts/evaluate.py --pattern labs/day05-rag/uc17-compliance-assistant/results/pattern.json --judge
   ```
5. **Ask it something**
   Answers cite the regulation section; try an out-of-scope question too.
   ```bash
   python labs/day05-rag/uc17-compliance-assistant/scripts/assistant.py --pattern labs/day05-rag/uc17-compliance-assistant/results/pattern.json What\ is\ the\ deadline\ for\ reporting\ a\ material\ data\ breach\ to\ the\ regulator\?
   ```
6. **(optional) Platform AutoRAG on this corpus**
   Same as UC16 with prefix 'regulations': CORPUS=data/regulations AUTORAG_PREFIX=regulations labs/day05-rag/uc16-autorag/run.sh, then create the run in the dashboard.
   ```bash
   CORPUS=/Users/svalluru/githubprojs/rhoai-prod-app/data/regulations AUTORAG_PREFIX=regulations labs/day05-rag/uc16-autorag/run.sh
   ```

## Metrics (`results/compliance_eval.json`)
| Metric | Meaning | Target |
|---|---|---|
| precision@k / recall@k / MRR | retrieved chunks come from the right rule | recall >= 0.9 |
| gold_recall | key figures of the reference answer appear in the answer | >= 0.8 |
| has_citation / cites_gold | the answer cites `[n]`, and a cited chunk is from the gold rule | >= 0.9 |
| correct / faithful (`--judge`) | LLM judge versus the reference and the context | >= 0.85 |
| abstention_rate | out-of-scope questions are declined | 1.0 |

<!-- ui-walkthrough:start -->
## UI walkthrough

Follow these in the browser to see what the lab built. Replace `${APPS_DOMAIN}` with your cluster's apps domain (`common/detect-cluster.sh` writes it to `common/env.local.sh`); the generated `lab-guide.html` shows the links resolved.

1. **Terminal (repo root):** Ask the compliance assistant a regulatory question, then an out-of-scope one.
   - What this step does: Shows a RAG assistant that answers only from regulations and refuses everything else: what compliance teams need.
   - Input:

     ```bash
     Run steps 2-3 from labs/day05-rag/uc17-compliance-assistant/README.md
     ```

   - Expect: Correct cited answers (e.g. 72 h / 4 h notification windows); out-of-scope questions are declined every time (judged correct 0.857, faithful 1.0).

<!-- ui-walkthrough:end -->

## Checkpoint
- [x] A compliance assistant answers regulatory questions accurately
