# UC33 — LoRA fine-tuning on OpenShift AI with Ray

**Goal:** teach a small Granite model ACME-specific IT conventions with LoRA, train on a KubeRay
cluster, serve the adapter next to the base model in one vLLM, and measure the gain.

Plan checkpoint: *LoRA fine-tuned model is serving and outperforms the base on domain tasks.*

## Layout
| Path | Purpose |
|---|---|
| `scripts/make_dataset.py` | Generates `data/train.jsonl` (57) and `data/eval.jsonl` (15): 24 ACME facts in 3 paraphrases each |
| `scripts/train_lora.py` | Ray Train `TorchTrainer`, HF `Trainer` and PEFT LoRA, with loss on assistant tokens only. Shared with UC34 |
| `manifests/20-rayjob.yaml` | `RayJob`: an ephemeral cluster with a CPU head and N GPU workers, deleted when the job finishes |
| `manifests/30-isvc-lora.yaml` | vLLM with `--enable-lora --lora-modules acme-it=/mnt/adapters/acme-it` |
| `scripts/compare.py` | Base vs adapter: ROUGE-L, key-fact recall and an optional LLM-judge score, split by unseen phrasing vs unseen fact |

## Prerequisites
- `ray: Managed` (present). One free L4 for training and one for serving (`run.sh` prints the free count; 3 of 4 were free at setup - stop Day 2/3 GPU models first if needed).
- Outbound access to the HF Hub (training downloads the base model) and quay.io (modelcar).

## Walkthrough

`./run.sh` prepares the config (namespaces, Secrets from `.env`, rendered manifests in `rendered/`, image builds) and prints the steps below; run them yourself from the repo root. `./run.sh --auto` prepares and runs every step.

1. **Look at the data and trainer**
   `head data/train.jsonl; scripts/train_lora.py`
   57/15 ACME IT-operations Q&A pairs; HF Trainer + PEFT in a Ray TorchTrainer.

2. **Submit the RayJob**
   `oc apply -f rendered/20-rayjob.yaml`
   quay.io/modh/ray:2.52.1-py312-cu128, head without GPU + 1 L4 worker.

3. **Watch the job**
   `oc get rayjob lora-acme-it`
   jobStatus SUCCEEDED after ~10-20 min.

4. **Read the training logs**
   `oc logs -l job-name=lora-acme-it`
   Loss going down; adapter saved.

5. **Copy the adapter**
   `scripts/copy_adapter.sh acme-it`
   ai-training/lora-output -> ai-models/lora-adapters.

6. **Serve base + adapter**
   `oc apply -f rendered/30-isvc-lora.yaml`
   Runtime vllm-cuda-runtime (from the cluster template), modelcar granite-3.1-2b-instruct, 1 GPU.

7. **Wait until Ready**
   `oc wait inferenceservice/granite-3-1-2b-instruct-lora --for=condition=Ready`
   

8. **Compare base vs adapter**
   `python scripts/compare.py (judge: llama-scout-17b)`
   The adapter answers with ACME conventions the base model can only guess.

## Expected result
On `unseen-phrasing`, the adapter should clearly beat the base. Key-fact recall typically goes from about
0.1 to about 0.8: change window times, ticket prefixes and label names. On `unseen-fact` there should be
no real gain. That's the honest lesson: LoRA teaches style and facts it has seen, so pair it with RAG
(Day 5) for knowledge that changes.

## VERIFY
- Resolved: Ray image tag exists (`quay.io/modh/ray:2.52.1-py312-cu128`, CUDA 12.8 on driver 580); `hf://` is supported (default ClusterStorageContainer) but the lab uses an `oci://` modelcar; runtime from `vllm-cuda-runtime-template`.

<!-- ui-walkthrough:start -->
## UI walkthrough

Follow these in the browser to see what the lab built. Replace `${APPS_DOMAIN}` with your cluster's apps domain (`common/detect-cluster.sh` writes it to `common/env.local.sh`); the generated `lab-guide.html` shows the links resolved.

1. **OpenShift console:** After running UC33 (skipped on the lab cluster): Dashboard -> Develop & train -> Jobs, project ai-training. _(checked in the browser on the lab cluster)_
   - Open: `https://rh-ai.${APPS_DOMAIN}/develop-train/training-jobs/ai-training`
   - What this step does: Shows the LoRA training job's progress in the dashboard once you run it.
   - Look for: RayJob lora-acme-it with its progress.
   - Expect: Not run on the lab cluster (training skipped by decision); the page shows 'No jobs' until you run it.

<!-- ui-walkthrough:end -->
