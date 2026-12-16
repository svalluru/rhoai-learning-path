# UC10 - Speculative decoding with a trained speculator and FastMTP heads

**Goal:** generate more tokens per target-model forward pass and measure the speedup.

- **EAGLE-3 speculator** (`scripts/train_speculator.sh`, Job `train-speculator`): a small draft head trained
  on the target model's hidden states. vLLM proposes `SPEC_TOKENS` draft tokens per step and the target
  verifies them in one pass. Output is lossless (same distribution as the target).
- **FastMTP** (`manifests/04-isvc-fastmtp.yaml`): the model itself is fine-tuned with a shared
  multi-token-prediction head, so no separate draft model is loaded. Train it per the FastMTP article, push
  the checkpoint (S3/OCI/PVC) and set `FASTMTP_MODEL_URI`.

## GPU budget and modes
| Mode | What runs | GPUs |
|---|---|---|
| default (trained) | EAGLE-3 training Job for UC4's Granite 8B (1-4 h), then `granite-3-1-8b-instruct-eagle3`; UC4's model is the baseline | 1 (+ UC4's) |
| `PREBUILT=1` | `qwen3-8b` baseline + `qwen3-8b-eagle3` with Red Hat's published `RedHatAI/Qwen3-8B-speculator.eagle3` (no Granite speculator is published; Qwen3-8B modelcar and the speculator exist and are not gated - checked) | 2 |
| `FASTMTP_MODEL_URI=...` | adds a FastMTP checkpoint (method `mtp`) | +1 |

Free GPUs first: UC6's W8A8 model (and UC7's llm-d replica if you use `PREBUILT=1`).

## Walkthrough
`./run.sh` renders `manifests/` (vLLM image digest from the cluster template), checks GPU capacity and
prints the steps; `./run.sh --auto` runs them.

| # | Command | What to look for |
|---|---|---|
| 1 | `oc apply -f labs/day03-inference/uc10-speculative-decoding/rendered/01-pvc.yaml` | 100 Gi PVC |
| 2-4 | (trained) ConfigMap + `oc apply -f .../rendered/02-train-speculator-job.yaml` + `oc logs -f job/train-speculator` | `--help` output, hidden-state generation, training loss, `speculator saved` |
| 2 | (prebuilt) `oc apply -f .../rendered/03b-isvc-baseline-prebuilt.yaml` | `qwen3-8b` |
| next | `oc apply -f .../rendered/03-isvc-eagle3.yaml` | `<target>-eagle3`; log shows the speculative config loaded |
| next | `oc get isvc -n ai-models -w` | Ready |
| next | port-forward both (`:80`) + `bench_compare.py` at c=1 and c=16 | `results/spec-c1*.md`: tokens/s gain at c=1, smaller at c=16 |
| last | `spec_metrics.py` | acceptance rate; > ~0.6 turns into speedup |

## Verify
- `results/spec-c1-*.md`: `tps_per_req_mean` for eagle3 should be roughly 1.5-2.5x baseline at concurrency 1.
- `results/spec-c16-*.md`: the gain shrinks (or reverses) as batch size grows - compute becomes the bottleneck.
- `results/spec-metrics-eagle3.json`: `acceptance_rate` and `mean_accept_length` (> 2 is good). A low
  acceptance rate means the speculator does not match your traffic; retrain on in-domain prompts.

## Notes
- VERIFY: speculators CLI paths/flags, the FastMTP speculative `method` and vLLM metric names, all marked
  in the files. The Job prints `--help` for both training stages first, so flag drift is visible in the log.
- Accuracy is unaffected by design; still spot-check the side-by-side outputs in the `.md` files.

## Checkpoint
- [ ] Speculative decoding is delivering measurable speedup
