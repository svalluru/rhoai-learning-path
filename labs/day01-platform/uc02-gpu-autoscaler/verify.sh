#!/usr/bin/env bash
source "$(cd "$(dirname "$0")/../../.." && pwd)/common/lib.sh"
require_login
HERE="$(cd "$(dirname "$0")" && pwd)"
if is_sno && [[ "${SCALE_OUT:-0}" != 1 ]]; then
  ok "SNO: autoscaler not applicable (${GPU_COUNT} GPUs on one node)"
  ts="$(oc get clusterpolicy gpu-cluster-policy -o jsonpath='{.spec.devicePlugin.config.name}')"
  [[ "$ts" == time-slicing-config ]] && ok "GPU time-slicing enabled (allocatable: $(oc get node -o jsonpath='{.items[0].status.allocatable.nvidia\.com/gpu}'))" \
    || warn "GPU time-slicing not enabled (optional)"
else
  GPU_MACHINESET="${GPU_MACHINESET:-gpu-workers}"
  oc get clusterautoscaler default >/dev/null && ok "ClusterAutoscaler present" || die "no ClusterAutoscaler"
  oc get machineautoscaler "$GPU_MACHINESET" -n openshift-machine-api >/dev/null && ok "MachineAutoscaler present" || die "no MachineAutoscaler"
  oc get deploy cluster-autoscaler-default -n openshift-machine-api >/dev/null && ok "autoscaler pod deployed" || die "autoscaler not running"
fi
f="$(ls -t "$HERE"/results/burst-*.csv 2>/dev/null | head -1)"
if [[ -n "$f" ]]; then
  ok "burst results: $f"
  column -s, -t < "$f" | sed 's/^/    /' | head -20
else
  warn "run scripts/burst_test.py to complete the checkpoint"
fi
