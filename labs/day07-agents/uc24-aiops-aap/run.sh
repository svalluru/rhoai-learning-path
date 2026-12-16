#!/usr/bin/env bash
# UC24: AIOps agent - LLM triage of infrastructure alerts -> Ansible Automation Platform job templates.
# AAP is not installed on this cluster (HAS_AAP=false), so launches stay in DRY-RUN mode: every decision
# records the exact AAP API call it would make. With AAP: export AAP_URL AAP_TOKEN, AIOPS_EXECUTE=true.
#   ./run.sh          prepare (namespace, Secrets, image build) + print the walkthrough
#   ./run.sh --auto   run it all
source "$(cd "$(dirname "$0")/../../.." && pwd)/common/lib.sh"
lab_mode "$@"
HERE="$(cd "$(dirname "$0")" && pwd)"; U="$(rel "$HERE")"
cd "$REPO_ROOT"
envcmd() { printf "bash -c 'source common/env.sh && %s'" "$1"; }
export AAP_URL="${AAP_URL:-}" AAP_TOKEN="${AAP_TOKEN:-}" AIOPS_EXECUTE="${AIOPS_EXECUTE:-false}"
require_login
ensure_ns "$NS_AGENTS"
ensure_remote_llm_secret "$NS_AGENTS"
R="$(render_dir "$HERE/manifests")"; RR="$(rel "$R")"
py_env
mkdir -p results
oc apply -f "$R/10-secret.yaml" -f "$R/00-build.yaml" >/dev/null
if [[ "${SKIP_BUILD:-0}" != 1 ]]; then
  log "building aiops-agent image in-cluster (SKIP_BUILD=1 to reuse)"
  oc start-build aiops-agent -n "$NS_AGENTS" --from-dir="$HERE" --follow --wait >/dev/null
fi
[[ "${HAS_AAP:-false}" == true || -n "$AAP_URL" ]] || warn "AAP not installed: AAP steps run as dry runs (that is expected for this lab)"

step_sh "Triage the 6 sample alerts locally" \
  "Each alert -> LLM classification (category, severity, confidence) -> a remediation from the fixed catalog in remediation/ (the model cannot invent playbooks). Low confidence or unknown alerts go to read-only diagnostics. Expect e.g. KubePodCrashLooping -> pod_crashloop_oom, conf ~0.9, launch 'AIOps - Restart crashlooping workload' (dry run)." \
  "$(envcmd "AIOPS_EXECUTE=$AIOPS_EXECUTE .venv/bin/python $U/scripts/aiops_agent.py --alerts $U/data/alerts --log results/uc24-decisions.jsonl")"

step_sh "Inspect the decision log" \
  "One JSON line per alert: the classification, the chosen job template, extra_vars, and the AAP API call it would make (aap.dry_run=true)." \
  "jq -c '{alert: .alertname, category: .classification.category, confidence: .classification.confidence, aap}' results/uc24-decisions.jsonl"

step_sh "Show the AAP objects the agent expects (project, inventory, job templates)" \
  "Dry run prints what setup_aap.py would create. With AAP: export AAP_URL/AAP_TOKEN and add --execute." \
  "$(envcmd ".venv/bin/python $U/scripts/setup_aap.py")"

step "Deploy the agent as a webhook service" \
  "Same logic behind POST /v1/alerts so Alertmanager (or EDA, rulebooks/) can call it." \
  oc apply -f "$RR/20-deployment.yaml"

step "Wait for it" "" oc rollout status deploy/aiops-agent -n "$NS_AGENTS" --timeout=300s

step_sh "Send a simulated Alertmanager webhook" \
  "Posts alerts/01-crashloop.json the way Alertmanager would. Expect the same decision as the local run." \
  "jq -c '{alerts:[.]}' $U/data/alerts/01-crashloop.json | oc exec -i -n $NS_AGENTS deploy/aiops-agent -- python -c \"import sys,urllib.request;r=urllib.request.urlopen(urllib.request.Request('http://localhost:8080/v1/alerts',data=sys.stdin.read().encode(),headers={'Content-Type':'application/json'}),timeout=120);print(r.read().decode())\""

if [[ "${UWM_ENABLED:-false}" == true ]]; then
  step "Route user-workload alerts from $NS_MODELS to the agent" \
    "AlertmanagerConfig in $NS_MODELS sends firing alerts to the webhook." \
    oc apply -f "$RR/40-alertmanager.yaml"
else
  warn "user-workload monitoring is off (UWM_ENABLED=false): skipping AlertmanagerConfig. Enable it in Day 4 UC13, re-run common/detect-cluster.sh, then: oc apply -f $RR/40-alertmanager.yaml"
fi
