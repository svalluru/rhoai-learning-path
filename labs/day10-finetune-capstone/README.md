# Day 10 — Fine-Tuning, Observability & Capstone Integration

| UC | Directory | What you build |
|---|---|---|
| 33 | [uc33-lora-ray](uc33-lora-ray/) | LoRA fine-tune on KubeRay (RayJob), adapter served by vLLM next to the base model, base vs adapter comparison |
| 34 | [uc34-structured-outputs](uc34-structured-outputs/) | Small model fine-tuned for strict JSON, compared with a large model plain and with guided decoding (accuracy and cost) |
| 35 | [uc35-tts-kubeflow-trainer](uc35-tts-kubeflow-trainer/) | Walkthrough: Kubeflow Trainer v2 `TrainJob` for TTS fine-tuning |
| 36 | [uc36-otel-tracing](uc36-otel-tracing/) | OTel Collector and Tempo, UC22 supervisor traced end to end, span metrics, trace bottleneck summary |
| 37 | [uc37-audit-trails](uc37-audit-trails/) | Four-question audit schema and library with hash chains, LokiStack shipping, audit report with pipeline profile |
| 38 | [uc38-capstone](uc38-capstone/) | End-to-end validation of the full stack, using the production app in `prod-app/` |

Order: 33, then 34 (reuses UC33's pipeline and server). 35 can go anywhere. Then 36, then 37, then 38.

## Running Day 10 on this cluster
Every `run.sh` prepares the configuration and prints the steps; run them from the repo root (`./run.sh --auto` runs everything). Printed Python commands are wrapped as `bash -c 'source common/env.sh && ...'` so they work from zsh too. Run `common/detect-cluster.sh` first (and again after installing operators).

| Order | UC | GPU | Prerequisites |
|---|---|---|---|
| 1 | UC33 | 1 for training (released), 1 for serving | `ray: Managed` (present); free GPUs - stop Day 2/3 models first if fewer than 2 are free |
| 2 | UC34 | 1 for training; reuses UC33's server | UC33 |
| 3 | UC35 | optional (1, ~1-2 h) | `trainer: Managed` (present); walkthrough + server dry-run by default |
| 4 | UC36 | none | Tempo + OpenTelemetry operators (not installed: Day 1 UC1 add-ons) |
| 5 | UC37 | none | - (Loki optional; reports work from pod logs and files) |
| 6 | UC38 | see its README | everything above |

GPU budget (4x L4, 1 used by the existing `my-first-model` project): UC33 training + serving fit in the 3
free GPUs at once; UC34 training needs one more while UC33's server keeps its GPU.

## Checkpoint
- [ ] LoRA fine-tuned model is serving and outperforms the base on domain tasks: `results/uc33-lora-compare.md`, `results/uc34-structured.md`
- [ ] Distributed tracing shows full request flow through the agentic stack: Jaeger UI and `results/uc36-trace-summary.md`
- [ ] Agent audit trails answer the four Fullsend questions: `results/uc37-audit-report.md`
- [ ] Capstone scenario exercises all 10 days of work in a single end-to-end flow (UC38)

Prerequisites: `ray: Managed` and `trainer: Managed` in the DataScienceCluster, at least 1 GPU for UC33 and UC34,
and cluster-admin installs of the OpenTelemetry and Tempo operators (UC36) and the Logging and Loki operators (UC37, optional).
