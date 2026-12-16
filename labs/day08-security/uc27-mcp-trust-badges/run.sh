#!/usr/bin/env bash
# UC27: MCP server trust badges -> enforced allowlist -> badges on the OpenShift AI MCP catalog card.
#   ./run.sh          prepare (namespace, tools, image builds) + print the walkthrough
#   ./run.sh --auto   run it all
# Signing (optional): COSIGN_KEY=cosign.key COSIGN_PUB=cosign.pub (cosign generate-key-pair); needs the
# internal registry exposed (oc patch configs.imageregistry.operator.openshift.io/cluster --type merge -p '{"spec":{"defaultRoute":true}}').
source "$(cd "$(dirname "$0")/../../.." && pwd)/common/lib.sh"
lab_mode "$@"
HERE="$(cd "$(dirname "$0")" && pwd)"; U="$(rel "$HERE")"
cd "$REPO_ROOT"
envcmd() { printf "bash -c 'source common/env.sh && %s'" "$1"; }
require_login
ensure_ns "$NS_AGENTS"
py_env
pip install -q bandit "mcp>=1.10,<2"
mkdir -p results

# ---- plumbing: build the MCP server and verifier images ----------------------------------------
render_tpl "$HERE/manifests/00-build.yaml" | oc apply -f - >/dev/null
if [[ "${SKIP_BUILD:-0}" != 1 ]]; then
  CTX="$(mktemp -d)"; trap 'rm -rf "$CTX"' EXIT
  cp "$HERE"/mcp-server/{server.py,requirements.txt,Containerfile} "$CTX/"
  mkdir -p "$CTX/data/policies"; cp "$REPO_ROOT"/data/policies/*.md "$CTX/data/policies/"
  log "building policy-docs-mcp and mcp-trust-verifier images (SKIP_BUILD=1 to reuse)"
  oc start-build policy-docs-mcp -n "$NS_AGENTS" --from-dir="$CTX" --follow --wait >/dev/null
  oc start-build mcp-trust-verifier -n "$NS_AGENTS" --from-dir="$HERE" --follow --wait >/dev/null
fi
DIGEST="$(oc get istag policy-docs-mcp:latest -n "$NS_AGENTS" -o jsonpath='{.image.metadata.name}' 2>/dev/null || true)"
export MCP_IMAGE="image-registry.openshift-image-registry.svc:5000/${NS_AGENTS}/policy-docs-mcp${DIGEST:+@$DIGEST}"
[[ -n "$DIGEST" ]] || MCP_IMAGE="${MCP_IMAGE}:latest"
R="$(render_dir "$HERE/manifests")"; RR="$(rel "$R")"
echo '{"policy-docs": {"ok": false, "detail": "image not signed (set COSIGN_KEY and COSIGN_PUB)"}}' > results/uc27-signature.json

step_sh "SAST evidence: scan the MCP server source with bandit" \
  "The 'sast' badge requires a report with zero HIGH findings." \
  ".venv/bin/bandit -q -r $U/mcp-server -f json -o results/uc27-sast-policy-docs.json || true; jq '{findings: (.results|length), high: ([.results[]|select(.issue_severity==\"HIGH\")]|length)}' results/uc27-sast-policy-docs.json"

step "Deploy the read-only policy-docs MCP server (TLS via the service-serving certificate)" \
  "Three tools, all annotated readOnlyHint=true: list_policies, get_policy, search_policies. TLS gives the secure_endpoint badge." \
  oc apply -f "$RR/10-mcp-server.yaml"
step "Wait for it" "" oc rollout status deploy/policy-docs-mcp -n "$NS_AGENTS" --timeout=180s

if [[ -n "${COSIGN_KEY:-}" && -n "${COSIGN_PUB:-}" ]]; then
  step_sh "Sign and verify the image (verified_source badge)" \
    "cosign signs the exact digest in the internal registry; the verifier only trusts a verified signature." \
    "PUB=\$(oc registry info --public) && oc registry login --skip-check && cosign sign --yes --key $COSIGN_KEY \$PUB/$NS_AGENTS/policy-docs-mcp@$DIGEST && cosign verify --key $COSIGN_PUB \$PUB/$NS_AGENTS/policy-docs-mcp@$DIGEST && echo '{\"policy-docs\": {\"ok\": true, \"detail\": \"cosign verified $DIGEST\"}}' > results/uc27-signature.json"
else
  log "COSIGN_KEY/COSIGN_PUB not set: the server will miss the verified_source badge (that is part of the lesson)"
fi

step_sh "Publish the evidence and run the in-cluster verifier" \
  "The verifier derives the 4 badges from evidence (signature, TLS handshake, SAST report, live MCP tools/list) and evaluates policy/trust-policy.yaml per environment: production needs all 4, dev/staging 2 + review." \
  "oc create configmap mcp-trust-evidence -n $NS_AGENTS --from-file=signature.json=results/uc27-signature.json --from-file=sast.json=results/uc27-sast-policy-docs.json --dry-run=client -o yaml | oc apply -f - && oc delete job mcp-trust-verifier -n $NS_AGENTS --ignore-not-found --wait && oc apply -f $RR/20-verifier-job.yaml && oc wait --for=condition=complete job/mcp-trust-verifier -n $NS_AGENTS --timeout=300s; oc logs job/mcp-trust-verifier -n $NS_AGENTS > results/uc27-verifier.log; grep -vE '^(ALLOWLIST|REPORT)_JSON=' results/uc27-verifier.log"

step_sh "Publish the allowlist agents enforce" \
  "Agents mount ConfigMap mcp-allowlist at /etc/mcp; scripts/mcp_guard.py refuses servers/tools not on it for the agent's environment." \
  "grep '^ALLOWLIST_JSON=' results/uc27-verifier.log | sed 's/^ALLOWLIST_JSON=//' > results/mcp-allowlist.json && oc create configmap mcp-allowlist -n $NS_AGENTS --from-file=allowlist.json=results/mcp-allowlist.json --dry-run=client -o yaml | oc apply -f - && jq 'map_values(map(.name))' results/mcp-allowlist.json"

step_sh "Turn the badges into an OpenShift AI MCP catalog source" \
  "catalog_entry.py writes mcp_servers entries whose securityIndicators (verifiedSource, secureEndpoint, sast, readOnlyTools) are the badges you just earned." \
  "$(envcmd ".venv/bin/python $U/scripts/catalog_entry.py --log results/uc27-verifier.log --out results/uc27-mcp-catalog.yaml")"

step_sh "Show the server and its badges in the dashboard (manual)" \
  "Dashboard (${RHOAI_DASHBOARD_URL:-RHOAI dashboard}) > Settings > MCP resources > MCP catalog sources > Add a source, upload results/uc27-mcp-catalog.yaml. Then open the MCP catalog and check the card shows the same badges as the verifier. (Admin alternative: add the file to ConfigMap mcp-catalog-sources in rhoai-model-registries under mcp_catalogs.)" \
  "cat results/uc27-mcp-catalog.yaml"

step_sh "Experiment: add a write tool and watch the badge disappear" \
  "With ENABLE_WRITE_TOOLS=true the server exposes update_policy (readOnlyHint=false). Re-run the verifier step: read_only_tools fails ('mutating tools: [update_policy]'). Without a cosign signature the server only had development access; it now drops to deny in every environment (live run). With a signature, it would lose production." \
  "oc set env deploy/policy-docs-mcp -n $NS_AGENTS ENABLE_WRITE_TOOLS=true && oc rollout status deploy/policy-docs-mcp -n $NS_AGENTS"
step_sh "Undo the experiment" \
  "Back to read-only tools; re-run the verifier step and policy-docs is allowed in development again." \
  "oc set env deploy/policy-docs-mcp -n $NS_AGENTS ENABLE_WRITE_TOOLS- && oc rollout status deploy/policy-docs-mcp -n $NS_AGENTS"

if [[ "${DSC_MCP_LIFECYCLE:-}" != Managed ]]; then
  log "note: the DSC mcplifecycleoperator component is not enabled (Day 1 UC1 add-ons). It deploys catalog MCP servers (e.g. kubernetes-mcp-server) for you; this lab deploys its own server, so it is not required."
fi
