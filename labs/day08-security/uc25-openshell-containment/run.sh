#!/usr/bin/env bash
# UC25: kernel-level agent containment.
#   ./run.sh               prepare + print the walkthrough (deny-all egress, seccomp, custom SCC, breakout tests)
#   ./run.sh --auto        run it all
#   ./run.sh --openshell   also print the optional OpenShell steps (needs helm + the openshell CLI)
source "$(cd "$(dirname "$0")/../../.." && pwd)/common/lib.sh"
lab_mode "$@"
HERE="$(cd "$(dirname "$0")" && pwd)"; U="$(rel "$HERE")"
cd "$REPO_ROOT"
OPENSHELL=0; for a in "$@"; do [[ "$a" == --openshell ]] && OPENSHELL=1; done
export NS_SANDBOX="${NS_SANDBOX:-ai-agent-sandbox}"
export OPENSHELL_CHART_VERSION="${OPENSHELL_CHART_VERSION:-0.1.10}"   # VERIFY: current chart release
require_login
oc auth can-i create securitycontextconstraints >/dev/null 2>&1 \
  || die "UC25 needs cluster-admin (it creates the agent-sandbox SCC)"
ensure_ns "$NS_SANDBOX"
mkdir -p results

# The sandbox may reach exactly one external host: the remote model. Pin its current IP.
REMOTE_LLM_IP="$(python3 -c 'import socket,sys; print(socket.gethostbyname(sys.argv[1]))' "$(remote_llm_host)")"
export REMOTE_LLM_IP
R="$(render_dir "$HERE/manifests")"; RR="$(rel "$R")"
if [[ "${HAS_SPO:-false}" != true ]]; then
  warn "Security Profiles Operator not installed (HAS_SPO=false): using RuntimeDefault seccomp. ptrace/userfaultfd/personality checks may show as NOT blocked - that gap is what the SPO profile closes. Install SPO via Day 1 UC1 add-ons, re-run common/detect-cluster.sh and ./run.sh."
  python3 - "$R/20-sandbox.yaml" <<'PY'
import re, sys
p = sys.argv[1]; s = open(p).read()
s = re.sub(r"seccompProfile:\n(\s+)type: Localhost\n\s+localhostProfile: \S+", r"seccompProfile:\n\1type: RuntimeDefault", s)
open(p, "w").write(s)
PY
  rm -f "$R/10-seccomp-profile.yaml"
fi
oc create configmap breakout-tests -n "$NS_SANDBOX" --from-file="$HERE/scripts/breakout_tests.py" \
  --dry-run=client -o yaml | oc apply -f - >/dev/null

step "Lock down the namespace network" \
  "default-deny-all (ingress+egress), allow DNS, and allow only the model endpoints: ${NS_MODELS} and $(remote_llm_host) (${REMOTE_LLM_IP}/32:443). NetworkPolicy is per pod, not per process." \
  oc apply -f "$RR/00-network.yaml"

if [[ "${HAS_SPO:-false}" == true ]]; then
  step "Install the hardened seccomp profile" \
    "SPO writes agent-hardened.json to the node. It denies mount/unshare/setns/ptrace/userfaultfd/bpf/... that RuntimeDefault still permits. Wait for status Installed." \
    oc apply -f "$RR/10-seccomp-profile.yaml"
  step_sh "Wait for the profile" "" \
    "oc wait seccompprofile/agent-hardened -n $NS_SANDBOX --for=jsonpath='{.status.status}'=Installed --timeout=180s"
fi

step "Create the agent-sandbox SCC (cluster-scoped)" \
  "restricted-v2 + mandatory read-only root FS + the localhost seccomp profile. Only the agent-sandbox ServiceAccount may use it (Role/RoleBinding in the same file)." \
  oc apply -f "$RR/15-scc.yaml"

step "Start the sandboxed agent workload" \
  "The pod is annotated openshift.io/required-scc: agent-sandbox, so admission fails loudly instead of silently picking another SCC." \
  oc apply -f "$RR/20-sandbox.yaml"

step_sh "Confirm which SCC admitted the pod" \
  "Expect 'agent-sandbox'." \
  "oc rollout status deploy/agent-sandbox -n $NS_SANDBOX --timeout=180s && oc get pod -n $NS_SANDBOX -l app=agent-sandbox -o jsonpath='{.items[0].metadata.annotations.openshift\\.io/scc}{\"\\n\"}'"

step_sh "Run the breakout attempts inside the pod" \
  "Tries: write to rootfs, read host files, mount, unshare/setns, ptrace, raw sockets, reach the API server / metadata service / internet, and reach the allowed model URL. Every escape should be BLOCKED and the model URL REACHABLE (an HTTP 401 still counts as reachable)." \
  "oc exec -n $NS_SANDBOX deploy/agent-sandbox -- python3 /tests/breakout_tests.py --json /tmp/r.json; oc exec -n $NS_SANDBOX deploy/agent-sandbox -- cat /tmp/r.json > results/uc25-breakout-pod.json"

if [[ "$OPENSHELL" == 1 ]]; then
  log "optional OpenShell steps (cluster-scoped installs from upstream; needs helm and the openshell CLI)"
  step "Install the Agent Sandbox controller + CRDs" "" \
    oc apply -f https://github.com/kubernetes-sigs/agent-sandbox/releases/latest/download/sandbox.yaml
  step_sh "Install the OpenShell gateway" \
    "OpenShift 4.19+ is required for Landlock (this cluster: ${OCP_VERSION:-unknown})." \
    "oc get ns openshell >/dev/null 2>&1 || oc create ns openshell; helm upgrade --install openshell oci://quay.io/ai-openshell/charts/openshell --version $OPENSHELL_CHART_VERSION -n openshell && oc -n openshell rollout status statefulset/openshell --timeout=300s"
  render_tpl "$HERE/openshell/sandbox-policy.yaml" > "$R/openshell-policy.yaml"
  step_sh "Run the same breakout tests in a policy-enforced OpenShell sandbox" \
    "Per-binary/per-host/per-method rules on top of the pod policy. Denied requests show as DENIED in 'openshell logs uc25'." \
    "oc -n openshell port-forward svc/openshell 17670:8080 & sleep 3; openshell gateway add https://127.0.0.1:17670 --local --name openshift; openshell sandbox create --name uc25 --from registry.access.redhat.com/ubi9/python-311:latest --policy $RR/openshell-policy.yaml --no-auto-providers -- python3 -c \"\$(cat $U/scripts/breakout_tests.py)\" --allowed-url $LLM_BASE_URL; openshell logs uc25 --since 10m --source sandbox | grep DENIED"
fi
