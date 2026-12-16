# Day 1 - Platform architecture, add-ons and multi-tenancy

OpenShift AI 3.5.6 and its DataScienceCluster are already installed on the lab cluster (SNO, AWS
g6.12xlarge, 4x NVIDIA L4). Day 1 adds what the later labs need and covers capacity and backup.

| UC | Dir | What you build | GPU |
|----|-----|----------------|-----|
| 1 | [uc01-helm-gitops](uc01-helm-gitops/) | Helm chart (Argo CD or direct) installing the add-on operators: Connectivity Link, Kueue, Tempo, OpenTelemetry, COO, Security Profiles; plus an opt-in DSC patch enabling AI gateway/MaaS, Batch Gateway, Kueue integration, LMEval online, MCP lifecycle | 0 |
| 2 | [uc02-gpu-autoscaler](uc02-gpu-autoscaler/) | SNO: why the Cluster Autoscaler has nothing to scale, optional GPU time-slicing, burst test showing fixed-capacity queueing. Multi-node: GPU MachineSet + autoscaler | all free, briefly |
| 3 | [uc03-vm-backup](uc03-vm-backup/) | OADP self-service (non-admin) backup and restore of an AI workload namespace (VM on clusters with OpenShift Virtualization) - needs an S3 bucket | 0 |

Every `run.sh` prepares config and prints the steps for you to run (`--auto` runs them).
Run order: **UC1 first** (UC4/UC5/UC8/UC13/UC25/UC36 depend on its operators), then re-run
`common/detect-cluster.sh`. UC2 and UC3 are independent and optional on the sandbox.

## Tenancy notes (concept walkthrough)
The lab namespaces in `common/env.sh` (`ai-models`, `ai-data`, `ai-agents`, ...) model a single-tenant
platform team. For multi-tenant hosting, repeat them per tenant and isolate with: namespace RBAC,
NetworkPolicy, ResourceQuota/Kueue ClusterQueues per tenant (Day 3), per-tenant API keys and token
quotas at the AI Gateway (Day 2 UC5), and self-service operations such as UC3's non-admin backup. Geography
(which cluster/region) does not give you any of these by itself.

## Checkpoint
- [ ] Platform add-ons are installed via Helm + GitOps (`uc01-helm-gitops/verify.sh`)
- [ ] GPU capacity behaviour under burst is understood: SNO queueing (+ optional time-slicing), or autoscaler scale-up/down on multi-node (`uc02-gpu-autoscaler/results/`)
- [ ] You can articulate the difference between single-tenant vs. multi-tenant AI hosting
- [ ] Self-service backup is configured for Day 2 resilience (`uc03-vm-backup/restore-test.sh`)
