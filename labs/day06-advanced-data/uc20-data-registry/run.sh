#!/usr/bin/env bash
# UC20 - Data Registry: register UC15-19 assets, discover them as a human and as an agent.
#   ./run.sh          print the walkthrough      ./run.sh --auto   run it
# RHOAI 3.5.6 on this cluster has no Data Registry component (not in the DSC schema, no UI/API
# deployment), so the default backend is `local` (results/registry.json, same metadata model).
# Point REGISTRY_BACKEND=rest + DATA_REGISTRY_URL at the 3.6 Data Registry API once you have it.
source "$(cd "$(dirname "$0")/../../.." && pwd)/common/lib.sh"
UC="$(cd "$(dirname "$0")" && pwd)"
source "$UC/../lib/steps.sh"
lab_mode "$@"
cd "$REPO_ROOT"
py_env
BACKEND="${REGISTRY_BACKEND:-local}"
if [[ "$BACKEND" == rest ]]; then
  [[ -n "${DATA_REGISTRY_URL:-}" ]] || die "set DATA_REGISTRY_URL (see README: locating the Data Registry API)"
elif oc whoami >/dev/null 2>&1 && oc get crd -o name 2>/dev/null | grep -qiE 'dataregistr|dataasset'; then
  warn "a Data Registry CRD exists on this cluster now - consider REGISTRY_BACKEND=rest (see README)"
fi
S="$(rel "$UC/scripts")"

step_sh "Load the lab environment in your shell" "Venv + LLM_* (the discovery agent uses the remote tool-calling model)." \
  "source .venv/bin/activate; set -a; source .env; source common/env.sh; set +a"
step_sh "Read the asset definitions" "8 assets from Days 5-6 with purpose, schema, type, format, license, maturity, owner, classification." \
  "sed -n 1,40p $(rel "$UC/assets.yaml")"
step "Register them ($BACKEND backend)" "Validates required metadata first; --dry-run shows the payloads a REST registry would receive." \
  python "$S/register_assets.py" --backend "$BACKEND"
step "Human discovery: production-ready policy data" \
  "Should return the policy corpus and the pgvector index, not the experimental feedback log." \
  python "$S/discover.py" "policy retrieval" --min-maturity production --backend "$BACKEND"
step "Agent discovery" \
  "A tool-calling agent searches the registry, checks maturity and classification, and recommends assets with access instructions. It usually filters out rag-feedback-log (Confidential, experimental) up front with min_maturity=production, so it may not mention it. Live test: it recommended acme-policies-corpus but called an Internal-classified corpus fine for a customer-facing bot - check its classification reasoning; that is the governance gap this lab is about." \
  python "$S/agent_discover.py" --backend "$BACKEND" "I'm building a customer-facing chatbot that answers expense and travel policy questions. Which data assets should it use, and how do I access them?"
