#!/usr/bin/env bash
source "$(cd "$(dirname "$0")/../../.." && pwd)/common/lib.sh"
require_login
for r in deploy/policy-docs-mcp svc/policy-docs-mcp cm/service-ca-bundle cm/mcp-trust-evidence cm/mcp-allowlist \
         job/mcp-trust-verifier bc/policy-docs-mcp is/policy-docs-mcp bc/mcp-trust-verifier is/mcp-trust-verifier \
         imagepolicy/mcp-signed-images; do
  oc delete -n "$NS_AGENTS" "$r" --ignore-not-found 2>/dev/null || true
done
