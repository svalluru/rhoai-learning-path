# Day 2 - Model serving, AI Gateway and quantization

These labs serve models on the cluster's own L4 GPUs (the remote MaaS endpoint in `.env` is for labs that
only consume an LLM). GPU budget: 4 L4s, 1 used by `my-first-model` -> 3 free.

| UC | Dir | What you build | GPU |
|----|-----|----------------|-----|
| 4 | [uc04-vllm-ai-gateway](uc04-vllm-ai-gateway/) | Granite 3.1 8B on vLLM (1 L4) behind a Gateway API gateway with a trusted cert, Kuadrant API-key auth and rate limiting | 1 |
| 5 | [uc05-token-provider](uc05-token-provider/) | tiered token quotas (`TokenRateLimitPolicy`), key issuance, usage report, developer portal | 0 (uses UC4's) |
| 6 | [uc06-w8a8-quantization](uc06-w8a8-quantization/) | llm-compressor W8A8 Job (or `PREBUILT=1`), quantized `InferenceService`, side-by-side benchmark | +1 |

Run order: UC1 (Connectivity Link) -> UC4 -> UC5; UC6 after UC4. Each `run.sh` prepares and prints the
steps (`--auto` runs them).

After UC4 the gateway endpoint and a key are in `uc04-vllm-ai-gateway/results/gateway.env`
(`AI_GATEWAY_BASE_URL=https://ai-gateway.apps.<domain>/granite-3-1-8b-instruct/v1`, `AI_GATEWAY_API_KEY`).
Labs about serving/gateways use it; labs that only consume an LLM keep using the remote endpoint
(`LLM_BASE_URL` from `.env`).

**Before Day 3:** delete UC6's W8A8 InferenceService to free its GPU
(`oc delete isvc granite-3-1-8b-instruct-w8a8 -n ai-models`).

## Model selection (pre-reading notes)
Pick the smallest model that meets quality for the task; spend GPU on context length and concurrency
rather than parameters when the task is narrow. UC6 gives you the numbers for one axis (precision); Day 4
UC14 builds the full matrix.

## Checkpoint
- [ ] A model is deployed and serving via vLLM
- [ ] AI Gateway is routing requests with auth and rate limits
- [ ] You have an internal AI API running (token provider pattern)
- [ ] You can compare quantized vs. full-precision inference with real numbers
