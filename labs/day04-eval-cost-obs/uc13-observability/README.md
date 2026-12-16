# UC13 — Full Inference-Stack Observability

**Goal:** monitor LLM inference in production: TTFT, inter-token latency, queue depth, KV cache, GPU utilisation and memory, error rates. Alert on SLO violations.

## On this cluster (RHOAI 3.5.6)
- The managed stack exists in 3.5.6: the DSCI `spec.monitoring` schema has `metrics`, `traces` (`storage.backend` pv|s3|gcs) and `alerting`, and `admin/03` passes a server dry-run. The DSCI currently reports `MonitoringStackAvailable=False` ("Metrics not configured"), because the COO, Tempo and OpenTelemetry operators are not installed. All three are in `redhat-operators`, channel `stable`.
- User-workload monitoring is off. DCGM GPU metrics are already collected by platform Prometheus.
- Load and metrics target UC4's local model (`--target local`): only models served here produce vLLM metrics.

## Two layers
1. **Red Hat AI 3.6 managed observability (GA).** Set `spec.monitoring.managementState: Managed` in the DSCInitialization (`admin/03`), after the prerequisite operators (`admin/02`: Cluster Observability Operator, Tempo, OpenTelemetry). The platform then deploys and manages Prometheus, Tempo, Loki and Perses, with OpenTelemetry metrics, logs and traces from vLLM, the llm-d scheduler, MaaS and KServe. That includes the llm-d dashboard panels (queue depth, KV cache, TTFT, prefill/decode split), MLflow agent observability, and Korrel8r signal correlation (Tech Preview).
2. **Your SLOs on top** (this lab): a PodMonitor for vLLM, SLO recording rules and alerts, GPU alerts, a versioned Grafana dashboard, alert routing, and a load generator to prove it all works.

## Files
| File | Scope | Purpose |
|---|---|---|
| `admin/01-enable-user-workload-monitoring.yaml` | cluster (admin) | UWM + user AlertmanagerConfig |
| `admin/02-observability-operators.yaml` | cluster (admin) | COO, Tempo, OpenTelemetry subscriptions |
| `admin/03-dsci-monitoring-patch.yaml` | cluster (admin) | Enable managed observability |
| `manifests/01-podmonitor-vllm.yaml` | `${NS_MODELS}` | Scrape vLLM `/metrics` |
| `manifests/02-slo-rules-models.yaml` | `${NS_MODELS}` | p95 TTFT/ITL/E2E, queue, KV cache, abort ratio; 6 alerts |
| `manifests/03-gpu-rules-platform.yaml` | `${NS_PLATFORM}` | DCGM GPU saturation, memory, XID alerts |
| `manifests/04-alertmanagerconfig.yaml` | `${NS_MODELS}` | Route alerts to `ALERT_WEBHOOK_URL` |
| `manifests/dashboard-llm-inference.json` + `05-dashboard.yaml` | `${NS_PLATFORM}` | 15-panel Grafana dashboard |

## Walkthrough
`./run.sh` does the plumbing (namespaces `ai-models` and `ai-platform`, rendered manifests, venv) and prints these steps for you to run; `./run.sh --auto` runs them unattended (cluster-admin steps are printed but skipped unless ALLOW_ADMIN=1). Run the commands from the repo root, in one shell.

1. **Load the lab environment in your shell**
   Venv + LLM_* and cluster vars.
   ```bash
   source .venv/bin/activate; set -a; source .env; source common/env.sh; set +a
   ```
2. **(cluster admin) Install Cluster Observability, Tempo and OpenTelemetry operators**
   Prerequisites of the managed stack (all 'stable' in redhat-operators on this cluster). Day 1 UC1 can do this instead. The DSCI currently reports MonitoringStackAvailable=False 'Metrics not configured'.
   ```bash
   oc apply -f labs/day04-eval-cost-obs/uc13-observability/admin/02-observability-operators.yaml
   ```
3. **(cluster admin) Turn on Red Hat AI managed metrics + traces**
   Patches the DSCI (validated with a server dry-run on RHOAI 3.5.6). The operator creates a MonitoringStack and Tempo in redhat-ods-monitoring and ships KServe/vLLM dashboards. Watch the DSCI condition MonitoringStackAvailable turn True.
   ```bash
   oc patch dscinitialization default-dsci --type merge --patch-file labs/day04-eval-cost-obs/uc13-observability/admin/03-dsci-monitoring-patch.yaml && oc get dscinitialization default-dsci -o jsonpath='{range .status.conditions[*]}{.type}={.status}{"\n"}{end}' | grep -i monitor
   ```
4. **(cluster admin) Enable monitoring for user-defined projects**
   cluster-monitoring-config does not exist yet on this cluster, so this creates it. Needed for the vLLM PodMonitor and the SLO rules below.
   ```bash
   oc apply -f labs/day04-eval-cost-obs/uc13-observability/admin/01-enable-user-workload-monitoring.yaml && oc get pods -n openshift-user-workload-monitoring
   ```
5. **Scrape vLLM metrics from the model pods**
   PodMonitor for /metrics on port 8080 of every vLLM predictor in ai-models. KServe on 3.5.6 also creates a <model>-metrics Service; if 'oc get servicemonitor -n ai-models' already lists one, skip this to avoid double counting. Check Observe -> Targets shows it Up after a minute.
   ```bash
   oc apply -f labs/day04-eval-cost-obs/uc13-observability/rendered/01-podmonitor-vllm.yaml
   ```
6. **SLO recording rules and alerts for the models**
   TTFT p95, inter-token latency, queue depth (vllm:num_requests_waiting), KV-cache usage, error rate; 6 alerts with 'for' windows.
   ```bash
   oc apply -f labs/day04-eval-cost-obs/uc13-observability/rendered/02-slo-rules-models.yaml
   ```
7. **GPU rules (DCGM)**
   DCGM metrics are already in platform Prometheus on this cluster (4 L4s report). These rules add per-model GPU utilisation and memory headroom.
   ```bash
   oc apply -f labs/day04-eval-cost-obs/uc13-observability/rendered/03-gpu-rules-platform.yaml
   ```
8. **Install Grafana (once, shared by UC12/UC13)**
   Not installed yet (HAS_GRAFANA=false). Day 1 UC1 can install it instead. Without Grafana, skip the next step and use Observe -> Metrics in the console.
   ```bash
   labs/day04-eval-cost-obs/grafana/install.sh
   ```
9. **Publish the 'LLM Inference - Full Stack' dashboard (15 panels)**
   Dashboard JSON goes in a ConfigMap; the GrafanaDashboard CR tells Grafana to load it.
   ```bash
   oc create configmap llm-inference-dashboard -n ai-platform --from-file=dashboard.json=labs/day04-eval-cost-obs/uc13-observability/manifests/dashboard-llm-inference.json --dry-run=client -o yaml | oc apply -f - && oc apply -f labs/day04-eval-cost-obs/uc13-observability/rendered/05-dashboard.yaml
   ```
10. **Port-forward the local model (separate terminal, leave running)**
   The load generator runs on your laptop and reaches UC4 through this.
   ```bash
   oc port-forward -n ai-models deploy/granite-3-1-8b-instruct-predictor 18080:8080
   ```
11. **Generate load in phases (2 -> 16 -> 64 -> 2 concurrent)**
   Watch the dashboard while it runs: TTFT and queue depth climb at 64, KV-cache usage rises, GPU util saturates; alerts may go Pending.
   ```bash
   python labs/day04-eval-cost-obs/uc13-observability/scripts/load_gen.py --target local --phase-seconds 90
   ```
12. **Check every expected metric is present**
   Queries Thanos for each vLLM/DCGM series the rules and dashboards use and reports gaps.
   ```bash
   python labs/day04-eval-cost-obs/uc13-observability/scripts/check_metrics.py --namespace ai-models
   ```

## Verify
- `check_metrics.py` reports OK for every required metric.
- The Grafana dashboard shows the TTFT and ITL percentiles rising with load, and GPU utilisation per pod.
- At least one SLO alert fires under overload and resolves after cool-down.

<!-- ui-walkthrough:start -->
## UI walkthrough

Follow these in the browser to see what the lab built. Replace `${APPS_DOMAIN}` with your cluster's apps domain (`common/detect-cluster.sh` writes it to `common/env.local.sh`); the generated `lab-guide.html` shows the links resolved.

1. **Grafana:** Grafana -> dashboard 'LLM Inference - Full Stack'. _(checked in the browser on the lab cluster)_
   - Open: `https://grafana-ai-route-ai-platform.${APPS_DOMAIN}/d/llm-inference`
   - What this step does: The full-stack view of inference: latency, queueing, KV cache and GPU usage in one place.
   - Look for: p95 TTFT, p95 ITL, Requests running/waiting, KV cache used, GPU util.
   - Expect: Under the load phases: up to 745 tok/s at concurrency 64, TTFT p95 <= 0.93 s, GPU util 100%.
2. **OpenShift console:** Console -> Observe -> Alerting -> Alerting rules. Filter by name LLM. _(checked in the browser on the lab cluster)_
   - Open: `https://console-openshift-console.${APPS_DOMAIN}/monitoring/alertrules`
   - What this step does: Alert rules turn those metrics into SLOs that page someone when latency or errors go wrong.
   - Look for: LLMTimeToFirstTokenHigh, LLMInterTokenLatencyHigh, LLMRequestQueueBacklog, LLMKVCacheNearlyFull, LLMAbortRatioHigh, LLMServerDown.
   - Expect: All Inactive unless you push the load phases hard.
3. **OpenShift console:** Observe -> Metrics with a ready query: p95 time-to-first-token for the models. _(checked in the browser on the lab cluster)_
   - Open: `https://console-openshift-console.${APPS_DOMAIN}/monitoring/query-browser?query0=histogram_quantile(0.95%2C%20sum%20by%20(le)%20(rate(vllm%3Atime_to_first_token_seconds_bucket%7Bnamespace%3D%22ai-models%22%7D%5B5m%5D)))`
   - What this step does: Lets you run the SLO query yourself and see the number the alert is based on.
   - Look for: A line around 0.5-0.9 s while load runs.
   - Expect: Observed SLO rule value 0.70 s.
4. **OpenShift AI dashboard:** Dashboard -> Observe & monitor -> Dashboard (the managed observability stack UC13 turned on). _(checked in the browser on the lab cluster)_
   - Open: `https://rh-ai.${APPS_DOMAIN}/observe-and-monitor/dashboard`
   - What this step does: RHOAI's own managed observability dashboard, which UC13 enabled; no Grafana needed.
   - Look for: Tabs Cluster, Models, LLM Traffic, LLM Utilization, LLM Performance; Deployed models and GPU utilization tiles.
   - Try: Open the LLM Performance tab and set Project = ai-models.
   - Expect: Deployed models and memory charts populate. On the lab cluster the 'GPU utilization' and 'Request success rate' tiles showed No data in this view; Grafana's LLM Inference dashboard (step 1) has those numbers.

<!-- ui-walkthrough:end -->

## Checkpoint
- [x] Full-stack observability dashboards show real-time inference metrics

## Seen on the lab cluster (single node)

- KServe already creates a `<model>-metrics` ServiceMonitor for every InferenceService, so skip the
  PodMonitor step (step 3) to avoid double counting.
- The managed stack's second Alertmanager replica (`alertmanager-data-science-monitoringstack-1`) stays
  Pending: the operator sets pod anti-affinity and there is only one node. That's expected and harmless.
- Measured: c=2 29 tok/s, c=16 223 tok/s, c=64 745 tok/s with TTFT p95 < 0.93 s and 0 errors; GPU util 100%.
