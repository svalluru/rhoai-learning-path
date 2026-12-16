#!/usr/bin/env bash
# UC37: agent audit trails that answer the four Fullsend questions (what / why / which data / outcome),
# hash-chained so tampering is detectable. Works from pod logs and files; LokiStack is optional.
#   ./run.sh          prepare + print the walkthrough
#   ./run.sh --auto   run it all
source "$(cd "$(dirname "$0")/../../.." && pwd)/common/lib.sh"
lab_mode "$@"
HERE="$(cd "$(dirname "$0")" && pwd)"; U="$(rel "$HERE")"
cd "$REPO_ROOT"
envcmd() { printf "bash -c 'source common/env.sh && %s'" "$1"; }
require_login
ensure_ns "$NS_AGENTS"
R="$(render_dir "$HERE/manifests")"; RR="$(rel "$R")"
py_env
mkdir -p results
oc create configmap audit-lib -n "$NS_AGENTS" \
  --from-file="$HERE/audit/__init__.py" --from-file="$HERE/audit/logger.py" --from-file="$HERE/audit/schema.json" \
  --from-file="$HERE/scripts/demo_pipeline.py" --dry-run=client -o yaml | oc apply -f - >/dev/null

step_sh "Read the audit schema and logger" \
  "One event per agent action: what (action_type, name, params), why (reason, plan step, policy refs), data_accessed (resource, classification, access), outcome (status, latency, side effects), plus correlation ids (session, request, trace_id) and a hash chain (prev_hash -> hash)." \
  "jq '.properties | keys' $U/audit/schema.json; sed -n '1,50p' $U/audit/logger.py"

step_sh "Run the audited demo pipeline locally and build the report" \
  "Simulates gateway -> guardrails -> supervisor -> research (retrieval, ticket, LLM) -> output rails for a few sessions, including a denied tool call and a blocked jailbreak. The report answers the four questions per session and verifies the hash chain ('intact')." \
  "$(envcmd ".venv/bin/python $U/scripts/demo_pipeline.py --speed 50 --quiet --out results/uc37-audit.jsonl && .venv/bin/python $U/scripts/audit_report.py --file results/uc37-audit.jsonl --out results/uc37-audit-report.md") && head -30 results/uc37-audit-report.md"

step_sh "Tamper with one event and verify again" \
  "Edit a field in the middle of the chain: the report flags 'content hash mismatch'; deleting a line shows a 'gap'. That is what makes the trail evidence rather than just logs." \
  "sed '5s/\"success\"/\"denied\"/' results/uc37-audit.jsonl > results/uc37-tampered.jsonl && $(envcmd ".venv/bin/python $U/scripts/audit_report.py --file results/uc37-tampered.jsonl --out results/uc37-tampered-report.md") ; grep -A3 -i integrity results/uc37-tampered-report.md"

step "Run the same pipeline in-cluster (audit lines go to the pod log)" \
  "The Job prints one JSON audit event per line to stdout - the form a log collector ships to Loki." \
  oc apply -f "$RR/20-audit-demo-job.yaml"

step_sh "Build the report from the pod logs" "" \
  "oc wait --for=condition=complete job/audit-demo -n $NS_AGENTS --timeout=300s && $(envcmd ".venv/bin/python $U/scripts/audit_report.py --oc-logs $NS_AGENTS/job/audit-demo --out results/uc37-audit-report-cluster.md") && head -20 results/uc37-audit-report-cluster.md"

if oc get deploy agent-supervisor -n "$NS_AGENTS" >/dev/null 2>&1; then
  step_sh "Look at the real agent's policy decisions (UC26)" \
    "With AGENT_POLICY_FILE set, the UC22 supervisor writes every tool-policy decision (agent, tool, allowed, reason) to /tmp/agent-audit.jsonl - the 'why/outcome' part of the trail for real traffic." \
    "oc exec -n $NS_AGENTS deploy/agent-supervisor -- tail -5 /tmp/agent-audit.jsonl"
fi

if [[ "${HAS_LOKI:-false}" == true && "${HAS_CLUSTER_LOGGING:-false}" == true ]]; then
  step_sh "Query the shipped audit events in Loki (LogQL)" \
    "See logql.md for more queries (per session, denied actions, confidential data access)." \
    "GW=\$(oc get route logging-loki -n openshift-logging -o jsonpath='{.spec.host}'); $(envcmd ".venv/bin/python $U/scripts/audit_report.py --loki https://\$GW/api/logs/v1/application --token \$(oc whoami -t) --insecure --out results/uc37-audit-report-loki.md")"
else
  log "LokiStack / Cluster Logging not installed (HAS_LOKI=${HAS_LOKI:-false}): audit events stay in pod logs and files, which is enough for this lab. Admin-side setup to ship them: $RR/../manifests/platform-admin/ (via Day 1 UC1 add-ons)."
fi
