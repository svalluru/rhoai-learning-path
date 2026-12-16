#!/usr/bin/env bash
# Deletes the tenant workload and restores it from the tenant's NonAdminBackup.
source "$(cd "$(dirname "$0")/../../.." && pwd)/common/lib.sh"
HERE="$(cd "$(dirname "$0")" && pwd)"
require_login
export WORKLOAD="${WORKLOAD:-$([[ "${HAS_KUBEVIRT:-false}" == true ]] && echo vm || echo ai)}"
export TENANT_NS="${TENANT_NS:-${VM_TENANT_NS:-$([[ $WORKLOAD == vm ]] && echo vm-tenant-a || echo ai-tenant-a)}}"
export WORKLOAD_APP="$([[ $WORKLOAD == vm ]] && echo app-vm || echo ai-workload)"
read -r -p "Delete the $WORKLOAD workload in $TENANT_NS and restore it from backup? [y/N] " ans
[[ "$ans" == "y" ]] || exit 0
if [[ $WORKLOAD == vm ]]; then
  oc delete vm app-vm -n "$TENANT_NS" --wait=true
  oc delete dv app-vm-root -n "$TENANT_NS" --ignore-not-found
else
  before="$(oc exec -n "$TENANT_NS" deploy/model-store-browser -- cat /models/marker.txt 2>/dev/null || true)"
  log "marker before: ${before:-<unknown>}"
  oc delete deploy,job,isvc -n "$TENANT_NS" -l app="$WORKLOAD_APP" --wait=true
  oc delete pvc model-store -n "$TENANT_NS" --wait=true
fi
oc delete nonadminrestore "${WORKLOAD_APP}-restore" -n "$TENANT_NS" --ignore-not-found
apply_tpl "$HERE/manifests/tenant/05-nonadminrestore.yaml"
wait_for "NonAdminRestore completed" 1800 bash -c \
  "oc get nonadminrestore ${WORKLOAD_APP}-restore -n $TENANT_NS -o jsonpath='{.status.veleroRestore.status.phase}' | grep -q Completed"
if [[ $WORKLOAD == vm ]]; then
  wait_for "restored VM Ready" 900 bash -c "[[ \$(oc get vm app-vm -n $TENANT_NS -o jsonpath='{.status.ready}') == true ]]"
  ok "VM restored. Check: virtctl ssh fedora@vm/app-vm -n $TENANT_NS -c 'cat /var/lib/lab/marker.txt'"
else
  wait_for "browser pod Ready" 300 oc rollout status deploy/model-store-browser -n "$TENANT_NS" --timeout=10s
  after="$(oc exec -n "$TENANT_NS" deploy/model-store-browser -- cat /models/marker.txt)"
  log "marker after:  $after"
  [[ -z "$before" || "$before" == "$after" ]] && ok "data restored intact" || die "marker changed: $before -> $after"
  oc get isvc acme-model -n "$TENANT_NS" -o jsonpath='{.metadata.annotations.serving\.kserve\.io/stop}{"\n"}' | grep -q true \
    && ok "InferenceService definition restored (still stopped)"
fi
