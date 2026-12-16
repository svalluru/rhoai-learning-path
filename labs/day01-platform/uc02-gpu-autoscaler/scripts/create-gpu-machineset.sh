#!/usr/bin/env bash
# Print a GPU MachineSet cloned from an existing worker MachineSet (AWS/Azure/GCP IPI clusters).
# Prints YAML/JSON only; apply it yourself:  scripts/create-gpu-machineset.sh | oc apply -f -
# Usage: scripts/create-gpu-machineset.sh [source-machineset] [instance-type]
source "$(cd "$(dirname "$0")/../../../.." && pwd)/common/lib.sh"
require_login; require_cmd jq
SRC="${1:-$(oc get machineset -n openshift-machine-api -o name | grep -v gpu | head -1 | cut -d/ -f2)}"
TYPE="${2:-${GPU_INSTANCE_TYPE}}"
DST="${GPU_MACHINESET}"
[[ -n "$SRC" ]] || die "no source MachineSet found"
oc get machineset "$DST" -n openshift-machine-api >/dev/null 2>&1 && { ok "MachineSet $DST already exists" >&2; exit 0; }
PLATFORM="$(oc get infrastructure cluster -o jsonpath='{.status.platformStatus.type}')"
log "Cloning $SRC -> $DST ($PLATFORM, $TYPE)" >&2
oc get machineset "$SRC" -n openshift-machine-api -o json | jq \
  --arg name "$DST" --arg type "$TYPE" --arg acc "$GPU_ACCELERATOR_LABEL" --arg platform "$PLATFORM" '
  del(.metadata.uid, .metadata.resourceVersion, .metadata.creationTimestamp, .metadata.generation, .metadata.annotations, .status)
  | .metadata.name = $name
  | .spec.replicas = 0
  | .spec.selector.matchLabels["machine.openshift.io/cluster-api-machineset"] = $name
  | .spec.template.metadata.labels["machine.openshift.io/cluster-api-machineset"] = $name
  | .metadata.labels["cluster-api/accelerator"] = $acc
  | .spec.template.spec.metadata.labels["cluster-api/accelerator"] = $acc
  | .spec.template.spec.metadata.labels["node-role.kubernetes.io/gpu"] = ""
  | .spec.template.spec.taints = [{"key":"nvidia.com/gpu","value":"true","effect":"NoSchedule"}]
  | if $platform == "AWS" then .spec.template.spec.providerSpec.value.instanceType = $type
    | .spec.template.spec.providerSpec.value.blockDevices[0].ebs.volumeSize = 200
    elif $platform == "Azure" then .spec.template.spec.providerSpec.value.vmSize = $type
    elif $platform == "GCP" then .spec.template.spec.providerSpec.value.machineType = $type
    else . end'
