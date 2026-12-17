#!/usr/bin/env bash
# UC16 - AutoRAG: let the platform pick chunking/embedding/retrieval settings against a labelled QA set.
#   ./run.sh          prepare (eval dataset, S3 connection, corpus ConfigMap) and print the walkthrough
#   ./run.sh --auto   run the scriptable steps (the dashboard run stays manual)
# Two ways, both shown: the platform AutoRAG (dashboard -> Gen AI studio -> AutoRAG, a KFP pipeline
# using the odh-autorag image; present on this cluster) and a transparent local sweep.
source "$(cd "$(dirname "$0")/../../.." && pwd)/common/lib.sh"
UC="$(cd "$(dirname "$0")" && pwd)"
source "$UC/../lib/steps.sh"
lab_mode "$@"
require_login
cd "$REPO_ROOT"
ensure_ns "$NS_DATA"
py_env
CORPUS="${CORPUS:-$REPO_ROOT/data/policies}"
export AUTORAG_PREFIX="${AUTORAG_PREFIX:-$(basename "$CORPUS")}"
mkdir -p "$UC/results"

# --- plumbing: eval set, S3 credentials from UC15's DSPA MinIO, corpus ConfigMap -----------------
python "$UC/scripts/to_autorag_eval.py" "$CORPUS/qa.jsonl" "$UC/results/eval-dataset.json" >/dev/null
oc get secret ds-pipeline-s3-dspa -n "$NS_DATA" >/dev/null 2>&1 \
  || die "UC15's pipeline server (DSPA + MinIO) is not in $NS_DATA yet - finish UC15 first"
export AUTORAG_S3_ACCESS_KEY="$(oc get secret ds-pipeline-s3-dspa -n "$NS_DATA" -o jsonpath='{.data.accesskey}' | base64 -d)"
export AUTORAG_S3_SECRET_KEY="$(oc get secret ds-pipeline-s3-dspa -n "$NS_DATA" -o jsonpath='{.data.secretkey}' | base64 -d)"
export AUTORAG_S3_ENDPOINT="${AUTORAG_S3_ENDPOINT:-http://minio-dspa.${NS_DATA}.svc.cluster.local:9000}"
export AUTORAG_S3_BUCKET="${AUTORAG_S3_BUCKET:-autorag}"
# Server-side apply: refreshes the keys when the DSPA is re-created, and never copies them into the
# last-applied-configuration annotation (plain oc apply would).
apply_tpl "$UC/manifests/01-s3-connection.yaml" --server-side --force-conflicts --field-manager=lab-secrets >/dev/null
oc create configmap autorag-corpus -n "$NS_DATA" --from-file="$CORPUS" \
  --from-file=eval-dataset.json="$UC/results/eval-dataset.json" --dry-run=client -o yaml | oc apply -f - >/dev/null
ok "S3 connection 'autorag-docs' and ConfigMap 'autorag-corpus' are in $NS_DATA"
R="$(rel "$(render_dir "$UC/manifests")")"
S="$(rel "$UC/scripts")"
export EMBEDDING_BASE_URL=http://localhost:18081/v1

step_sh "Load the lab environment in your shell" "Venv + LLM_* + the embedding endpoint through UC15's port-forward." \
  "source .venv/bin/activate; set -a; source .env; source common/env.sh; set +a; export EMBEDDING_BASE_URL=http://localhost:18081/v1"
step_sh "Look at the evaluation set AutoRAG optimises against" \
  "One entry per QA pair: question, correct_answers[], correct_answer_document_ids[] (the format the platform expects)." \
  "jq '.[0]' $(rel "$UC")/results/eval-dataset.json"
step "Upload the corpus and eval set to S3 (DSPA MinIO)" \
  "A Job copies data/policies/*.md to s3://$AUTORAG_S3_BUCKET/$AUTORAG_PREFIX/documents/ and the eval file next to it; the log ends with a listing." \
  oc apply -f "$R/02-upload-job.yaml"
watch_step "Wait for the upload" "Complete in <1 min; then read the listing with: oc logs job/autorag-upload -n $NS_DATA" \
  "oc get job autorag-upload -n $NS_DATA -w" \
  "oc wait --for=condition=complete job/autorag-upload -n $NS_DATA --timeout=10s" 300
step_sh "Run the platform AutoRAG (dashboard, manual)" \
  "Gen AI studio -> AutoRAG -> create a run in project $NS_DATA. Generation model: a Gen AI asset model (your llama-32-3b-instruct in my-first-model is one; the remote MaaS models appear if registered as MaaS models). Embedding model: granite-embedding (UC15, labelled as a Gen AI asset). Data: connection autorag-docs, prefix $AUTORAG_PREFIX/documents/. Eval: $AUTORAG_PREFIX/eval-dataset.json. Vector store: pgvector. If the wizard asks for a Llama Stack/OGX server, that component is Removed on this cluster (DSC spec.components.ogx) - a cluster admin must enable it. Watch the run's KFP pipeline under Data science pipelines -> Runs." \
  "echo ${RHOAI_DASHBOARD_URL:-https://data-science-gateway.$APPS_DOMAIN}"
pf_step "Port-forward the embedding service (if not still running from UC15)" "For the endpoint embedder in the sweep." \
  "$NS_MODELS" deploy/granite-embedding-predictor 18081:8080
step "Local AutoRAG-style sweep: retrieval stage" \
  "Grid over chunk strategy x size x overlap x embedder (offline hash vs granite) x retrieval (dense/BM25/hybrid) x top_k, scored by recall@k and MRR. No LLM calls yet." \
  python "$S/autorag_sweep.py" --corpus data/policies --qa data/policies/qa.jsonl --embeddings "hash,$EMBED_MODEL_NAME"
step "Re-rank the top 3 patterns by answer quality" \
  "Generates answers with the remote model and judges them; writes results/leaderboard.csv and results/pattern.json (UC17, UC18 and the capstone read pattern.json)." \
  python "$S/autorag_sweep.py" --corpus data/policies --qa data/policies/qa.jsonl --embeddings "hash,$EMBED_MODEL_NAME" --generate 3 --judge
step_sh "Compare winners" "Is the platform's top pattern close to the local one? Both vs UC15's defaults (markdown/200/40/dense/top_k 4)." \
  "jq .config $(rel "$UC")/results/pattern.json"
