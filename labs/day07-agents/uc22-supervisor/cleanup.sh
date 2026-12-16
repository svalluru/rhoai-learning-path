#!/usr/bin/env bash
source "$(cd "$(dirname "$0")/../../.." && pwd)/common/lib.sh"
require_login
for r in deploy/agent-supervisor svc/agent-supervisor cm/agent-supervisor-config \
         sa/agent-supervisor bc/agent-supervisor is/agent-supervisor networkpolicy/agent-supervisor-ingress; do
  oc delete -n "$NS_AGENTS" "$r" --ignore-not-found
done
