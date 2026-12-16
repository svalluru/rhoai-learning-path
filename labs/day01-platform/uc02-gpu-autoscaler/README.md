# UC2: GPU capacity under burst load (Cluster Autoscaler / SNO time-slicing)

**Goal:** see what happens to GPU inference workloads when demand exceeds capacity, and how
the platform responds.

## Which path runs on this cluster

| Cluster | Path |
|---|---|
| **SNO (the lab cluster)** | The Cluster Autoscaler doesn't apply. The only Machine is the single control-plane/worker node, a g6.12xlarge with 4x L4. The three worker MachineSets are CPU-only (m6a.4xlarge, 0 replicas). You can optionally enable **GPU time-slicing** so small models share an L4. The burst test runs in **queue mode**: overflow replicas stay `Pending` with `Insufficient nvidia.com/gpu` until a GPU frees up. |
| Multi-node, or `SCALE_OUT=1` on SNO | The plan's lab. Clone a GPU MachineSet (default `g6.xlarge`, 1x L4), add a ClusterAutoscaler and a MachineAutoscaler, and watch a new GPU node join during the burst, then scale back in. On the sandbox this adds **billed GPU nodes** and can hit the AWS quota. |

**GPU budget:** the burst uses all free GPUs plus one (it sizes itself from `gpus_free`).
It frees them again at the end; `cleanup.sh` removes the Deployment.

## Walkthrough (SNO)

`./run.sh` creates the namespace and renders `manifests/` into `rendered/`, using the vLLM
image from the cluster's `vllm-cuda-runtime-template`. It then prints these steps.
`./run.sh --auto` runs them all.

| # | Command | What to look for |
|---|---|---|
| 1 | `oc get machines,machinesets -n openshift-machine-api` | One Machine (the SNO node); CPU-only MachineSets at 0, so there's no GPU node group to autoscale |
| 2 | *(optional)* `oc apply -f labs/day01-platform/uc02-gpu-autoscaler/rendered/04-time-slicing.yaml` | ConfigMap `time-slicing-config` in `nvidia-gpu-operator` |
| 3 | *(optional)* `oc patch clusterpolicy gpu-cluster-policy --type merge -p "$(cat .../clusterpolicy-time-slicing.json)"` | Device-plugin pods restart; allocatable `nvidia.com/gpu` goes 4 -> 8. Re-run `common/detect-cluster.sh` and `./run.sh` so the burst is sized for the new capacity. |
| 4 | *(optional)* watch the device plugin and the new allocatable count | |
| 5 | `oc apply -f .../rendered/03-gpu-burst.yaml` | `gpu-burst` Deployment at 0 replicas |
| 6 | `python3 labs/day01-platform/uc02-gpu-autoscaler/scripts/burst_test.py --replicas <free+1>` | Ready replicas serve 200 requests through a port-forward. The overflow replica stays Pending, and the script prints the `FailedScheduling` reason. Results go to `results/burst-*.csv`. |
| 7 | `oc get pods -n ai-models -l app=gpu-burst -w` (second terminal) | Pods: Pending -> ContainerCreating -> Running (model download ~2-4 min) |
| 8 | `verify.sh` | Time-slicing state and a summary of the burst CSV |

Both time-slicing objects passed `--dry-run=server` against this cluster's ClusterPolicy
(`spec.devicePlugin.config.{name,default}`).

**Time-slicing caveat:** compute is shared round-robin and memory is **not** isolated. Two
8B models can't share a 24 GB L4. Use it for the embedding model, 2-3B models, and the
burst test (each replica uses `--gpu-memory-utilization 0.40`).

## Multi-node / scale-out path

Run `SCALE_OUT=1 ./run.sh` (implied on multi-node clusters). It replaces steps 1-4 with:
1. `scripts/create-gpu-machineset.sh | oc apply -f -`. The script only prints the cloned
   MachineSet, so you can review it first.
2. `oc apply -f rendered/01-clusterautoscaler.yaml`
3. `oc apply -f rendered/02-machineautoscaler.yaml`

Then run the burst test in `autoscale` mode. Watch
`oc get machines -n openshift-machine-api -w` and the `cluster-autoscaler-default` logs.

## Checkpoint

- [ ] SNO: you can explain why the autoscaler has nothing to scale, and you saw fixed-capacity
  queueing (Pending pods) in the burst test. Multi-node: GPU nodes scaled up and back down.
- [ ] Optional: time-slicing doubled the schedulable GPUs for small models
