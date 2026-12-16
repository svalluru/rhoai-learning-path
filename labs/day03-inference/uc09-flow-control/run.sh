#!/usr/bin/env bash
# UC9: priority-aware GPU sharing with llm-d flow control on the UC7 LLMInferenceService.
#   ./run.sh [--auto]
source "$(cd "$(dirname "$0")/../../.." && pwd)/common/lib.sh"
HERE="$(cd "$(dirname "$0")" && pwd)"
lab_mode "$@"
require_login

export LLMD_NAME="${LLMD_NAME:-granite-llmd}"
export LLMD_SERVED_NAME="${LLMD_SERVED_NAME:-${SMALL_MODEL_HF_ID}}"
export LLMD_POOL="${LLMD_POOL:-$(oc get inferencepool.inference.networking.k8s.io -n "$NS_MODELS" -o name 2>/dev/null | grep "$LLMD_NAME" | head -1 | cut -d/ -f2)}"
export LLMD_URL="${LLMD_URL:-$(oc get llminferenceservice "$LLMD_NAME" -n "$NS_MODELS" -o jsonpath='{.status.url}' 2>/dev/null)}"
if [[ -z "$LLMD_POOL" ]]; then
  [[ "${SHOW_ALL_STEPS:-0}" == 1 ]] || die "no InferencePool for $LLMD_NAME in $NS_MODELS - run UC7 first (SHOW_ALL_STEPS=1 previews)"
  export LLMD_POOL="${LLMD_NAME}-inference-pool"
fi
export LLMD_URL="${LLMD_URL:-https://inference-gateway.${APPS_DOMAIN}/${NS_MODELS}/${LLMD_NAME}}"
R="$(rel "$(render_dir "$HERE/manifests")")"
DEMO="source .venv/bin/activate 2>/dev/null || true; LLM_BASE_URL=${LLMD_URL}/v1 LLM_MODEL=${LLMD_SERVED_NAME} LLM_API_KEY=none python3 $(rel "$HERE/scripts/priority_demo.py")"

step_sh "Baseline: first-come-first-served" \
  "Before flow control: high- and low-tier clients flood the pool together. With no priority, high-tier TTFT climbs with the low-tier load (results/priority-fcfs.json)." \
  "$DEMO --no-headers"
step "Create the EPP flow-control config" \
  "EndpointPickerConfig with the flowControl feature gate; saturation detection uses the EPP defaults (a saturationDetector block is rejected by this EPP version - verified)." \
  oc apply -f "$R/01-epp-config.yaml"
step "Create the priority objectives" \
  "interactive (100) and batch (0) on ${LLMD_POOL}; clients choose one with the x-gateway-inference-objective header." \
  oc apply -f "$R/03-objectives.yaml"
step "Point the scheduler at the config" \
  "Merge patch: spec.router.scheduler.config.ref -> ConfigMap ${LLMD_NAME}-epp-config. The controller rolls the EPP pod; vLLM pods are not restarted." \
  oc patch llminferenceservice "$LLMD_NAME" -n "$NS_MODELS" --type merge --patch-file "$R/02-llmisvc-flowcontrol-patch.yaml"
step_sh "Confirm the EPP loaded it" \
  "Wait for Ready, then look for flowControl / saturation in the scheduler log (an unknown-field error here means the config keys need adjusting for this EPP version)." \
  "oc wait llminferenceservice/${LLMD_NAME} -n ${NS_MODELS} --for=condition=Ready --timeout=600s; oc logs -n ${NS_MODELS} \$(oc get pods -n ${NS_MODELS} -o name | grep ${LLMD_NAME} | grep -iE 'scheduler|epp' | head -1) --tail=300 | grep -iE 'flow|saturat|config' | head"
step_sh "With priority" \
  "Same load, tiers tagged. High-tier ttft_p95 should drop to near-idle; low-tier latency rises and some low-tier requests may time out - the intended trade (results/priority-priority.json)." \
  "$DEMO"
step "Optional: undo" "Back to the default scheduler config." \
  oc patch llminferenceservice "$LLMD_NAME" -n "$NS_MODELS" --type merge --patch-file "$R/02b-llmisvc-flowcontrol-undo.yaml"
