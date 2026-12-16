#!/usr/bin/env bash
# UC6: quantize the UC4 model to W8A8 INT8, serve it next to the fp16 original on its own L4,
# and benchmark both (latency, throughput, KV-cache headroom, output quality).
#   ./run.sh [--auto]
#   PREBUILT=1 ./run.sh   skip the 20-60 min quantization job and serve Red Hat's published
#                         granite-3.1-8b-instruct-quantized.w8a8 modelcar instead
source "$(cd "$(dirname "$0")/../../.." && pwd)/common/lib.sh"
HERE="$(cd "$(dirname "$0")" && pwd)"
lab_mode "$@"
require_login

export LLMCOMPRESSOR_IMAGE="$(oc get imagestream runtime-pytorch-llmcompressor -n redhat-ods-applications \
  -o jsonpath='{.status.tags[0].items[0].dockerImageReference}' 2>/dev/null)"
export LLMCOMPRESSOR_IMAGE="${LLMCOMPRESSOR_IMAGE:-quay.io/modh/training:py311-cuda124-torch251}"
export W8A8_STORAGE_URI="$([[ "${PREBUILT:-0}" == 1 ]] \
  && echo oci://quay.io/redhat-ai-services/modelcar-catalog:granite-3.1-8b-instruct-quantized.w8a8 \
  || echo pvc://quantized-models/granite-w8a8)"

ensure_ns "$NS_MODELS"
isvc_ready "$NS_MODELS" "$MODEL_NAME" || warn "UC4's ${MODEL_NAME} is not Ready - the comparison needs it (run UC4 first)"
# Job (1 GPU, finishes) then the W8A8 InferenceService (1 GPU) alongside UC4's model.
require_gpus 1 "UC6"
R="$(rel "$(render_dir "$HERE/manifests")")"
rm -f "$HERE/rendered/04-guidellm-job.yaml"   # template; per-model copies below
for t in "$MODEL_NAME" "${MODEL_NAME}-w8a8"; do
  TARGET_ISVC="$t" render_tpl "$HERE/manifests/04-guidellm-job.yaml" > "$HERE/rendered/guidellm-$t.yaml"
done
log "W8A8 source: $W8A8_STORAGE_URI"

if [[ "${PREBUILT:-0}" != 1 ]]; then
  step_sh "Ship the quantization script to the cluster" "ConfigMap mounted into the Job." \
    "oc create configmap quantize-scripts -n ${NS_MODELS} --from-file=$(rel "$HERE/scripts/quantize_w8a8.py") --dry-run=client -o yaml | oc apply -f -"
  step "Create the PVC for the quantized model" "" oc apply -f "$R/01-pvc.yaml"
  step "Run the W8A8 quantization Job" \
    "SmoothQuant (moves activation outliers into weights) + GPTQ to INT8 weights and activations, calibrated on 256 UltraChat samples. Uses RHOAI's runtime-pytorch-llmcompressor image; the model is staged in CPU RAM and onloaded layer by layer, so 1 L4 is enough. 20-60 min." \
    oc apply -f "$R/02-quantize-job.yaml"
  step_sh "Follow the job" "Look for calibration progress per layer, then 'saved quantized model'." \
    "oc logs -f job/quantize-w8a8 -n ${NS_MODELS}"
fi
step "Serve the W8A8 model" \
  "InferenceService ${MODEL_NAME}-w8a8 on its own L4 with the same args as UC4." \
  oc apply -f "$R/03-inferenceservice-w8a8.yaml"
step_sh "Wait until both variants are Ready" "" \
  "oc get isvc -n ${NS_MODELS} -w"
step_sh "Compare memory headroom" \
  "vLLM logs the KV-cache it could allocate after loading weights: INT8 weights (~8.5 GB) leave roughly twice the KV cache of fp16 (~16 GB) on the same 24 GB GPU." \
  "for m in ${MODEL_NAME} ${MODEL_NAME}-w8a8; do echo \"== \$m\"; oc logs -n ${NS_MODELS} deploy/\$m-predictor -c kserve-container | grep -iE 'KV cache|Model loading took|memory' | tail -3; done"
step_sh "Benchmark both side by side" \
  "Same prompts, concurrency 8, 3 repeats: TTFT, inter-token latency, tokens/s, plus outputs for a quality check. Writes results/w8a8-vs-fp16*.json/md." \
  "source .venv/bin/activate 2>/dev/null || true; oc port-forward -n ${NS_MODELS} svc/${MODEL_NAME}-predictor 8001:80 >/dev/null & oc port-forward -n ${NS_MODELS} svc/${MODEL_NAME}-w8a8-predictor 8002:80 >/dev/null & sleep 5; python3 $(rel "$HERE/scripts/bench_compare.py") --tag w8a8-vs-fp16 --endpoint fp16=http://localhost:8001/v1,${MODEL_NAME} --endpoint w8a8=http://localhost:8002/v1,${MODEL_NAME}-w8a8; kill %1 %2"
step_sh "Optional: standard load sweep with guidellm" \
  "In-cluster Jobs sweeping request rates against each variant; compare the throughput/latency curves in the logs." \
  "oc apply -f $(rel "$HERE/rendered/guidellm-${MODEL_NAME}.yaml") -f $(rel "$HERE/rendered/guidellm-${MODEL_NAME}-w8a8.yaml") && oc wait job/guidellm-${MODEL_NAME} job/guidellm-${MODEL_NAME}-w8a8 -n ${NS_MODELS} --for=condition=complete --timeout=1800s; oc logs job/guidellm-${MODEL_NAME}-w8a8 -n ${NS_MODELS} | tail -40"
