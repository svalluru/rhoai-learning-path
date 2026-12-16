#!/usr/bin/env bash
# UC18 - Self-improving RAG retrieval with ZenML: feedback -> tune -> evaluate -> gated promote.
#   ./run.sh          prepare (namespace, rendered manifests, zenml in venv) and print the walkthrough
#   ./run.sh --auto   run it unattended
source "$(cd "$(dirname "$0")/../../.." && pwd)/common/lib.sh"
UC="$(cd "$(dirname "$0")" && pwd)"
source "$UC/../lib/steps.sh"
lab_mode "$@"
require_login
require_cmd helm
cd "$REPO_ROOT"
ensure_ns "$NS_DATA"
py_env
pip install -q "zenml[local]>=0.70" || die "pip install zenml failed"   # [local]: pipelines also run before `zenml login` (local SQLite store)
R="$(rel "$(render_dir "$UC/manifests")")"
S="$(rel "$UC/scripts")"
P="$(rel "$UC/pipeline")"
BASELINE="${BASELINE:-$(rel "$UC/current_pattern.json")}"   # or labs/day05-rag/uc16-autorag/results/pattern.json

step_sh "Load the lab environment in your shell" "Venv (now with zenml) + LLM_*." \
  "source .venv/bin/activate; set -a; source .env; source common/env.sh; set +a"
step "Install the ZenML server in $NS_DATA (Helm)" \
  "Tracks every pipeline run, its artifacts and the promotion decision. Values null the chart's fixed UID 1000 for the restricted-v2 SCC." \
  helm upgrade --install zenml oci://public.ecr.aws/zenml/zenml -n "$NS_DATA" -f "$(rel "$UC/manifests/01-zenml-values.yaml")" --wait --timeout 10m
step "Expose the ZenML UI" "Edge-TLS Route to the chart's Service." oc apply -f "$R/02-route.yaml"
if [[ "$AUTO" == 1 ]]; then
  step "Use a local ZenML store (auto mode cannot do the browser login)" "Runs are recorded locally; log in later to see them in the UI." \
    bash -c "zenml init >/dev/null 2>&1 || true"
else
  step_sh "Log in to ZenML" \
    "Open the UI, create the admin user, then connect this laptop (device login in the browser)." \
    "zenml login https://\$(oc get route zenml -n $NS_DATA -o jsonpath='{.spec.host}')"
fi
step "Simulate a week of user feedback on the current pattern" \
  "Each QA question is asked in 3 phrasings; a 'click' is recorded when the right policy is retrieved. Same schema as the prod app's POST /v1/feedback. Add --llm-paraphrase to have the remote model write the phrasings." \
  python "$S/simulate_feedback.py" --pattern "$BASELINE"
step "Run the self-improvement pipeline" \
  "Steps: load feedback -> mine failures -> tune retrieval (boosts, hybrid weight, top_k) -> evaluate on held-out QA -> promote only if the gain >= --min-gain. Each step appears in the ZenML UI DAG." \
  python "$P/self_improving_pipeline.py" --baseline "$BASELINE"
step_sh "Read the decision" "promoted_pattern.json only exists if the gate passed. Re-run with the AutoRAG winner as --baseline (labs/day05-rag/uc16-autorag/results/pattern.json): it should refuse to promote (already near the ceiling) - confirmed in the live test. That run uses the granite embedder, takes ~7 min, and needs the UC15 embedding port-forward on :18081 to stay up (restart it if you see 'Connection error')." \
  "ls $(rel "$UC")/results/ && cat $(rel "$UC")/results/promoted_pattern.json 2>/dev/null || echo 'not promoted'"
if [[ "$GIT_REPO_URL" != *CHANGE-ME* ]]; then
  step "(optional) Schedule it weekly in-cluster" \
    "CronJob clones $GIT_REPO_URL and runs the same pipeline on the feedback PVC, embedding through the in-cluster granite-embedding endpoint." \
    oc apply -f "$R/03-cronjob.yaml"
else
  warn "GIT_REPO_URL not set: skipping the in-cluster CronJob step (it clones the repo)"
fi
