# UC8 - Batch Gateway and latency protection

**Goal:** keep offline batch traffic from degrading interactive latency on the same GPUs.

Three layers, from coarse to fine:
1. **Batch Gateway** - async, OpenAI Batch API style submission (`/v1/files` + `/v1/batches`). On RHOAI 3.5.6
   it is the DSC sub-component `aigateway.batchGateway` (llm-d batch-gateway: operator, apiserver,
   processor, gc), enabled by UC1's DSC patch. `scripts/submit_batch.py` is the client.
2. **Kueue** (`manifests/01-kueue-batch-queue.yaml`) - batch *driver* Jobs run in their own namespace
   `ai-batch` (labelled `kueue.openshift.io/managed=true`) through LocalQueue `batch` (ClusterQueue
   `inference-batch`, WorkloadPriorityClass `batch-low`), so only a bounded number run at once.
3. **Request priority at the Endpoint Picker** (`manifests/02-inferenceobjectives.yaml`,
   `llm-d.ai/v1alpha2` - checked on the cluster) - `interactive` (priority 100) vs `batch` (-10).
   Requests pick an objective with the `x-gateway-inference-objective` header.

## Walkthrough
`./run.sh` needs UC7's LLMInferenceService (`SHOW_ALL_STEPS=1` previews without it), renders `manifests/`
and prints the steps; `./run.sh --auto` runs them. Layers whose prerequisites are missing (Kueue,
Batch Gateway - both from UC1) are skipped with a message.

| # | Command | What to look for |
|---|---|---|
| 1 | `oc apply -f labs/day03-inference/uc08-batch-gateway/rendered/02-inferenceobjectives.yaml` | `interactive`, `batch` on pool `granite-llmd-inference-pool` |
| 2 | `labs/day03-inference/uc08-batch-gateway/scripts/experiment.sh` | `results/latency/report.md` (see Verify) |
| 3 | create `ai-batch` + `oc label ns ai-batch kueue.openshift.io/managed=true` | |
| 4 | `oc apply -f .../rendered/01-kueue-batch-queue.yaml` | ClusterQueue, LocalQueue, WorkloadPriorityClass |
| 5 | `batch-scripts` ConfigMap in `ai-batch` | |
| 6 | `oc create -f .../rendered/03-batch-driver-job.yaml` (twice) | Workloads created; Jobs start suspended |
| 7 | `oc get workloads,jobs -n ai-batch -w` | Kueue admits within quota; the rest waits (reason in `oc describe workload`) |
| 8 | `oc api-resources \| grep -i batch; oc get pods,svc,route -n redhat-ods-applications \| grep -i batch` | the batch-gateway apiserver and how it is exposed -> `BATCH_GATEWAY_URL` |
| 9 | `submit_batch.py --model ...` | batch status `completed`, output file with 500 results |

## Verify
`results/latency/report.md`: interactive `ttft_p95_ms` in the *unprotected* phase is much higher than
baseline; in the *protected* phase it returns close to baseline, while the batch run still progresses
(possibly with some shed/retried requests - see `results/protected/summary.json`).

## Notes
- Remaining VERIFY: the EPP header name for RHOAI's EPP 0.10.0; Kueue `v1beta1` APIs (the CRDs appear only
  after UC1 installs the Kueue operand); how the Batch Gateway apiserver is exposed (step 8 discovers it -
  no manifest is guessed).
- The Kueue integrations installed by UC1 exclude Pod/Deployment so labelling a namespace managed never
  puts model-serving pods under Kueue; drivers live in `ai-batch` anyway.
- Priority only matters under saturation. With one L4 replica, saturation comes quickly; if the protected
  and unprotected phases look identical, raise `EXPERIMENT_BATCH_CONCURRENCY`.

## Checkpoint
- [ ] Batch Gateway separates batch and interactive traffic
