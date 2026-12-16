#!/usr/bin/env bash
# UC10: speculative decoding - EAGLE-3 draft head next to its target model, measure the speedup.
#   ./run.sh [--auto]       train an EAGLE-3 speculator for UC4's Granite 8B (1-4 h on one L4)
#   PREBUILT=1 ./run.sh     skip training: Qwen3-8B + Red Hat's published RedHatAI/Qwen3-8B-speculator.eagle3
#   FASTMTP_MODEL_URI=...   also serve a FastMTP checkpoint (method "mtp")
source "$(cd "$(dirname "$0")/../../.." && pwd)/common/lib.sh"
HERE="$(cd "$(dirname "$0")" && pwd)"
BENCH="$(rel "$HERE/../../day02-serving/uc06-w8a8-quantization/scripts/bench_compare.py")"
lab_mode "$@"
require_login

export VLLM_IMAGE="$(oc get template vllm-cuda-runtime-template -n redhat-ods-applications \
  -o jsonpath='{.objects[0].spec.containers[0].image}' 2>/dev/null || echo "$VLLM_IMAGE")"
[[ "$MODEL_URI" == *rhelai1/modelcar-granite-3-1-8b-instruct* ]] \
  && export MODEL_URI="oci://quay.io/redhat-ai-services/modelcar-catalog:granite-3.1-8b-instruct"
export SPEC_TOKENS="${SPEC_TOKENS:-3}" SPEC_NUM_SAMPLES="${SPEC_NUM_SAMPLES:-2000}"
export FASTMTP_MODEL_URI="${FASTMTP_MODEL_URI:-}"
if [[ "${PREBUILT:-0}" == 1 ]]; then
  export SPEC_TARGET_NAME="qwen3-8b" SPEC_TARGET_URI="oci://quay.io/redhat-ai-services/modelcar-catalog:qwen3-8b"
  export SPECULATOR_MODEL="RedHatAI/Qwen3-8B-speculator.eagle3"
  GPUS=2   # baseline + eagle3
else
  export SPEC_TARGET_NAME="$MODEL_NAME" SPEC_TARGET_URI="$MODEL_URI" SPECULATOR_MODEL="/speculator/speculator"
  GPUS=1   # training Job, then the eagle3 model (UC4's model is the baseline)
  isvc_ready "$NS_MODELS" "$MODEL_NAME" || warn "UC4's ${MODEL_NAME} is the baseline and is not Ready"
fi

ensure_ns "$NS_MODELS"
require_gpus "$GPUS" "UC10 ($([[ "${PREBUILT:-0}" == 1 ]] && echo prebuilt || echo trained) mode)"
R="$(rel "$(render_dir "$HERE/manifests")")"
log "target: $SPEC_TARGET_URI  speculator: $SPECULATOR_MODEL  tokens: $SPEC_TOKENS"

step "Create the speculator PVC" "Holds hidden states and the trained draft head (mounted read-only by the serving pod)." \
  oc apply -f "$R/01-pvc.yaml"
if [[ "${PREBUILT:-0}" != 1 ]]; then
  step_sh "Ship the training script" "" \
    "oc create configmap speculator-scripts -n ${NS_MODELS} --from-file=$(rel "$HERE/scripts/train_speculator.sh") --dry-run=client -o yaml | oc apply -f -"
  step "Train the EAGLE-3 speculator" \
    "Stage 1 runs Granite 8B over ${SPEC_NUM_SAMPLES} ShareGPT conversations (1024 tokens) and saves hidden states; stage 2 fits the small draft head on them. Uses the cluster's vLLM image + pip install speculators. 1-4 h on one L4." \
    oc apply -f "$R/02-train-speculator-job.yaml"
  step_sh "Follow training" "The log starts with --help for both entrypoints (flags drift between releases), then data generation and training loss." \
    "oc logs -f job/train-speculator -n ${NS_MODELS}"
else
  step "Deploy the baseline (no speculation)" "Qwen3-8B on one L4." oc apply -f "$R/03b-isvc-baseline-prebuilt.yaml"
fi
step "Deploy target + EAGLE-3 draft head" \
  "vLLM --speculative-config method eagle3, ${SPEC_TOKENS} draft tokens per step: the draft proposes, the target verifies them in one forward pass." \
  oc apply -f "$R/03-isvc-eagle3.yaml"
if [[ -n "$FASTMTP_MODEL_URI" ]]; then
  step "Deploy the FastMTP variant" "Shared multi-token-prediction head (method mtp). Needs another free L4." \
    oc apply -f "$R/04-isvc-fastmtp.yaml"
fi
step_sh "Wait until the variants are Ready" "" "oc get isvc -n ${NS_MODELS} -w"
step_sh "Benchmark: baseline vs EAGLE-3 at concurrency 1 and 16" \
  "Speculation pays off most when decode is memory-bound (low concurrency): expect a clear tokens/s gain at c=1 and a smaller one (or none) at c=16. Results: results/spec-c*.md." \
  "source .venv/bin/activate 2>/dev/null || true; oc port-forward -n ${NS_MODELS} svc/${SPEC_TARGET_NAME}-predictor 8001:80 >/dev/null & oc port-forward -n ${NS_MODELS} svc/${SPEC_TARGET_NAME}-eagle3-predictor 8002:80 >/dev/null & sleep 5; for c in 1 16; do python3 $BENCH --tag spec-c\$c --out-dir $(rel "$HERE/results") --concurrency \$c --repeats 2 --max-tokens 384 --endpoint baseline=http://localhost:8001/v1,${SPEC_TARGET_NAME} --endpoint eagle3=http://localhost:8002/v1,${SPEC_TARGET_NAME}-eagle3; done; kill %1 %2"
step_sh "Acceptance rate" \
  "vLLM's spec-decode metrics: accepted / draft tokens. High acceptance (> ~0.6) is what turns into speedup." \
  "source .venv/bin/activate 2>/dev/null || true; oc port-forward -n ${NS_MODELS} svc/${SPEC_TARGET_NAME}-eagle3-predictor 8002:80 >/dev/null & sleep 3; python3 $(rel "$HERE/scripts/spec_metrics.py") --metrics-url http://localhost:8002/metrics --name eagle3; kill %1"
