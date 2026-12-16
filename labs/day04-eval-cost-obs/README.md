# Day 4 — Model Evaluation, Cost Tracking and Inference Observability

| UC | Directory | What you build |
|---|---|---|
| 11 | `uc11-predeploy-gate/` | Release gate: macro-F1 accuracy, latency SLA, TrustyAI LMEvalJob, GuideLLM sweep, Tekton pipeline -> PASS/FAIL report |
| 12 | `uc12-cost-tracking/` | Cost recording rules (GPU-hours x rate, cost per 1K tokens and per request, idle spend), Grafana dashboard, quarterly report by model/team/workload |
| 13 | `uc13-observability/` | 3.6 managed observability enablement + vLLM PodMonitor, SLO rules and alerts, GPU alerts, 15-panel dashboard, load generator |
| 14 | `uc14-model-selection/` | Tool-calling + reasoning + latency + cost evaluation across candidates -> weighted decision matrix |

Shared pieces: `lib/evalkit.py` (OpenAI client, streaming TTFT/ITL probe, concurrent load runner, Thanos client) and `grafana/` (Grafana Operator, instance and Thanos datasource used by UC12 and UC13).

Admin-owned (cluster-scoped) changes are kept in `admin/` folders, separate from namespaced `manifests/`: enabling user workload monitoring, the label-enforcement exemption for cross-namespace cost rules, observability operators, and the DSCI monitoring patch.

## Running Day 4 on this cluster
Each `run.sh` prepares the lab and prints a numbered walkthrough; `--auto` runs it unattended. Cluster-admin steps are printed, but `--auto` skips them unless you set `ALLOW_ADMIN=1`.

| | Needs | Notes |
|---|---|---|
| UC11 | the remote model, or UC4 for the full gate | LMEval also needs DSC `permitOnline: allow` (admin, currently deny) |
| UC12 | UC4 serving traffic, user-workload monitoring (admin), Grafana | DCGM GPU metrics already flow; vLLM token metrics need UWM |
| UC13 | UC4, user-workload monitoring; managed stack needs COO + Tempo + OTel (admin) | DSCI patch validated by server dry-run |
| UC14 | the remote models; UC4 optional | runs from the laptop only |

GPU: none of these labs adds GPU workloads. They measure UC4's model, which uses 1 L4.

Order:
1. Admin steps: enable UWM; optionally install COO/Tempo/OTel and patch the DSCI; set permitOnline.
2. `grafana/install.sh`.
3. UC11 -> UC12 -> UC13 -> UC14. UC14 can run first if UC4 is not up yet.

## Day 4 Checkpoint
- [ ] Pre-deployment gate catches models that don't meet accuracy/latency thresholds (UC11)
- [ ] Cost tracking is running and you can answer "what did AI cost?" by workload (UC12)
- [ ] Full-stack observability dashboards show real-time inference metrics (UC13)
- [ ] You have a documented model selection matrix for agentic work (UC14)
