#!/usr/bin/env bash
# Grafana (community operator, namespaced to ai-platform) with a Thanos datasource, shared by UC12/UC13.
# Skip this if Day 1 UC1 already installed Grafana (HAS_GRAFANA=true).
#   ./install.sh          prepare + print steps      ./install.sh --auto   run them
source "$(cd "$(dirname "$0")/../../.." && pwd)/common/lib.sh"
G="$(cd "$(dirname "$0")" && pwd)"
source "$G/../lib/steps.sh"
lab_mode "$@"
require_login
cd "$REPO_ROOT"
ensure_ns "$NS_PLATFORM"
unset token     # 02-grafana.yaml keeps a literal ${token} for Grafana's own templating
R="$(rel "$(render_dir "$G" "$G/rendered")")"

step "Subscribe to the Grafana operator (community-operators, channel v5)" \
  "OLM installs the operator into $NS_PLATFORM only (OperatorGroup targets this namespace). Watch the CSV reach Succeeded." \
  oc apply -f "$R/01-operator.yaml"
watch_step "Wait for the operator" "Ctrl-C once PHASE is Succeeded (1-3 min)." \
  "oc get csv -n $NS_PLATFORM -w | grep grafana-operator" \
  "oc get csv -n $NS_PLATFORM --no-headers -o custom-columns=N:.metadata.name,P:.status.phase | grep '^grafana-operator' | grep -q Succeeded" 600
step "Create Grafana + the Thanos datasource" \
  "A ServiceAccount with cluster-monitoring-view gives Grafana read access to Thanos Querier (platform + user-workload metrics)." \
  oc apply -f "$R/02-grafana.yaml"
step_sh "Open Grafana" "Login admin / the password in 02-grafana.yaml; Dashboards appear as UC12/UC13 create them." \
  "echo https://\$(oc get route -n $NS_PLATFORM grafana-ai-route -o jsonpath='{.spec.host}')"
