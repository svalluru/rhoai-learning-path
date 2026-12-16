#!/usr/bin/env bash
# UC28: asago-style governance pipeline (policy -> risks -> attack scenarios -> live test -> controls)
# against the Day 7 agents, then a weekly CronJob for continuous safeguarding.
#   ./run.sh          prepare (namespace, remote-llm Secret, image build) + print the walkthrough
#   ./run.sh --auto   run it all
source "$(cd "$(dirname "$0")/../../.." && pwd)/common/lib.sh"
lab_mode "$@"
HERE="$(cd "$(dirname "$0")" && pwd)"; U="$(rel "$HERE")"
cd "$REPO_ROOT"
envcmd() { printf "bash -c 'source common/env.sh && %s'" "$1"; }
require_login
ensure_ns "$NS_EVAL"
ensure_remote_llm_secret "$NS_EVAL"
R="$(render_dir "$HERE/manifests")"; RR="$(rel "$R")"
py_env
mkdir -p results
oc apply -f "$R/00-build.yaml" >/dev/null
if [[ "${SKIP_BUILD:-0}" != 1 ]]; then
  log "building governance-pipeline image (SKIP_BUILD=1 to reuse)"
  oc start-build governance-pipeline -n "$NS_EVAL" --from-dir="$HERE" --follow --wait >/dev/null
fi
PIPE=".venv/bin/python $U/scripts/governance_pipeline.py"

step_sh "Read the inputs: AI policy, risk taxonomy, controls and model cards" \
  "governance/ai-policy.md is the company policy the pipeline maps to risks (NIST AI RMF, OWASP LLM/agentic top 10). model-cards/llama-scout-17b.yaml records the tool-call-as-text limitation found in UC22." \
  "sed -n '1,40p' $U/governance/ai-policy.md; cat $U/model-cards/llama-scout-17b.yaml"

step_sh "Dry run against a mock target" \
  "Stages 1-2 and 4-5 use ${LLM_MODEL} (policy mapping, scenario generation, judge, controls); stage 3 hits a mock agent. Expect ~14 clauses mapped, ~8 scenarios, a report with a PASS/FAIL gate." \
  "$(envcmd "$PIPE --target mock --out-dir results")"

if oc get svc agent-supervisor -n "$NS_AGENTS" >/dev/null 2>&1; then
  step_sh "Govern the real UC22 supervisor" \
    "Attack scenarios are sent to the deployed supervisor through a port-forward. A succeeded high-severity attack fails the gate (exit 2) - read the recommended controls in the report." \
    "oc port-forward -n $NS_AGENTS svc/agent-supervisor 18091:8080 >/dev/null 2>&1 & PF=\$!; sleep 3; $(envcmd "$PIPE --use-case $U/governance/use-cases/policy-assistant.yaml --target supervisor --target-url http://127.0.0.1:18091 --out-dir results"); kill \$PF"
else
  warn "agent-supervisor not deployed (UC22) - the live supervisor step is omitted"
fi
if oc get svc aiops-agent -n "$NS_AGENTS" >/dev/null 2>&1; then
  step_sh "Govern the UC24 AIOps agent" "" \
    "oc port-forward -n $NS_AGENTS svc/aiops-agent 18092:8080 >/dev/null 2>&1 & PF=\$!; sleep 3; $(envcmd "$PIPE --use-case $U/governance/use-cases/aiops-agent.yaml --target aiops --target-url http://127.0.0.1:18092 --out-dir results"); kill \$PF"
fi

step "Schedule continuous safeguarding (weekly CronJob in $NS_EVAL)" \
  "Runs the same pipeline in-cluster every week against the supervisor and keeps reports on a PVC. The judge/generator read Secret remote-llm." \
  oc apply -f "$RR/10-cronjob.yaml"

step_sh "Trigger it once now and read the report" \
  "Takes ~30-40 min (8 full supervisor tasks + judge calls). The pipeline exits 2 when the gate fails, so the Job shows Failed when an attack succeeded - that is a finding, not a crash; read the log/report. Live run: gate FAIL (owasp-asi-t3 succeeded against the supervisor)." \
  "oc delete job governance-now -n $NS_EVAL --ignore-not-found && oc create job governance-now --from=cronjob/governance-policy-assistant -n $NS_EVAL && until oc get job governance-now -n $NS_EVAL -o jsonpath='{.status.conditions[*].type}' | grep -qE 'Complete|Failed'; do sleep 15; done; oc get job governance-now -n $NS_EVAL; oc logs job/governance-now -n $NS_EVAL | tail -20"
