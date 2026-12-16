# Day 5 — RAG Pipelines and AutoRAG

| UC | Directory | What you build |
|---|---|---|
| 15 | `uc15-production-rag/` | pgvector + KFP ingestion pipeline (docling, chunk, embed, index) + cited answers + eval |
| 16 | `uc16-autorag/` | Platform AutoRAG run (corpus + eval set staged in S3) and a transparent local sweep |
| 17 | `uc17-compliance-assistant/` | Compliance assistant over a fictional regulatory corpus, with precision, accuracy, citation and abstention metrics |
| 18 | `uc18-self-improving-zenml/` | ZenML feedback loop that re-tunes retrieval and promotes only measured improvements |

`lib/ragkit.py` is the shared toolkit:
- chunkers
- embedders: an OpenAI-compatible endpoint, sentence-transformers, or an offline `hash` fallback
- memory and pgvector stores
- BM25/hybrid retrieval
- cited generation, and metrics

It also handles reasoning models: `rk.chat()` gives them a larger token budget and strips `<think>`.

Data: `data/policies/` (10 Acme Financial policies plus 32 QA pairs), `data/regulations/` (5 AFSA rules plus 21 QA pairs).

## Running Day 5 on this cluster
- **Generation:** the remote `llama-scout-17b` from `.env` (`LLM_*`). No GPU is needed for Day 5.
- **Embeddings:** the remote key cannot call embedding models, so UC15 deploys `granite-embedding` on **vLLM CPU** in `ai-models`, using the platform's own CPU runtime template. Every later lab, the KFP pipeline, the ZenML CronJob and the prod app use it. From the laptop it is reached through `oc port-forward -n ai-models deploy/granite-embedding-predictor 18081:8080` (the predictor Service is headless, so `svc/...:80` port-forwards fail), with `EMBEDDING_BASE_URL=http://localhost:18081/v1`. `EMBEDDING_MODEL=hash` still works offline for smoke tests.
- **Workflow:** each `run.sh` prepares the lab and prints a numbered walkthrough; `--auto` runs it unattended. Port-forwards print as "separate terminal" steps; in `--auto` they run in the background and stop when the script exits.
- **CPU/memory added:**

  | Component | Requests |
  |---|---|
  | embedding | 2 CPU / 4 Gi |
  | pgvector | 0.25 CPU / 0.5 Gi |
  | DSPA (API server, MariaDB, MinIO) | about 1 CPU / 2 Gi |
  | ZenML | 0.1 CPU / 0.5 Gi |

  The SNO node has 47 CPU and 180 Gi allocatable.

Order: UC15 -> UC16 (needs UC15's MinIO) -> UC17 (laptop only) -> UC18 (can start from UC16's pattern).

## Day 5 Checkpoint
- [ ] A production RAG pipeline is running end-to-end (UC15)
- [ ] AutoRAG has optimised retrieval without manual tuning (UC16)
- [ ] A compliance assistant answers regulatory questions accurately (UC17)
- [ ] You understand the feedback loop for self-improving retrieval (UC18)
