# UC11 — Pre-Deployment Performance and Accuracy Gate

**Goal:** stop a model from being promoted unless it meets accuracy, latency and throughput targets, and produce a pass/fail report.

## Components
| Check | Tool | Output |
|---|---|---|
| Task accuracy (macro F1) on 60 labelled support messages | `scripts/accuracy_eval.py` | `results/accuracy.json` |
| Latency SLA (TTFT p95, ITL p95, error rate, tokens/s) at fixed concurrency | `scripts/latency_probe.py` | `results/latency.json` |
| Standard benchmarks (arc_easy, hellaswag, truthfulqa_mc2) | TrustyAI `LMEvalJob` (`manifests/01`) + `scripts/fetch_lmeval_results.py` | `results/lmeval.json` |
| Capacity sweep (max sustainable rate) | GuideLLM Job (`manifests/02`) | Job log |
| Decision | `scripts/gate.py` + `gate.yaml` | `results/gate_report.md`, exit code |
| Automation | Tekton `predeploy-gate` pipeline (`manifests/03`) | PipelineRun result `verdict` |

## Prerequisites
- **Gate target.** The gate judges the model you are about to release: UC4's local Granite when it is Ready. Until then, `run.sh` gates the remote `llama-scout-17b` from `.env`, so you can learn the gate without a GPU. The LMEvalJob and GuideLLM steps are skipped in that case, because multiple-choice benchmarks need prompt log-probabilities, which the remote endpoint does not provide.
- **TrustyAI** is Managed on this cluster. LMEval also needs online access (`spec.components.trustyai.eval.lmeval.permitOnline: allow`, field path confirmed with `oc explain`), which is a one-time cluster-admin step printed in the walkthrough. It is currently `deny`.
- If model namespaces use NetworkPolicies, allow ingress from `${NS_EVAL}`.
- Measured on the remote Scout: macro F1 0.97 on all 60 tickets; TTFT p95 0.56 s at concurrency 3.

## Walkthrough
`./run.sh` does the plumbing (namespace `ai-eval`, rendered manifests in `rendered/`, venv; it picks the local UC4 model as the gate target when it is Ready, else the remote model) and prints these steps for you to run; `./run.sh --auto` runs them unattended (the cluster-admin step is printed but skipped unless ALLOW_ADMIN=1). Run the commands from the repo root, in one shell.

1. **Load the lab environment in your shell**
   Activates the shared venv and exports LLM_* (remote MaaS from .env) plus cluster facts. Every later command assumes this shell, at the repo root.
   ```bash
   source .venv/bin/activate; set -a; source .env; source common/env.sh; set +a
   ```
2. **Port-forward the local model (separate terminal, leave running)**
   Lets laptop scripts reach the UC4 vLLM pod at localhost:18080. --target local uses this address.
   ```bash
   oc port-forward -n ai-models deploy/granite-3-1-8b-instruct-predictor 18080:8080
   ```
3. **(cluster admin, once) Allow LMEval online access**
   Cluster-scoped DSC change, also offered by Day 1 UC1. Skip it and the LMEvalJob fails with an 'online access not permitted' status.
   ```bash
   oc patch datasciencecluster default-dsc --type merge -p '{"spec":{"components":{"trustyai":{"eval":{"lmeval":{"permitOnline":"allow"}}}}}}'
   ```
4. **Start the TrustyAI LMEvalJob (standard benchmarks, ~20 min)**
   TrustyAI's operator turns this CR into a pod running lm-evaluation-harness against the in-cluster vLLM. Watch .status.state go Scheduled -> Running -> Complete.
   ```bash
   oc apply -f labs/day04-eval-cost-obs/uc11-predeploy-gate/rendered/01-lmevaljob.yaml
   ```
5. **Watch it**
   Ctrl-C when state is Complete; the results JSON lands in .status.results.
   ```bash
   oc get lmevaljob predeploy-gate -n ai-eval -w -o custom-columns=NAME:.metadata.name,STATE:.status.state,REASON:.status.reason
   ```
6. **Start the GuideLLM rate sweep (~5 min)**
   Finds the highest sustainable request rate and TTFT/ITL at each rate. It also produces the vLLM metrics UC12/UC13 chart.
   ```bash
   oc apply -f labs/day04-eval-cost-obs/uc11-predeploy-gate/rendered/02-guidellm-job.yaml
   ```
7. **Accuracy check: macro F1 on 60 labelled support tickets**
   Zero-shot classification by the target model; writes results/accuracy.json. Look at per-label F1 - a gate on the average hides one weak class.
   ```bash
   python labs/day04-eval-cost-obs/uc11-predeploy-gate/scripts/accuracy_eval.py --target local
   ```
8. **Latency check at the SLA concurrency**
   Streams 64 requests at concurrency 8; reports TTFT/ITL p95 and error rate (results/latency.json). Remote numbers include internet latency.
   ```bash
   python labs/day04-eval-cost-obs/uc11-predeploy-gate/scripts/latency_probe.py --target local --concurrency 8
   ```
9. **Collect LMEval scores**
   Copies .status.results into results/lmeval.json for the gate.
   ```bash
   python labs/day04-eval-cost-obs/uc11-predeploy-gate/scripts/fetch_lmeval_results.py
   ```
10. **Read the GuideLLM summary**
   The last lines are the JSON report: max rate before TTFT degrades.
   ```bash
   oc logs job/guidellm-benchmark -n ai-eval --tail=40
   ```
11. **Install the gate as a Tekton pipeline (optional)**
   So every model promotion runs the same checks. Start it with: tkn pipeline start predeploy-gate -n ai-eval ...
   ```bash
   oc apply -f labs/day04-eval-cost-obs/uc11-predeploy-gate/rendered/03-tekton-gate.yaml
   ```
12. **Gate decision**
   Compares results/*.json with gate.yaml thresholds and exits non-zero on FAIL. Missing LMEval results count as failures unless you add --allow-missing.
   ```bash
   python labs/day04-eval-cost-obs/uc11-predeploy-gate/scripts/gate.py
   ```

## Verify
- `results/gate_report.md` lists each check as PASS, WARN, FAIL or SKIPPED, with an overall verdict.
- `oc get lmevaljob predeploy-gate -n $NS_EVAL -o jsonpath='{.status.state}'` reports `Complete`.
- `tkn pipeline start predeploy-gate -n $NS_EVAL --use-param-defaults --showlog` fails when thresholds are not met.

<!-- ui-walkthrough:start -->
## UI walkthrough

Follow these in the browser to see what the lab built. Replace `${APPS_DOMAIN}` with your cluster's apps domain (`common/detect-cluster.sh` writes it to `common/env.local.sh`); the generated `lab-guide.html` shows the links resolved.

1. **OpenShift console:** Console -> ai-eval -> LMEvalJob predeploy-gate. Look at Status (state) and the YAML's status.results. _(checked in the browser on the lab cluster)_
   - Open: `https://console-openshift-console.${APPS_DOMAIN}/k8s/ns/ai-eval/trustyai.opendatahub.io~v1alpha1~LMEvalJob/predeploy-gate`
   - What this step does: LMEval runs standard benchmarks against the model; the CR shows progress and the final scores the gate uses.
   - Look for: State Complete, reason Succeeded; tasks arc_easy, hellaswag, truthfulqa_mc2.
   - Expect: arc_easy 0.765, hellaswag acc_norm 0.71, truthfulqa_mc2 0.597. If it stays Scheduled after the pod says 'job completed', nudge it (see UC11 README).
2. **OpenShift AI dashboard:** Develop & train -> Evaluations, project ai-eval -> Start evaluation run -> Benchmark -> pick a benchmark (e.g. Basic science Q&A) -> Select benchmark. _(checked in the browser on the lab cluster)_
   - Open: `https://rh-ai.${APPS_DOMAIN}/evaluation/ai-eval`
   - What this step does: Runs a benchmark from the UI and records it as an MLflow experiment, so results are comparable over time.
   - Look for: The 'Start evaluation run' form: Evaluation name, MLflow Experiment, Source, Model, Benchmark.
   - Input:

     ```
     MLflow Experiment: Create new experiment 'EvalHub'. Model: Other (External endpoint). Model name: granite-3-1-8b-instruct. Endpoint URL: http://granite-3-1-8b-instruct-predictor.ai-models.svc.cluster.local:8080/v1. API key secret name: empty. Then Start evaluation run.
     ```

   - Expect: The run appears under Evaluations; its metrics land in Develop & train -> Experiments -> EvalHub. Needs MLflow (enabled on the lab cluster; see UC11's admin/mlflow.yaml). Models deployed in other projects are not in the Model list, hence the external endpoint.
3. **OpenShift AI dashboard:** Develop & train -> Experiments, Project ai-eval (EvalHub records into this project's MLflow workspace). _(checked in the browser on the lab cluster)_
   - Open: `https://rh-ai.${APPS_DOMAIN}/develop-train/mlflow/experiments/ai-eval`
   - What this step does: MLflow keeps every evaluation run with its parameters and metrics, so you can compare models and runs over time.
   - Look for: The MLflow experiments list for ai-eval and a 'Launch MLflow' link for the full MLflow UI.
   - Expect: Experiment 'EvalHub' appears after your first UI evaluation run (step 2), with one run per evaluation. Before that it says 'Create your first experiment'.
4. **OpenShift console:** Jobs -> guidellm-benchmark -> Logs (the rate sweep). _(checked in the browser on the lab cluster)_
   - Open: `https://console-openshift-console.${APPS_DOMAIN}/k8s/ns/ai-eval/jobs/guidellm-benchmark/logs`
   - What this step does: GuideLLM measures latency and throughput at increasing request rates: the performance half of the gate.
   - Look for: The end of the log is the JSON report; the log viewer shows the last lines, so use the summary command below for a readable table.
   - Input:

     ```
     Better view: oc logs job/guidellm-benchmark -n ai-eval | python labs/day04-eval-cost-obs/uc11-predeploy-gate/scripts/guidellm_summary.py
     ```

   - Expect: Up to ~1.3 req/s with TTFT p95 under 430 ms.
5. **Terminal (repo root):** Run the gate decision.
   - What this step does: Combines accuracy, latency and benchmark scores into one pass/fail decision before a model is promoted.
   - Input:

     ```bash
     source .venv/bin/activate; set -a; source .env; source common/env.sh; set +a; python labs/day04-eval-cost-obs/uc11-predeploy-gate/scripts/gate.py
     ```

   - Expect: 9/9 PASS: macro F1 0.949, TTFT p95 0.62 s, ITL p95 68.5 ms, 0 errors, 107 tok/s, plus the three LMEval scores.

<!-- ui-walkthrough:end -->

## Checkpoint
- [x] Pre-deployment gate catches models that don't meet accuracy/latency thresholds
