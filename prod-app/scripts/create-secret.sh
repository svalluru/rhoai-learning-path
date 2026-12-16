#!/usr/bin/env bash
# Create the production Secret consumed via existingSecret (values-prod.yaml).
# Prefer External Secrets Operator / Vault in real environments; this script is the manual equivalent.
#   LLM_API_KEY=<gateway key from UC5> PG_DSN=postgresql://... ./create-secret.sh
source "$(cd "$(dirname "$0")/../.." && pwd)/common/lib.sh"
require_login
ensure_ns "$NS_PROD"

: "${LLM_API_KEY:?set LLM_API_KEY (AI Gateway / MaaS key from UC5)}"
EMBED_API_KEY="${EMBED_API_KEY:-$LLM_API_KEY}"
PG_DSN="${PG_DSN:-}"
CLIENT_KEY="${CLIENT_KEY:-$(openssl rand -hex 24)}"
digest="$(printf '%s' "$CLIENT_KEY" | shasum -a 256 | cut -d' ' -f1)"

oc create secret generic policy-assistant-secrets -n "$NS_PROD" \
  --from-literal=APP_LLM_API_KEY="$LLM_API_KEY" \
  --from-literal=APP_EMBED_API_KEY="$EMBED_API_KEY" \
  --from-literal=APP_API_KEYS="$digest" \
  --from-literal=APP_PG_DSN="$PG_DSN" \
  --dry-run=client -o yaml | oc apply --server-side --force-conflicts --field-manager=lab-secrets -f -
ok "secret policy-assistant-secrets updated"
echo "Client API key (store it in your secrets manager; only its sha256 is in the cluster):"
echo "  $CLIENT_KEY"
