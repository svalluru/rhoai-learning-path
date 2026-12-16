#!/usr/bin/env bash
# UC1: install the add-on operators the later labs need, declaratively (Helm chart synced by
# Argo CD), then opt in to the extra DataScienceCluster components.
# OpenShift AI and its DSC already exist on the lab cluster and are not touched here.
#   ./run.sh          prepare + print the steps (GitOps if GIT_REPO_URL is set, else direct Helm)
#   ./run.sh --auto   run every step
#   MODE=helm|gitops  force a mode
source "$(cd "$(dirname "$0")/../../.." && pwd)/common/lib.sh"
HERE="$(cd "$(dirname "$0")" && pwd)"
lab_mode "$@"
require_login
require_cmd helm jq

oc get datasciencecluster default-dsc >/dev/null 2>&1 \
  || die "no DataScienceCluster 'default-dsc' - this lab assumes OpenShift AI is already installed"
MODE="${MODE:-$([[ "$GIT_REPO_URL" == *CHANGE-ME* ]] && echo helm || echo gitops)}"
CHART="$(rel "$HERE/chart")"
R="$(rel "$(render_dir "$HERE/manifests")")"
render_tpl "$HERE/argocd/application.yaml" > "$HERE/rendered/application.yaml"
log "mode: $MODE   (cluster: $CLUSTER_PROFILE, RHOAI $RHOAI_VERSION)"
is_sno && log "SNO: LWS stays disabled (single-node llm-d does not need LeaderWorkerSet)"
log "what the chart will install:"
helm template rhoai-addons "$HERE/chart" --show-only templates/operators.yaml \
  | awk '/^kind: Subscription/{s=1} s&&/^  name:/{print "    - " $2; s=0}'


if [[ "$MODE" == gitops ]]; then
  step "Install the OpenShift GitOps operator" \
    "Argo CD will own the add-on operators from Git. Watch the openshift-gitops namespace appear." \
    oc apply -f "$R/01-gitops-operator.yaml"
  step_sh "Wait for Argo CD" "The operator creates the default Argo CD instance in openshift-gitops." \
    "until oc get route openshift-gitops-server -n openshift-gitops >/dev/null 2>&1; do sleep 10; done; echo https://\$(oc get route openshift-gitops-server -n openshift-gitops -o jsonpath='{.spec.host}')"
  step "Grant Argo CD rights to install operators" \
    "Cluster-admin for the application controller (lab shortcut; scope it down in production)." \
    oc apply -f "$R/02-gitops-rbac.yaml"
  step "Create the Argo CD Application" \
    "Argo CD renders $CHART from $GIT_REPO_URL@$GIT_REVISION and syncs it in waves: namespaces (-10), Subscriptions (-5), operands (0). In the Argo CD UI, watch the waves go green." \
    oc apply -f "$(rel "$HERE/rendered/application.yaml")"
else
  step_sh "Install the add-on operators (direct Helm)" \
    "Renders the chart and applies Namespaces, OperatorGroups and Subscriptions. No Argo CD, so the waves are done by hand: operands come after the CSVs succeed. (Set GIT_REPO_URL to use the GitOps path.)" \
    "helm template rhoai-addons $CHART --show-only templates/operators.yaml | oc apply -f -"
fi
step_sh "Watch the operators install" \
  "Each CSV goes Pending -> Installing -> Succeeded (2-5 min). RHCL reuses the Authorino already in openshift-operators." \
  "$(rel "$HERE/scripts/wait-operators.sh")"
[[ "$MODE" == helm ]] && step_sh "Create the operand CRs" \
  "Kueue 'cluster' starts the Kueue controller; Kuadrant 'kuadrant' deploys Authorino + Limitador for the AI gateway policies." \
  "helm template rhoai-addons $CHART --show-only templates/operands.yaml | oc apply -f -"
step_sh "Check Kuadrant is ready" \
  "Ready=True means AuthPolicy/RateLimitPolicy/TokenRateLimitPolicy will be enforced on Gateways (UC4/UC5)." \
  "oc wait kuadrant/kuadrant -n kuadrant-system --for=condition=Ready --timeout=600s"
step_sh "Turn on TLS for Authorino (required by RHOAI 3.x)" \
  "RHOAI's EnvoyFilter openshift-ai-inference-authn-ssl adds a cluster named kuadrant-auth-service that speaks TLS (trusting the OpenShift service CA) to Authorino, and it lands on every Gateway in openshift-ingress. Connectivity Link installs Authorino with TLS off, so every Kuadrant-protected request fails with HTTP 500 ('gRPC status code is not OK' in the gateway log). A service-CA serving cert + the Authorino TLS listener fixes it." \
  "oc annotate svc authorino-authorino-authorization -n kuadrant-system service.beta.openshift.io/serving-cert-secret-name=authorino-server-cert --overwrite && sleep 5 && oc patch authorino authorino -n kuadrant-system --type merge -p '{\"spec\":{\"listener\":{\"tls\":{\"enabled\":true,\"certSecretRef\":{\"name\":\"authorino-server-cert\"}}}}}' && oc rollout status deploy/authorino -n kuadrant-system"
step_sh "Opt in to the extra DSC components" \
  "Enables the AI gateway + Models-as-a-Service + Batch Gateway, Kueue integration, LMEval online access and the MCP lifecycle operator. See $(rel "$HERE/dsc-patch/README.md"). Validated with --dry-run=server on this cluster." \
  "oc patch datasciencecluster default-dsc --type merge -p \"\$(cat $(rel "$HERE/dsc-patch/dsc-components.json"))\""
step_sh "Watch the new components come up" \
  "Look for aigateway/kueue/mcplifecycleoperator conditions turning True, and new pods in redhat-ods-applications (maas-api, maas-controller, batch-gateway-*)." \
  "oc get datasciencecluster default-dsc -o jsonpath='{range .status.conditions[*]}{.type}={.status} {.reason}{\"\\n\"}{end}'; oc get pods -n redhat-ods-applications | grep -Ei 'maas|gateway|batch|mcp'"
step_sh "Refresh the lab's view of the cluster" \
  "Updates HAS_KUADRANT, HAS_KUEUE, DSC_* in common/env.local.sh so later labs see the new capabilities." \
  "common/detect-cluster.sh"
step "Verify" "Checks every add-on and the DSC conditions." "$(rel "$HERE/verify.sh")"
