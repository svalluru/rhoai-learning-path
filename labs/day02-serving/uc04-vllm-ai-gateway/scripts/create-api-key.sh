#!/usr/bin/env bash
# Create an API key Secret Authorino will accept. Prints the key once.
# Usage: scripts/create-api-key.sh <user-id> [tier]   (tier: free|premium|enterprise used by UC5; service = application identity, higher request limit in UC4)
source "$(cd "$(dirname "$0")/../../../.." && pwd)/common/lib.sh"
require_login
USER_ID="${1:?usage: create-api-key.sh <user-id> [tier]}"
TIER="${2:-free}"
KEY="sk-lab-$(openssl rand -hex 20)"
# Server-side apply: client-side `oc apply` would copy stringData (the plaintext key) into the
# kubectl.kubernetes.io/last-applied-configuration annotation, which `oc describe secret` prints.
cat <<YAML | oc apply --server-side --field-manager=lab-api-keys -f - >/dev/null
apiVersion: v1
kind: Secret
metadata:
  name: apikey-${USER_ID}
  namespace: kuadrant-system
  labels:
    authorino.kuadrant.io/managed-by: authorino
    app: ai-gateway
  annotations:
    secret.kuadrant.io/user-id: "${USER_ID}"
    kuadrant.io/tier: "${TIER}"
stringData:
  api_key: "${KEY}"
type: Opaque
YAML
echo "$KEY"
