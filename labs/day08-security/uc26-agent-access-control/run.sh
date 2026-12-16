#!/usr/bin/env bash
# UC26: policy-driven access control for agents - identities, RBAC, network reach, gateway AuthPolicy,
# and the in-process tool policy engine the UC22 supervisor calls before every tool call.
#   ./run.sh          prepare + print the walkthrough
#   ./run.sh --auto   run it all
source "$(cd "$(dirname "$0")/../../.." && pwd)/common/lib.sh"
lab_mode "$@"
HERE="$(cd "$(dirname "$0")" && pwd)"; U="$(rel "$HERE")"
cd "$REPO_ROOT"
envcmd() { printf "bash -c 'source common/env.sh && %s'" "$1"; }
# Day 2 UC4: Gateway ${AI_GATEWAY_NAME} in ${AI_GATEWAY_NAMESPACE} (common/env.sh), model HTTPRoute
# ${MODEL_NAME} in ${NS_MODELS}. UC26 adds its own route for agents on the same Gateway.
export AGENT_ROUTE="${AGENT_ROUTE:-agents-${MODEL_NAME}}"
export AGENT_ROUTE_PREFIX="${AGENT_ROUTE_PREFIX:-/agents/${MODEL_NAME}}"
REMOTE_LLM_IP="$(python3 -c 'import socket,sys; print(socket.gethostbyname(sys.argv[1]))' "$(remote_llm_host)")"
export REMOTE_LLM_IP
require_login
ensure_ns "$NS_AGENTS"; ensure_ns "$NS_MODELS"
R="$(render_dir "$HERE/manifests")"; RR="$(rel "$R")"
py_env
oc create configmap agent-policy -n "$NS_AGENTS" --from-file="$HERE/policy/agent-policy.yaml" \
  --dry-run=client -o yaml | oc apply -f - >/dev/null

step_sh "Read the policy, then run the policy-engine tests (allowed vs denied)" \
  "policy/agent-policy.yaml says which tools, data and APIs each agent may use (default deny). The 16 tests show e.g. research may read_document on policies but not *salary* or *-confidential.md docs, code may run_python but no sockets/subprocess and no network APIs, summarizer only count_words." \
  "sed -n '1,60p' $U/policy/agent-policy.yaml; (cd $U && ../../../.venv/bin/python -m unittest discover -s tests -v)"

step "Create one ServiceAccount per agent, least-privilege RBAC, and per-role network reach" \
  "agent-code gets no egress at all; research/summarizer/supervisor may reach DNS, ${NS_MODELS}, ${NS_DATA}, ${NS_PLATFORM} (gateway, OTLP 4318), ${NS_GUARDRAILS}, and the remote model ${REMOTE_LLM_IP}/32:443 only." \
  oc apply -f "$RR/00-serviceaccounts.yaml" -f "$RR/10-rbac.yaml" -f "$RR/20-networkpolicy.yaml"

step "Verify the RBAC matrix" \
  "oc auth can-i --as=<agent SA> for each rule. Expect all PASS (e.g. agent-research can get configmap policy-docs, cannot get secrets)." \
  "$U/verify.sh"

if [[ "${HAS_KUADRANT:-false}" == true ]] && oc get httproute "$MODEL_NAME" -n "$NS_MODELS" >/dev/null 2>&1; then
  step "Add an agents route to the AI Gateway and attach the agent AuthPolicy" \
    "Separate HTTPRoute $AGENT_ROUTE (path $AGENT_ROUTE_PREFIX/v1) to the same UC4 model, so UC4's API-key policy is untouched. Agents authenticate with their SA token (audience ai-gateway); OPA allows research -> chat/embeddings, code -> nothing. Wait until Enforced=True." \
    oc apply -f "$RR/25-agents-httproute.yaml" -f "$RR/30-authpolicy.yaml"
  step_sh "Check the policy is enforced" "" \
    "oc wait authpolicy/agent-api-access -n $NS_MODELS --for=condition=Enforced --timeout=180s"
  step_sh "Test the gateway matrix (agent-research 200, agent-code 403)" \
    "Same verify.sh, now with the agents route URL: tokens are minted per agent SA with audience ai-gateway." \
    "AI_GATEWAY_URL=https://ai-gateway.$APPS_DOMAIN$AGENT_ROUTE_PREFIX $U/verify.sh"
else
  if [[ "${HAS_KUADRANT:-false}" != true ]]; then why="Kuadrant AuthPolicy CRD not installed (Day 1 UC1 add-ons: Connectivity Link)"
  else why="UC4 HTTPRoute $NS_MODELS/$MODEL_NAME not found (run Day 2 UC4 first)"; fi
  warn "Gateway layer skipped: $why. RBAC, NetworkPolicy and the tool policy below still apply; re-run this script after fixing it to get the AuthPolicy step."
fi

if oc get deploy agent-supervisor -n "$NS_AGENTS" >/dev/null 2>&1; then
  step "Turn on tool-policy enforcement in the UC22 supervisor" \
    "Every tool call is checked against agent-policy.yaml; denials go back to the agent as 'DENIED by policy: ...' and every decision is written to the audit log." \
    oc set env deploy/agent-supervisor -n "$NS_AGENTS" AGENT_POLICY_FILE=/opt/app/vendor/agent-policy.yaml AGENT_AUDIT_LOG=/tmp/agent-audit.jsonl
  step_sh "Run a task and read the policy decisions" \
    "Expect allow decisions for search_knowledge_base/read_document/run_python and a deny if an agent reaches outside its grants." \
    "oc rollout status deploy/agent-supervisor -n $NS_AGENTS --timeout=180s && labs/day07-agents/uc22-supervisor/verify.sh && oc exec -n $NS_AGENTS deploy/agent-supervisor -- cat /tmp/agent-audit.jsonl | tail -5"
else
  warn "agent-supervisor not deployed yet (UC22): run UC22, then re-run ./run.sh to get the enforcement steps"
fi
