# DataScienceCluster patch (opt-in, not owned by Argo CD)

The DSC already exists on the lab cluster, so it is patched rather than managed by the chart.
Field paths were checked with `oc explain datasciencecluster.spec.components` and the patch
was validated with `oc patch ... --dry-run=server` (the RHOAI admission webhook accepted it).

| Field | Why | Used by |
|---|---|---|
| `aigateway.managementState: Managed` | AI gateway operator (ai-gateway-operator) | UC4/UC5 |
| `aigateway.modelsAsAService` | Models-as-a-Service API + controller (maas-api, maas-controller) | UC4/UC5 |
| `aigateway.batchGateway` | llm-d Batch Gateway (apiserver, processor, gc) | UC8 |
| `kueue.managementState: Unmanaged` | RHOAI integrates with the Red Hat build of Kueue; `Managed` is rejected by the webhook | UC8, UC33 |
| `trustyai.eval.lmeval.permitOnline: allow` | LMEvalJob may download datasets/tokenizers | UC11, UC32 |
| `mcplifecycleoperator: Managed` | MCP server lifecycle / catalog | UC27 |

Apply only after UC1's operators are Succeeded (Kueue and Connectivity Link first):

    oc patch datasciencecluster default-dsc --type merge -p "$(cat labs/day01-platform/uc01-helm-gitops/dsc-patch/dsc-components.json)"

Undo a component by setting its `managementState` back to `Removed`.
