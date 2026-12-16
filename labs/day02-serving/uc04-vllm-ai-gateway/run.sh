#!/usr/bin/env bash
# UC4: serve Granite 3.1 8B with vLLM on one L4 and front it with the AI Gateway
# (Gateway API + Connectivity Link: API-key auth, per-user rate limit, path routing).
#   ./run.sh [--auto]
# Gateway steps need Connectivity Link (UC1). Without it, only the serving steps are printed.
source "$(cd "$(dirname "$0")/../../.." && pwd)/common/lib.sh"
HERE="$(cd "$(dirname "$0")" && pwd)"
lab_mode "$@"
require_login; require_cmd openssl jq

export VLLM_IMAGE="$(oc get template vllm-cuda-runtime-template -n redhat-ods-applications \
  -o jsonpath='{.objects[0].spec.containers[0].image}' 2>/dev/null || echo "$VLLM_IMAGE")"
# The common default (registry.redhat.io/rhelai1/...) is unverified; this public modelcar exists.
[[ "$MODEL_URI" == *rhelai1/modelcar-granite-3-1-8b-instruct* ]] \
  && export MODEL_URI="oci://quay.io/redhat-ai-services/modelcar-catalog:granite-3.1-8b-instruct"
export APPS_DOMAIN="${APPS_DOMAIN:-$(oc get ingresses.config cluster -o jsonpath='{.spec.domain}')}"
export AI_GATEWAY_NAME="${AI_GATEWAY_NAME:-ai-gateway}"
export SERVICE_REQUESTS_PER_MINUTE="${SERVICE_REQUESTS_PER_MINUTE:-600}"   # tier "service" keys (apps)
export AI_GATEWAY_HOST="${AI_GATEWAY_HOST:-ai-gateway.${APPS_DOMAIN}}"
export REQUESTS_PER_MINUTE="${REQUESTS_PER_MINUTE:-30}"
# Same ACME ClusterIssuer that signs the router's *.apps certificate (cert-manager-ingress-cert).
export GATEWAY_CERT_ISSUER="${GATEWAY_CERT_ISSUER:-$(oc get certificate cert-manager-ingress-cert -n openshift-ingress -o jsonpath='{.spec.issuerRef.name}' 2>/dev/null || true)}"
GW_URL="https://${AI_GATEWAY_HOST}/${MODEL_NAME}/v1"
mkdir -p "$HERE/results"

ensure_ns "$NS_MODELS"; ensure_ns "$NS_PLATFORM"
require_gpus 1 "UC4 (${MODEL_NAME})"
R="$(rel "$(render_dir "$HERE/manifests")")"
log "model: $MODEL_URI  image: ${VLLM_IMAGE##*@}  gateway: $AI_GATEWAY_HOST  cert issuer: ${GATEWAY_CERT_ISSUER:-<none: self-signed>}"

step "Install the vLLM ServingRuntime" \
  "Same spec as the cluster's vllm-cuda-runtime-template, named vllm-cuda (shared by UC6/UC10/UC33)." \
  oc apply -f "$R/01-servingruntime.yaml"
step "Deploy the model" \
  "InferenceService ${MODEL_NAME} from the modelcar image (no S3 needed), 1 L4, --max-model-len 8192, --gpu-memory-utilization 0.92, granite tool-call parser." \
  oc apply -f "$R/02-inferenceservice.yaml"
watch_step "Watch it load" \
  "Pod pulls the modelcar (~16 GB; ~15 min on this cluster), then vLLM loads weights and captures CUDA graphs. READY=True when /health passes. Ctrl-C when Ready." \
  "oc get isvc ${MODEL_NAME} -n ${NS_MODELS} -w" \
  "oc wait isvc/${MODEL_NAME} -n ${NS_MODELS} --for=condition=Ready --timeout=10s" 2400
step_sh "Talk to vLLM directly (no gateway yet)" \
  "Port-forward the predictor and list models; note there is no auth here - that is what the gateway adds. (The predictor Service is headless: port-forward the Deployment on 8080, not svc port 80.)" \
  "oc port-forward -n ${NS_MODELS} deploy/${MODEL_NAME}-predictor 18080:8080 >/dev/null & sleep 4; curl -s localhost:18080/v1/models | jq '.data[].id'; kill %1"

if [[ "${HAS_KUADRANT:-false}" != true && "${SHOW_ALL_STEPS:-0}" != 1 ]]; then
  echo
  warn "Connectivity Link (Kuadrant) is not installed (HAS_KUADRANT=false): the gateway steps need AuthPolicy/RateLimitPolicy."
  warn "Run labs/day01-platform/uc01-helm-gitops (steps 1-4), then common/detect-cluster.sh, then re-run this script (SHOW_ALL_STEPS=1 previews them now)."
  warn "There is no Authorino-only fallback: wiring Authorino into the OpenShift-managed gateway's Envoy needs Kuadrant."
  exit 0
fi

if [[ -n "$GATEWAY_CERT_ISSUER" ]]; then
  step "Request a trusted TLS certificate for the gateway" \
    "cert-manager solves a DNS-01 challenge in Route 53 via ClusterIssuer ${GATEWAY_CERT_ISSUER}; READY=True after ~1-2 min. Clients can then verify TLS (SSL_VERIFY stays true)." \
    oc apply -f "$R/03a-certificate.yaml"
  watch_step "Wait for the certificate" \
    "READY=True once the DNS-01 challenge is solved (1-5 min with ZeroSSL). Until then the Gateway listener reports InvalidCertificateRef and no DNS record is created for the hostname." \
    "oc get certificate ai-gateway-tls -n ${AI_GATEWAY_NAMESPACE} -w" \
    "oc wait certificate/ai-gateway-tls -n ${AI_GATEWAY_NAMESPACE} --for=condition=Ready --timeout=10s" 900
else
  step_sh "Create a self-signed TLS certificate for the gateway" \
    "No ACME ClusterIssuer found. Clients will need SSL_VERIFY=false." \
    "openssl req -x509 -newkey rsa:2048 -nodes -days 365 -subj /CN=${AI_GATEWAY_HOST} -addext subjectAltName=DNS:${AI_GATEWAY_HOST} -keyout /tmp/gw.key -out /tmp/gw.crt && oc create secret tls ai-gateway-tls -n ${AI_GATEWAY_NAMESPACE} --cert=/tmp/gw.crt --key=/tmp/gw.key"
fi
step "Create the Gateway" \
  "GatewayClass openshift-default (OpenShift's built-in Gateway API controller) + Gateway ${AI_GATEWAY_NAME} with an HTTPS listener for ${AI_GATEWAY_HOST}. On AWS an ELB and a DNS record are created for you." \
  oc apply -f "$R/03-gateway.yaml"
LISTENER_JP='{.status.listeners[0].conditions[?(@.type=="Programmed")].status}'
watch_step "Wait for the Gateway listener and its DNS name" \
  "The Gateway-level PROGRAMMED=True is not enough: the https listener must be Programmed too (needs the TLS Secret), then OpenShift creates a DNSRecord and ${AI_GATEWAY_HOST} stops resolving to the router wildcard. Until then requests get the router's 503 'Application is not available' page." \
  "oc get gateway ${AI_GATEWAY_NAME} -n ${AI_GATEWAY_NAMESPACE} -o jsonpath='${LISTENER_JP}{\"\\n\"}'; oc get dnsrecord -n openshift-ingress | grep ${AI_GATEWAY_NAME}; curl -s -o /dev/null -w '%{http_code}\\n' https://${AI_GATEWAY_HOST}/" \
  "[[ \$(oc get gateway ${AI_GATEWAY_NAME} -n ${AI_GATEWAY_NAMESPACE} -o jsonpath='${LISTENER_JP}') == True ]] && c=\$(curl -s -o /dev/null -w '%{http_code}' https://${AI_GATEWAY_HOST}/) && [[ \$c != 503 && \$c != 000 ]]" 900
step "Route /${MODEL_NAME}/ to the model" \
  "HTTPRoute in ${NS_MODELS}: https://${AI_GATEWAY_HOST}/${MODEL_NAME}/v1/... -> vLLM /v1/... (prefix rewrite)." \
  oc apply -f "$R/04-httproute.yaml"
step "Require an API key" \
  "AuthPolicy on the HTTPRoute: Authorino accepts 'Authorization: Bearer <key>' where the key is a Secret labelled app=ai-gateway; it exposes userid and tier to later policies." \
  oc apply -f "$R/05-authpolicy.yaml"
step "Limit requests per user" \
  "RateLimitPolicy: ${REQUESTS_PER_MINUTE} requests/min per userid (Limitador); keys with tier 'service' (applications) get ${SERVICE_REQUESTS_PER_MINUTE}/min. UC5 adds token-based limits per tier." \
  oc apply -f "$R/06-ratelimitpolicy.yaml"
POLICY_JP='{range .items[*]}{.kind}/{.metadata.name}: Enforced={.status.conditions[?(@.type=="Enforced")].status}{"\n"}{end}'
watch_step "Check the policies are enforced" \
  "Both should report Enforced=True (Accepted alone means Kuadrant has not wired the gateway yet; takes ~1 min after the listener is Programmed)." \
  "oc get authpolicy,ratelimitpolicy -n ${NS_MODELS} -o jsonpath='${POLICY_JP}'" \
  "[[ \$(oc get authpolicy,ratelimitpolicy -n ${NS_MODELS} -o jsonpath='${POLICY_JP}' | grep -c Enforced=True) -ge 2 ]]" 600
step_sh "Create an API key and save the gateway endpoint" \
  "Creates Secret apikey-lab-user (tier premium) in kuadrant-system and writes $(rel "$HERE/results/gateway.env") (git-ignored) for the following labs." \
  "KEY=\$($(rel "$HERE/scripts/create-api-key.sh") lab-user premium) && printf 'export AI_GATEWAY_BASE_URL=%s\\nexport AI_GATEWAY_API_KEY=%s\\nexport AI_GATEWAY_MODEL=%s\\n' ${GW_URL} \$KEY ${MODEL_NAME} > $(rel "$HERE/results/gateway.env") && echo saved"
step_sh "Test the full path: client -> gateway -> vLLM" \
  "Expect: 401 without a key, 200 with it, and 429 once you exceed ${REQUESTS_PER_MINUTE}/min." \
  "source .venv/bin/activate 2>/dev/null || true; source $(rel "$HERE/results/gateway.env") && LLM_BASE_URL=\$AI_GATEWAY_BASE_URL LLM_API_KEY=\$AI_GATEWAY_API_KEY LLM_MODEL=\$AI_GATEWAY_MODEL SSL_VERIFY=$([[ -n "$GATEWAY_CERT_ISSUER" ]] && echo true || echo false) python3 $(rel "$HERE/scripts/test_gateway.py")"

if [[ "${DSC_MAAS:-}" == Managed ]]; then
  step_sh "Compare with RHOAI Models-as-a-Service" \
    "You enabled aigateway.modelsAsAService in UC1. MaaS uses the same building blocks (Gateway + Kuadrant AuthPolicy/TokenRateLimitPolicy) behind a self-service UI: open the dashboard's Models as a Service page and look at what it created." \
    "oc api-resources | grep -iE 'maas|aigateway'; oc get gateway -A; oc get authpolicy,tokenratelimitpolicy -A"
fi
