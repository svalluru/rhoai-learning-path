#!/usr/bin/env bash
# Runs the rail test-suite against the deployed guardrails via its Route.
source "$(cd "$(dirname "$0")/../../.." && pwd)/common/lib.sh"
HERE="$(cd "$(dirname "$0")" && pwd)"
require_login
py_env
host="$(oc get route -n "$NS_GUARDRAILS" -o jsonpath='{.items[0].spec.host}' 2>/dev/null || true)"
if [[ -n "$host" ]]; then
  url="https://${host}"
  token="$(oc create token guardrails-client -n "$NS_GUARDRAILS" --duration=1h)"
else
  warn "no route; port-forwarding svc/guardrails"
  oc port-forward -n "$NS_GUARDRAILS" svc/guardrails 18000:8000 >/dev/null 2>&1 & pf=$!
  trap 'kill $pf' EXIT; sleep 3
  url="http://localhost:18000"; token=""
fi
python "$HERE/scripts/test_rails.py" --url "$url" --token "$token" --insecure --config-id rhoai-labs
