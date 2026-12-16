#!/usr/bin/env bash
# UC33: LoRA fine-tuning with KubeRay (RayJob) on one L4, then serve base + adapter with vLLM and compare.
#   ./run.sh          prepare (namespaces, PVCs, code ConfigMap, vLLM runtime) + print the walkthrough
#   ./run.sh --auto   run it all
# GPU budget: training uses 1 GPU (freed when the RayJob ends), serving keeps 1 GPU. Free GPUs before
# starting if earlier GPU labs are still running (see README "GPU budget").
source "$(cd "$(dirname "$0")/../../.." && pwd)/common/lib.sh"
lab_mode "$@"
HERE="$(cd "$(dirname "$0")" && pwd)"; U="$(rel "$HERE")"
cd "$REPO_ROOT"
envcmd() { printf "bash -c 'source common/env.sh && %s'" "$1"; }
export ADAPTER_NAME="${ADAPTER_NAME:-acme-it}"
export RAY_JOB_NAME="${RAY_JOB_NAME:-lora-${ADAPTER_NAME}}"
export TRAIN_BASE_MODEL="${TRAIN_BASE_MODEL:-$SMALL_MODEL_HF_ID}"
export TRAIN_FILE="${TRAIN_FILE:-train.jsonl}" EVAL_FILE="${EVAL_FILE:-eval.jsonl}"
export TRAIN_EPOCHS="${TRAIN_EPOCHS:-3}"
export RAY_NUM_WORKERS="${RAY_NUM_WORKERS:-1}"
# RHOAI does not pin a default Ray image; this tag exists on quay.io/modh/ray (checked) and its CUDA 12.8
# runtime works with this cluster's driver (580). Ray version must match the image.
export RAY_VERSION="${RAY_VERSION:-2.52.1}"
export RAY_IMAGE="${RAY_IMAGE:-quay.io/modh/ray:2.52.1-py312-cu128}"
export TRAINING_PVC_ACCESS_MODE="${TRAINING_PVC_ACCESS_MODE:-ReadWriteOnce}"
export SMALL_MODEL_URI="${SMALL_MODEL_URI:-oci://quay.io/redhat-ai-services/modelcar-catalog:granite-3.1-2b-instruct}"
DATA_DIR="${DATA_DIR:-$HERE/data}"
require_login
need_capability HAS_RAY "KubeRay (RayJob)" "Set ray: Managed in the DataScienceCluster."
ensure_ns "$NS_TRAINING"; ensure_ns "$NS_MODELS"
R="$(render_dir "$HERE/manifests")"; RR="$(rel "$R")"
py_env
oc apply -f "$R/10-pvc.yaml" >/dev/null
oc create configmap "${RAY_JOB_NAME}-code" -n "$NS_TRAINING" \
  --from-file="$HERE/scripts/train_lora.py" --from-file="$DATA_DIR/$TRAIN_FILE" --from-file="$DATA_DIR/$EVAL_FILE" \
  --dry-run=client -o yaml | oc apply -f - >/dev/null
oc get servingruntime vllm-cuda-runtime -n "$NS_MODELS" >/dev/null 2>&1 \
  || oc process vllm-cuda-runtime-template -n redhat-ods-applications | oc apply -n "$NS_MODELS" -f - >/dev/null
[[ "$AUTO" == 1 ]] && require_gpus 1 "UC33 LoRA training"
log "GPUs free now: $(gpus_free)/${GPU_COUNT} (${GPU_PRODUCT}); this lab needs 1 at a time"

step_sh "Look at the training data and the trainer" \
  "57 train / 15 eval ACME IT-operations Q&A pairs (chat format) about internal conventions. train_lora.py wraps HF Trainer + PEFT LoRA (r=16 on q/k/v/o) in a Ray TorchTrainer, so the same script scales to more workers." \
  "head -2 $U/data/$TRAIN_FILE; sed -n '1,30p' $U/scripts/train_lora.py"

step "Submit the RayJob" \
  "KubeRay creates an ephemeral Ray cluster (head without GPU + 1 GPU worker on ${GPU_PRODUCT}), pip-installs transformers/peft via runtimeEnv, runs train_lora.py, writes the adapter to PVC lora-output and tears the cluster down." \
  oc apply -f "$RR/20-rayjob.yaml"

step_sh "Watch the job" \
  "jobDeploymentStatus: Initializing -> Running -> Complete; jobStatus SUCCEEDED. The Ray dashboard is on the head pod (oc port-forward svc/${RAY_JOB_NAME}-raycluster-*-head-svc 8265). Training takes ~10-20 min on one L4." \
  "until oc get rayjob $RAY_JOB_NAME -n $NS_TRAINING -o jsonpath='{.status.jobStatus}' | grep -qE 'SUCCEEDED|FAILED|STOPPED'; do oc get rayjob $RAY_JOB_NAME -n $NS_TRAINING; sleep 30; done; oc get rayjob $RAY_JOB_NAME -n $NS_TRAINING"

step_sh "Read the training logs" "Look for the loss going down and 'saved adapter to /mnt/output/${ADAPTER_NAME}'." \
  "oc logs -n $NS_TRAINING -l job-name=$RAY_JOB_NAME --tail=40"

step "Copy the adapter next to the model server" \
  "PVCs are namespaced: stream it from ${NS_TRAINING}/lora-output to ${NS_MODELS}/lora-adapters." \
  "$U/scripts/copy_adapter.sh" "$ADAPTER_NAME"

step "Serve base + adapter from one vLLM" \
  "vLLM loads ${SMALL_MODEL_NAME} (modelcar) with --enable-lora --lora-modules ${ADAPTER_NAME}=/mnt/adapters/${ADAPTER_NAME}. Clients choose with model=${SMALL_MODEL_NAME} (base) or model=${ADAPTER_NAME} (fine-tuned). Uses 1 GPU." \
  oc apply -f "$RR/30-isvc-lora.yaml"

step "Wait until it is Ready" "" \
  oc wait "inferenceservice/${SMALL_MODEL_NAME}-lora" -n "$NS_MODELS" --for=condition=Ready --timeout=1800s

step_sh "Compare base vs adapter on the 15 held-out questions" \
  "Port-forwards the predictor and asks both models. ${REMOTE_TOOL_MODEL} on the remote endpoint judges correctness. Expect the adapter to answer with ACME conventions (e.g. one-week on-call shifts handed over Mondays 10:00, where training jobs must run) that the base model can only guess." \
  "oc port-forward -n $NS_MODELS deploy/${SMALL_MODEL_NAME}-lora-predictor 18080:8080 >/dev/null 2>&1 & PF=\$!; sleep 4; $(envcmd "LORA_BASE_URL=http://localhost:18080/v1 .venv/bin/python $U/scripts/compare.py --judge-model \$REMOTE_TOOL_MODEL --judge-url \$REMOTE_LLM_BASE_URL --out results/uc33-lora-compare"); kill \$PF"
