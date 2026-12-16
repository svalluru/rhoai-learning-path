#!/usr/bin/env bash
# UC5: token provider pattern - tiered token quotas, API keys, usage metrics, developer portal.
# Builds on UC4's gateway (needs Connectivity Link from UC1).
#   ./run.sh [--auto]
source "$(cd "$(dirname "$0")/../../.." && pwd)/common/lib.sh"
HERE="$(cd "$(dirname "$0")" && pwd)"
lab_mode "$@"
require_login

export APPS_DOMAIN="${APPS_DOMAIN:-$(oc get ingresses.config cluster -o jsonpath='{.spec.domain}')}"
export AI_GATEWAY_NAME="${AI_GATEWAY_NAME:-ai-gateway}"
export AI_GATEWAY_HOST="${AI_GATEWAY_HOST:-ai-gateway.${APPS_DOMAIN}}"
export TIER_FREE_TOKENS_PER_MIN="${TIER_FREE_TOKENS_PER_MIN:-2000}"
export TIER_PREMIUM_TOKENS_PER_MIN="${TIER_PREMIUM_TOKENS_PER_MIN:-20000}"
export TIER_ENTERPRISE_TOKENS_PER_MIN="${TIER_ENTERPRISE_TOKENS_PER_MIN:-100000}"
export TIER_ENTERPRISE_TOKENS_PER_DAY="${TIER_ENTERPRISE_TOKENS_PER_DAY:-20000000}"
UC4="$HERE/../uc04-vllm-ai-gateway"

[[ "${SHOW_ALL_STEPS:-0}" == 1 ]] || need_capability HAS_KUADRANT "Connectivity Link (Kuadrant)" "Run UC1 steps 1-4 and UC4 first."
[[ "${SHOW_ALL_STEPS:-0}" == 1 ]] || oc get gateway "$AI_GATEWAY_NAME" -n "$AI_GATEWAY_NAMESPACE" >/dev/null 2>&1 \
  || die "gateway $AI_GATEWAY_NAME not found in $AI_GATEWAY_NAMESPACE - run UC4 first"
[[ -f "$UC4/results/gateway.env" ]] || warn "UC4 results/gateway.env missing - the quota test needs it (UC4 step 12)"
[[ "${UWM_ENABLED:-false}" == true ]] || warn "user-workload monitoring is off: Limitador metrics/usage report need the Day 4 UC13 admin step"

R="$(rel "$(render_dir "$HERE/manifests")")"
mkdir -p "$HERE/rendered/portal" "$HERE/results"
for f in index.html openapi.yaml; do
  sed -e "s|__GATEWAY_HOST__|${AI_GATEWAY_HOST}|g" -e "s|__MODEL_NAME__|${MODEL_NAME}|g" \
      -e "s|__FREE__|${TIER_FREE_TOKENS_PER_MIN}|g" -e "s|__PREMIUM__|${TIER_PREMIUM_TOKENS_PER_MIN}|g" \
      -e "s|__ENTERPRISE__|${TIER_ENTERPRISE_TOKENS_PER_MIN}|g" "$HERE/portal/$f" > "$HERE/rendered/portal/$f"
done
KEYS="$(rel "$HERE/results/keys.env")"
MKKEY="$(rel "$UC4/scripts/create-api-key.sh")"

step "Apply tiered token quotas" \
  "TokenRateLimitPolicy on the whole Gateway: free ${TIER_FREE_TOKENS_PER_MIN}, premium ${TIER_PREMIUM_TOKENS_PER_MIN}, enterprise ${TIER_ENTERPRISE_TOKENS_PER_MIN} tokens/min per user (+ a daily cap). Tokens are counted from the 'usage' block of each response, so a long prompt costs more than 'hi'." \
  oc apply -f "$R/01-tokenratelimitpolicy.yaml"
step_sh "Check it is enforced" "Enforced=True once Kuadrant has configured Limitador." \
  "oc get tokenratelimitpolicy ai-gateway-token-tiers -n ${AI_GATEWAY_NAMESPACE} -o jsonpath='{.status.conditions[?(@.type==\"Enforced\")].status}{\"\\n\"}'"
step "Scrape Limitador usage counters" \
  "PodMonitor in kuadrant-system so per-user/tier token usage lands in Prometheus (needs user-workload monitoring)." \
  oc apply -f "$R/02-limitador-monitoring.yaml"
step_sh "Issue keys for two consumer teams" \
  "Keys are Secrets in kuadrant-system annotated with a tier; only their values go to $KEYS (git-ignored)." \
  "printf 'FREE_KEY=%s\\nPREMIUM_KEY=%s\\n' \$($MKKEY team-free free) \$($MKKEY team-premium premium) > $KEYS && oc get secrets -n kuadrant-system -l app=ai-gateway -L kuadrant.io/tier"
step_sh "Publish the developer portal content" \
  "Static docs rendered with your gateway host and tier limits (how to get a key, examples, OpenAPI)." \
  "oc create configmap ai-dev-portal-site -n ${NS_PLATFORM} --from-file=$(rel "$HERE/rendered/portal") --dry-run=client -o yaml | oc apply -f -"
step "Deploy the developer portal" "nginx serving the ConfigMap, with a Route." oc apply -f "$R/03-developer-portal.yaml"
step_sh "Open the portal" "" "echo https://\$(oc get route ai-dev-portal -n ${NS_PLATFORM} -o jsonpath='{.spec.host}')"
step_sh "Test the quotas" \
  "Sends requests with both keys until one is limited: expect the free key to hit 429 well before premium. Results in results/." \
  "source .venv/bin/activate 2>/dev/null || true; source $(rel "$UC4/results/gateway.env") && source $KEYS && LLM_BASE_URL=\$AI_GATEWAY_BASE_URL LLM_MODEL=\$AI_GATEWAY_MODEL python3 $(rel "$HERE/scripts/quota_test.py") --free-key \$FREE_KEY --premium-key \$PREMIUM_KEY"
step_sh "Usage report per consumer" \
  "Reads Limitador counters from Thanos (needs user-workload monitoring)." \
  "source .venv/bin/activate 2>/dev/null || true; THANOS_URL=https://\$(oc get route thanos-querier -n openshift-monitoring -o jsonpath='{.spec.host}') python3 $(rel "$HERE/scripts/usage_report.py") --window 1h"
