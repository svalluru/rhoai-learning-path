#!/usr/bin/env bash
# UC32: five-pillar evaluation - a GitOps "gallery" of LMEvalJobs (correctness, safety, fairness,
# robustness) + GuideLLM (efficiency, local models only), and the EvalHub Evaluation Gallery in the dashboard.
#   ./run.sh                              prepare + print the walkthrough
#   ./run.sh --auto                       run it all
#   PILLARS=correctness,safety ./run.sh   subset;  EVAL_LIMIT=20 ./run.sh  fewer samples (smoke test)
source "$(cd "$(dirname "$0")/../../.." && pwd)/common/lib.sh"
lab_mode "$@"
HERE="$(cd "$(dirname "$0")" && pwd)"; U="$(rel "$HERE")"
cd "$REPO_ROOT"
envcmd() { printf "bash -c 'source common/env.sh && %s'" "$1"; }
require_login
need_capability HAS_EVALHUB "TrustyAI (LMEvalJob/EvalHub)" "Set trustyai: Managed in the DataScienceCluster."
ensure_ns "$NS_EVAL"
ensure_remote_llm_secret "$NS_EVAL"
R="$(render_dir "$HERE/manifests")"; RR="$(rel "$R")"
rm -f "$R/lmevaljob.tmpl.yaml" "$R/guidellm-job.tmpl.yaml"   # rendered by render_jobs.py, not envsubst
py_env
mkdir -p results
RUN_ID="${RUN_ID:-$(date +%Y%m%d%H%M)}"
args=(--namespace "$NS_EVAL" --run-id "$RUN_ID")
[[ -n "${PILLARS:-}" ]] && args+=(--pillars "$PILLARS")
args+=(--limit "${EVAL_LIMIT:-50}")
python "$HERE/scripts/render_jobs.py" "${args[@]}" > "$R/jobs-${RUN_ID}.yaml"
ok "rendered $(grep -c '^kind:' "$R/jobs-${RUN_ID}.yaml") jobs -> $(rel "$R")/jobs-${RUN_ID}.yaml (limit ${EVAL_LIMIT:-50}/task)"

ONLINE="$(oc get datasciencecluster -o jsonpath='{.items[0].spec.components.trustyai.eval.lmeval.permitOnline}' 2>/dev/null || true)"
if [[ "$ONLINE" != allow ]]; then
  warn "DSC trustyai.eval.lmeval.permitOnline is '${ONLINE:-deny (default)}': LMEvalJobs cannot download datasets/tokenizers or call the remote model. Enable it with the Day 1 UC1 DSC patch (cluster-admin):"
  warn "  oc patch datasciencecluster default-dsc --type merge -p '{\"spec\":{\"components\":{\"trustyai\":{\"eval\":{\"lmeval\":{\"permitOnline\":\"allow\"}}}}}}'"
fi

step_sh "Read the gallery and the model list" \
  "gallery.yaml pins tasks, few-shot, limits and thresholds per pillar; models.yaml lists ${REMOTE_TOOL_MODEL} (all tasks - the endpoint returns prompt logprobs), ${REMOTE_REASONING_MODEL} (Gaudi backend: no logprobs -> gsm8k only, 2048-token budget) and, commented out, your local UC4/UC6 models. Efficiency (GuideLLM) only runs for local models: never load-test a shared endpoint." \
  "cat $U/gallery/gallery.yaml $U/gallery/models.yaml; grep -E '^  name:|taskNames' -A1 $RR/jobs-${RUN_ID}.yaml"

step "Submit the evaluation jobs" \
  "One LMEvalJob per model x pillar x few-shot group, labelled rhoai-labs/run=${RUN_ID}. The TrustyAI operator turns each into a pod running lm-evaluation-harness against the model's /v1/completions." \
  oc apply -f "$RR/jobs-${RUN_ID}.yaml"

step_sh "Watch them" \
  "state goes New -> Scheduled -> Running -> Complete (reason Succeeded). ~10-30 min at limit 50. If a job stays Scheduled/Failed with an 'online' message, permitOnline is still deny. If a job stays Scheduled while its pod's driver log says 'job completed' (operator race when several jobs start at once - seen live), delete that LMEvalJob and re-apply it from the same jobs file." \
  "until [ \"\$(oc get lmevaljob -n $NS_EVAL -l rhoai-labs/run=$RUN_ID -o jsonpath='{range .items[*]}{.status.state}{\"\\n\"}{end}' | grep -vc Complete)\" = 0 ]; do oc get lmevaljob -n $NS_EVAL -l rhoai-labs/run=$RUN_ID; sleep 60; done; oc get lmevaljob -n $NS_EVAL -l rhoai-labs/run=$RUN_ID"

step_sh "Build the five-pillar report" \
  "Reads status.results from each LMEvalJob, applies the gallery thresholds, writes a PASS/FAIL table per model and pillar. Expect ${REMOTE_REASONING_MODEL} to have only the gsm8k row." \
  "$(envcmd ".venv/bin/python $U/scripts/report.py --run-id $RUN_ID --namespace $NS_EVAL --out results/uc32-five-pillars")"

step "Create the EvalHub instance (Evaluation Gallery backend)" \
  "EvalHub with the lm-evaluation-harness, garak, guidellm and ragas providers and four curated collections (safety-and-fairness-v1, standard-llm-evals-v1, reasoning-v1, toxicity-and-ethical-principles)." \
  oc apply -f "$RR/30-evalhub.yaml"

step_sh "Run a curated collection from the dashboard (manual)" \
  "Dashboard (${RHOAI_DASHBOARD_URL:-RHOAI dashboard}) > Evaluations: pick project ${NS_EVAL}, the 'Safety & Fairness' collection, and an endpoint (e.g. a local model, or ${REMOTE_TOOL_MODEL} at ${REMOTE_LLM_BASE_URL} with its key). Compare the collection's weighted pass criteria with the gallery's safety/fairness rows above." \
  "for i in \$(seq 60); do s=\$(oc get evalhub evalhub -n $NS_EVAL -o jsonpath='{.status.phase}/{.status.ready}'); echo \"\$s\"; case \"\$s\" in Ready*|*/True|*/true) break;; esac; sleep 5; done; oc get evalhub evalhub -n $NS_EVAL -o jsonpath='{.status.url}{\"\\n\"}{.status.activeCollections}{\"\\n\"}'"
