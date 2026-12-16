#!/usr/bin/env bash
# Wait until every enabled add-on operator's CSV is Succeeded (reads chart/values.yaml via helm).
set -euo pipefail
HERE="$(cd "$(dirname "$0")/.." && pwd)"
TIMEOUT="${TIMEOUT:-1200}"
pairs="$(helm template rhoai-addons "$HERE/chart" --show-only templates/operators.yaml \
  | awk '/^kind: Subscription/{s=1} s&&/^  name:/{n=$2} s&&/^  namespace:/{print n" "$2; s=0}')"
start=$SECONDS
while read -r sub ns; do
  printf '%-34s %-42s ' "$sub" "$ns"
  until phase="$(oc get subscription "$sub" -n "$ns" -o jsonpath='{.status.installedCSV}' 2>/dev/null)" && [[ -n "$phase" ]] \
        && [[ "$(oc get csv "$phase" -n "$ns" -o jsonpath='{.status.phase}' 2>/dev/null)" == Succeeded ]]; do
    (( SECONDS - start > TIMEOUT )) && { echo "TIMEOUT"; exit 1; }
    printf '.'; sleep 10
  done
  echo " Succeeded ($phase)"
done <<<"$pairs"
