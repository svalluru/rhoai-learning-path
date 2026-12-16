# UC12 — AI Cost Tracking Dashboard

**Goal:** answer "what did AI cost this quarter?", broken down by model, workload type, team and consumer, with unit economics: cost per 1K tokens, cost per request and GPU-hours.

## On this cluster
- Cost is measured for models served on the cluster's GPUs (4x NVIDIA L4; UC4's Granite). The remote MaaS endpoint exposes no metrics here, so put its price in `cost-model.yaml` and in UC14's `models.yaml` from your provider's bill.
- DCGM GPU metrics already reach platform Prometheus (all 4 L4s report). vLLM token metrics need user-workload monitoring, which is **off**. Enabling it is a cluster-admin step in the walkthrough; `cluster-monitoring-config` does not exist yet, so applying the admin file creates it safely.
- Grafana is not installed (`HAS_GRAFANA=false`): the walkthrough installs it once via `../grafana/install.sh` (community operator, namespaced), or Day 1 UC1 does.

## How cost is computed
- **Spend** = GPU-hours allocated to running pods (`kube_pod_container_resource_requests{resource="nvidia_com_gpu"}`) x hourly rate (`GPU_HOURLY_COST_USD`, or per GPU type in `cost-model.yaml`). Allocated GPUs cost money whether or not they are busy, so that is what is charged.
- **Usage** = vLLM counters `vllm:prompt_tokens_total`, `vllm:generation_tokens_total`, `vllm:request_success_total`.
- **Unit cost** = spend / usage, per namespace. A namespace's GPU-hours are split across models by token share.
- **Idle spend** = allocated GPUs under 10% DCGM utilisation (`DCGM_FI_DEV_GPU_UTIL`), with alert `AIGpuIdleSpend`.
- **Attribution**: namespace -> team / workload type, via `cost-model.yaml`.

## Walkthrough
`./run.sh` does the plumbing (namespace `ai-platform`, rendered manifests, venv) and prints these steps for you to run; `./run.sh --auto` runs them unattended (cluster-admin steps are printed but skipped unless ALLOW_ADMIN=1). Run the commands from the repo root, in one shell.

1. **Load the lab environment in your shell**
   Venv + LLM_*/cluster vars (GPU_HOURLY_COST_USD=2.50 drives the $ figures).
   ```bash
   source .venv/bin/activate; set -a; source .env; source common/env.sh; set +a
   ```
2. **(cluster admin) Enable monitoring for user-defined projects**
   cluster-monitoring-config does not exist on this cluster yet, so applying the file is safe (it creates it). Prometheus for user workloads starts in openshift-user-workload-monitoring.
   ```bash
   oc apply -f labs/day04-eval-cost-obs/uc13-observability/admin/01-enable-user-workload-monitoring.yaml
   ```
3. **(cluster admin) Let ai-platform rules aggregate across namespaces**
   Cost rules in ai-platform sum vLLM (ai-models) and DCGM (nvidia-gpu-operator) series; without this they only see their own namespace. Run after UWM is up. Applying replaces config.yaml in user-workload-monitoring-config - if you customised it already, merge by hand (oc edit).
   ```bash
   oc apply -f labs/day04-eval-cost-obs/uc12-cost-tracking/admin/uwm-config-patch.yaml
   ```
4. **Create the cost recording rules**
   ai:gpu_allocated:sum, ai:gpu_cost_usd_per_hour:sum (by namespace), token/request rates, ai:cost_usd_per_1k_tokens, ai:cost_usd_per_request, ai:gpu_idle_cost_usd_per_hour:sum. Rules evaluate every 1m; give them a few minutes of traffic.
   ```bash
   oc apply -f labs/day04-eval-cost-obs/uc12-cost-tracking/rendered/01-cost-recording-rules.yaml
   ```
5. **Install Grafana (once, shared by UC12/UC13)**
   Not installed yet (HAS_GRAFANA=false). Day 1 UC1 can install it instead. Without Grafana, skip the next step and use Observe -> Metrics in the console.
   ```bash
   labs/day04-eval-cost-obs/grafana/install.sh
   ```
6. **Publish the 'AI Cost' dashboard**
   Dashboard JSON goes in a ConfigMap; the GrafanaDashboard CR tells Grafana to load it.
   ```bash
   oc create configmap ai-cost-dashboard -n ai-platform --from-file=dashboard.json=labs/day04-eval-cost-obs/uc12-cost-tracking/manifests/dashboard-ai-cost.json --dry-run=client -o yaml | oc apply -f - && oc apply -f labs/day04-eval-cost-obs/uc12-cost-tracking/rendered/02-cost-dashboard.yaml
   ```
7. **Port-forward the local model (separate terminal, leave running)**
   UC13's load generator reaches UC4 through this.
   ```bash
   oc port-forward -n ai-models deploy/granite-3-1-8b-instruct-predictor 18080:8080
   ```
8. **Generate some traffic on the local model so there is something to cost**
   Two short phases (4 then 16 concurrent) so token counters and GPU-hours move.
   ```bash
   python labs/day04-eval-cost-obs/uc13-observability/scripts/load_gen.py --target local --phases 4,16 --phase-seconds 60
   ```
9. **Query a rule yourself**
   Observe -> Metrics in the console accepts the same PromQL.
   ```bash
   echo 'In the console: Observe -> Metrics -> ai:cost_usd_per_1k_tokens   and   ai:gpu_cost_usd_per_hour:sum   and   ai:gpu_idle_cost_usd_per_hour:sum'
   ```
10. **Quarterly-style report from live metrics**
   Answers 'what did AI cost?' by model, namespace and workload type. --demo prints the same report from synthetic data if the cluster has no history yet.
   ```bash
   python labs/day04-eval-cost-obs/uc12-cost-tracking/scripts/cost_report.py --live --range 7d
   ```

## Verify
- Querying `ai:gpu_cost_usd_per_hour:sum` in the console (Observe -> Metrics) returns one series per namespace with GPUs.
- The Grafana dashboard "AI Cost" shows spend, projected quarter, cost per 1K tokens and idle spend.
- `results/cost_report.md` has the four breakdown tables.

<!-- ui-walkthrough:start -->
## UI walkthrough

Follow these in the browser to see what the lab built. Replace `${APPS_DOMAIN}` with your cluster's apps domain (`common/detect-cluster.sh` writes it to `common/env.local.sh`); the generated `lab-guide.html` shows the links resolved.

1. **Grafana:** Open Grafana (admin / password from labs/day04-eval-cost-obs/grafana/02-grafana.yaml) -> dashboard 'AI Cost - What did AI cost this quarter?'. _(checked in the browser on the lab cluster)_
   - Open: `https://grafana-ai-route-ai-platform.${APPS_DOMAIN}/d/ai-cost`
   - What this step does: Answers 'what is AI costing us?' at a glance: spend per hour, per namespace, per 1K tokens, and idle GPU spend.
   - Look for: Panels: GPU spend (USD/hour, now), Projected spend this quarter, Blended cost per 1K tokens, Idle GPU spend, GPU spend by namespace.
   - Expect: GPU spend 2.5 USD/h per allocated L4 (rate from GPU_HOURLY_COST_USD); ai-models cost per 1K tokens ~0.005.
2. **OpenShift console:** Console -> Observe -> Metrics, query ai:cost_usd_per_1k_tokens (a recording rule from this lab). _(checked in the browser on the lab cluster)_
   - Open: `https://console-openshift-console.${APPS_DOMAIN}/monitoring/query-browser?query0=ai%3Acost_usd_per_1k_tokens`
   - What this step does: Shows the recording rule behind the dashboard, so you can query cost metrics yourself.
   - Look for: A series per namespace (ai-models).
   - Expect: Observed ~0.0049 USD per 1K tokens for ai-models.
3. **Terminal (repo root):** Print the quarterly-style report from live metrics.
   - What this step does: Turns the same metrics into a report broken down by model, workload, team and namespace.
   - Input:

     ```bash
     source .venv/bin/activate; set -a; source .env; source common/env.sh; set +a; python labs/day04-eval-cost-obs/uc12-cost-tracking/scripts/cost_report.py --live --range 7d
     ```

   - Expect: Cost by model, workload type, team and namespace (small numbers on a young cluster).

<!-- ui-walkthrough:end -->

## Checkpoint
- [x] Cost tracking is running and you can answer "what did AI cost?" by workload
