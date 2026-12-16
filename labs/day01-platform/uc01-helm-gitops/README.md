# UC1: Platform add-ons with Helm and GitOps

**Goal:** manage the AI platform declaratively. OpenShift AI 3.5.6 and its DataScienceCluster
already run on the lab cluster. This lab adds the operators the later labs need and turns on
the extra DSC components, all from a Helm chart that Argo CD syncs from Git.

**Already on the cluster (not managed here):** RHOAI (`rhods-operator`, `stable-3.x`), NFD,
the NVIDIA GPU operator, cert-manager, Authorino, Serverless, OpenShift Pipelines, JobSet.

## What the chart installs

Package names, channels, install modes and namespaces were read from this cluster's
`packagemanifests`, and every Subscription and OperatorGroup passes `oc apply --dry-run=server`.

| Operator (package / channel) | Namespace | Needed by | Default |
|---|---|---|---|
| Connectivity Link (`rhcl-operator` / `stable`) | `openshift-operators`, next to the existing Authorino | UC4/UC5 AI gateway policies | on |
| Red Hat build of Kueue (`kueue-operator` / `stable-v1.5`) | `openshift-kueue-operator` | UC8, UC33 | on |
| Tempo (`tempo-product` / `stable`) | `openshift-tempo-operator` | UC13, UC36 | on |
| OpenTelemetry (`opentelemetry-product` / `stable`) | `openshift-opentelemetry-operator` | UC36 | on |
| Cluster Observability (`cluster-observability-operator` / `stable`) | `openshift-cluster-observability-operator` | UC13 | on |
| Security Profiles (`security-profiles-operator` / `release-alpha-rhel-8`) | `openshift-security-profiles` | UC25 | on |
| LeaderWorkerSet (`leader-worker-set` / `stable-v1.1`) | `openshift-lws-operator` | multi-node llm-d only | off on SNO |
| OADP (`redhat-oadp-operator` / `stable`) | `openshift-adp` | UC3 (needs an S3 bucket) | off |
| Logging + Loki (`stable-6.6`) | `openshift-logging`, `openshift-operators-redhat` | UC37 (needs object storage) | off |

It also creates two operand CRs: Kueue `cluster` and Kuadrant `kuadrant` in `kuadrant-system`.
Grafana isn't installed here; the Day 4 labs install their own (`labs/day04-eval-cost-obs/grafana`).

Turn components on or off in [chart/values.yaml](chart/values.yaml).

## Walkthrough

`./run.sh` checks prerequisites, renders the manifests into `rendered/`, and prints the steps
below for you to run from the repo root. `./run.sh --auto` runs them all unattended.

The mode is chosen automatically. Direct Helm is used while `GIT_REPO_URL` is still
`CHANGE-ME`. GitOps is used once it points at a Git repo containing this folder; set it in
`common/env.local.sh`. Force a mode with `MODE=helm|gitops`.

| # | Command (direct Helm mode) | What to look for |
|---|---|---|
| 1 | `helm template rhoai-addons labs/day01-platform/uc01-helm-gitops/chart --show-only templates/operators.yaml \| oc apply -f -` | Namespaces, OperatorGroups and Subscriptions created |
| 2 | `labs/day01-platform/uc01-helm-gitops/scripts/wait-operators.sh` | Each Subscription's CSV reaches `Succeeded` (2-5 min each) |
| 3 | `helm template ... --show-only templates/operands.yaml \| oc apply -f -` | `kueue.kueue.openshift.io/cluster` and `kuadrant/kuadrant` created |
| 4 | `oc wait kuadrant/kuadrant -n kuadrant-system --for=condition=Ready --timeout=600s` | `condition met`; Authorino and Limitador pods in `kuadrant-system` |
| 5 | `oc patch datasciencecluster default-dsc --type merge -p "$(cat labs/day01-platform/uc01-helm-gitops/dsc-patch/dsc-components.json)"` | See [dsc-patch/README.md](dsc-patch/README.md) |
| 6 | `oc get datasciencecluster default-dsc -o jsonpath=...; oc get pods -n redhat-ods-applications \| grep -Ei 'maas\|gateway\|batch\|mcp'` | New conditions turn True; `maas-api`, `maas-controller` and `batch-gateway-*` pods start |
| 7 | `common/detect-cluster.sh` | `HAS_KUADRANT=true`, `HAS_KUEUE=true`, `DSC_AIGATEWAY=Managed` |
| 8 | `labs/day01-platform/uc01-helm-gitops/verify.sh` | All checks `OK` |

GitOps mode replaces step 1 with four steps:
1. Install the GitOps operator (`rendered/01-gitops-operator.yaml`).
2. Wait for the Argo CD route.
3. Grant the RBAC (`rendered/02-gitops-rbac.yaml`).
4. Create the Argo CD Application (`rendered/application.yaml`).

Argo CD then syncs in waves: namespaces (-10), then Subscriptions (-5), then operands (0).
Operands use `SkipDryRunOnMissingResource`, so they wait for their CRDs. Watch the waves in
the Argo CD UI.

## Notes

- **Why the DSC is patched, not managed:** the DSC already exists, and the patch is
  additive. Argo CD owning a DSC that someone created by hand leads to sync fights.
- **The DSC patch was checked server-side** (`oc patch --dry-run=server`), and the RHOAI
  webhook accepted it. The webhook rejects `kueue: Managed`, so the patch uses `Unmanaged`.
- **What the AI gateway / MaaS operator creates** (CRDs, Gateway, routes) isn't visible
  until step 5 runs. UC4 detects it at runtime.
- **VERIFY:** Kuadrant attaching to the OCP 4.20 built-in Gateway controller
  (`openshift.io/gateway-controller/v1`). If Kuadrant reports "no gateway provider",
  install OpenShift Service Mesh 3 (`servicemeshoperator3`).

<!-- ui-walkthrough:start -->
## UI walkthrough

Follow these in the browser to see what the lab built. Replace `${APPS_DOMAIN}` with your cluster's apps domain (`common/detect-cluster.sh` writes it to `common/env.local.sh`); the generated `lab-guide.html` shows the links resolved.

1. **OpenShift console:** Operators -> Installed Operators, Project: All Projects. _(checked in the browser on the lab cluster)_
   - Open: `https://console-openshift-console.${APPS_DOMAIN}/k8s/all-namespaces/operators.coreos.com~v1alpha1~ClusterServiceVersion`
   - What this step does: Confirms the add-on operators the later labs depend on (gateway policies, tracing, observability, seccomp) are installed and healthy.
   - Look for: Red Hat Connectivity Link, Tempo Operator, Red Hat build of OpenTelemetry, Cluster Observability Operator, Security Profiles Operator, all with status Succeeded.
   - Input:

     ```
     Type each name into 'Search by name...': Connectivity Link, Tempo, OpenTelemetry, Cluster Observability, Security Profiles.
     ```

   - Expect: All five Succeeded. Connectivity Link shows version 1.4.5 (channel stable-1.4; the default 'stable' channel conflicted with RHOAI's Authorino 1.4.5).
2. **OpenShift console:** Open the Kuadrant instance (project kuadrant-system) and look at Conditions. _(checked in the browser on the lab cluster)_
   - Open: `https://console-openshift-console.${APPS_DOMAIN}/k8s/ns/kuadrant-system/kuadrant.io~v1beta1~Kuadrant/kuadrant`
   - What this step does: Kuadrant is the control plane behind the AI gateway's AuthPolicy and RateLimitPolicy; Ready means policies can be enforced.
   - Look for: Condition Ready = True.
   - Expect: Ready=True. Authorino and Limitador pods run in kuadrant-system.
3. **OpenShift console:** Open the Authorino instance -> YAML tab and find spec.listener.tls. _(checked in the browser on the lab cluster)_
   - Open: `https://console-openshift-console.${APPS_DOMAIN}/k8s/ns/kuadrant-system/operator.authorino.kuadrant.io~v1beta1~Authorino/authorino/yaml`
   - What this step does: Shows the TLS setting that makes Kuadrant work with RHOAI: RHOAI's gateway filter always talks TLS to Authorino.
   - Look for: spec.listener.tls.enabled: true with certSecretRef authorino-server-cert (scroll down in the YAML editor or use its search, Ctrl/Cmd+F).
   - Expect: TLS on. Without it every Kuadrant-protected request returned HTTP 500 because RHOAI's EnvoyFilter forces TLS to Authorino.
4. **OpenShift console:** Open the DataScienceCluster default-dsc -> YAML tab, search for permitOnline. _(checked in the browser on the lab cluster)_
   - Open: `https://console-openshift-console.${APPS_DOMAIN}/k8s/cluster/datasciencecluster.opendatahub.io~v2~DataScienceCluster/default-dsc/yaml`
   - What this step does: Shows the one DataScienceCluster setting Days 4-10 needed: LMEval jobs may reach the network (datasets, remote model).
   - Look for: spec.components.trustyai.eval.lmeval.permitOnline: allow (use the editor's search, Ctrl/Cmd+F, for permitOnline).
   - Expect: allow (needed by LMEval jobs that download datasets or call the remote model).

<!-- ui-walkthrough:end -->

## Checkpoint

- [ ] Platform add-ons are installed via Helm + GitOps
- [ ] You can articulate the difference between single-tenant vs. multi-tenant AI hosting
  (see the plan's article #4)
