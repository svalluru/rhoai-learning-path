#!/usr/bin/env bash
source "$(cd "$(dirname "$0")/../../.." && pwd)/common/lib.sh"
export NS_SANDBOX="${NS_SANDBOX:-ai-agent-sandbox}"
require_login
command -v openshell >/dev/null && openshell sandbox delete uc25 2>/dev/null || true
oc delete project "$NS_SANDBOX" --ignore-not-found
oc delete scc agent-sandbox --ignore-not-found
