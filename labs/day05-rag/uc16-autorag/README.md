# UC16 — AutoRAG: Automatic Retrieval Optimisation

**Goal:** have AutoRAG pick the chunking, embedding and retrieval settings by measuring them against a labelled QA set, instead of hand-tuning them.

AutoRAG in OpenShift AI (Tech Preview from 3.5) runs on Kubeflow Pipelines with the IBM `ai4rag` engine. You start it from **Gen AI studio -> AutoRAG**. It sweeps the settings, scores each pattern with an LLM judge (faithfulness, correctness), and shows a leaderboard. For the winning pattern it generates an ingestion KFP pipeline plus a Responses API endpoint (`file_search` over a vector store); open "View Code" to see it. Milvus and pgvector are supported vector stores.

## Prerequisites
- UC15 (pgvector, DSPA MinIO, and the `granite-embedding` model labelled as a Gen AI asset).
- **AutoRAG is present on this cluster.** The dashboard runs an `autorag-ui` module (image `odh-mod-arch-autorag`, pipeline image `odh-autorag`), and `OdhDashboardConfig` has `genAiStudio: true`. No DSC flag is needed on 3.5.6.
- Generation model: a model registered as a Gen AI asset, such as your `llama-32-3b-instruct` in `my-first-model` (label `opendatahub.io/genai-asset: "true"`).
- **RHOAI 3.6 wizard needs a MaaS connection, not OGX.** It asks for one OpenAI-compatible **HTTPS** base URL (reachable from outside the cluster; `svc.cluster.local` addresses are rejected) plus an API key, and picks both the generation and the embedding model from that server's `/v1/models` list. On this cluster nothing qualifies: the remote MaaS in `.env` has no embedding model and `granite-embedding` is internal-only. Options: put one OpenAI-compatible proxy (e.g. LiteLLM) with a Route in front of a chat model and `granite-embedding`, or skip the platform run and use the local sweep (steps 6-8), which needs none of this.

## Walkthrough
`./run.sh` does the plumbing (AutoRAG eval dataset, S3 connection `autorag-docs` from UC15's MinIO, corpus ConfigMap, rendered manifests) and prints these steps for you to run; `./run.sh --auto` runs them unattended (the dashboard run stays manual). Run the commands from the repo root, in one shell.

1. **Load the lab environment in your shell**
   Venv + LLM_* + the embedding endpoint through UC15's port-forward.
   ```bash
   source .venv/bin/activate; set -a; source .env; source common/env.sh; set +a; export EMBEDDING_BASE_URL=http://localhost:18081/v1
   ```
2. **Look at the evaluation set AutoRAG optimises against**
   One entry per QA pair: question, correct_answers[], correct_answer_document_ids[] (the format the platform expects).
   ```bash
   jq '.[0]' labs/day05-rag/uc16-autorag/results/eval-dataset.json
   ```
3. **Upload the corpus and eval set to S3 (DSPA MinIO)**
   A Job copies data/policies/*.md to s3://autorag/policies/documents/ and the eval file next to it; the log ends with a listing.
   ```bash
   oc apply -f labs/day05-rag/uc16-autorag/rendered/02-upload-job.yaml
   ```
4. **Wait for the upload**
   Complete in <1 min; then read the listing with: oc logs job/autorag-upload -n ai-data
   ```bash
   oc get job autorag-upload -n ai-data -w
   ```
5. **Run the platform AutoRAG (dashboard, manual)**
   Gen AI studio -> AutoRAG -> create a run in project ai-data. MaaS connection (RHOAI 3.6): one HTTPS OpenAI-compatible base URL + API key whose /v1/models lists both a chat model and an embedding model (internal svc URLs are rejected; this cluster has no such endpoint, see Prerequisites). Data: connection autorag-docs, prefix policies/documents/. Eval: policies/eval-dataset.json. Vector store: pgvector. Optional on this cluster: skip to the local sweep below. Watch the run's KFP pipeline under Data science pipelines -> Runs.
   ```bash
   echo https://data-science-gateway.<apps-domain>
   ```
6. **Port-forward the embedding service (if not still running from UC15) (separate terminal, leave running)**
   For the endpoint embedder in the sweep.
   ```bash
   oc port-forward -n ai-models deploy/granite-embedding-predictor 18081:8080
   ```
7. **Local AutoRAG-style sweep: retrieval stage**
   Grid over chunk strategy x size x overlap x embedder (offline hash vs granite) x retrieval (dense/BM25/hybrid) x top_k, scored by recall@k and MRR. No LLM calls yet.
   ```bash
   python labs/day05-rag/uc16-autorag/scripts/autorag_sweep.py --corpus data/policies --qa data/policies/qa.jsonl --embeddings hash\,granite-embedding-125m-english
   ```
8. **Re-rank the top 3 patterns by answer quality**
   Generates answers with the remote model and judges them; writes results/leaderboard.csv and results/pattern.json (UC17, UC18 and the capstone read pattern.json).
   ```bash
   python labs/day05-rag/uc16-autorag/scripts/autorag_sweep.py --corpus data/policies --qa data/policies/qa.jsonl --embeddings hash\,granite-embedding-125m-english --generate 3 --judge
   ```
9. **Compare winners**
   Is the platform's top pattern close to the local one? Both vs UC15's defaults (markdown/200/40/dense/top_k 4).
   ```bash
   jq .config labs/day05-rag/uc16-autorag/results/pattern.json
   ```

## Verify
- The upload job lists `documents/*.md` and `eval-dataset.json` in the bucket.
- The platform run shows a leaderboard, and the best pattern answers with retrieved sources.
- `results/pattern.json` exists. Compare its config with the platform winner, and both with UC15's defaults.

<!-- ui-walkthrough:start -->
## UI walkthrough

Follow these in the browser to see what the lab built. Replace `${APPS_DOMAIN}` with your cluster's apps domain (`common/detect-cluster.sh` writes it to `common/env.local.sh`); the generated `lab-guide.html` shows the links resolved.

1. **OpenShift AI dashboard:** Look for AutoRAG in the dashboard menu (Gen AI studio / Develop & train).
   - What this step does: AutoRAG tries many retrieval settings for you; this tells you where (if anywhere) it appears in this dashboard version.
   - Look for: RHOAI 3.5.6 on the lab cluster has no AutoRAG page (the menu has no entry and its URLs return 404).
   - Expect: Not available here; the lab reproduces AutoRAG with a local sweep (next step). On 3.6 look for it under Gen AI studio.
2. **Terminal (repo root):** Compare with the local sweep's winner.
   - What this step does: Shows the winning retrieval settings from the local sweep, which the capstone reuses.
   - Input:

     ```bash
     cat labs/day05-rag/uc16-autorag/results/pattern.json | jq .config
     ```

   - Expect: chunk_strategy markdown, chunk_size 100, top_k 3 (the capstone converts 100 words to 600 characters).

<!-- ui-walkthrough:end -->

## Checkpoint
- [x] AutoRAG has optimised retrieval without manual tuning
