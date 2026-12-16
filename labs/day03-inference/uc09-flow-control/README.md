# UC9 - Priority-aware GPU sharing with llm-d flow control

**Goal:** two tiers share one llm-d pool: high priority (interactive users) and low priority (batch
analytics). Under load, interactive requests jump the queue.

## How it works
Without flow control the Endpoint Picker forwards every request immediately and vLLM serves in FIFO
order, so a flood of long batch generations sits ahead of short interactive ones. With the `flowControl`
feature gate the EPP detects saturation (queue depth / KV-cache thresholds in `01-epp-config.yaml`), holds
requests in per-priority bands and dispatches the highest band first. The band comes from the request's
`InferenceObjective` (`03-objectives.yaml`), selected by header.

## Walkthrough
Needs UC7's LLMInferenceService (`SHOW_ALL_STEPS=1` previews without it). `./run.sh` renders `manifests/`
and prints the steps; `./run.sh --auto` runs them. No extra GPU.

| # | Command | What to look for |
|---|---|---|
| 1 | `priority_demo.py --no-headers` | FCFS baseline: high-tier `ttft_p95_s` grows with the low-tier load |
| 2 | `oc apply -f labs/day03-inference/uc09-flow-control/rendered/01-epp-config.yaml` | ConfigMap `granite-llmd-epp-config` |
| 3 | `oc apply -f .../rendered/03-objectives.yaml` | InferenceObjectives `interactive` (100), `batch` (0) |
| 4 | `oc patch llminferenceservice granite-llmd -n ai-models --type merge --patch-file .../rendered/02-llmisvc-flowcontrol-patch.yaml` | sets `spec.router.scheduler.config.ref`; the EPP pod rolls, vLLM pods do not |
| 5 | `oc wait ... Ready; oc logs <scheduler pod> \| grep -iE 'flow\|saturat\|config'` | config parsed without unknown-field errors |
| 6 | `priority_demo.py` | priority mode: high-tier p95 near idle, low-tier slower |
| 7 | optional undo patch (`02b-...`) | default scheduler config again |

## Verify
Compare `results/priority-fcfs.json` and `results/priority-priority.json`: high-tier `ttft_p95_s` should
drop from seconds (stuck behind batch) to near-idle values with priority on; low-tier latency goes up
and some low-tier requests may time out - that is the intended trade.

## Notes
- Checked on the lab cluster: `spec.router.scheduler.config.{inline,ref}` exists in
  `serving.kserve.io/v1alpha2` (ref = ConfigMap `{name, key}`), so the config is attached without
  touching the EPP container spec from RHOAI's scheduler preset; InferenceObjective is `llm-d.ai/v1alpha2`.
- Remaining VERIFY: EndpointPickerConfig keys (`featureGates: [flowControl]`, `saturationDetector`,
  `flowControl`) for RHOAI's EPP 0.10.0, and the objective header name. Step 5 shows whether the EPP
  accepted the config.
- UC8 used negative priority (sheddable) for batch; here batch is 0 so it queues rather than being
  dropped. Pick per workload.

## Checkpoint
- [ ] Priority queuing prevents batch from starving interactive workloads
