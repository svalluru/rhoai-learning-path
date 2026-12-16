# UC15 — Orchestrate a Production RAG Pipeline

**Goal:** an end-to-end RAG pipeline on OpenShift AI: ingestion -> chunking -> embedding -> pgvector -> retrieval -> cited generation, over the Acme Financial policy corpus (`data/policies`).

## What gets deployed
| Manifest | Namespace | Purpose |
|---|---|---|
| `manifests/00-embedding-vllm-cpu.yaml` | `${NS_MODELS}` | `granite-embedding` InferenceService on **vLLM CPU** (runtime cloned from the platform's `vllm-cpu-x86-runtime-template`, model from `hf://`). It provides `EMBED_BASE_URL` for every RAG lab and the prod app. No GPU. |
| `manifests/00b-embedding-tei-fallback.yaml` | `${NS_MODELS}` | Fallback (HF Text Embeddings Inference, CPU) behind the same Service name, in case vLLM CPU will not start: this node's AMD EPYC has AVX2 but no AVX512 (NFD labels) |
| `manifests/01-pgvector.yaml` | `${NS_DATA}` | PostgreSQL 15 + pgvector (Secret, PVC, Deployment, Service) |
| `manifests/02-dspa.yaml` | `${NS_DATA}` | Data Science Pipelines server (KFP v2) with lab MinIO + MariaDB |
| `manifests/03-llamastack-optional.yaml` | `${NS_DATA}` | **Not used on this cluster.** RHOAI 3.5.6 has no LlamaStackDistribution CRD; the DSC shows Llama Stack's successor `ogx` as Removed. Kept for reference. |

All of these pass a server dry-run on the cluster.

## Prerequisites
- Generation uses the remote model from `.env` (`LLM_*`). The remote key cannot call embedding models, which is why embeddings run in-cluster.
- `aipipelines` is Managed on this cluster.
- The KFP pipeline clones the corpus from `GIT_REPO_URL`. Until you push this repo and set that variable, the walkthrough ingests from the laptop instead, with the same chunking and the same embedder.

## Walkthrough
`./run.sh` does the plumbing (namespaces `ai-data` and `ai-models`, the vLLM CPU image from the platform template, rendered manifests, venv + kfp-kubernetes) and prints these steps for you to run; `./run.sh --auto` runs them unattended. Run the commands from the repo root, in one shell.

1. **Load the lab environment in your shell**
   Venv + LLM_* (remote generation) + the laptop endpoints for embeddings and pgvector used by the scripts.
   ```bash
   source .venv/bin/activate; set -a; source .env; source common/env.sh; set +a; export EMBEDDING_BASE_URL=http://localhost:18081/v1 EMBEDDING_MODEL=granite-embedding-125m-english PGVECTOR_DSN=postgresql://rag:change-me-rag-password@localhost:15432/rag
   ```
2. **Deploy the embedding model (granite-embedding-125m on vLLM CPU)**
   A ServingRuntime cloned from the platform's vLLM CPU template + an InferenceService pulling the model from Hugging Face (hf://). Every RAG lab and the prod app reuse it.
   ```bash
   oc apply -f labs/day05-rag/uc15-production-rag/rendered/00-embedding-vllm-cpu.yaml
   ```
3. **Wait for it to be Ready (2-5 min: image pull + model download)**
   READY=True means /v1/embeddings is up. If the predictor pod crash-loops with 'Illegal instruction' (this node has AVX2, no AVX512), delete the InferenceService and apply labs/day05-rag/uc15-production-rag/rendered/00b-embedding-tei-fallback.yaml instead.
   ```bash
   oc get inferenceservice granite-embedding -n ai-models -w
   ```
4. **Port-forward the embedding service (separate terminal, leave running)**
   Laptop scripts embed through localhost:18081.
   ```bash
   oc port-forward -n ai-models deploy/granite-embedding-predictor 18081:8080
   ```
5. **Try it**
   Expect a 768-dimensional vector. This is the call every ingest and query makes.
   ```bash
   curl -s localhost:18081/v1/embeddings -H 'Content-Type: application/json' -d '{"model":"granite-embedding-125m-english","input":"remote work policy"}' | jq '.data[0].embedding | length'
   ```
6. **Deploy PostgreSQL + pgvector**
   The production vector store (AutoRAG in UC16 also supports it). PVC on gp3-csi.
   ```bash
   oc apply -f labs/day05-rag/uc15-production-rag/rendered/01-pgvector.yaml
   ```
7. **Wait for pgvector**
   Ready when the pod is 1/1.
   ```bash
   oc get pods -n ai-data -l app=pgvector -w
   ```
8. **Deploy the pipeline server (DataSciencePipelinesApplication)**
   KFP v2 API server, MariaDB and MinIO in ai-data. It also shows up in the dashboard under Data science pipelines.
   ```bash
   oc apply -f labs/day05-rag/uc15-production-rag/rendered/02-dspa.yaml
   ```
9. **Wait for the pipeline server**
   ds-pipeline-dspa becomes Available in 2-4 min.
   ```bash
   oc get dspa dspa -n ai-data -w
   ```
10. **Compile the ingestion pipeline (git -> [docling] -> chunk -> embed -> pgvector)**
   Produces pipeline/ingest_pipeline.yaml. Read pipeline/ingest_pipeline.py: each @dsl.component becomes a pod.
   ```bash
   python labs/day05-rag/uc15-production-rag/pipeline/ingest_pipeline.py
   ```
11. **Port-forward pgvector (separate terminal, leave running)**
   Laptop ingest/query reach Postgres on localhost:15432.
   ```bash
   oc port-forward -n ai-data svc/pgvector 15432:5432
   ```
12. **Ingest from the laptop (same chunking and embedder as the pipeline)**
   Chunks data/policies, embeds through localhost:18081, writes table 'policies'. To use the pipeline instead, push this repo and set GIT_REPO_URL in common/env.local.sh.
   ```bash
   python labs/day05-rag/uc15-production-rag/scripts/ingest.py --store pgvector --collection policies --embedding-model granite-embedding-125m-english
   ```
13. **Look inside the vector store**
   One row per chunk; the embedding column is vector(768) with an HNSW index.
   ```bash
   oc exec -n ai-data deploy/pgvector -- psql -U rag -d rag -c 'select doc_id, count(*) from policies group by 1 order by 1'
   ```
14. **Ask a question (retrieve from pgvector, generate with the remote model)**
   Answer cites passages as [n]; --retrieve-only shows just the hits and scores.
   ```bash
   python labs/day05-rag/uc15-production-rag/scripts/query.py --store pgvector How\ many\ PTO\ days\ can\ I\ carry\ over\ into\ next\ year\?
   ```
15. **Evaluate retrieval and answers on 8 QA pairs**
   recall@k / MRR need no LLM; --generate --judge adds answer correctness and faithfulness scored by the remote model. Drop --limit for all 32.
   ```bash
   python labs/day05-rag/uc15-production-rag/scripts/eval_rag.py --generate --judge --limit 8
   ```

## Verify
- `oc get pods -n $NS_DATA` shows `pgvector`, `ds-pipeline-dspa`, `minio-dspa` and `mariadb-dspa` Running.
- The pipeline run finishes green. `SELECT count(*) FROM policies;` in pgvector returns about 100 rows.
- `results/eval.json`: recall@4 >= 0.9 with a real embedding model, and answers that cite `[n]` sources.

<!-- ui-walkthrough:start -->
## UI walkthrough

Follow these in the browser to see what the lab built. Replace `${APPS_DOMAIN}` with your cluster's apps domain (`common/detect-cluster.sh` writes it to `common/env.local.sh`); the generated `lab-guide.html` shows the links resolved.

1. **OpenShift AI dashboard:** Dashboard -> Projects -> ai-models -> Deployments tab. _(checked in the browser on the lab cluster)_
   - Open: `https://rh-ai.${APPS_DOMAIN}/projects/ai-models?section=model-server`
   - What this step does: The embedding model turns text into vectors for search; RAG can't work without it.
   - Look for: Row granite-embedding-125m-english (deployment granite-embedding, CPU vLLM v0.24.0), status Ready.
   - Expect: Ready in ~2.5 minutes; 768-dimension vectors.
2. **OpenShift AI dashboard:** Dashboard -> Projects -> ai-data -> Pipelines tab. _(checked in the browser on the lab cluster)_
   - Open: `https://rh-ai.${APPS_DOMAIN}/projects/ai-data?section=pipelines-projects`
   - What this step does: The ingestion pipeline converts, chunks, embeds and stores the policy documents: the 'R' in RAG.
   - Look for: Pipeline uc15-rag-ingest-livetest (1 version).
   - Try: Click the pipeline to see its graph: docling -> chunk -> embed -> pgvector.
   - Expect: The ingest pipeline that produced 103 chunks from 10 policies in pgvector.
3. **Terminal (repo root):** Ask a question against the index.
   - What this step does: Asks a question end to end: retrieve passages, then generate an answer that cites them.
   - Input:

     ```bash
     Run step 'Query' from labs/day05-rag/uc15-production-rag/README.md (needs the embedding port-forward on 18081).
     ```

   - Expect: Answer: '5 days (40 hours) [1]'; eval recall 1.0, judged correct 0.875.

<!-- ui-walkthrough:end -->

## Checkpoint
- [x] A production RAG pipeline is running end-to-end
