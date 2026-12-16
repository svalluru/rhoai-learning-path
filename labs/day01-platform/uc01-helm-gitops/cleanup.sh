#!/usr/bin/env bash
# Removes the Argo CD Application only. Operators stay installed (prune is disabled) because
# later labs depend on them. To revert the DSC opt-ins set those components back to Removed.
source "$(cd "$(dirname "$0")/../../.." && pwd)/common/lib.sh"
require_login
oc patch application rhoai-addons -n openshift-gitops --type=json \
  -p='[{"op":"remove","path":"/metadata/finalizers"}]' 2>/dev/null || true
oc delete application rhoai-addons -n openshift-gitops --ignore-not-found
