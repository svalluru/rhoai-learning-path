#!/usr/bin/env bash
# UC13 - Full inference-stack observability: vLLM + GPU metrics, SLO rules/alerts, dashboards, load test.
#   ./run.sh          prepare + print the walkthrough      ./run.sh --auto   run it unattended
# Two layers, both shown:
#   A. Red Hat AI managed observability (DSCI spec.monitoring) - needs COO + Tempo + OTel operators.
#   B. Do-it-yourself on user-workload monitoring - PodMonitor, PrometheusRules, Grafana.
# Metrics only exist for models served on THIS cluster, so the load test targets UC4 (--target local).
source "$(cd "$(dirname "$0")/../../.." && pwd)/common/lib.sh"
UC="$(cd "$(dirname "$0")" && pwd)"
source "$(cd "$(dirname "$0")/.." && pwd)/lib/steps.sh"
lab_mode "$@"
require_login
cd "$REPO_ROOT"
ensure_ns "$NS_MODELS"; ensure_ns "$NS_PLATFORM"
py_env
R="$(rel "$(render_dir "$UC/manifests")")"
A="$(rel "$UC/admin")"
S="$(rel "$UC/scripts")"
admin_step() { if [[ "$AUTO" == 1 && "${ALLOW_ADMIN:-0}" != 1 ]]; then warn "skipping admin step '$1' (set ALLOW_ADMIN=1)"; else step_sh "$@"; fi; }

step_sh "Load the lab environment in your shell" "Venv + LLM_* and cluster vars." \
  "source .venv/bin/activate; set -a; source .env; source common/env.sh; set +a"

# ---- A: managed observability ------------------------------------------------
if [[ "$HAS_COO" == true && "$HAS_TEMPO" == true && "$HAS_OTEL" == true ]]; then
  ok "COO, Tempo and OTel operators present"
else
  admin_step "(cluster admin) Install Cluster Observability, Tempo and OpenTelemetry operators" \
    "Prerequisites of the managed stack (all 'stable' in redhat-operators on this cluster). Day 1 UC1 can do this instead. The DSCI currently reports MonitoringStackAvailable=False 'Metrics not configured'." \
    "oc apply -f $A/02-observability-operators.yaml"
fi
admin_step "(cluster admin) Turn on Red Hat AI managed metrics + traces" \
  "Patches the DSCI (validated with a server dry-run on RHOAI 3.5.6). The operator creates a MonitoringStack and Tempo in redhat-ods-monitoring and ships KServe/vLLM dashboards. Watch the DSCI condition MonitoringStackAvailable turn True." \
  "oc patch dscinitialization default-dsci --type merge --patch-file $A/03-dsci-monitoring-patch.yaml && oc get dscinitialization default-dsci -o jsonpath='{range .status.conditions[*]}{.type}={.status}{\"\\n\"}{end}' | grep -i monitor"

# ---- B: user-workload monitoring -----------------------------------------------
if [[ "$UWM_ENABLED" != true ]]; then
  admin_step "(cluster admin) Enable monitoring for user-defined projects" \
    "cluster-monitoring-config does not exist yet on this cluster, so this creates it. Needed for the vLLM PodMonitor and the SLO rules below." \
    "oc apply -f $A/01-enable-user-workload-monitoring.yaml && oc get pods -n openshift-user-workload-monitoring"
fi
isvc_ready "$NS_MODELS" "$MODEL_NAME" || warn "UC4 model $MODEL_NAME is not Ready: deploy it (Day 2 UC4) or the vLLM panels stay empty"
step "Scrape vLLM metrics from the model pods" \
  "PodMonitor for /metrics on port 8080 of every vLLM predictor in $NS_MODELS. KServe on 3.5.6 also creates a <model>-metrics Service; if 'oc get servicemonitor -n $NS_MODELS' already lists one, skip this to avoid double counting. Check Observe -> Targets shows it Up after a minute." \
  oc apply -f "$R/01-podmonitor-vllm.yaml"
step "SLO recording rules and alerts for the models" \
  "TTFT p95, inter-token latency, queue depth (vllm:num_requests_waiting), KV-cache usage, error rate; 6 alerts with 'for' windows." \
  oc apply -f "$R/02-slo-rules-models.yaml"
step "GPU rules (DCGM)" \
  "DCGM metrics are already in platform Prometheus on this cluster (4 L4s report). These rules add per-model GPU utilisation and memory headroom." \
  oc apply -f "$R/03-gpu-rules-platform.yaml"
if [[ -n "${ALERT_WEBHOOK_URL:-}" ]]; then
  step "Route alerts to your webhook" "AlertmanagerConfig in $NS_MODELS (needs enableUserAlertmanagerConfig from the admin step)." \
    oc apply -f "$R/04-alertmanagerconfig.yaml"
fi
if [[ "$HAS_GRAFANA" != true ]] && ! oc get crd grafanadashboards.grafana.integreatly.org >/dev/null 2>&1; then
  step "Install Grafana (once, shared by UC12/UC13)" \
    "Not installed yet (HAS_GRAFANA=false). Day 1 UC1 can install it instead. Without Grafana, skip the next step and use Observe -> Metrics in the console." \
    labs/day04-eval-cost-obs/grafana/install.sh $([[ "$AUTO" == 1 ]] && echo --auto)
fi
step_sh "Publish the 'LLM Inference - Full Stack' dashboard (15 panels)" "Dashboard JSON goes in a ConfigMap; the GrafanaDashboard CR tells Grafana to load it." \
  "oc create configmap llm-inference-dashboard -n $NS_PLATFORM --from-file=dashboard.json=$(rel "$UC/manifests/dashboard-llm-inference.json") --dry-run=client -o yaml | oc apply -f - && oc apply -f $R/05-dashboard.yaml"
pf_step "Port-forward the local model" \
  "The load generator runs on your laptop and reaches UC4 through this." \
  "$NS_MODELS" "deploy/${MODEL_NAME}-predictor" 18080:8080
step "Generate load in phases (2 -> 16 -> 64 -> 2 concurrent)" \
  "Watch the dashboard while it runs: TTFT and queue depth climb at 64, KV-cache usage rises, GPU util saturates; alerts may go Pending." \
  python "$S/load_gen.py" --target local --phase-seconds "${LOAD_PHASE_SECONDS:-90}"
step "Check every expected metric is present" \
  "Queries Thanos for each vLLM/DCGM series the rules and dashboards use and reports gaps." \
  python "$S/check_metrics.py" --namespace "$NS_MODELS"
