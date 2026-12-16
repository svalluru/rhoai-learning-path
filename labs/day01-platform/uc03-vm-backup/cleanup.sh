#!/usr/bin/env bash
source "$(cd "$(dirname "$0")/../../.." && pwd)/common/lib.sh"
require_login
WORKLOAD="${WORKLOAD:-$([[ "${HAS_KUBEVIRT:-false}" == true ]] && echo vm || echo ai)}"
TENANT_NS="${TENANT_NS:-${VM_TENANT_NS:-$([[ $WORKLOAD == vm ]] && echo vm-tenant-a || echo ai-tenant-a)}}"
oc delete project "$TENANT_NS" --ignore-not-found
oc delete schedule tenants-nightly -n openshift-adp --ignore-not-found
warn "OADP operator and DPA left installed"
