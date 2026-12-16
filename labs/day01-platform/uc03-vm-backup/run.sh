#!/usr/bin/env bash
# UC3: self-service backup with OADP non-admin backups (NonAdminBackup / NonAdminRestore).
#  - With OpenShift Virtualization: back up a VM (the plan's lab).
#  - Without it (the lab SNO is an AWS g6.12xlarge, not metal, so KubeVirt cannot run VMs):
#    back up an AI workload namespace instead - model-store PVC, a (stopped) InferenceService
#    definition and a small Deployment. Same OADP self-service mechanics.
# Needs an S3 bucket + AWS credentials for the BackupStorageLocation:
#   BACKUP_BUCKET=<bucket> BACKUP_REGION=eu-central-1 [BACKUP_CREDENTIALS_FILE=~/.aws/credentials] ./run.sh [--auto]
source "$(cd "$(dirname "$0")/../../.." && pwd)/common/lib.sh"
HERE="$(cd "$(dirname "$0")" && pwd)"
lab_mode "$@"
require_login

export WORKLOAD="${WORKLOAD:-$([[ "${HAS_KUBEVIRT:-false}" == true ]] && echo vm || echo ai)}"
export TENANT_NS="${TENANT_NS:-${VM_TENANT_NS:-$([[ $WORKLOAD == vm ]] && echo vm-tenant-a || echo ai-tenant-a)}}"
export TENANT_USER="${TENANT_USER:-${VM_TENANT_USER:-tenant-a}}"
export WORKLOAD_APP="$([[ $WORKLOAD == vm ]] && echo app-vm || echo ai-workload)"
export OADP_PLUGINS="$([[ $WORKLOAD == vm ]] && echo 'openshift, aws, kubevirt, csi' || echo 'openshift, aws, csi')"
export BACKUP_REGION="${BACKUP_REGION:-$(oc get infrastructure cluster -o jsonpath='{.status.platformStatus.aws.region}' 2>/dev/null || echo us-east-1)}"
export BACKUP_S3_URL="${BACKUP_S3_URL:-https://s3.${BACKUP_REGION}.amazonaws.com}"
export BACKUP_BUCKET="${BACKUP_BUCKET:-}"
BACKUP_CREDENTIALS_FILE="${BACKUP_CREDENTIALS_FILE:-$HOME/.aws/credentials}"
[[ $WORKLOAD == vm && "${HAS_KUBEVIRT:-false}" != true ]] && die "WORKLOAD=vm needs OpenShift Virtualization (HAS_KUBEVIRT=false)"
log "workload: $WORKLOAD  tenant namespace: $TENANT_NS  bucket: ${BACKUP_BUCKET:-<unset>} ($BACKUP_REGION)"
[[ -n "$BACKUP_BUCKET" ]] || warn "BACKUP_BUCKET is not set: steps 2-3 need it (create a bucket first: aws s3 mb s3://<name> --region $BACKUP_REGION)"
[[ -f "$BACKUP_CREDENTIALS_FILE" ]] || warn "no AWS credentials file at $BACKUP_CREDENTIALS_FILE (INI format with [default])"

# Plumbing: tenant namespace + render
ensure_ns "$TENANT_NS"
RA="$(rel "$(render_dir "$HERE/manifests/admin" "$HERE/rendered/admin")")"
RT="$(rel "$(render_dir "$HERE/manifests/tenant" "$HERE/rendered/tenant")")"
RW="$(rel "$(render_dir "$HERE/manifests/workload-$WORKLOAD" "$HERE/rendered/workload")")"

echo; log "--- platform admin part ---"
if [[ "${HAS_OADP:-false}" != true ]]; then
  step "Install the OADP operator" \
    "OADP 1.5 (Velero) with the non-admin controller. Wait until 'oc get csv -n openshift-adp' shows Succeeded." \
    oc apply -f "$RA/01-operators.yaml"
fi
step_sh "Give Velero the S3 credentials" \
  "Secret cloud-credentials in openshift-adp, from your AWS credentials file." \
  "oc create secret generic cloud-credentials -n openshift-adp --from-file=cloud=$BACKUP_CREDENTIALS_FILE --dry-run=client -o yaml | oc apply --server-side --force-conflicts --field-manager=lab-secrets -f -"
step "Create the DataProtectionApplication" \
  "Velero + node agent (kopia) + plugins [$OADP_PLUGINS], and nonAdmin.enable=true - the switch that lets namespace admins create their own backups." \
  oc apply -f "$RA/02-dpa.yaml"
step_sh "Wait for the backup location" \
  "The BackupStorageLocation turns Available once Velero can write to s3://${BACKUP_BUCKET:-<bucket>}." \
  "oc get backupstoragelocation -n openshift-adp -w"
step "Admin safety net: nightly backup of the tenant namespace" "" oc apply -f "$RA/03-schedule.yaml"

echo; log "--- tenant part (namespace admin, no access to openshift-adp) ---"
step "Tenant RBAC" \
  "User '$TENANT_USER' becomes admin of $TENANT_NS and may create NonAdminBackup/NonAdminRestore; ServiceAccount backup-scheduler is for the tenant's own schedule." \
  oc apply -f "$RT/01-rbac.yaml"
if [[ $WORKLOAD == ai ]]; then
  step_sh "Install the vLLM ServingRuntime in the tenant namespace" \
    "Rendered from the cluster's vllm-cuda-runtime-template so the InferenceService definition is valid." \
    "oc process vllm-cuda-runtime-template -n redhat-ods-applications | oc apply -n $TENANT_NS -f -"
  step "Deploy the AI workload" \
    "model-store PVC seeded with a timestamped marker, a browser Deployment, and InferenceService acme-model kept stopped (no GPU)." \
    oc apply -f "$RW/02-ai-workload.yaml"
  step_sh "Check the data you will protect" \
    "Note the timestamp in marker.txt - the restore test compares against it." \
    "oc wait job/seed-model-store -n $TENANT_NS --for=condition=complete --timeout=300s && oc logs job/seed-model-store -n $TENANT_NS | head -5; oc get pvc,isvc,deploy -n $TENANT_NS"
else
  step "Deploy the VM" "Fedora VM whose cloud-init writes /var/lib/lab/marker.txt." oc apply -f "$RW/02-vm.yaml"
  step_sh "Wait for the VM" "" "oc wait vm/app-vm -n $TENANT_NS --for=condition=Ready --timeout=900s"
fi
step "Tenant takes a backup (self-service)" \
  "NonAdminBackup in the tenant namespace; the OADP controller turns it into a Velero Backup in openshift-adp the tenant never sees. PVC data moves to S3 (snapshotMoveData)." \
  oc apply -f "$RT/03-nonadminbackup.yaml"
step_sh "Watch it complete" \
  "status.veleroBackup.status.phase goes InProgress -> Completed (a few minutes)." \
  "oc get nonadminbackup ${WORKLOAD_APP}-manual -n $TENANT_NS -o jsonpath='{.status.phase} {.status.veleroBackup.status.phase}{\"\\n\"}' -w"
step "Tenant-owned schedule (CronJob creating NonAdminBackups every 6 h)" "" oc apply -f "$RT/04-backup-cronjob.yaml"
step "Prove restore" "Deletes the workload and restores it from the tenant's backup (asks first)." "$(rel "$HERE/restore-test.sh")"
