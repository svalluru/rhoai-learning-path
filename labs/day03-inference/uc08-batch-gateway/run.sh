#!/usr/bin/env bash
# UC8: Batch Gateway + latency protection on shared GPUs. Three layers:
#   1. Batch Gateway (RHOAI DSC aigateway.batchGateway) - OpenAI Batch API (/v1/files + /v1/batches)
#   2. Kueue - batch *driver* Jobs admitted through a low-priority LocalQueue in ${NS_BATCH}
#   3. InferenceObjectives - request priority at the llm-d Endpoint Picker
#   ./run.sh [--auto]       needs UC7's LLMInferenceService
source "$(cd "$(dirname "$0")/../../.." && pwd)/common/lib.sh"
HERE="$(cd "$(dirname "$0")" && pwd)"
UC7="$HERE/../uc07-llmd-batch"
lab_mode "$@"
require_login

export NS_BATCH="${NS_BATCH:-ai-batch}"
export LLMD_NAME="${LLMD_NAME:-granite-llmd}"
export LLMD_SERVED_NAME="${LLMD_SERVED_NAME:-${SMALL_MODEL_HF_ID}}"
export LLMD_POOL="${LLMD_POOL:-$(oc get inferencepool.inference.networking.k8s.io -n "$NS_MODELS" -o name 2>/dev/null | grep "$LLMD_NAME" | head -1 | cut -d/ -f2)}"
export LLMD_URL="${LLMD_URL:-$(oc get llminferenceservice "$LLMD_NAME" -n "$NS_MODELS" -o jsonpath='{.status.url}' 2>/dev/null)}"
export BATCH_DOCS="${BATCH_DOCS:-500}" BATCH_CONCURRENCY="${BATCH_CONCURRENCY:-32}"
if [[ -z "$LLMD_POOL" ]]; then
  [[ "${SHOW_ALL_STEPS:-0}" == 1 ]] || die "no InferencePool for $LLMD_NAME in $NS_MODELS - run UC7 first (SHOW_ALL_STEPS=1 previews)"
  export LLMD_POOL="${LLMD_NAME}-inference-pool"
fi
export LLMD_URL="${LLMD_URL:-https://inference-gateway.${APPS_DOMAIN}/${NS_MODELS}/${LLMD_NAME}}"

R="$(rel "$(render_dir "$HERE/manifests")")"
log "pool: $LLMD_POOL  endpoint: $LLMD_URL  batch namespace: $NS_BATCH"

# --- layer 3: request priority (works today) ---
step "Create the priority objectives" \
  "InferenceObjectives (llm-d.ai/v1alpha2) on pool ${LLMD_POOL}: interactive (priority 100) and batch (-10). Requests pick one with the x-gateway-inference-objective header; under saturation the EPP serves higher priority first." \
  oc apply -f "$R/02-inferenceobjectives.yaml"
step_sh "Run the latency-protection experiment" \
  "~8 min, from your laptop through the gateway: interactive TTFT with no batch, under an untagged batch flood, and under a flood tagged 'batch'. Report: results/latency/report.md (unprotected p95 high; protected close to baseline)." \
  "$(rel "$HERE/scripts/experiment.sh")"

# --- layer 2: Kueue ---
if [[ "${HAS_KUEUE:-false}" == true || "${SHOW_ALL_STEPS:-0}" == 1 ]]; then
  step_sh "Create the batch namespace and opt it in to Kueue" \
    "Batch drivers live in ${NS_BATCH}, apart from model serving. Red Hat build of Kueue only manages namespaces labelled kueue.openshift.io/managed=true." \
    "oc new-project ${NS_BATCH} >/dev/null 2>&1 || true; oc label ns ${NS_BATCH} kueue.openshift.io/managed=true --overwrite"
  step "Create the Kueue queue" \
    "ResourceFlavor + ClusterQueue inference-batch (4 CPU / 8 Gi for drivers) + LocalQueue batch in ${NS_BATCH} + WorkloadPriorityClass batch-low." \
    oc apply -f "$R/01-kueue-batch-queue.yaml"
  step_sh "Ship the batch scripts to ${NS_BATCH}" "" \
    "oc create configmap batch-scripts -n ${NS_BATCH} --from-file=$(rel "$UC7/scripts/batch_summarize.py") --from-file=data/batch-corpus/generate_corpus.py --dry-run=client -o yaml | oc apply -f -"
  step_sh "Submit two batch drivers through Kueue" \
    "Both Jobs start suspended; Kueue admits what fits the ClusterQueue quota and keeps the rest pending. Each driver tags its requests 'batch'." \
    "oc create -f $R/03-batch-driver-job.yaml && oc create -f $R/03-batch-driver-job.yaml && oc get workloads -n ${NS_BATCH}"
  step_sh "Watch admission" "ADMITTED flips to True as quota allows; 'oc describe workload' explains waits." \
    "oc get workloads,jobs -n ${NS_BATCH} -w"
else
  warn "Kueue is not installed (HAS_KUEUE=false): skipping the Kueue layer. Install it with UC1 (+ DSC patch kueue: Unmanaged)."
fi

# --- layer 1: Batch Gateway ---
if [[ "${DSC_BATCH_GATEWAY:-}" == Managed || "${SHOW_ALL_STEPS:-0}" == 1 ]]; then
  step_sh "Find what the Batch Gateway component created" \
    "RHOAI 3.5.6 ships it as llm-d batch-gateway (operator, apiserver, processor, gc). Look for its CRD/route; set BATCH_GATEWAY_URL to the apiserver's /v1 URL." \
    "oc api-resources | grep -i batch; oc get pods,svc,route -n redhat-ods-applications | grep -i batch"
  step_sh "Submit the corpus as an OpenAI Batch job" \
    "Uploads a JSONL of 500 chat requests (/v1/files), creates a batch (/v1/batches) and polls until done; the gateway meters it into llm-d." \
    "source .venv/bin/activate 2>/dev/null || true; python3 data/batch-corpus/generate_corpus.py --count 500 >/dev/null; BATCH_GATEWAY_URL=\${BATCH_GATEWAY_URL:?set it from the previous step} LLM_API_KEY=none python3 $(rel "$HERE/scripts/submit_batch.py") --model ${LLMD_SERVED_NAME}"
else
  warn "Batch Gateway not enabled (DSC aigateway.batchGateway). Enable it with UC1's DSC patch to do the Batch API part."
fi
