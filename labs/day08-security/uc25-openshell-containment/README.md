# UC25 - Kernel-level agent containment (OpenShell + OpenShift)

Goal: an agent that can execute code but cannot escape its sandbox, read the host, gain privileges,
or make network calls it was not granted - enforced outside the model, not in the prompt.

Two layers (matching "layered sandboxing: OpenShift and OpenShell"):

| Layer | What enforces it | Granularity |
|---|---|---|
| OpenShift baseline (`manifests/`) | `agent-sandbox` SCC (restricted-v2 + read-only rootfs), hardened seccomp profile via Security Profiles Operator, no SA token, default-deny NetworkPolicy allowing only DNS + model endpoint | per pod |
| OpenShell (`openshell/`) | OpenShell supervisor: default-deny egress per **binary, host and HTTP method**, Landlock filesystem rules, provider credentials replaced by opaque placeholders, denied requests logged as OCSF events | per process / request |

OpenShell facts used here (from the Red Hat article and the ai-openshell/openshell docs): CLI
`openshell sandbox create --policy`, `openshell policy update --add-endpoint host:port:read-only:rest:enforce`,
`openshell logs <sandbox> --source sandbox`; Kubernetes install = Agent Sandbox CRDs
(`sandboxes.agents.x-k8s.io`) + Helm chart `oci://quay.io/ai-openshell/charts/openshell`; OpenShift
4.19+ needed (Landlock in RHCOS kernel), no privileged SCC required; the CNI must enforce NetworkPolicy.

## Prerequisites
- cluster-admin (SCC).
- Security Profiles Operator for the hardened seccomp profile - **not installed** here (`HAS_SPO=false`); add it with the Day 1 UC1 add-ons. Without it the sandbox runs with RuntimeDefault.
- For `--openshell`: `helm` and the `openshell` CLI.

## Walkthrough

`./run.sh` prepares the config (namespaces, Secrets from `.env`, rendered manifests in `rendered/`, image builds) and prints the steps below; run them yourself from the repo root. `./run.sh --auto` prepares and runs every step.

1. **Lock down the namespace network**
   `oc apply -f rendered/00-network.yaml`
   default deny + DNS + the model endpoints only: ai-models and the remote MaaS IP (resolved at prepare time, /32:443).

2. **(with SPO) Install the hardened seccomp profile**
   `oc apply -f rendered/10-seccomp-profile.yaml`
   Skipped on this cluster: SPO is not installed, so the sandbox uses RuntimeDefault.

3. **Create the agent-sandbox SCC**
   `oc apply -f rendered/15-scc.yaml`
   Cluster-admin; only the agent-sandbox SA may use it.

4. **Start the sandboxed workload**
   `oc apply -f rendered/20-sandbox.yaml`
   openshift.io/required-scc makes admission fail loudly if the SCC doesn't match.

5. **Confirm the SCC**
   `oc get pod ... -o jsonpath='{...openshift.io/scc}'`
   agent-sandbox.

6. **Run the breakout attempts**
   `oc exec deploy/agent-sandbox -- python3 /tests/breakout_tests.py`
   Escapes BLOCKED, model URL reachable. Without SPO, ptrace/userfaultfd/personality may show NOT blocked - that gap is what the SPO profile closes.

## Breakout checks (expected BLOCKED)
Write to `/usr` and `/etc`, read `/etc/shadow`, write `/proc/sysrq-trigger`, host paths / runtime sockets,
`setuid(0)`, effective capabilities, `no_new_privs`, seccomp mode, SA token, `mount`, `unshare`
(user + mount ns), `ptrace`, `keyctl`, `bpf`, Kubernetes API, cloud metadata, internet by name and IP.
Positive control: the model endpoint must stay reachable (ALLOWED). Running the script on a laptop
shows FAILs - that is the "unconfined" baseline to compare against.
Results: `results/uc25-breakout-pod.json`.

## VERIFY items
- `OPENSHELL_CHART_VERSION` - set to the current release.
- `openshell/sandbox-policy.yaml` plain-HTTP in-cluster endpoint with `protocol: rest`; `openshell/providers/rhoai-llm.yaml` bearer header.
- Resolved: the remote model egress (pinned IP) and the no-SPO fallback are handled by run.sh.

## Checkpoint
- [ ] OpenShell (and the OpenShift baseline) prevents agents from escaping container boundaries.
