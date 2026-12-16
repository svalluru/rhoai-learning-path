#!/usr/bin/env bash
# UC11 - Pre-deployment performance and accuracy gate.
#   ./run.sh          prepare (namespace, rendered manifests, checks) and print the walkthrough
#   ./run.sh --auto   run every step unattended
source "$(cd "$(dirname "$0")/../../.." && pwd)/common/lib.sh"
UC="$(cd "$(dirname "$0")" && pwd)"
source "$(cd "$(dirname "$0")/.." && pwd)/lib/steps.sh"
lab_mode "$@"
require_login
cd "$REPO_ROOT"
ensure_ns "$NS_EVAL"
py_env

# Which model does the gate judge? The model you are about to release = UC4's local Granite, if it is
# deployed. Without it, the accuracy/latency checks still run against the remote MaaS model so you can
# learn the gate, and the in-cluster benchmarks (LMEvalJob, GuideLLM) are skipped.
if isvc_ready "$NS_MODELS" "$MODEL_NAME"; then
  TARGET=local; ok "gating the local model $MODEL_NAME (UC4)"
else
  TARGET=remote; warn "UC4 model $MODEL_NAME is not Ready in $NS_MODELS: gating the remote $LLM_MODEL instead (LMEvalJob/GuideLLM skipped)"
fi
permit="$(oc get datasciencecluster -o jsonpath='{.items[0].spec.components.trustyai.eval.lmeval.permitOnline}' 2>/dev/null || true)"
R="$(rel "$(render_dir "$UC/manifests")")"
S="$(rel "$UC/scripts")"

step_sh "Load the lab environment in your shell" \
  "Activates the shared venv and exports LLM_* (remote MaaS from .env) plus cluster facts. Every later command assumes this shell, at the repo root." \
  "source .venv/bin/activate; set -a; source .env; source common/env.sh; set +a"

if [[ "$TARGET" == local ]]; then
  pf_step "Port-forward the local model" \
    "Lets laptop scripts reach the UC4 vLLM pod at localhost:18080. --target local uses this address." \
    "$NS_MODELS" "deploy/${MODEL_NAME}-predictor" 18080:8080
  if [[ "$permit" != allow ]]; then
    warn "DSC trustyai.eval.lmeval.permitOnline is '${permit:-deny}': the LMEvalJob cannot download datasets"
    step_sh "(cluster admin, once) Allow LMEval online access" \
      "Cluster-scoped DSC change, also offered by Day 1 UC1. Skip it and the LMEvalJob fails with an 'online access not permitted' status." \
      "oc patch datasciencecluster default-dsc --type merge -p '{\"spec\":{\"components\":{\"trustyai\":{\"eval\":{\"lmeval\":{\"permitOnline\":\"allow\"}}}}}}'"
  fi
  step "Start the TrustyAI LMEvalJob (standard benchmarks, ~20 min)" \
    "TrustyAI's operator turns this CR into a pod running lm-evaluation-harness against the in-cluster vLLM. Watch .status.state go Scheduled -> Running -> Complete." \
    oc apply -f "$R/01-lmevaljob.yaml"
  watch_step "Watch it" "Ctrl-C when state is Complete; the results JSON lands in .status.results. Known TrustyAI race (seen on this cluster): if the operator logs 'Failed to create pod ... already exists' on the first reconcile, the CR stays Scheduled even after the pod log says 'job completed'. Nudge a reconcile with: oc annotate lmevaljob predeploy-gate -n $NS_EVAL lab/reconcile=\$(date +%s) --overwrite" \
    "oc get lmevaljob predeploy-gate -n $NS_EVAL -w -o custom-columns=NAME:.metadata.name,STATE:.status.state,REASON:.status.reason" \
    "s=\$(oc get lmevaljob predeploy-gate -n $NS_EVAL -o jsonpath='{.status.state}'); [[ \$s == Complete ]] && exit 0; oc logs predeploy-gate -n $NS_EVAL -c main --tail=5 2>/dev/null | grep -q 'job completed' && oc annotate lmevaljob predeploy-gate -n $NS_EVAL lab/reconcile=\$(date +%s) --overwrite >/dev/null; exit 1" "${LMEVAL_TIMEOUT:-3600}"
  step "Start the GuideLLM rate sweep (~5 min)" \
    "Finds the highest sustainable request rate and TTFT/ITL at each rate. It also produces the vLLM metrics UC12/UC13 chart." \
    oc apply -f "$R/02-guidellm-job.yaml"
fi
step "Accuracy check: macro F1 on 60 labelled support tickets" \
  "Zero-shot classification by the target model; writes results/accuracy.json. Look at per-label F1 - a gate on the average hides one weak class." \
  python "$S/accuracy_eval.py" --target "$TARGET"
step "Latency check at the SLA concurrency" \
  "Streams 64 requests at concurrency ${SLA_CONCURRENCY:-8}; reports TTFT/ITL p95 and error rate (results/latency.json). Remote numbers include internet latency." \
  python "$S/latency_probe.py" --target "$TARGET" --concurrency "${SLA_CONCURRENCY:-8}"
if [[ "$TARGET" == local ]]; then
  step "Collect LMEval scores" "Copies .status.results into results/lmeval.json for the gate." \
    python "$S/fetch_lmeval_results.py"
  step_sh "Read the GuideLLM summary" "One row per sweep step (synchronous, throughput, then constant rates): req/s, TTFT, ITL, tokens/s. The highest rate whose TTFT p95 still meets the SLA is the sustainable rate." \
    "oc logs job/guidellm-benchmark -n $NS_EVAL | python $(rel "$UC/scripts/guidellm_summary.py")"
fi
# ---- optional: run evaluations from the dashboard (needs MLflow) ------------------
admin_step() { if [[ "$AUTO" == 1 && "${ALLOW_ADMIN:-0}" != 1 ]]; then warn "skipping admin step '$1' (set ALLOW_ADMIN=1)"; else step_sh "$@"; fi; }
if [[ "$(oc get datasciencecluster -o jsonpath='{.items[0].spec.components.mlflowoperator.managementState}' 2>/dev/null)" != Managed ]] || ! oc get mlflows.mlflow.opendatahub.io mlflow >/dev/null 2>&1; then
  admin_step "(cluster admin, optional) Enable MLflow for the dashboard's Evaluations page" \
    "Develop & train -> Evaluations records each run as an MLflow experiment; without MLflow the form shows 'Error loading experiments'. This enables the DSC component, creates a lab-sized MLflow server (SQLite + 10 Gi PVC) and gives EvalHub (UC32) the tracking URI. Uses ~3 pods: check headroom on single-node clusters." \
    "oc patch datasciencecluster default-dsc --type merge -p '{\"spec\":{\"components\":{\"mlflowoperator\":{\"managementState\":\"Managed\"}}}}' && sleep 30 && oc apply -f $(rel "$UC/admin/mlflow.yaml") && oc wait mlflows.mlflow.opendatahub.io/mlflow --for=condition=Available --timeout=600s && { oc get evalhub evalhub -n $NS_EVAL >/dev/null 2>&1 && oc patch evalhub evalhub -n $NS_EVAL --type merge -p '{\"spec\":{\"env\":[{\"name\":\"MLFLOW_TRACKING_URI\",\"value\":\"https://mlflow.redhat-ods-applications.svc:8443/mlflow\"}]}}' || echo 'EvalHub not deployed yet (UC32): set MLFLOW_TRACKING_URI on it later'; }"
fi
if [[ "${HAS_TEKTON}" == true ]]; then
  step "Install the gate as a Tekton pipeline (optional)" \
    "So every model promotion runs the same checks. Start it with: tkn pipeline start predeploy-gate -n $NS_EVAL ..." \
    oc apply -f "$R/03-tekton-gate.yaml"
fi
step "Gate decision" \
  "Compares results/*.json with gate.yaml thresholds and exits non-zero on FAIL. Missing LMEval results count as failures unless you add --allow-missing." \
  python "$S/gate.py" $([[ "$TARGET" == remote ]] && echo --allow-missing)
