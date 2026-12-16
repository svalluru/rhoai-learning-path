#!/usr/bin/env bash
# UC7: llm-d (LLMInferenceService) + batch summarisation of 500 documents.
#   ./run.sh [--auto]
# Uses RHOAI's llm-d gateway (openshift-ingress/openshift-ai-inference). On the lab cluster that gateway
# needs two one-time fixes, printed as the first steps when needed: a TLS certificate (its Secret is
# missing) and allowing routes from the ${NS_MODELS} namespace.
source "$(cd "$(dirname "$0")/../../.." && pwd)/common/lib.sh"
HERE="$(cd "$(dirname "$0")" && pwd)"
lab_mode "$@"
require_login; require_cmd jq

export APPS_DOMAIN="${APPS_DOMAIN:-$(oc get ingresses.config cluster -o jsonpath='{.spec.domain}')}"
export LLMD_NAME="${LLMD_NAME:-granite-llmd}"
export LLMD_MODEL_URI="${LLMD_MODEL_URI:-hf://${SMALL_MODEL_HF_ID}}"   # plan tip: smaller model on Day 3
export LLMD_SERVED_NAME="${LLMD_SERVED_NAME:-${SMALL_MODEL_HF_ID}}"
export LLMD_REPLICAS="${LLMD_REPLICAS:-$(is_sno && echo 1 || echo 2)}"
export LLMD_GPU_UTIL="${LLMD_GPU_UTIL:-0.90}"
export BATCH_DOCS="${BATCH_DOCS:-500}"
export BATCH_CONCURRENCY="${BATCH_CONCURRENCY:-32}"
export INFERENCE_GATEWAY_HOST="$(oc get gateway openshift-ai-inference -n openshift-ingress -o jsonpath='{.spec.listeners[0].hostname}' 2>/dev/null)"
export INFERENCE_GATEWAY_HOST="${INFERENCE_GATEWAY_HOST:-inference-gateway.${APPS_DOMAIN}}"
export GATEWAY_CERT_ISSUER="${GATEWAY_CERT_ISSUER:-$(oc get certificate cert-manager-ingress-cert -n openshift-ingress -o jsonpath='{.spec.issuerRef.name}' 2>/dev/null || true)}"
# status.url of the LLMInferenceService once deployed; known in advance from the route template.
export LLMD_URL="${LLMD_URL:-https://${INFERENCE_GATEWAY_HOST}/${NS_MODELS}/${LLMD_NAME}}"

ensure_ns "$NS_MODELS"
require_gpus "$LLMD_REPLICAS" "UC7 (llm-d, ${LLMD_REPLICAS} replica(s))"
R="$(rel "$(render_dir "$HERE/manifests")")"
log "model: $LLMD_MODEL_URI  replicas: $LLMD_REPLICAS  endpoint: $LLMD_URL"

if ! oc get gateway openshift-ai-inference -n openshift-ingress >/dev/null 2>&1; then
  step "Create the llm-d gateway" "This cluster has no RHOAI llm-d gateway; create one." oc apply -f "$R/01-inference-gateway.yaml"
else
  if ! oc get secret default-gateway-tls -n openshift-ingress >/dev/null 2>&1; then
    step "Fix the llm-d gateway's TLS (one-time)" \
      "Gateway openshift-ai-inference points at Secret default-gateway-tls, which is missing, so its HTTPS listener is not Programmed. This Certificate (ClusterIssuer ${GATEWAY_CERT_ISSUER}) creates it for ${INFERENCE_GATEWAY_HOST}. Undo: oc delete certificate,secret default-gateway-tls -n openshift-ingress" \
      oc apply -f "$R/00a-inference-gateway-cert.yaml"
  fi
  if ! oc get gateway openshift-ai-inference -n openshift-ingress -o jsonpath='{.spec.listeners[0].allowedRoutes.namespaces.selector.matchExpressions[0].values}' | grep -q "\"${NS_MODELS}\""; then
    step_sh "Allow llm-d routes from ${NS_MODELS} (one-time)" \
      "The gateway only admits HTTPRoutes from a fixed namespace list; add ${NS_MODELS}. Validated with --dry-run=server. Undo: remove the value with oc edit gateway openshift-ai-inference -n openshift-ingress" \
      "oc patch gateway openshift-ai-inference -n openshift-ingress --type json -p '[{\"op\":\"add\",\"path\":\"/spec/listeners/0/allowedRoutes/namespaces/selector/matchExpressions/0/values/-\",\"value\":\"${NS_MODELS}\"}]'"
  fi
  step_sh "Check the gateway listener" "Programmed=True, ResolvedRefs=True." \
    "oc get gateway openshift-ai-inference -n openshift-ingress -o jsonpath='{range .status.listeners[0].conditions[*]}{.type}={.status} {.reason}{\"\\n\"}{end}'"
fi
step "Deploy the model with llm-d" \
  "LLMInferenceService ${LLMD_NAME}: ${LLMD_REPLICAS} vLLM replica(s) of ${SMALL_MODEL_HF_ID} on L4, an Endpoint Picker (EPP) that routes by prefix-cache hit / queue depth / KV-cache pressure, an InferencePool and an HTTPRoute on the gateway." \
  oc apply -f "$R/02-llminferenceservice.yaml"
step_sh "Watch the pieces come up" \
  "Look for the vLLM pod(s), the -epp scheduler pod, the InferencePool and the HTTPRoute; the service is Ready when all are." \
  "oc get llminferenceservice,inferencepool,httproute,pods -n ${NS_MODELS} -l app.kubernetes.io/name=${LLMD_NAME} 2>/dev/null; oc wait llminferenceservice/${LLMD_NAME} -n ${NS_MODELS} --for=condition=Ready --timeout=1800s && oc get llminferenceservice ${LLMD_NAME} -n ${NS_MODELS} -o jsonpath='{.status.url}{\"\\n\"}'"
step_sh "Smoke-test through the gateway" "One chat completion via ${LLMD_URL}." \
  "curl -s ${LLMD_URL}/v1/chat/completions -H 'Content-Type: application/json' -d '{\"model\":\"${LLMD_SERVED_NAME}\",\"messages\":[{\"role\":\"user\",\"content\":\"Say hi\"}],\"max_tokens\":20}' | jq -r '.choices[0].message.content'"
step_sh "Ship the batch scripts" "" \
  "oc create configmap batch-scripts -n ${NS_MODELS} --from-file=$(rel "$HERE/scripts/batch_summarize.py") --from-file=data/batch-corpus/generate_corpus.py --dry-run=client -o yaml | oc apply -f -"
step "Run the batch Job" \
  "Generates ${BATCH_DOCS} synthetic documents and summarises them with concurrency ${BATCH_CONCURRENCY}, 120 s timeout, 4 retries with backoff. Re-run with other BATCH_CONCURRENCY values to compare docs/min." \
  oc apply -f "$R/03-batch-job.yaml"
step_sh "Follow progress and read the summary" "summary.json: docs ok/failed, docs_per_min, p50/p95 latency, retries." \
  "oc logs -f job/batch-summarize -n ${NS_MODELS} | tail -25 | tee $(rel "$HERE/results")/job-summary.log"
step_sh "Optional: run the batch from your laptop instead" "Same client, through the public gateway URL." \
  "source .venv/bin/activate 2>/dev/null || true; python3 data/batch-corpus/generate_corpus.py --count ${BATCH_DOCS} && LLM_BASE_URL=${LLMD_URL}/v1 LLM_MODEL=${LLMD_SERVED_NAME} LLM_API_KEY=none python3 $(rel "$HERE/scripts/batch_summarize.py") --input data/batch-corpus/docs --output $(rel "$HERE/results")/run-local --concurrency ${BATCH_CONCURRENCY}"
