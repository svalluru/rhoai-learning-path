#!/usr/bin/env bash
# UC17 - Compliance assistant: optimise retrieval over the regulatory corpus, then evaluate answers.
#   ./run.sh          print the walkthrough      ./run.sh --auto   run it
# Laptop-only: reuses UC16's sweep and the remote model; no cluster objects.
source "$(cd "$(dirname "$0")/../../.." && pwd)/common/lib.sh"
UC="$(cd "$(dirname "$0")" && pwd)"
source "$UC/../lib/steps.sh"
lab_mode "$@"
cd "$REPO_ROOT"
py_env
S="$(rel "$UC/scripts")"
U16="$(rel "$REPO_ROOT/labs/day05-rag/uc16-autorag/scripts")"
OUT="$(rel "$UC")/results"

step_sh "Load the lab environment in your shell" "Venv + LLM_* (remote model answers and judges)." \
  "source .venv/bin/activate; set -a; source .env; source common/env.sh; set +a"
step_sh "Skim the corpus" "5 synthetic regulations from a fictional regulator (AFSA); 21 QA pairs with the source document." \
  "ls data/regulations && head -c 600 data/regulations/*.md | head -30"
step "Optimise retrieval for this corpus (AutoRAG-style sweep)" \
  "Legal text has long numbered sections, so the winner usually differs from the policy corpus. Writes $OUT/pattern.json." \
  python "$U16/autorag_sweep.py" --corpus data/regulations --qa data/regulations/qa.jsonl --out-dir "$OUT"
step "Evaluate the assistant (retrieval precision/recall, citations, abstention, judge)" \
  "Abstention matters for compliance: questions outside the corpus must get 'not found', not a guess. Results in $OUT/compliance_eval.json." \
  python "$S/evaluate.py" --pattern "$OUT/pattern.json" --judge
step "Ask it something" "Answers cite the regulation section; try an out-of-scope question too." \
  python "$S/assistant.py" --pattern "$OUT/pattern.json" "What is the deadline for reporting a material data breach to the regulator?"
step_sh "(optional) Platform AutoRAG on this corpus" \
  "Same as UC16 with prefix 'regulations': CORPUS=data/regulations AUTORAG_PREFIX=regulations labs/day05-rag/uc16-autorag/run.sh, then create the run in the dashboard." \
  "CORPUS=data/regulations AUTORAG_PREFIX=regulations labs/day05-rag/uc16-autorag/run.sh"
