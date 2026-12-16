# UC35 — Text-to-speech for a new language with Kubeflow Trainer (walkthrough)

**Goal:** understand how a TTS fine-tune is packaged as a Kubeflow Trainer v2 `TrainJob` on
OpenShift AI, even if you have no audio data or GPU time for it today. This is a 30-minute walkthrough.

## What to read, in order
1. `manifests/20-trainjob.yaml` covers the three parts of a TrainJob:
   - `runtimeRef` points at a **ClusterTrainingRuntime**, a template the platform team owns (image,
     torchrun launcher, JobSet topology). Data scientists only reference it.
   - `initializer` lists the dataset and model that are pulled into `/workspace/{dataset,model}` before training.
     That keeps the HF download out of the GPU pods' critical path.
   - `trainer` sets the image, command, `numNodes` and `resourcesPerNode`. Scale out by raising `numNodes`.
2. `scripts/finetune_tts.py` covers the five steps that make TTS different from LLM fine-tuning:
   resampling to 16 kHz, character normalisation for the new language, x-vector speaker embeddings,
   log-mel targets (the vocoder is left alone), and a collator that knows about the reduction factor.

## Walkthrough

`./run.sh` prepares the config (namespaces, Secrets from `.env`, rendered manifests in `rendered/`, image builds) and prints the steps below; run them yourself from the repo root. `./run.sh --auto` prepares and runs every step.

1. **See the platform's training runtimes**
   `oc get clustertrainingruntimes`
   torch-distributed (CUDA, RH image), -cpu, -rocm, training-hub variants.

2. **Read the TrainJob and script**
   `cat rendered/20-trainjob.yaml`
   runtimeRef torch-distributed; podTemplateOverrides mount code + output PVC into the 'node' job.

3. **Validate it server-side**
   `oc apply --dry-run=server -f rendered/20-trainjob.yaml`
   Schema accepted (checked against this cluster).

4. **(optional) Submit it**
   `oc apply -f rendered/10-pvc.yaml -f rendered/tts-code-cm.yaml -f rendered/20-trainjob.yaml`
   1 GPU, ~1-2 h.

## Compare with UC33
| | UC33 (RayJob) | UC35 (TrainJob) |
|---|---|---|
| Orchestrator | KubeRay: a Ray cluster per job | Kubeflow Trainer: JobSet and torchrun |
| Best for | Python-native distributed work, Ray Data, hyperparameter tuning | Standard PyTorch DDP/FSDP with platform-owned runtimes |
| Data staging | Your code | `initializer` |

## VERIFY
Resolved against this cluster: runtime `torch-distributed` exists (RH CUDA torch image), the TrainJob uses `podTemplateOverrides` and no initializer (the runtime has no initializer jobs); server dry-run accepted. Still unrun end to end (needs ~1-2 GPU hours).

