#!/usr/bin/env bash
# UC2: GPU capacity under burst load.
#  multi-node: Cluster Autoscaler + MachineAutoscaler on a GPU MachineSet (the plan's lab).
#  SNO (this lab cluster): the control plane is a single node and the only GPUs are the 4 L4s
#    on it, so there is nothing for the autoscaler to grow. Instead you (optionally) enable GPU
#    time-slicing so small models can share an L4, and the burst test shows what fixed capacity
#    does under load: overflow replicas sit Pending with "Insufficient nvidia.com/gpu".
#    SCALE_OUT=1 forces the autoscaler path on SNO (adds billed GPU worker nodes; check quota).
#   ./run.sh [--auto]
source "$(cd "$(dirname "$0")/../../.." && pwd)/common/lib.sh"
HERE="$(cd "$(dirname "$0")" && pwd)"
lab_mode "$@"
require_login
require_cmd jq

export VLLM_IMAGE="$(oc get template vllm-cuda-runtime-template -n redhat-ods-applications \
  -o jsonpath='{.objects[0].spec.containers[0].image}' 2>/dev/null || echo "$VLLM_IMAGE")"
export GPU_TIMESLICE_REPLICAS="${GPU_TIMESLICE_REPLICAS:-2}"
export BURST_GPU_UTIL="${BURST_GPU_UTIL:-0.40}"   # 2B model; leaves room for a time-sliced neighbour
export GPU_MACHINESET="${GPU_MACHINESET:-gpu-workers}"
export GPU_INSTANCE_TYPE="${GPU_INSTANCE_TYPE:-g6.xlarge}"        # 1x L4, same family as the SNO node
export GPU_ACCELERATOR_LABEL="${GPU_ACCELERATOR_LABEL:-nvidia-l4}"
export GPU_MIN_REPLICAS="${GPU_MIN_REPLICAS:-0}" GPU_MAX_REPLICAS="${GPU_MAX_REPLICAS:-2}"
export GPU_MAX="${GPU_MAX:-$(( GPU_COUNT + GPU_MAX_REPLICAS ))}" MAX_NODES_TOTAL="${MAX_NODES_TOTAL:-6}"

ensure_ns "$NS_MODELS"
R="$(rel "$(render_dir "$HERE/manifests")")"
FREE="$(gpus_free)"
BURST=$(( FREE + 1 ))            # one more replica than there are free GPUs -> one Pending
log "GPUs: ${GPU_COUNT}x ${GPU_PRODUCT}, ${FREE} free. Burst size: ${BURST} replicas."

if is_sno && [[ "${SCALE_OUT:-0}" != 1 ]]; then
  log "single-node cluster: the Cluster Autoscaler has no GPU node group to grow (see README)."
  step_sh "See why autoscaling does not apply here" \
    "The only Machine is the control-plane/worker node; the worker MachineSets are CPU-only (m6a.4xlarge) at 0 replicas. GPUs come from the single g6.12xlarge node." \
    "oc get machines,machinesets -n openshift-machine-api"
  step "Optional: enable GPU time-slicing (x${GPU_TIMESLICE_REPLICAS})" \
    "Creates the device-plugin sharing config. Each L4 will be advertised as ${GPU_TIMESLICE_REPLICAS} nvidia.com/gpu. Memory is shared, so only small models (embeddings, 2-3B) should co-locate. Skip this step to keep 1 model per GPU." \
    oc apply -f "$R/04-time-slicing.yaml"
  step_sh "Optional: point the GPU operator at it" \
    "The device plugin restarts; running pods are not evicted. Afterwards allocatable nvidia.com/gpu goes from ${GPU_COUNT} to $(( GPU_COUNT * GPU_TIMESLICE_REPLICAS ))." \
    "oc patch clusterpolicy gpu-cluster-policy --type merge -p \"\$(cat $(rel "$HERE/manifests/clusterpolicy-time-slicing.json"))\""
  step_sh "Optional: watch the advertised GPUs change" \
    "Wait for the device-plugin pods to restart, then re-run detect-cluster so GPU_COUNT matches." \
    "oc get pods -n nvidia-gpu-operator -l app=nvidia-device-plugin-daemonset -w & sleep 60; kill %1; oc get node -o jsonpath='{.items[0].status.allocatable.nvidia\\.com/gpu}{\"\\n\"}'; common/detect-cluster.sh | grep GPU_COUNT"
else
  step_sh "Render a GPU MachineSet (${GPU_INSTANCE_TYPE}) from a worker MachineSet" \
    "Prints a cloned MachineSet with replicas=0, the cluster-api/accelerator=${GPU_ACCELERATOR_LABEL} label and a GPU taint. Review it, then apply." \
    "$(rel "$HERE/scripts/create-gpu-machineset.sh") | tee $R/gpu-machineset.json | oc apply -f -"
  step "Create the ClusterAutoscaler" \
    "Cluster-wide limits: max ${GPU_MAX} GPUs of type ${GPU_ACCELERATOR_LABEL}, scale-down after 5 min idle." \
    oc apply -f "$R/01-clusterautoscaler.yaml"
  step "Create the MachineAutoscaler for the GPU MachineSet" \
    "Lets the autoscaler grow ${GPU_MACHINESET} between ${GPU_MIN_REPLICAS} and ${GPU_MAX_REPLICAS} nodes." \
    oc apply -f "$R/02-machineautoscaler.yaml"
fi

step "Deploy the burst workload (0 replicas)" \
  "A small vLLM server (${SMALL_MODEL_HF_ID}); each replica asks for one nvidia.com/gpu." \
  oc apply -f "$R/03-gpu-burst.yaml"
step_sh "Run the burst test" \
  "Scales to ${BURST} replicas, records nodes/pods every 20 s, sends 200 requests through a port-forward, then scales to 0. $(is_sno && echo 'Expect the extra replica to stay Pending with Insufficient nvidia.com/gpu (fewer if you enabled time-slicing).' || echo 'Expect a new GPU Machine to provision (5-10 min), then scale-down ~10 min after the burst.')" \
  "source .venv/bin/activate 2>/dev/null || true; CLUSTER_PROFILE=$CLUSTER_PROFILE GPU_MACHINESET=$GPU_MACHINESET python3 $(rel "$HERE/scripts/burst_test.py") --replicas $BURST"
step_sh "Watch from another terminal while it runs" \
  "Pending pods and their scheduling events$(is_sno || echo ', plus new Machines and autoscaler decisions')." \
  "oc get pods -n $NS_MODELS -l app=gpu-burst -w$(is_sno || echo "  # and: oc get machines -n openshift-machine-api -w ; oc logs -f -n openshift-machine-api deploy/cluster-autoscaler-default")"
step "Verify" "" "$(rel "$HERE/verify.sh")"
