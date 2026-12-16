#!/usr/bin/env bash
source "$(cd "$(dirname "$0")/../../.." && pwd)/common/lib.sh"
require_login
HERE="$(cd "$(dirname "$0")" && pwd)"
isvc_ready "$NS_MODELS" "$MODEL_NAME" && ok "InferenceService $MODEL_NAME Ready" || die "InferenceService not Ready"
if [[ "${HAS_KUADRANT:-false}" != true ]]; then warn "Kuadrant not installed: gateway not checked (UC1)"; exit 0; fi
for k in authpolicy ratelimitpolicy; do
  st="$(oc get $k -n "$NS_MODELS" -o jsonpath='{range .items[*]}{.metadata.name}={.status.conditions[?(@.type=="Enforced")].status}{" "}{end}')"
  [[ "$st" == *True* ]] && ok "$k enforced: $st" || warn "$k not enforced: $st"
done
[[ -f "$HERE/results/gateway.env" ]] || die "no results/gateway.env - run the API key step"
# shellcheck disable=SC1091
source "$HERE/results/gateway.env"
py_env
LLM_BASE_URL="$AI_GATEWAY_BASE_URL" LLM_API_KEY="$AI_GATEWAY_API_KEY" LLM_MODEL="$AI_GATEWAY_MODEL" \
  python3 "$HERE/scripts/test_gateway.py"
