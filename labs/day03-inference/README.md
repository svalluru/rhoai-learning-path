# Day 3 - Batch inference, priority queuing and GPU sharing

| UC | Dir | What you build | GPU |
|----|-----|----------------|-----|
| 7 | [uc07-llmd-batch](uc07-llmd-batch/) | `LLMInferenceService` (llm-d, v1alpha2) on RHOAI's `openshift-ai-inference` gateway + resumable batch summariser over a 500-doc corpus | 1 per replica (1 on SNO) |
| 8 | [uc08-batch-gateway](uc08-batch-gateway/) | InferenceObjectives + latency-protection experiment, Kueue-admitted batch drivers in `ai-batch`, Batch Gateway (DSC `aigateway.batchGateway`) client | 0 |
| 9 | [uc09-flow-control](uc09-flow-control/) | EPP flow control via `spec.router.scheduler.config.ref` + priority tiers, FCFS vs priority demo | 0 |
| 10 | [uc10-speculative-decoding](uc10-speculative-decoding/) | EAGLE-3 speculator training (or `PREBUILT=1` Qwen3-8B + published speculator), FastMTP variant, speedup benchmark | 1-2 |

Run order: UC7 -> UC8 -> UC9 (they share the `granite-llmd` LLMInferenceService). UC10 builds on UC4.
Each `run.sh` prepares and prints the steps (`--auto` runs them; `SHOW_ALL_STEPS=1` previews UC8/UC9
before UC7 exists). Uses the small model by default (`SMALL_MODEL_HF_ID`); set `LLMD_MODEL_URI` to use 8B.

**GPU budget (4 L4, 1 used by `my-first-model`):** UC4 (1) + llm-d (1) leaves 1 for UC10's trained mode.
Delete UC6's W8A8 model before Day 3. For UC10 `PREBUILT=1` (2 GPUs) also delete the llm-d service after UC9:
`oc delete llminferenceservice granite-llmd -n ai-models`.

**One-time gateway fixes (UC7 prints them only if needed):** RHOAI's `openshift-ai-inference` gateway on
the lab cluster references a TLS Secret that does not exist (listener not Programmed) and only admits
routes from a fixed namespace list. UC7 adds a cert-manager Certificate and the `ai-models` namespace.

Corpus: `python3 data/batch-corpus/generate_corpus.py --count 500` (the scripts do this for you).

## The GPU memory wall (pre-reading)
Every technique today trades against KV-cache memory: batch concurrency fills it, priority decides who
gets it when it is full, and speculative decoding spends a bit of it (draft model) to cut per-token latency.

## Checkpoint
- [ ] Batch inference pipeline is running with llm-d (`uc07-llmd-batch/results/`)
- [ ] Batch Gateway separates batch and interactive traffic (`uc08-batch-gateway/results/latency/report.md`)
- [ ] Priority queuing prevents batch from starving interactive workloads (`uc09-flow-control/results/`)
- [ ] Speculative decoding is delivering measurable speedup (`uc10-speculative-decoding/results/`)
