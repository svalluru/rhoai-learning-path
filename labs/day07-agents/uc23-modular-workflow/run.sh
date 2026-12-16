#!/usr/bin/env bash
# UC23: monolithic prompt vs modular agentic workflow, run from your workstation against LLM_BASE_URL
# (the remote MaaS model by default - no cluster objects needed).
#   ./run.sh          prepare (Python venv) + print the walkthrough
#   ./run.sh --auto   run it all
source "$(cd "$(dirname "$0")/../../.." && pwd)/common/lib.sh"
lab_mode "$@"
HERE="$(cd "$(dirname "$0")" && pwd)"; U="$(rel "$HERE")"
cd "$REPO_ROOT"
envcmd() { printf "bash -c 'source common/env.sh && %s'" "$1"; }
py_env
mkdir -p results

step_sh "Compare both designs on 12 labelled IT tickets (2 runs each)" \
  "Monolithic = one prompt does classification, priority, escalation and reply. Modular = classify -> prioritise -> escalate -> reply, each a small validated step. Look at schema_valid_rate, task_success_rate and latency: modular costs ~3x the LLM calls; whether it wins on accuracy depends on the model - with ${LLM_MODEL} both are usually schema-valid, so watch escalate_acc and consistency between runs." \
  "$(envcmd ".venv/bin/python $U/scripts/compare.py --runs 2 --out results/uc23-comparison.json | tee results/uc23-comparison.md")"

step_sh "Repeat with guided decoding (vLLM guided_json) for the structured parts" \
  "Constrains generation to the JSON schema server-side (the MaaS gateway passes it through - checked). Schema failures should drop to zero; compare task_success_rate with the previous run." \
  "$(envcmd ".venv/bin/python $U/scripts/compare.py --runs 1 --guided --out results/uc23-guided.json")"

step_sh "Optional: add an LLM judge for reply quality" \
  "Adds reply_quality_1to5 (extra LLM calls). Useful when both designs score the same on the structured fields." \
  "$(envcmd ".venv/bin/python $U/scripts/compare.py --runs 1 --judge --out results/uc23-judge.json")"
