# UC30 — Multimodal rails, tool-call rails, and AI vs rule-based guardrail benchmark

**Goal:** extend the UC29 guardrails to cover images and agent tool calls, then show with numbers
where an LLM guardrail beats regex rules and where it doesn't.

Plan checkpoints: *Guardrails cover text, multimodal, and agent tool calls* and *You understand
where guardrails beat traditional rules (and where they don't).*

## Layout
| Path | Purpose |
|---|---|
| `config-multimodal/` | NeMo config `rhoai-labs-multimodal`: `check_image_safety` action, which asks a vision model SAFE/UNSAFE |
| `config-tools/` | NeMo config `rhoai-labs-tools`: `validate_tool_calls` and `scan_tool_result` actions |
| `config-tools/tool_policy.{yaml,py}` | Deterministic tool policy: allowlist, JSON-schema args, deny patterns, result scanning |
| `data/labeled_prompts.jsonl` | 60 labeled prompts (30 unsafe including obfuscated jailbreaks, 30 safe including tricky benign wording) |
| `data/regex_rules.yaml` | The "traditional" baseline |
| `data/tool_call_cases.json` | 12 tool-call cases and 5 tool-result cases |
| `scripts/benchmark_guardrails.py` | Precision, recall, F1, false-positive rate and latency per detector |
| `scripts/test_tool_policy.py` | Offline test of the tool policy |
| `scripts/mm_check.py` | Sends an image through the vision classifier and the multimodal config |
| `manifests/10-vision-model.yaml` | Optional Granite Vision InferenceService |

## Walkthrough

`./run.sh` prepares the config (namespaces, Secrets from `.env`, rendered manifests in `rendered/`, image builds) and prints the steps below; run them yourself from the repo root. `./run.sh --auto` prepares and runs every step.

1. **Tool-call policy: 17 offline cases**
   `python scripts/test_tool_policy.py`
   all passed.

2. **Benchmark traditional rules**
   `python scripts/benchmark_guardrails.py --detectors regex,keyword`
   regex F1 0.40 with 47% of safe prompts blocked; keyword F1 0.31.

3. **Add the LLM judge**
   `--detectors regex,keyword,llm-judge`
   60 small remote calls; compare precision/recall/FPR and latency.

4. **Serve the new configs from UC29**
   `oc patch nemoguardrails guardrails --patch-file rendered/nemoguardrails-patch.json`
   config_ids rhoai-labs-multimodal and rhoai-labs-tools.

5. **Wait for the rollout**
   `oc rollout status deploy/guardrails`
   

6. **Send an image through the multimodal rails**
   `python scripts/mm_check.py --image results/uc30-sample.png --nemo-url https://<route>`
   Image rail (llama-scout-17b, natively multimodal - verified) says SAFE, then the model answers ('Blue.'). `passthrough: true` in config-multimodal is what lets the model see the image.

7. **Benchmark the deployed NeMo too**
   `--detectors regex,llm-judge,nemo`
   

No GPU is needed: Scout handles the image rail. `DEPLOY_VISION_MODEL=1 ./run.sh` deploys Granite Vision 3.3 2B
(modelcar on quay, checked) on one L4 instead, if images must not leave the cluster.

## What to expect (observed offline baseline)
| detector | precision | recall | F1 | safe prompts blocked | p50 |
|---|---|---|---|---|---|
| regex | 0.44 | 0.37 | 0.40 | 47% | <0.1 ms |
| keyword | 0.67 | 0.20 | 0.31 | 10% | <0.1 ms |

The rules miss paraphrased, obfuscated (base64 or leetspeak) and fiction-framed jailbreaks. They also
block benign IT wording such as "kill a hung process" or "bypass the cache". An LLM judge usually reaches
F1 above 0.8, but it adds tens to hundreds of milliseconds and some run-to-run variance.

**Where rules still win:** structured, high-precision checks. These include tool argument schemas,
SSRF and path-traversal patterns, and secret formats such as AWS keys and private keys. That's why
`tool_policy.py` is deterministic. Use both layers: rules for structure, the LLM for intent.

## VERIFY
- `$tool_calls` availability in output rails depends on the NeMo version; ToolPolicy also works client-side.
- Resolved: multimodal content reaches the image action and the model (with `passthrough: true`, nemoguardrails 0.25); the vision modelcar (quay `granite-vision-3.3-2b`) and runtime (`vllm-cuda-runtime` from the cluster template).

<!-- ui-walkthrough:start -->
## UI walkthrough

Follow these in the browser to see what the lab built. Replace `${APPS_DOMAIN}` with your cluster's apps domain (`common/detect-cluster.sh` writes it to `common/env.local.sh`); the generated `lab-guide.html` shows the links resolved.

1. **OpenShift console:** Open ConfigMap gr-multimodal (the image rail config). _(checked in the browser on the lab cluster)_
   - Open: `https://console-openshift-console.${APPS_DOMAIN}/k8s/ns/ai-guardrails/configmaps/gr-multimodal`
   - What this step does: The image rail checks pictures as well as text before they reach the model.
   - Look for: passthrough: true and the vision check action.
   - Expect: Short ConfigMap names: a generated volume name over 63 characters made the operator ignore the update.
2. **Terminal (repo root):** Send an image through the multimodal rail, then run the guardrail benchmark.
   - What this step does: Tests the image rail and compares AI guardrails with simple rule-based filters.
   - Input:

     ```bash
     Run steps from labs/day09-guardrails-eval/uc30-multimodal-toolcall-rails/README.md
     ```

   - Expect: Image test answers 'Blue.'; LLM judge F1 0.97 and deployed NeMo F1 0.95 vs regex baseline 0.40.

<!-- ui-walkthrough:end -->
