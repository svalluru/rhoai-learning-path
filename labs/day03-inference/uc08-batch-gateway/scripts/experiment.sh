#!/usr/bin/env bash
# Latency-protection experiment (~8 min): interactive TTFT with no batch, under an untagged batch
# flood, and under a flood tagged low-priority (interactive tagged high). Needs UC7's llm-d service.
source "$(cd "$(dirname "$0")/../../../.." && pwd)/common/lib.sh"
HERE="$(cd "$(dirname "$0")/.." && pwd)"
UC7="$HERE/../uc07-llmd-batch"
require_login
LLMD_NAME="${LLMD_NAME:-granite-llmd}"
LLMD_URL="$(oc get llminferenceservice "$LLMD_NAME" -n "$NS_MODELS" -o jsonpath='{.status.url}')"
[[ -n "$LLMD_URL" ]] || die "LLMInferenceService $LLMD_NAME has no status.url - run UC7 first"
export LLM_BASE_URL="$LLMD_URL/v1" LLM_MODEL="${LLMD_SERVED_NAME:-$SMALL_MODEL_HF_ID}" LLM_API_KEY=none
CONC="${EXPERIMENT_BATCH_CONCURRENCY:-128}"
py_env
python3 "$REPO_ROOT/data/batch-corpus/generate_corpus.py" --count 500 >/dev/null
BATCH_ARGS=(--input "$REPO_ROOT/data/batch-corpus/docs" --concurrency "$CONC" --max-tokens 400)
log "phase 1/3: baseline (no batch)"
python3 "$HERE/scripts/latency_probe.py" --phase baseline --duration 120
log "phase 2/3: batch flood (concurrency $CONC), no priority"
python3 "$UC7/scripts/batch_summarize.py" "${BATCH_ARGS[@]}" --output "$HERE/results/unprotected" & B=$!
sleep 20; python3 "$HERE/scripts/latency_probe.py" --phase unprotected --duration 120; kill $B 2>/dev/null || true
log "phase 3/3: batch tagged 'batch' (priority -10), interactive tagged 'interactive' (100)"
python3 "$UC7/scripts/batch_summarize.py" "${BATCH_ARGS[@]}" --output "$HERE/results/protected" \
  --header x-gateway-inference-objective=batch & B=$!
sleep 20; python3 "$HERE/scripts/latency_probe.py" --phase protected --duration 120 \
  --header x-gateway-inference-objective=interactive; kill $B 2>/dev/null || true
python3 "$HERE/scripts/latency_probe.py" --report
