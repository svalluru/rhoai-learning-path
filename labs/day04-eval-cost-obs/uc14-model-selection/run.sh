#!/usr/bin/env bash
# UC14 - Model selection matrix for agentic workloads. Runs from your laptop; no cluster objects.
#   ./run.sh          print the walkthrough      ./run.sh --auto   run it
# Candidates (models.yaml): the three remote MaaS models + UC4's local Granite (if port-forwarded).
source "$(cd "$(dirname "$0")/../../.." && pwd)/common/lib.sh"
UC="$(cd "$(dirname "$0")" && pwd)"
source "$(cd "$(dirname "$0")/.." && pwd)/lib/steps.sh"
lab_mode "$@"
cd "$REPO_ROOT"
py_env
S="$(rel "$UC/scripts")"

step_sh "Load the lab environment in your shell" "Exports REMOTE_* (from .env) and LOCAL_* used by models.yaml." \
  "source .venv/bin/activate; set -a; source .env; source common/env.sh; set +a"
if isvc_ready "$NS_MODELS" "$MODEL_NAME"; then
  pf_step "Port-forward the local Granite to include it" "Without it the local candidate is skipped with a hint." \
    "$NS_MODELS" "deploy/${MODEL_NAME}-predictor" 18080:8080
else
  warn "UC4 model not deployed: the matrix covers the three remote models only"
fi
step "Smoke run: 3 cases per model" \
  "Proves every endpoint answers before the full run. Expect Scout to call tools, DeepSeek-R1 to return none (reasoning model; ~20 s per answer), the CPU 70B to be slow." \
  python "$S/evaluate_models.py" --limit 3
step "Full evaluation (tool selection, arguments, JSON validity, reasoning, latency)" \
  "About 20 tool-calling + reasoning cases per model; the CPU model samples 4 (max_cases). Writes results/model_eval.json with per-case detail." \
  python "$S/evaluate_models.py"
step "Build the weighted decision matrix" \
  "Applies weights and hard requirements from models.yaml; writes results/model_matrix.md with the ranking and a failure analysis. Edit the cost placeholders for the remote models first." \
  python "$S/build_matrix.py"
step_sh "Read it" "Pick the model for the Day 7 agents; Scout is the default in common/env.sh (LLM_MODEL)." \
  "cat $(rel "$UC")/results/model_matrix.md"
