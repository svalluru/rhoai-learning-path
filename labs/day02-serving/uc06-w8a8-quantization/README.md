# UC6 - Quantize a model with W8A8 INT8 and benchmark it

**Goal:** produce a W8A8 (INT8 weights and activations) version of the UC4 model with llm-compressor,
serve it next to the full-precision model, and compare with real numbers.

## How
1. `scripts/quantize_w8a8.py` (GPU Job): SmoothQuant (strength 0.8) moves activation outliers into the
   weights, then GPTQ quantizes all `Linear` layers to INT8 (except `lm_head`), calibrated on UltraChat
   samples (256 by default so it fits one L4). Output: compressed-tensors checkpoint on PVC `quantized-models`.
2. `InferenceService ${MODEL_NAME}-w8a8` serves it from `pvc://quantized-models/granite-w8a8`; vLLM detects
   the compressed-tensors format and uses INT8 kernels (needs compute capability 7.5+: T4, A10G, L4, A100, H100).
3. `scripts/bench_compare.py` sends identical prompts (`data/quality_prompts.jsonl`) to both.

## Prerequisites and GPU budget
- UC4's `granite-3-1-8b-instruct` Ready (1 L4).
- 1 more free L4: first for the quantization Job (it finishes), then for the W8A8 InferenceService.
  With your `my-first-model` deployment that is 3 of 4 GPUs in use while both variants run.
- Free GPUs before Day 3: delete the W8A8 InferenceService (and UC4's model if you need two GPUs for llm-d).
  UC10 needs this lab's GPU back.

## Walkthrough
`./run.sh` renders `manifests/` (injecting RHOAI's `runtime-pytorch-llmcompressor` image digest), checks
GPU capacity and prints the steps; `./run.sh --auto` runs them. `PREBUILT=1 ./run.sh` skips quantization
and serves Red Hat's published `granite-3.1-8b-instruct-quantized.w8a8` modelcar (exists, checked with
`oc image info`) - use it if you are short on time, or to compare against your own quantization.

| # | Command | What to look for |
|---|---|---|
| 1 | `oc create configmap quantize-scripts ...` | |
| 2 | `oc apply -f labs/day02-serving/uc06-w8a8-quantization/rendered/01-pvc.yaml` | 60 Gi PVC (binds when the Job starts) |
| 3 | `oc apply -f .../rendered/02-quantize-job.yaml` | Job pod on 1 L4 |
| 4 | `oc logs -f job/quantize-w8a8 -n ai-models` | llm-compressor version, per-layer SmoothQuant/GPTQ progress, `saved quantized model` (20-60 min) |
| 5 | `oc apply -f .../rendered/03-inferenceservice-w8a8.yaml` | `granite-3-1-8b-instruct-w8a8` |
| 6 | `oc get isvc -n ai-models -w` | both READY=True |
| 7 | grep both predictors' logs for KV cache / memory | W8A8 allocates roughly twice the KV cache of fp16 on the same 24 GB L4 |
| 8 | port-forward both (`svc/...-predictor 800x:80`) + `bench_compare.py` | `results/w8a8-vs-fp16*.md`: TTFT, ITL, tokens/s, accuracy, side-by-side outputs |
| 9 | optional guidellm Jobs (`rendered/guidellm-*.yaml`) | throughput/latency per request rate |

Set `THANOS_URL=https://$(oc get route thanos-querier -n openshift-monitoring -o jsonpath='{.spec.host}')`
before step 8 to also record GPU memory (needs user-workload monitoring, Day 4).

## What to record (results/w8a8-vs-fp16-*.md)
| Metric | Typical direction for W8A8 vs BF16 |
|--------|-------------------------------------|
| Weight memory | about half (8B: ~16 GB -> ~8.5 GB), leaving more room for KV cache |
| Aggregate tokens/s at concurrency | up, often 1.3-1.8x on A100/H100 |
| TTFT at low load | similar or slightly better |
| Exact-match accuracy | within 1-2 points; read the long-form answers side by side |

Write down the trade-off for your workload: fewer GPUs per replica vs. any quality loss you see.

## Checkpoint
- [ ] You can compare quantized vs. full-precision inference with real numbers
