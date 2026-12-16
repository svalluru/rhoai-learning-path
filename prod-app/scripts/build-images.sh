#!/usr/bin/env bash
# Build the app (and stub LLM) images in-cluster with binary Docker-strategy builds.
# Quick path for labs; production builds go through prod-app/pipeline (Tekton).
source "$(cd "$(dirname "$0")/../.." && pwd)/common/lib.sh"
require_login
ensure_ns "$NS_PROD"

ctx="$(mktemp -d)"; trap 'rm -rf "$ctx"' EXIT
mkdir -p "$ctx/prod-app" "$ctx/data"
cp -R "$REPO_ROOT/prod-app/app" "$REPO_ROOT/prod-app/stub_llm" "$REPO_ROOT/prod-app/requirements.txt" \
      "$REPO_ROOT/prod-app/Containerfile" "$ctx/prod-app/"
cp -R "$REPO_ROOT/data/policies" "$ctx/data/"
find "$ctx" -name __pycache__ -prune -exec rm -rf {} +

build() {  # build <name> <dockerfile path in context>
  local name="$1" df="$2"
  if ! oc get bc "$name" -n "$NS_PROD" >/dev/null 2>&1; then
    oc new-build --binary --strategy=docker --name="$name" -n "$NS_PROD" >/dev/null
  fi
  oc patch bc "$name" -n "$NS_PROD" --type merge \
    -p "{\"spec\":{\"strategy\":{\"dockerStrategy\":{\"dockerfilePath\":\"$df\"}}}}" >/dev/null
  log "building $name"
  oc start-build "$name" -n "$NS_PROD" --from-dir="$ctx" --follow --wait
}

build policy-assistant prod-app/Containerfile
oc tag "$NS_PROD/policy-assistant:latest" "$NS_PROD/policy-assistant:1.0.0" >/dev/null
[[ "${1:-}" == "--with-stub" ]] && build stub-llm prod-app/stub_llm/Containerfile
ok "images in image-registry.openshift-image-registry.svc:5000/$NS_PROD"
