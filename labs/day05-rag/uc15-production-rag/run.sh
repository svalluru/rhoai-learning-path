#!/usr/bin/env bash
# UC15 - Production RAG: in-cluster embeddings + pgvector + KFP ingestion + cited answers.
#   ./run.sh          prepare (namespaces, rendered manifests, venv) and print the walkthrough
#   ./run.sh --auto   run every step unattended
# Generation uses the remote MaaS model (LLM_*, from .env). Embeddings run in-cluster on CPU
# because the remote key cannot call embedding models. No GPU needed for this lab.
source "$(cd "$(dirname "$0")/../../.." && pwd)/common/lib.sh"
UC="$(cd "$(dirname "$0")" && pwd)"
source "$UC/../lib/steps.sh"
lab_mode "$@"
require_login
cd "$REPO_ROOT"
ensure_ns "$NS_DATA"; ensure_ns "$NS_MODELS"
py_env
pip install -q kfp-kubernetes

# Image of the cluster's own vLLM CPU (x86) runtime, so the embedding runtime matches the platform build.
VLLM_CPU_IMAGE="$(oc get template vllm-cpu-x86-runtime-template -n redhat-ods-applications \
  -o jsonpath='{.objects[0].spec.containers[0].image}' 2>/dev/null || true)"
[[ -n "$VLLM_CPU_IMAGE" ]] || die "vllm-cpu-x86-runtime-template not found in redhat-ods-applications"
export VLLM_CPU_IMAGE
R="$(rel "$(render_dir "$UC/manifests")")"
S="$(rel "$UC/scripts")"

# Laptop-side endpoints (through port-forwards) - exported here for --auto, printed below for you.
export EMBEDDING_BASE_URL=http://localhost:18081/v1 EMBEDDING_MODEL="$EMBED_MODEL_NAME"
export PGVECTOR_DSN="postgresql://rag:change-me-rag-password@localhost:15432/rag"

step_sh "Load the lab environment in your shell" \
  "Venv + LLM_* (remote generation) + the laptop endpoints for embeddings and pgvector used by the scripts." \
  "source .venv/bin/activate; set -a; source .env; source common/env.sh; set +a; export EMBEDDING_BASE_URL=http://localhost:18081/v1 EMBEDDING_MODEL=$EMBED_MODEL_NAME PGVECTOR_DSN=postgresql://rag:change-me-rag-password@localhost:15432/rag"

step "Deploy the embedding model (granite-embedding-125m on vLLM CPU)" \
  "A ServingRuntime cloned from the platform's vLLM CPU template + an InferenceService pulling the model from Hugging Face (hf://). Every RAG lab and the prod app reuse it." \
  oc apply -f "$R/00-embedding-vllm-cpu.yaml"
watch_step "Wait for it to be Ready (2-5 min: image pull + model download)" \
  "READY=True means /v1/embeddings is up. Tested on this cluster: Ready in ~2.5 min (vLLM 0.24 CPU). If on another node the predictor crash-loops with 'Illegal instruction' (CPU without the needed AVX level), delete the InferenceService and apply $R/00b-embedding-tei-fallback.yaml instead." \
  "oc get inferenceservice granite-embedding -n $NS_MODELS -w" \
  "[[ \$(oc get inferenceservice granite-embedding -n $NS_MODELS -o jsonpath='{.status.conditions[?(@.type==\"Ready\")].status}') == True ]]" 900
pf_step "Port-forward the embedding service" "Laptop scripts embed through localhost:18081." \
  "$NS_MODELS" deploy/granite-embedding-predictor 18081:8080
step_sh "Try it" "Expect a 768-dimensional vector. This is the call every ingest and query makes." \
  "curl -s localhost:18081/v1/embeddings -H 'Content-Type: application/json' -d '{\"model\":\"$EMBED_MODEL_NAME\",\"input\":\"remote work policy\"}' | jq '.data[0].embedding | length'"

step "Deploy PostgreSQL + pgvector" \
  "The production vector store (AutoRAG in UC16 also supports it). PVC on $STORAGE_CLASS." \
  oc apply -f "$R/01-pgvector.yaml"
watch_step "Wait for pgvector" "Ready when the pod is 1/1." "oc get pods -n $NS_DATA -l app=pgvector -w" \
  "oc rollout status deploy/pgvector -n $NS_DATA --timeout=10s" 300
step "Deploy the pipeline server (DataSciencePipelinesApplication)" \
  "KFP v2 API server, MariaDB and MinIO in $NS_DATA. It also shows up in the dashboard under Data science pipelines." \
  oc apply -f "$R/02-dspa.yaml"
watch_step "Wait for the pipeline server" "ds-pipeline-dspa becomes Available in 2-4 min." \
  "oc get dspa dspa -n $NS_DATA -w" "oc rollout status deploy/ds-pipeline-dspa -n $NS_DATA --timeout=10s" 600

step "Compile the ingestion pipeline (git -> [docling] -> chunk -> embed -> pgvector)" \
  "Produces pipeline/ingest_pipeline.yaml. Read pipeline/ingest_pipeline.py: each @dsl.component becomes a pod." \
  python "$(rel "$UC/pipeline/ingest_pipeline.py")"
if [[ "$GIT_REPO_URL" != *CHANGE-ME* ]]; then
  step "Run the pipeline on the cluster" \
    "Clones $GIT_REPO_URL, chunks data/policies, embeds via the in-cluster endpoint, writes pgvector. Watch it in the dashboard: Data science pipelines -> Runs." \
    python "$S/submit_pipeline.py" --namespace "$NS_DATA"
else
  warn "GIT_REPO_URL is not set (the pipeline clones the corpus from git): ingesting from the laptop instead"
  pf_step "Port-forward pgvector" "Laptop ingest/query reach Postgres on localhost:15432." "$NS_DATA" pgvector 15432:5432
  step "Ingest from the laptop (same chunking and embedder as the pipeline)" \
    "Chunks data/policies, embeds through localhost:18081, writes table 'policies'. To use the pipeline instead, push this repo and set GIT_REPO_URL in common/env.local.sh." \
    python "$S/ingest.py" --store pgvector --collection policies --embedding-model "$EMBED_MODEL_NAME"
fi
step_sh "Look inside the vector store" "One row per chunk; the embedding column is vector(768) with an HNSW index." \
  "oc exec -n $NS_DATA deploy/pgvector -- psql -U rag -d rag -c 'select doc_id, count(*) from policies group by 1 order by 1'"
step "Ask a question (retrieve from pgvector, generate with the remote model)" \
  "Answer cites passages as [n]; --retrieve-only shows just the hits and scores." \
  python "$S/query.py" --store pgvector "How many PTO days can I carry over into next year?"
step "Evaluate retrieval and answers on 8 QA pairs" \
  "recall@k / MRR need no LLM; --generate --judge adds answer correctness and faithfulness scored by the remote model. Drop --limit for all 32." \
  python "$S/eval_rag.py" --generate --judge --limit 8
