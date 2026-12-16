# Test report: Days 4-10 on the live cluster

**Summary:** every Day 4-10 lab was run on the cluster except the training runs (UC33-35, validated by
server dry-run by decision). Most labs needed instruction or code fixes, all made in the repo and
re-run. The UC38 capstone passes all 8 layers, and the production app passes its quality gate end to
end (0 errors, hit rate 1.00). Two steps need a person: the UC16 AutoRAG dashboard wizard and the
UC18 ZenML browser login. Day 5-6 and Day 7-9 detail: `docs/test-report-parts/`.

Cluster: SNO OCP 4.20 on AWS (g6.12xlarge), 4x L4, RHOAI 3.5.6. Remote models from `.env`.
Scope approved by the user: user-workload monitoring + DSC `permitOnline`, the UC4 local Granite
model (1 GPU), observability operators (Grafana, COO, Tempo, OTel), gateway + security operators
(Connectivity Link, SPO, UC4 gateway, Day 3 llm-d). Training (UC33-35) skipped. End state: left running.

Legend: PASS = ran as documented. FIXED = failed, instructions/code corrected, re-run passed.
BLOCKED = could not complete; reason given. DRY-RUN = validated without running (by decision).

## Prerequisites

| Item | Result | Notes |
|---|---|---|
| Preflight snapshot | PASS | `results/preflight/` (namespaces, CSVs, DSC/DSCI, GPU ClusterPolicy, my-first-model) |
| UC1 operators: COO, Tempo, OTel, SPO | PASS | All CSVs Succeeded |
| UC1 operator: Connectivity Link | FIXED | `stable` channel (rhcl 1.4.3) needs authorino ==1.4.3; RHOAI installed 1.4.5 -> ResolutionFailed. Chart default changed to `stable-1.4` (rhcl 1.4.5) |
| User-workload monitoring | PASS | `cluster-monitoring-config` did not exist; created from UC13 admin/01 |
| DSC `trustyai.eval.lmeval.permitOnline: allow` | PASS | Only this field patched; other DSC components untouched |
| User-workload monitoring config (UC12 admin) | PASS | `user-workload-monitoring-config` existed but was empty; applied (namespacesWithoutLabelEnforcement ai-platform, 15d retention, 50Gi PVC Bound) |
| Kuadrant CR | PASS | Ready=True |
| Authorino TLS | FIXED | RHOAI's EnvoyFilter `openshift-ai-inference-authn-ssl` adds `kuadrant-auth-service` with TLS (service CA) and it applies to every gateway in openshift-ingress; RHCL installs Authorino plaintext -> every request HTTP 500, envoy `cx_connect_fail`. New UC1 step: service-CA serving cert + Authorino TLS listener |
| Grafana (UC12/13) | FIXED | `grafana/install.sh` wait matched other operators' copied CSVs and passed while Grafana was still Installing; now checks the grafana-operator CSV itself |
| UC4 model (Granite 8B, 1 L4) | FIXED | Ready after ~25 min (16 GB modelcar pull). `--auto` hung on a bare `oc get isvc -w` -> now `watch_step` (prints -w in prepare, polls in auto); `watch_step`/`pf_step` moved to common/lib.sh |
| UC4 port-forward | FIXED | Predictor Service is headless (80->8080): `svc/...-predictor 18080:80` fails. Now `deploy/...-predictor 18080:8080` (UC4, UC11-14 run.sh + READMEs, evalkit, UC33/34) |
| UC4 gateway DNS | FIXED | OpenShift only publishes DNS for Gateways in openshift-ingress; ai-platform Gateway got an ELB but hostname hit the router (503). Gateway + cert moved to `AI_GATEWAY_NAMESPACE=openshift-ingress` (new in common/env.sh); UC5 TokenRateLimitPolicy follows |
| UC4 waits | FIXED | Gateway-level Programmed=True while the listener had no cert; added waits: certificate Ready, listener Programmed + hostname answering, policies Enforced |
| UC4 end to end | PASS | test_gateway.py: no key 401, bad key 401, valid key 200, burst 29x200 / 21x429 |

## Day 4

| UC | Status | Evidence | Fixes |
|---|---|---|---|
| UC11 pre-deploy gate (local Granite) | FIXED | Gate PASS 9/9: macro F1 0.949, TTFT p95 0.62 s, ITL p95 68.5 ms, 0 errors, 107 tok/s; LMEval arc_easy 0.765, hellaswag acc_norm 0.71, truthfulqa_mc2 0.597; GuideLLM sweep up to ~1.3 req/s with TTFT p95 < 430 ms; Tekton gate applied | GuideLLM `:latest` (0.9) dropped `benchmark` -> pinned `v0.3.1` (flags verified from its --help); TrustyAI race left LMEvalJob `Scheduled` after completion -> wait step now detects "job completed" and nudges a reconcile (annotation); new `scripts/guidellm_summary.py` replaces a raw `--tail=40` of the JSON |
| UC12 cost tracking | FIXED | Rules live (e.g. `ai:cost_usd_per_1k_tokens`{ai-models} = 0.0049, `ai:gpu_cost_usd_per_hour:sum` 2.5 per allocated GPU, idle-spend rule); load phases c=4/16 with 0 errors (c=16: 220 tok/s); AI Cost dashboard `DashboardSynchronized=True`; live report by model/workload/team/namespace | Step text + README named non-existent rules (`ai:cost_usd_total`, `ai:gpu_hours`) -> real rule names; report rounded cost/GPU-hours to integers (showed 0 for short histories) -> 2 decimals. Note: KServe already creates a ServiceMonitor per InferenceService, so vLLM metrics flow without UC13 |
| UC13 observability | PASS | DSCI monitoring patch -> MonitoringReady/StackAvailable True (MonitoringStack, TempoMonolithic, collector, Perses, Thanos in redhat-ods-monitoring); SLO + GPU rules and the 15-panel dashboard applied; load c=2/16/64/2: up to 745 tok/s, TTFT p95 <= 0.93 s, 0 errors; check_metrics 10/10 OK (GPU util 100%, SLO rule 0.70 s, no alerts firing) | README: skip PodMonitor (KServe ServiceMonitor exists); 2nd managed Alertmanager replica Pending on SNO (anti-affinity) is expected |

## Day 10 (UC38 below)

| UC | Status | Evidence | Fixes |
|---|---|---|---|
| UC33 LoRA (Ray) | DRY-RUN | Training skipped by decision. Prepare mode prints 8 steps; PVC, RayJob, LoRA InferenceService pass `oc apply --dry-run=server` | Port-forward fixed to `deploy/...-lora-predictor 18080:8080` (headless predictor) |
| UC34 structured outputs | DRY-RUN | Prepare 6 steps; RayJob passes server dry-run | Same port-forward fix |
| UC35 TTS (Kubeflow Trainer) | DRY-RUN | Prepare 4 steps; PVC + TrainJob (runtime torch-distributed) pass server dry-run | - |
| UC36 tracing | FIXED | TempoMonolithic Ready, collector 2/2, UC22 supervisor exporting; trace of a multi-agent task: 23 spans, 17.3 s, 9 llm.chat spans = ~100% self time, tools < 25 ms | `trace_summary.py` picked the newest trace (a /readyz probe) -> new `--root` filter (default `POST /v1/tasks`); port-forward `sleep 3` raced -> 6 s; README notes Tempo's "unsupported without multi-tenancy" warning |
| UC37 audit trails | PASS | Local + in-cluster Job: per-session tables answer what/why/data/outcome; outcomes success 17 / denied 1 / blocked 2; hash chain intact in-cluster, tampered copy flagged "seq 5: content hash mismatch"; real UC22 supervisor policy log shows UC26 allow/deny decisions (e.g. denied `top_k` argument) | - |
| UC14 model selection | PASS | 4 models evaluated (3 remote + local Granite via port-forward). Matrix: Scout 0.896 (100% tool selection/args, p50 0.43 s) recommended; Granite-8B local 0.637 eligible; DeepSeek-R1 0.321 and 70B-CPU 0.278 disqualified (tool selection < 0.8, p95 > 10 s) | Port-forward form fixed (shared with UC11-13) |
| Day 3 UC7 llm-d (capstone prereq) | PASS | Inference-gateway TLS Certificate + `ai-models` allowed on `openshift-ai-inference` (RHOAI did not revert it); LLMInferenceService Ready in 3.5 min; chat via https://inference-gateway.../ai-models/granite-llmd works |
| Day 3 UC9 flow control (capstone prereq) | FIXED | EPP crash-looped: strict parser rejects `saturationDetector.queueDepthThreshold/kvCacheUtilThreshold` -> block removed (EPP defaults). Then: flowControl loaded; InferenceObjectives interactive=100 / batch=0; priority demo high-tier TTFT p95 0.33 s vs low-tier 1.24 s (low latency p50 29 s), 0 errors |

## UC38 capstone

| Layer | Status | Evidence |
|---|---|---|
| 1 AI Gateway | PASS | no key 401, key 200; app LLM URL = gateway |
| 2 Input guardrails | PASS | app rail blocks injection; NeMo (called from the app pod with its SA token) refuses it |
| 3 Supervisor | PASS | multi-step question -> route=agent, agents research/summarizer |
| 4 AutoRAG + Data Registry | PASS | pgvector top_k 3 / 600-char chunks from the UC16 winner; cites pto-policy.md; registry finds the policy assets |
| 5 Priority + fine-tuned | PASS (partial) | interactive objective priority 100, header sent; LoRA part skipped (training not run, by decision) |
| 6 Policy + tracing | PASS | supervisor has UC26 policy; one trace with 36 spans across policy-assistant + agent-supervisor |
| 7 Output guardrails | PASS | app output rails + NeMo output self-check (fact-check rail off, see below) |
| 8 Observability + audit | PASS | `pa_requests_total` in Thanos; audit record answers what/why/data/outcome and links to its trace |

Final run (production path: Route -> app -> NeMo `policy-assistant` -> AI Gateway (service identity) ->
Granite on L4, pgvector + CPU embeddings, supervisor for multi-step): quality gate on 32 questions
**0 errors, retrieval hit rate 1.00, answer overlap 0.72 (PASS)**; latency p50 8.8 s, p95 19.7 s, max 25.9 s;
0 gateway 429s; smoke test 5/5; verify.sh 8/8 PASS.

Fixes made while getting there:

| Problem | Fix |
|---|---|
| UC16 chunk sizes are words, the app chunks by characters | run.sh converts (x6): 100 words -> 600 chars |
| LoRA patch unconditional; UC26 prerequisite check looked for a ConfigMap | Patch only when the UC33 InferenceService exists (else only tracing); check `AGENT_POLICY_FILE` on the supervisor |
| App-level API keys enabled by create-secret.sh but step 5 curl sent none | run.sh says to export CLIENT_KEY; step 5 sends it |
| Chart: Postgres unreachable (namespace default-deny ingress) | NetworkPolicies for Postgres and the stub LLM |
| Chart: `helm --wait` deadlock (readiness needed the table the post-install ingest Job creates) | readiness = DB reachable; missing table -> "not found" answer until ingest runs |
| `/readyz` timed out (30 s pool wait) | checks bounded (3-4 s) and run concurrently |
| NeMo's `/v1/models` 502s (`MAIN_MODEL_BASE_URL is not set`) | NeMo-mode readiness probes `/v1/rails/configs` |
| UC29's `rhoai-labs` config generates with the remote model (bypasses the gateway) | New NeMo config `policy-assistant` (uc38 `guardrails/`): main model = AI Gateway -> Granite, key from Secret `ai-gateway-key`; added to the NemoGuardrails CR by a guarded run.sh step |
| Guarded answers took ~39 s; the operator-managed kube-rbac-proxy in front of NeMo times out at ~30 s (HTTP 502) | `passthrough: true` + `max_tokens: 5` on the Yes/No self-check prompts -> ~17.5 s with 3 chunks. Passthrough rejects the role "context" message, so the app setting `guardrailsFactCheck: false` (new) stops sending it; NeMo's fact-check rail is therefore off in the capstone |
| NeMo returns failures as HTTP 200 text ("Internal server error", "I'm sorry, an internal error has occurred.") | App treats them as backend errors (retries, circuit breaker, 503) |
| Smoke test aborted silently on a slow request (`set -e` + curl timeout) | curl timeout 180 s and failures print FAIL |
| Route timeout 90 s too short for guarded answers under load | capstone values: Route 180 s, LLM timeout 150 s |
| Granite streams ~15 tok/s; a 400-token generation took 26 s and some answers crossed the proxy's 30 s | NeMo main model `max_tokens: 150`, app `llmMaxTokens: 150`, `llmMaxRetries: 1` (a retry after a proxy timeout costs another 30 s) |
| NeMo hit the gateway's 30 req/min per-user limit (HTTP 429): each question = ~3 gateway calls on the shared lab-user key | UC4 RateLimitPolicy now has a `service` tier (`SERVICE_REQUESTS_PER_MINUTE`, default 600/min); the capstone creates key `policy-assistant` (tier service) for the app and NeMo. Verified: lab-user 30x200 then 429, service 45x200 |
| `quality_gate.py` crashed on the first failed request | per-question errors are counted and reported (`errors` field) |
| `oc rollout restart deploy/guardrails` is silently reverted by the TrustyAI operator, so Secret/config changes never loaded | NeMo step deletes the pod (`-l app=guardrails`) instead |
| **Secret values leaked into annotations**: `create-api-key.sh`, `ensure_remote_llm_secret` (common/lib.sh), `prod-app/scripts/create-secret.sh` and UC3/UC38 used client-side `oc apply`, which copies the data (incl. the remote MaaS token and gateway keys) into `kubectl.kubernetes.io/last-applied-configuration`, visible in `oc describe` | All switched to `oc apply --server-side`; annotation stripped from 14 existing lab Secrets; the capstone service key was rotated. Two DSPA-operator-owned Secrets (`ds-pipeline-*-dspa`) carry the annotation from the operator itself and were left alone |

## Cluster-wide observations

- **Single-node pod limit (250).** With every Day 4-10 lab left running, the node reached 250 running pods and new pods stayed Pending ("Too many pods"). Freed slots by nudging a stuck LMEvalJob (its pod was still Running), scaling the UC36 collector 2 -> 1 and the UC22 supervisor 2 -> 1. Raising maxPods needs a KubeletConfig change that reboots the node, so it was not done.
- **TrustyAI LMEvalJob race (seen 3 times).** A pod-creation conflict on the first reconcile leaves the CR `Scheduled` after the driver logs "job completed"; an annotation nudges it to Complete. UC11 and UC32 now detect and handle it.
- **Transient API DNS failures.** Twice `oc` could not resolve the API host for 1-3 minutes while `dig` could (macOS resolver cache); retrying works.

## Follow-up: Evaluations page (dashboard)

The dashboard's Develop & train -> Evaluations form showed "Error loading experiments": it records runs in
MLflow, which was disabled (DSC `mlflowoperator: Removed`), and EvalHub logged "MLFlow tracking URI is not set".
Fixed with the user's approval:
- DSC `mlflowoperator: Managed`; MLflow server from `labs/day04-eval-cost-obs/uc11-predeploy-gate/admin/mlflow.yaml`
  (SQLite + 10 Gi PVC) -> Available, MLflow 3.14.0.
- EvalHub CR `spec.env` MLFLOW_TRACKING_URI=https://mlflow.redhat-ods-applications.svc:8443/mlflow -> "MLFlow tracking enabled".
- Result: the form loads experiments; the menu gained Develop & train -> Experiments (MLflow, per project).
- The Model list only shows models deployed in the selected project, so for ai-eval use "Other (External endpoint)"
  with the in-cluster Granite URL (see the UC11 UI walkthrough).
- To make pod room on the 250-pod node: `docling-serve` (ai-data) and `aiops-agent` (ai-agents) scaled to 0
  (`oc scale --replicas=1` to restore).

## Follow-up: RHOAI auto-upgraded to 3.6.0 (stuck on the pod limit)

The rhods-operator Subscription (channel stable-3.x, **Automatic** approval) upgraded RHOAI 3.5.6 -> 3.6.0 on its
own. The new operator and ~31 component pods could not schedule (node at 250 pods), the 3.6.0 CSV went Failed and
MLflow (Recreate strategy) went down -> EvalHub "mlflow_request_failed ... connection refused".

Recovery (user-approved):
- Paused idle labs to free slots: deleted UC15's pipeline server (DSPA `dspa` in ai-data; backup in
  results/paused-labs/dspa-ai-data.yaml, or re-run UC15), scaled neo4j (UC19), agent-sandbox (UC25),
  policy-docs-mcp (UC27) to 0; docling-serve (UC21) and aiops-agent (UC24) were already at 0.
  zenml and pgvector were restored. Restore any with `oc scale deploy/<name> -n <ns> --replicas=1` when room allows.
- Result: CSV 3.6.0 Succeeded; MLflow Available; new 3.6.0 NeMo Guardrails pod Running; TrustyAI ready.
- Subscription switched to **installPlanApproval: Manual** so future upgrades wait for approval.
- Still open: the AI hub model catalog (`catalog` in rhoai-model-registries) timed out during the crunch and
  scaled to 0 ("ActivationTimedOut"); DSC Ready=False only because of `aihub`. Fix: delete the Catalog CR so
  its owner (AIHub default-aihub) re-creates it: `oc delete catalog catalog -n rhoai-model-registries`.
- Node headroom kept at ~4 pods: 246/250 running.
