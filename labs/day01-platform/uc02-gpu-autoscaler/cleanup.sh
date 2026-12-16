#!/usr/bin/env bash
# Frees the burst GPUs. Time-slicing is left as configured (undo command printed below).
source "$(cd "$(dirname "$0")/../../.." && pwd)/common/lib.sh"
require_login
HERE="$(cd "$(dirname "$0")" && pwd)"
oc delete deploy/gpu-burst svc/gpu-burst -n "$NS_MODELS" --ignore-not-found
if ! is_sno || [[ "${SCALE_OUT:-0}" == 1 ]]; then
  GPU_MACHINESET="${GPU_MACHINESET:-gpu-workers}"
  oc delete machineautoscaler "$GPU_MACHINESET" -n openshift-machine-api --ignore-not-found
  oc scale machineset "$GPU_MACHINESET" -n openshift-machine-api --replicas=0 2>/dev/null || true
  warn "ClusterAutoscaler 'default' left in place (delete manually if unwanted)"
fi
echo "To turn time-slicing off:"
echo "  oc patch clusterpolicy gpu-cluster-policy --type merge -p \"\$(cat $(rel "$HERE/manifests/clusterpolicy-time-slicing-undo.json"))\" && oc delete cm time-slicing-config -n nvidia-gpu-operator"
