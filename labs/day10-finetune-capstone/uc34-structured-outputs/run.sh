#!/usr/bin/env bash
# UC34: a small specialised model for structured outputs - train a second LoRA adapter (acme-incident)
# with the UC33 Ray pipeline, add it to the UC33 vLLM server, and compare it with a large general model
# (remote ${REMOTE_TOOL_MODEL}) with and without guided decoding.
#   ./run.sh          prepare + print the walkthrough       (needs UC33's InferenceService for the serving part)
#   ./run.sh --auto   run it all
source "$(cd "$(dirname "$0")/../../.." && pwd)/common/lib.sh"
lab_mode "$@"
HERE="$(cd "$(dirname "$0")" && pwd)"; U="$(rel "$HERE")"
UC33="$REPO_ROOT/labs/day10-finetune-capstone/uc33-lora-ray"; U33="$(rel "$UC33")"
cd "$REPO_ROOT"
envcmd() { printf "bash -c 'source common/env.sh && %s'" "$1"; }
set -a; source "$HERE/train-config.env"; set +a          # ADAPTER_NAME=acme-incident, RAY_JOB_NAME, epochs
export TRAIN_BASE_MODEL="${TRAIN_BASE_MODEL:-$SMALL_MODEL_HF_ID}" RAY_NUM_WORKERS="${RAY_NUM_WORKERS:-1}"
export RAY_VERSION="${RAY_VERSION:-2.52.1}" RAY_IMAGE="${RAY_IMAGE:-quay.io/modh/ray:2.52.1-py312-cu128}"
export TRAINING_PVC_ACCESS_MODE="${TRAINING_PVC_ACCESS_MODE:-ReadWriteOnce}"
require_login
need_capability HAS_RAY "KubeRay (RayJob)" "Set ray: Managed in the DataScienceCluster."
ensure_ns "$NS_TRAINING"; ensure_ns "$NS_MODELS"
py_env
mkdir -p "$HERE/rendered" results
R="$HERE/rendered"; RR="$(rel "$R")"
render_tpl "$UC33/manifests/10-pvc.yaml" | oc apply -f - >/dev/null      # same PVCs as UC33
render_tpl "$UC33/manifests/20-rayjob.yaml" > "$R/20-rayjob-${ADAPTER_NAME}.yaml"
oc create configmap "${RAY_JOB_NAME}-code" -n "$NS_TRAINING" \
  --from-file="$UC33/scripts/train_lora.py" --from-file="$HERE/data/$TRAIN_FILE" --from-file="$HERE/data/$EVAL_FILE" \
  --dry-run=client -o yaml | oc apply -f - >/dev/null
ISVC="${SMALL_MODEL_NAME}-lora"

step_sh "Look at the target schema and a training example" \
  "IncidentTriage: enums for service/severity/component/action/priority plus free-text fields. 300 train / 60 eval alerts; labels come from the generator, so ground truth is exact." \
  "cat $U/data/incident_schema.json; head -1 $U/data/$TRAIN_FILE | cut -c1-600"

step "Train the acme-incident adapter (UC33 RayJob, ${TRAIN_EPOCHS} epochs, 1 GPU)" \
  "Same Ray/PEFT pipeline as UC33 with a different dataset - the point of a reusable training pipeline." \
  oc apply -f "$RR/20-rayjob-${ADAPTER_NAME}.yaml"

step_sh "Wait for training" "" \
  "until oc get rayjob $RAY_JOB_NAME -n $NS_TRAINING -o jsonpath='{.status.jobStatus}' | grep -qE 'SUCCEEDED|FAILED|STOPPED'; do oc get rayjob $RAY_JOB_NAME -n $NS_TRAINING; sleep 30; done; oc get rayjob $RAY_JOB_NAME -n $NS_TRAINING"

step "Copy the adapter to the model server's PVC" \
  "Briefly scales the UC33 server to 0 (RWO volume), copies, and the next step brings it back with both adapters." \
  "$U33/scripts/copy_adapter.sh" "$ADAPTER_NAME"

step_sh "Register the second adapter on the UC33 vLLM server" \
  "Adds ${ADAPTER_NAME}=/mnt/adapters/${ADAPTER_NAME} to --lora-modules. One base model in GPU memory now serves base, acme-it and acme-incident." \
  "oc get isvc $ISVC -n $NS_MODELS -o json | python3 -c 'import json,sys; i=json.load(sys.stdin); a=i[\"spec\"][\"predictor\"][\"model\"][\"args\"]; e=\"$ADAPTER_NAME=/mnt/adapters/$ADAPTER_NAME\"; e in a or a.insert(a.index(\"--lora-modules\")+1, e); print(json.dumps([{\"op\":\"replace\",\"path\":\"/spec/predictor/model/args\",\"value\":a}]))' > $RR/isvc-patch.json && oc patch isvc $ISVC -n $NS_MODELS --type=json --patch-file=$RR/isvc-patch.json && sleep 10 && oc wait isvc/$ISVC -n $NS_MODELS --for=condition=Ready --timeout=1800s"

step_sh "Compare 2B base / 2B+LoRA / 2B+LoRA+guided against ${REMOTE_TOOL_MODEL} (plain and guided)" \
  "Parse rate, schema-valid rate, exact-record and per-field accuracy, latency and \$/1k requests for your GPU (remote targets show GPU cost 0: you pay the provider instead). Expect the LoRA adapter to close most of the gap to the large model on enum fields, and guided decoding to make every target 100% schema-valid. Free-text suggested_action keeps exact-record accuracy low for everyone." \
  "oc port-forward -n $NS_MODELS deploy/${ISVC}-predictor 18081:8080 >/dev/null 2>&1 & PF=\$!; sleep 4; $(envcmd ".venv/bin/python $U/scripts/eval_structured.py --limit ${EVAL_LIMIT:-60} --target \"2b-base|http://localhost:18081/v1|$SMALL_MODEL_NAME|plain|1\" --target \"2b-lora|http://localhost:18081/v1|$ADAPTER_NAME|plain|1\" --target \"2b-lora-guided|http://localhost:18081/v1|$ADAPTER_NAME|guided|1\" --target \"scout|\$REMOTE_LLM_BASE_URL|\$REMOTE_TOOL_MODEL|plain|0\" --target \"scout-guided|\$REMOTE_LLM_BASE_URL|\$REMOTE_TOOL_MODEL|guided|0\" --out results/uc34-structured"); kill \$PF"

oc get isvc "$ISVC" -n "$NS_MODELS" >/dev/null 2>&1 || warn "UC33's $ISVC is not deployed yet: run UC33 first (the serving steps above need it)"
