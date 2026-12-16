#!/usr/bin/env bash
source "$(cd "$(dirname "$0")/../../.." && pwd)/common/lib.sh"
require_login
fail=0
check() { if eval "$2" >/dev/null 2>&1; then ok "$1"; else warn "$1"; fail=1; fi; }
csv_ok() { oc get csv -n "$1" -o json | jq -e --arg n "$2" '[.items[]|select(.metadata.name|startswith($n))|.status.phase]|index("Succeeded")' >/dev/null; }

check "OpenShift AI DSC Ready (pre-existing)" "[[ \$(oc get datasciencecluster default-dsc -o jsonpath='{.status.conditions[?(@.type==\"Ready\")].status}') == True ]]"
check "Connectivity Link (rhcl-operator)"   "csv_ok openshift-operators rhcl-operator"
check "Kuadrant ready"                      "oc wait kuadrant/kuadrant -n kuadrant-system --for=condition=Ready --timeout=5s"
check "Red Hat build of Kueue"              "csv_ok openshift-kueue-operator kueue-operator"
check "Tempo operator"                      "csv_ok openshift-tempo-operator tempo-operator"
check "OpenTelemetry operator"              "csv_ok openshift-opentelemetry-operator opentelemetry-operator"
check "Cluster Observability Operator"      "csv_ok openshift-cluster-observability-operator cluster-observability-operator"
check "Security Profiles Operator"          "csv_ok openshift-security-profiles security-profiles-operator"
check "DSC aigateway Managed"               "[[ \$(oc get datasciencecluster default-dsc -o jsonpath='{.spec.components.aigateway.managementState}') == Managed ]]"
check "DSC kueue Unmanaged"                 "[[ \$(oc get datasciencecluster default-dsc -o jsonpath='{.spec.components.kueue.managementState}') == Unmanaged ]]"
if oc get application rhoai-addons -n openshift-gitops >/dev/null 2>&1; then
  check "Argo CD app Synced/Healthy" "[[ \$(oc get application rhoai-addons -n openshift-gitops -o jsonpath='{.status.sync.status}/{.status.health.status}') == Synced/Healthy ]]"
fi
oc get datasciencecluster default-dsc -o jsonpath='{range .status.conditions[*]}{.type}={.status}{"\n"}{end}' 2>/dev/null | sed 's/^/    /'
exit $fail
