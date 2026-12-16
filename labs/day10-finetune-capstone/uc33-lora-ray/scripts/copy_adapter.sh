#!/usr/bin/env bash
# Copy a trained LoRA adapter from the training PVC (NS_TRAINING/lora-output) to the model server's
# PVC (NS_MODELS/lora-adapters). PVCs are namespaced, so we stream a tar between two helper pods.
#   copy_adapter.sh <adapter-name>
source "$(cd "$(dirname "$0")/../../../.." && pwd)/common/lib.sh"
NAME="${1:-${ADAPTER_NAME:-acme-it}}"
helper() {  # helper <ns> <pvc> <pod-name>
  oc run "$3" -n "$1" --image=registry.access.redhat.com/ubi9/ubi-minimal --restart=Never \
    --overrides="{\"spec\":{\"containers\":[{\"name\":\"$3\",\"image\":\"registry.access.redhat.com/ubi9/ubi-minimal\",\"command\":[\"sleep\",\"3600\"],\"volumeMounts\":[{\"name\":\"d\",\"mountPath\":\"/d\"}]}],\"volumes\":[{\"name\":\"d\",\"persistentVolumeClaim\":{\"claimName\":\"$2\"}}]}}" >/dev/null
  oc wait -n "$1" --for=condition=Ready "pod/$3" --timeout=300s >/dev/null
}
# An RWO PVC can only be written while no other pod holds it: stop the model server first.
oc scale deploy -n "$NS_MODELS" -l "serving.kserve.io/inferenceservice=${SMALL_MODEL_NAME}-lora" --replicas=0 2>/dev/null || true
helper "$NS_TRAINING" lora-output lora-src
helper "$NS_MODELS" lora-adapters lora-dst
oc exec -n "$NS_TRAINING" lora-src -- tar -C /d -cf - "$NAME" | oc exec -i -n "$NS_MODELS" lora-dst -- tar -C /d -xf -
oc exec -n "$NS_MODELS" lora-dst -- ls -la "/d/$NAME"
oc delete pod lora-src -n "$NS_TRAINING" --wait=false >/dev/null
oc delete pod lora-dst -n "$NS_MODELS" --wait=true >/dev/null
ok "adapter $NAME copied to $NS_MODELS/lora-adapters"
