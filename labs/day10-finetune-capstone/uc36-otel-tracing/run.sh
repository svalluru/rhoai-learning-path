#!/usr/bin/env bash
# UC36: distributed tracing for the agentic workflow - Tempo + OpenTelemetry Collector, then point the
# UC22 supervisor (and optionally vLLM) at it and read a trace end to end.
#   ./run.sh                          prepare + print the walkthrough
#   ./run.sh --auto                   run it all
#   ENABLE_VLLM_TRACING=1 ./run.sh    also add --otlp-traces-endpoint to the UC4 model
source "$(cd "$(dirname "$0")/../../.." && pwd)/common/lib.sh"
lab_mode "$@"
HERE="$(cd "$(dirname "$0")" && pwd)"; U="$(rel "$HERE")"
cd "$REPO_ROOT"
envcmd() { printf "bash -c 'source common/env.sh && %s'" "$1"; }
require_login
MISSING=()
[[ "${HAS_OTEL:-false}" == true ]] || MISSING+=("Red Hat build of OpenTelemetry")
[[ "${HAS_TEMPO:-false}" == true ]] || MISSING+=("Tempo Operator")
if (( ${#MISSING[@]} )); then
  msg="not installed: ${MISSING[*]}. Install them with the Day 1 UC1 platform add-ons (labs/day01-platform/uc01-helm-gitops), then re-run common/detect-cluster.sh and this script."
  [[ "$AUTO" == 1 ]] && die "$msg"
  warn "$msg The steps below are printed for reference; steps 1-3 will fail until then."
fi
ensure_ns "$NS_PLATFORM"
R="$(render_dir "$HERE/manifests")"; RR="$(rel "$R")"
py_env
OTLP_HTTP="http://otel-collector.${NS_PLATFORM}.svc.cluster.local:4318"
OTLP_GRPC="http://otel-collector.${NS_PLATFORM}.svc.cluster.local:4317"

step "Deploy Tempo (single-binary TempoMonolithic with a PV and the Jaeger UI)" \
  "Stores traces; exposes the Tempo query API on tempo-traces:3200 and a Jaeger UI route." \
  oc apply -f "$RR/10-tempo.yaml"

step "Deploy the OpenTelemetry Collector" \
  "Receives OTLP (4317 gRPC / 4318 HTTP) from the agents, batches, exports to Tempo, and derives RED metrics per agent/tool/model (spanmetrics connector, port 8889)." \
  oc apply -f "$RR/20-otel-collector.yaml"

step_sh "Scrape span metrics and allow OTLP from the agent namespaces" \
  "ServiceMonitor for the spanmetrics port (user-workload monitoring must be on to see them in Prometheus) + NetworkPolicy." \
  "oc apply -f $RR/30-monitoring.yaml; oc rollout status deploy/otel-collector -n $NS_PLATFORM --timeout=300s; oc get pods -n $NS_PLATFORM"

step_sh "Point the UC22 supervisor at the collector" \
  "Sets OTEL_EXPORTER_OTLP_ENDPOINT in its ConfigMap and restarts it. The UC26 egress policy already allows ${NS_PLATFORM}:4318." \
  "oc patch cm agent-supervisor-config -n $NS_AGENTS --type merge -p '{\"data\":{\"OTEL_EXPORTER_OTLP_ENDPOINT\":\"$OTLP_HTTP\"}}' && oc rollout restart deploy/agent-supervisor -n $NS_AGENTS && oc rollout status deploy/agent-supervisor -n $NS_AGENTS --timeout=300s"

if [[ "${ENABLE_VLLM_TRACING:-0}" == 1 ]]; then
  step_sh "Trace inside vLLM too (local UC4 model)" \
    "Adds --otlp-traces-endpoint so model-server spans join the same trace (traceparent propagated by the client). VERIFY: the vLLM image must include the OpenTelemetry packages." \
    "oc patch isvc $MODEL_NAME -n $NS_MODELS --type=json -p '[{\"op\":\"add\",\"path\":\"/spec/predictor/model/args/-\",\"value\":\"--otlp-traces-endpoint=$OTLP_GRPC\"},{\"op\":\"add\",\"path\":\"/spec/predictor/model/args/-\",\"value\":\"--collect-detailed-traces=all\"}]'"
fi

step_sh "Send one traced multi-agent task" \
  "The supervisor emits supervisor.run > supervisor.decide / agent.<name> > llm.chat (gen_ai.* attributes, token usage) and tool.<name>. Calls to the remote model are client spans; the remote side is not traced." \
  "oc port-forward -n $NS_AGENTS svc/agent-supervisor 18090:8080 >/dev/null 2>&1 & PF=\$!; sleep 6; curl -s -X POST http://127.0.0.1:18090/v1/tasks -H 'Content-Type: application/json' -d '{\"task\":\"Find the travel hotel limit and compute the max reimbursement for 2 people, 3 nights.\"}' | jq '{task_id, latency_ms, agents: [.steps[].agent]}'; kill \$PF"

step_sh "Read the trace: where did the time go?" \
  "trace_summary.py pulls the latest agent-supervisor trace from Tempo and prints the span tree with durations: expect most time in llm.chat spans (remote model), little in tools. Then open the Jaeger UI route and find the same trace." \
  "sleep 10; oc port-forward -n $NS_PLATFORM svc/tempo-traces 13200:3200 >/dev/null 2>&1 & PF=\$!; sleep 3; $(envcmd ".venv/bin/python $U/scripts/trace_summary.py --tempo http://127.0.0.1:13200 --service agent-supervisor --out results/uc36-trace-summary.md"); kill \$PF; oc get route -n $NS_PLATFORM -o jsonpath='{range .items[*]}https://{.spec.host}{\"\\n\"}{end}'"

log "prod app / capstone: set config.otelEndpoint=$OTLP_HTTP (prod-app values) to join the same traces"
