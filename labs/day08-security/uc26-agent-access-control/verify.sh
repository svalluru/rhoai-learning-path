#!/usr/bin/env bash
# UC26 verification: Kubernetes RBAC matrix + gateway API matrix (if a gateway URL is given).
source "$(cd "$(dirname "$0")/../../.." && pwd)/common/lib.sh"
HERE="$(cd "$(dirname "$0")" && pwd)"
require_login
FAIL=0
check() {  # check <expect yes|no> <sa> <verb> <resource> <ns> [name]
  local exp="$1" sa="$2" verb="$3" res="$4" ns="$5" name="${6:-}"
  local got; got="$(oc auth can-i "$verb" "$res${name:+/$name}" -n "$ns" --as="system:serviceaccount:${NS_AGENTS}:$sa" 2>/dev/null || true)"
  if [[ "$got" == "$exp" ]]; then echo "PASS  $sa $verb $res${name:+/$name} -n $ns -> $got"
  else echo "FAIL  $sa $verb $res${name:+/$name} -n $ns -> $got (expected $exp)"; FAIL=1; fi
}
log "Kubernetes RBAC matrix"
check yes agent-research get    configmaps "$NS_AGENTS" policy-docs
check no  agent-research get    configmaps "$NS_AGENTS" agent-supervisor-config
check no  agent-research get    secrets    "$NS_AGENTS"
check no  agent-code     get    pods       "$NS_AGENTS"
check no  agent-code     create pods       "$NS_AGENTS"
check yes agent-aiops    list   pods       "$NS_MODELS"
check no  agent-aiops    delete pods       "$NS_MODELS"
check no  agent-aiops    get    secrets    "$NS_MODELS"
check no  agent-summarizer list configmaps "$NS_AGENTS"

if [[ -n "${AI_GATEWAY_URL:-}" ]]; then
  log "Gateway matrix via $AI_GATEWAY_URL"
  for sa in agent-research agent-code; do
    tok="$(oc create token "$sa" -n "$NS_AGENTS" --audience=ai-gateway --duration=10m)"
    code="$(curl -sk -o /dev/null -w '%{http_code}' -X POST "$AI_GATEWAY_URL/v1/chat/completions" \
      -H "Authorization: Bearer $tok" -H 'Content-Type: application/json' \
      -d "{\"model\":\"${GATEWAY_MODEL:-$MODEL_NAME}\",\"messages\":[{\"role\":\"user\",\"content\":\"ping\"}],\"max_tokens\":5}")"
    exp=200; [[ "$sa" == agent-code ]] && exp=403
    [[ "$code" == "$exp" ]] && echo "PASS  $sa POST /v1/chat/completions -> $code" \
                             || { echo "FAIL  $sa POST /v1/chat/completions -> $code (expected $exp)"; FAIL=1; }
  done
else
  warn "set AI_GATEWAY_URL=https://<gateway-host> to test the AuthPolicy matrix"
fi
[[ $FAIL -eq 0 ]] && ok "UC26 access matrix as expected" || die "UC26 access matrix deviations"
