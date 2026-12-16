# UC3: Self-service backup on OpenShift (OADP non-admin backups)

**Goal:** before deploying models, set up backups that **tenants run themselves**. A
namespace admin creates `NonAdminBackup` / `NonAdminRestore` objects in their own namespace
and never touches `openshift-adp`.

## Which workload is backed up

| Cluster | Workload |
|---|---|
| **Lab SNO (no OpenShift Virtualization)** | An AI workload in `ai-tenant-a`. The node is an AWS g6.12xlarge, which isn't metal, so KubeVirt can't run VMs there. The workload is: a `model-store` PVC seeded with an adapter config and a timestamped marker; InferenceService `acme-model`, stopped with `serving.kserve.io/stop: "true"` so it uses no GPU; and a small Deployment that reads the store. |
| Clusters with OpenShift Virtualization | The plan's lab: a Fedora VM in `vm-tenant-a` (`WORKLOAD=vm`) |

The choice is automatic: `HAS_KUBEVIRT` from `common/detect-cluster.sh` picks the VM path.

## Prerequisites

- An S3 bucket and AWS credentials (INI file, `[default]` profile) for the BackupStorageLocation:
  `aws s3 mb s3://<bucket> --region eu-central-1`
- `BACKUP_BUCKET=<bucket>` (required); optionally `BACKUP_REGION` (defaults to the cluster's
  region, eu-central-1) and `BACKUP_CREDENTIALS_FILE` (defaults to `~/.aws/credentials`)
- OADP: the run script installs it if `HAS_OADP=false`. You can also enable `oadp` in UC1's chart.
- GPU: none

## Walkthrough

`BACKUP_BUCKET=<bucket> ./run.sh` creates the tenant namespace and renders `manifests/` into
`rendered/{admin,tenant,workload}`. It then prints these steps. `--auto` runs them all.

| # | Command | What to look for |
|---|---|---|
| 1 | `oc apply -f .../rendered/admin/01-operators.yaml` | `oadp-operator.v1.5.x` Succeeded in `openshift-adp` (channel `stable`, OwnNamespace; checked against the packagemanifest) |
| 2 | `oc create secret generic cloud-credentials -n openshift-adp --from-file=cloud=...` | |
| 3 | `oc apply -f .../rendered/admin/02-dpa.yaml` | Velero and node-agent pods start; `nonAdmin.enable: true` starts the non-admin controller |
| 4 | `oc get backupstoragelocation -n openshift-adp -w` | `default` becomes `Available` |
| 5 | `oc apply -f .../rendered/admin/03-schedule.yaml` | Admin's nightly Schedule for the tenant namespace |
| 6 | `oc apply -f .../rendered/tenant/01-rbac.yaml` | `tenant-a` is admin of the namespace and can manage NonAdminBackup/NonAdminRestore |
| 7 | `oc process vllm-cuda-runtime-template -n redhat-ods-applications \| oc apply -n ai-tenant-a -f -` | ServingRuntime `vllm-cuda-runtime` |
| 8 | `oc apply -f .../rendered/workload/02-ai-workload.yaml` | PVC Bound; seed Job Complete; InferenceService shows as stopped in the dashboard |
| 9 | `oc logs job/seed-model-store -n ai-tenant-a` | Note the marker timestamp |
| 10 | `oc apply -f .../rendered/tenant/03-nonadminbackup.yaml` | `NonAdminBackup ai-workload-manual` is created in the tenant namespace |
| 11 | `oc get nonadminbackup ai-workload-manual -n ai-tenant-a -o jsonpath=... -w` | Velero phase goes `InProgress` -> `Completed` |
| 12 | `oc apply -f .../rendered/tenant/04-backup-cronjob.yaml` | Tenant-owned 6-hourly schedule (a CronJob that creates NonAdminBackups) |
| 13 | `labs/day01-platform/uc03-vm-backup/restore-test.sh` | Deletes the PVC, Deployment and InferenceService, then restores from the backup. `data restored intact` means the marker matches; the InferenceService comes back still stopped. |

All tenant and workload manifests passed `oc apply --dry-run=server` on the lab cluster.
The OADP CRs (DPA, NonAdmin*, Schedule) are validated only once the OADP operator is installed.

## Checkpoint

- [ ] Backup is configured for Day 2 resilience: a tenant backed up and restored their own
  AI workload (or VM) without admin access to `openshift-adp`
