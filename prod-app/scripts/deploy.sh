#!/usr/bin/env bash
# Deploy the Policy Assistant with Helm.
#   ./deploy.sh lab     # remote MaaS LLM from .env (no GPU), BM25 retriever  <- start here
#   ./deploy.sh dev     # stub LLM in-cluster (no GPU, no internet)
#   ./deploy.sh prod    # values-prod.yaml: AI Gateway + NeMo + pgvector + OTel (after Days 2-10)
# Default is PREPARE mode: namespace, secret and Helm values are set up for you, then the
# important steps are printed for you to run. Add --auto to run them unattended.
source "$(cd "$(dirname "$0")/../.." && pwd)/common/lib.sh"
require_login
require_cmd helm jq
profile="${1:-lab}"; shift || true
lab_mode "$@"
chart="$(rel "$REPO_ROOT/prod-app/chart/policy-assistant")"
cd "$REPO_ROOT"

# ---- plumbing (always done) -----------------------------------------------------
oc apply -f prod-app/gitops/namespace.yaml >/dev/null
ok "namespace $NS_PROD (restricted PSA, default-deny ingress, quota)"
values=(-f "$chart/values.yaml")
case "$profile" in
  lab)
    [[ -n "${REMOTE_LLM_BASE_URL:-}" ]] || die "set VLLM_URL / VLLM_API_TOKEN in .env"
    if ! oc get secret policy-assistant-secrets -n "$NS_PROD" >/dev/null 2>&1; then
      LLM_API_KEY="$REMOTE_LLM_API_KEY" "$REPO_ROOT/prod-app/scripts/create-secret.sh" | tail -2
    fi
    values+=(-f "$chart/values-lab.yaml" --set "config.llmBaseUrl=$REMOTE_LLM_BASE_URL" --set "config.llmModel=$REMOTE_TOOL_MODEL")
    ok "secret policy-assistant-secrets (LLM key from .env, client key sha256)" ;;
  dev)
    values+=(-f "$chart/values-dev.yaml") ;;
  prod)
    oc get secret policy-assistant-secrets -n "$NS_PROD" >/dev/null 2>&1 \
      || die "create the prod secret first: LLM_API_KEY=<UC4 gateway key> prod-app/scripts/create-secret.sh"
    values+=(-f "$chart/values-prod.yaml") ;;
  *) die "unknown profile: $profile (lab|dev|prod)" ;;
esac
build_args=(); [[ "$profile" == dev ]] && build_args=(--with-stub)

# ---- the steps that matter ----------------------------------------------------------
step "Build the image in-cluster" \
  "Binary Docker-strategy build: uploads prod-app/ + data/policies and builds prod-app/Containerfile (UBI9, non-root). Watch: oc get builds -n $NS_PROD -w" \
  prod-app/scripts/build-images.sh ${build_args[@]+"${build_args[@]}"}

step "Preview what Helm will create" \
  "Read the rendered Deployment (probes, securityContext, topology spread), NetworkPolicy (egress allowlist$([[ $profile == lab ]] && echo ', external 443 for the remote LLM')), Route (edge TLS + rate limits), PrometheusRule (SLO alerts)." \
  helm template policy-assistant "$chart" -n "$NS_PROD" "${values[@]}"

step "Install / upgrade the release" \
  "--wait blocks until pods pass /readyz, which checks the retriever AND the LLM backend - a bad LLM URL or key shows up here as pods that never become Ready." \
  helm upgrade --install policy-assistant "$chart" -n "$NS_PROD" "${values[@]}" --wait --timeout 10m

step "Watch the rollout and the readiness checks" \
  "Then: oc logs deploy/policy-assistant -n $NS_PROD | jq . to see JSON logs and the startup record." \
  oc rollout status deploy/policy-assistant -n "$NS_PROD" --timeout=5m

step "Smoke test through the Route" \
  "Health, readiness, a cited RAG answer, a blocked prompt injection, metrics. Set CLIENT_KEY if you enabled app-level API keys." \
  prod-app/scripts/smoke-test.sh

step_sh "Ask your own question" \
  "Open the UI at the Route URL, or curl it. Look at route, citations and latency_ms in the response." \
  "curl -sk https://\$(oc get route policy-assistant -n $NS_PROD -o jsonpath='{.spec.host}')/v1/ask -H 'Content-Type: application/json' -d '{\"question\":\"Can I carry over unused PTO?\"}' | jq ."

step_sh "Read the audit trail for that request" \
  "Every request writes one audit record: who, what, why, which policy docs were read, outcome." \
  "oc logs deploy/policy-assistant -n $NS_PROD --tail=50 | jq -c 'select(.logger==\"audit\") | .audit'"

step_sh "Quality gate and load test" \
  "Quality gate scores retrieval hit rate and answer overlap on data/policies/qa.jsonl (remote Scout locally: hit 0.97, overlap 0.77). Load test reports p50/p95/error ratio against an SLO." \
  "URL=https://\$(oc get route policy-assistant -n $NS_PROD -o jsonpath='{.spec.host}'); python prod-app/scripts/quality_gate.py --url \$URL && python prod-app/scripts/load_test.py --url \$URL --concurrency 10 --duration 60"
