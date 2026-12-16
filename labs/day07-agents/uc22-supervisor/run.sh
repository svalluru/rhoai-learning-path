#!/usr/bin/env bash
# UC22: multi-agent supervisor.
#   ./run.sh          prepare (namespace, remote-llm Secret, image build) + print the walkthrough
#   ./run.sh --auto   prepare + run every step
source "$(cd "$(dirname "$0")/../../.." && pwd)/common/lib.sh"
lab_mode "$@"
HERE="$(cd "$(dirname "$0")" && pwd)"; U="$(rel "$HERE")"
cd "$REPO_ROOT"
# Printed commands run from the repo root in any shell (zsh too): env.sh is bash, so wrap it.
envcmd() { printf "bash -c 'source common/env.sh && %s'" "$1"; }
require_login
ensure_ns "$NS_AGENTS"
ensure_remote_llm_secret "$NS_AGENTS"
R="$(render_dir "$HERE/manifests")"; RR="$(rel "$R")"
py_env

# ---- plumbing: build the image (app + data/policies + UC26 policy engine) --------------------
oc apply -f "$R/00-build.yaml" >/dev/null
CTX="$(mktemp -d)"; trap 'rm -rf "$CTX"' EXIT
cp -R "$HERE/Containerfile" "$HERE/requirements.txt" "$HERE/supervisor" "$CTX/"
mkdir -p "$CTX/data/policies" "$CTX/vendor"
cp "$REPO_ROOT"/data/policies/*.md "$CTX/data/policies/"
UC26="$REPO_ROOT/labs/day08-security/uc26-agent-access-control"
cp "$UC26/scripts/policy_engine.py" "$UC26/policy/agent-policy.yaml" "$CTX/vendor/"
find "$CTX" -name __pycache__ -prune -exec rm -rf {} +
if [[ "${SKIP_BUILD:-0}" != 1 ]]; then
  log "building agent-supervisor image in-cluster (SKIP_BUILD=1 to reuse the last image)"
  oc start-build agent-supervisor -n "$NS_AGENTS" --from-dir="$CTX" --follow --wait >/dev/null
  ok "image agent-supervisor:latest built"
fi

step_sh "Run the supervisor locally against ${LLM_MODEL}" \
  "In-process run on your laptop (remote MaaS model, no GPU). Watch the per-agent trace: research should call search_knowledge_base/read_document, code computes, summarizer writes the answer. Expect: hotel cap 180 (Tier C), meals 75/day, total 3060, cited [travel-policy.md]. If a step shows the model writing [read_document(...)] as text, supervisor/llm.py recovers it (tool_calls.recovered_from_text in the trace)." \
  "$(envcmd "cd $U && ../../../.venv/bin/python -m supervisor.cli --out ../../../results/uc22-local.json")"

step "Deploy the supervisor (ConfigMap, Deployment, Service, ingress NetworkPolicy)" \
  "The pods read LLM_BASE_URL/LLM_API_KEY/LLM_MODEL from Secret remote-llm and settings from the ConfigMap." \
  oc apply -f "$RR/10-config.yaml" -f "$RR/20-deployment.yaml" -f "$RR/30-service.yaml"

step "Watch the rollout" \
  "2 replicas on one node is fine (no anti-affinity). If pods crash, check 'oc logs deploy/agent-supervisor -n $NS_AGENTS'." \
  oc rollout status deploy/agent-supervisor -n "$NS_AGENTS" --timeout=300s

step "Run a task through the deployed API" \
  "verify.sh port-forwards svc/agent-supervisor and POSTs the default task to /v1/tasks. Expect 'PASS: all 3 sub-agents used'." \
  "$U/verify.sh"

step_sh "Read the supervisor's own logs and metrics" \
  "Each task logs its steps; /metrics exposes supervisor_tasks_total and supervisor_agent_steps_total{agent}." \
  "oc logs deploy/agent-supervisor -n $NS_AGENTS --tail=20; oc exec -n $NS_AGENTS deploy/agent-supervisor -- python -c \"import urllib.request;print(urllib.request.urlopen('http://localhost:8080/metrics').read().decode())\" | grep -E '^supervisor_'"

[[ "$AUTO" == 1 ]] && ok "UC22 done" || log "prepared. Run the steps above from the repo root ($REPO_ROOT)."
