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

<!-- ui-walkthrough:start -->
## UI walkthrough

Follow these in the browser to see what the lab built. Replace `${APPS_DOMAIN}` with your cluster's apps domain (`common/detect-cluster.sh` writes it to `common/env.local.sh`); the generated `lab-guide.html` shows the links resolved.

1. **OpenShift console:** Console -> ai-models -> InferenceObjectives. _(checked in the browser on the lab cluster)_
   - Open: `https://console-openshift-console.${APPS_DOMAIN}/k8s/ns/ai-models/llm-d.ai~v1alpha2~InferenceObjective`
   - What this step does: InferenceObjectives give traffic a priority class; this is how interactive users can jump ahead of batch jobs.
   - Look for: interactive (priority 100) and batch (priority 0), both pointing at granite-llmd-inference-pool.
   - Expect: Two objectives. Clients pick one with the header x-gateway-inference-objective.
2. **OpenShift console:** Open ConfigMap granite-llmd-epp-config (the scheduler config). _(checked in the browser on the lab cluster)_
   - Open: `https://console-openshift-console.${APPS_DOMAIN}/k8s/ns/ai-models/configmaps/granite-llmd-epp-config`
   - What this step does: The scheduler config switches flow control on, which holds and orders requests by priority when the GPU is saturated.
   - Look for: featureGates: flowControl, the scorer plugins, and no saturationDetector block.
   - Expect: This EPP version rejects a saturationDetector block (strict parsing, crash-loop), so defaults are used.
3. **Terminal (repo root):** Run the priority demo: high- and low-tier clients flood the pool together.
   - What this step does: Runs both tiers at once so you can see priority working: interactive stays fast while batch waits.
   - Input:

     ```bash
     source .venv/bin/activate; LLM_BASE_URL=https://inference-gateway.${APPS_DOMAIN}/ai-models/granite-llmd/v1 LLM_MODEL=ibm-granite/granite-3.1-2b-instruct LLM_API_KEY=none python3 labs/day03-inference/uc09-flow-control/scripts/priority_demo.py
     ```

   - Expect: Observed: high tier TTFT p95 0.33 s vs low tier 1.24 s; low tier latency p50 29 s; 0 errors.

<!-- ui-walkthrough:end -->

## Checkpoint
- [ ] Priority queuing prevents batch from starving interactive workloads
