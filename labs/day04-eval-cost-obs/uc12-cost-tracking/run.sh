#!/usr/bin/env bash
# UC12 - AI cost tracking: recording rules turn GPU-hours and token counts into dollars.
#   ./run.sh          prepare + print the walkthrough      ./run.sh --auto   run it unattended
# Cost is measured on models served on THIS cluster (UC4 Granite on an L4); the remote MaaS endpoint
# exposes no metrics here, so its cost comes from your provider's bill (see cost-model.yaml).
source "$(cd "$(dirname "$0")/../../.." && pwd)/common/lib.sh"
UC="$(cd "$(dirname "$0")" && pwd)"
source "$(cd "$(dirname "$0")/.." && pwd)/lib/steps.sh"
lab_mode "$@"
require_login
cd "$REPO_ROOT"
ensure_ns "$NS_PLATFORM"
py_env
R="$(rel "$(render_dir "$UC/manifests")")"
S="$(rel "$UC/scripts")"
admin_step() { if [[ "$AUTO" == 1 && "${ALLOW_ADMIN:-0}" != 1 ]]; then warn "skipping admin step '$1' (set ALLOW_ADMIN=1)"; else step_sh "$@"; fi; }

step_sh "Load the lab environment in your shell" \
  "Venv + LLM_*/cluster vars (GPU_HOURLY_COST_USD=$GPU_HOURLY_COST_USD drives the \$ figures)." \
  "source .venv/bin/activate; set -a; source .env; source common/env.sh; set +a"
if [[ "$UWM_ENABLED" != true ]]; then
  warn "user-workload monitoring is OFF: vLLM token metrics are not collected yet (GPU metrics from DCGM already are)"
  admin_step "(cluster admin) Enable monitoring for user-defined projects" \
    "cluster-monitoring-config does not exist on this cluster yet, so applying the file is safe (it creates it). Prometheus for user workloads starts in openshift-user-workload-monitoring." \
    "oc apply -f $(rel "$REPO_ROOT/labs/day04-eval-cost-obs/uc13-observability/admin/01-enable-user-workload-monitoring.yaml")"
fi
admin_step "(cluster admin) Let ai-platform rules aggregate across namespaces" \
  "Cost rules in $NS_PLATFORM sum vLLM (ai-models) and DCGM (nvidia-gpu-operator) series; without this they only see their own namespace. Run after UWM is up. Applying replaces config.yaml in user-workload-monitoring-config - if you customised it already, merge by hand (oc edit)." \
  "oc apply -f $(rel "$UC/admin/uwm-config-patch.yaml")"
isvc_ready "$NS_MODELS" "$MODEL_NAME" || warn "UC4 model $MODEL_NAME is not Ready: token/cost-per-request series stay empty until it serves traffic"

step "Create the cost recording rules" \
  "ai:gpu_allocated:sum, ai:gpu_cost_usd_per_hour:sum (by namespace), token/request rates, ai:cost_usd_per_1k_tokens, ai:cost_usd_per_request, ai:gpu_idle_cost_usd_per_hour:sum. Rules evaluate every 1m; give them a few minutes of traffic." \
  oc apply -f "$R/01-cost-recording-rules.yaml"
if [[ "$HAS_GRAFANA" != true ]] && ! oc get crd grafanadashboards.grafana.integreatly.org >/dev/null 2>&1; then
  step "Install Grafana (once, shared by UC12/UC13)" \
    "Not installed yet (HAS_GRAFANA=false). Day 1 UC1 can install it instead. Without Grafana, skip the next step and use Observe -> Metrics in the console." \
    labs/day04-eval-cost-obs/grafana/install.sh $([[ "$AUTO" == 1 ]] && echo --auto)
fi
step_sh "Publish the 'AI Cost' dashboard" "Dashboard JSON goes in a ConfigMap; the GrafanaDashboard CR tells Grafana to load it." \
  "oc create configmap ai-cost-dashboard -n $NS_PLATFORM --from-file=dashboard.json=$(rel "$UC/manifests/dashboard-ai-cost.json") --dry-run=client -o yaml | oc apply -f - && oc apply -f $R/02-cost-dashboard.yaml"
pf_step "Port-forward the local model" "UC13's load generator reaches UC4 through this." \
  "$NS_MODELS" "deploy/${MODEL_NAME}-predictor" 18080:8080
step_sh "Generate some traffic on the local model so there is something to cost" \
  "Two short phases (4 then 16 concurrent) so token counters and GPU-hours move." \
  "python $(rel "$REPO_ROOT/labs/day04-eval-cost-obs/uc13-observability/scripts/load_gen.py") --target local --phases 4,16 --phase-seconds 60"
step_sh "Query a rule yourself" "Observe -> Metrics in the console accepts the same PromQL." \
  "echo 'In the console: Observe -> Metrics -> ai:cost_usd_per_1k_tokens   and   ai:gpu_cost_usd_per_hour:sum   and   ai:gpu_idle_cost_usd_per_hour:sum'"
step "Quarterly-style report from live metrics" \
  "Answers 'what did AI cost?' by model, namespace and workload type. --demo prints the same report from synthetic data if the cluster has no history yet." \
  python "$S/cost_report.py" --live --range "${COST_RANGE:-7d}"
