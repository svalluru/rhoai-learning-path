# UC26 - Policy-driven access control for agents

Goal: every agent has its own identity and may only use the tools, data and APIs it was granted.
Containment (UC25) limits blast radius; this layer decides what each agent is *allowed* to do;
governance (UC27/UC28) decides which tools and agents are trusted at all.

| Control | Where | File |
|---|---|---|
| Tool grants + argument constraints (enum, regex, max length, deny patterns), data scopes, API grants, rate limits, human-approval triggers, audit log | in-process, before every tool call | `policy/agent-policy.yaml`, `scripts/policy_engine.py` |
| Identity per agent | ServiceAccounts, no auto-mounted tokens | `manifests/00-serviceaccounts.yaml` |
| Kubernetes API access | Roles scoped to resource names; no secrets | `manifests/10-rbac.yaml` |
| Network reach per agent role | NetworkPolicy on `agent-role` label (code agent: no egress) | `manifests/20-networkpolicy.yaml` |
| Model/API access at the gateway | Dedicated agents HTTPRoute + Kuadrant AuthPolicy: SA token review + OPA rego per method/path | `manifests/25-agents-httproute.yaml`, `manifests/30-authpolicy.yaml` |

The UC22 supervisor calls the engine for each tool call when `AGENT_POLICY_FILE` is set
(`run.sh` sets it); denials are returned to the model as `DENIED by policy: <reason>` and audited.
In UC22 all sub-agents share one pod, so the in-process engine is their boundary; the per-role
NetworkPolicies apply once you split agents into their own Deployments with `agent-role` labels.

## Walkthrough

`./run.sh` prepares the config (namespaces, Secrets from `.env`, rendered manifests in `rendered/`, image builds) and prints the steps below; run them yourself from the repo root. `./run.sh --auto` prepares and runs every step.

1. **Read the policy and run the 16 policy-engine tests**
   `python -m unittest discover -s tests`
   All pass. research may read policies but not *salary*/*-confidential* docs; code has no network; the remote MaaS host is an allowed API for research/summarizer/supervisor only (python scripts/policy_engine.py api code POST <url> -> denied).

2. **Create identities, RBAC and per-role network reach**
   `oc apply -f rendered/00-serviceaccounts.yaml -f rendered/10-rbac.yaml -f rendered/20-networkpolicy.yaml`
   Egress for agent-role=supervisor/research/summarizer: DNS, ai-models, ai-data, ai-platform (gateway, OTLP 4318), ai-guardrails, remote model IP/32:443. agent-code: nothing.

3. **Verify the RBAC matrix**
   `./verify.sh`
   All PASS.

4. **(needs Kuadrant and UC4) Agents route and gateway AuthPolicy**
   `oc apply -f rendered/25-agents-httproute.yaml -f rendered/30-authpolicy.yaml`, then
   `oc wait authpolicy/agent-api-access -n ai-models --for=condition=Enforced`.
   The agents get their own HTTPRoute (`/agents/<model>/v1` to the same UC4 predictor). A second
   AuthPolicy on UC4's route would conflict with UC4's API-key policy, since only one is effective per
   target. Authorino matches on the path before the rewrite, so the OPA grants include the
   `/agents/<model>` prefix.
   Then `AI_GATEWAY_URL=https://ai-gateway.<apps-domain>/agents/<model> ./verify.sh`.
   Live run: agent-research 200, agent-code 403, no token 401. UC4's own route was still 401 without
   a key and 200 with one.

5. **Enforce the tool policy in the UC22 supervisor**
   `oc set env deploy/agent-supervisor AGENT_POLICY_FILE=... AGENT_AUDIT_LOG=...`
   Shown once UC22 is deployed.

6. **Run a task and read the decisions**
   `verify.sh + cat /tmp/agent-audit.jsonl`
   allow/deny records per tool call.

## VERIFY items
- Gateway pieces are verified live: Gateway `ai-gateway` in `openshift-ingress` (`AI_GATEWAY_NAMESPACE`), UC4 route `${MODEL_NAME}` in `ai-models`, agents route `agents-${MODEL_NAME}`. The OPA v0 rego syntax was accepted by RHCL 1.4.5's Authorino (Enforced=True, decisions correct).
- Rego syntax version for your Authorino build.

<!-- ui-walkthrough:start -->
## UI walkthrough

Follow these in the browser to see what the lab built. Replace `${APPS_DOMAIN}` with your cluster's apps domain (`common/detect-cluster.sh` writes it to `common/env.local.sh`); the generated `lab-guide.html` shows the links resolved.

1. **OpenShift console:** Open AuthPolicy agent-api-access -> YAML (on HTTPRoute agents-granite-3-1-8b-instruct). _(checked in the browser on the lab cluster)_
   - Open: `https://console-openshift-console.${APPS_DOMAIN}/k8s/ns/ai-models/kuadrant.io~v1~AuthPolicy/agent-api-access/yaml`
   - What this step does: Shows per-agent API permissions enforced at the gateway: each agent identity may call only what it needs.
   - Look for: Kubernetes token auth (audience ai-gateway) and an OPA rule listing which agent ServiceAccount may call which path.
   - Expect: research may call chat completions; code may not.
2. **OpenShift console:** Project ai-agents -> NetworkPolicies. _(checked in the browser on the lab cluster)_
   - Open: `https://console-openshift-console.${APPS_DOMAIN}/k8s/ns/ai-agents/networkpolicies`
   - What this step does: Network policies are the second layer: the code agent can't reach the network at all.
   - Look for: agent-code-no-egress, agent-llm-and-data-egress, agent-supervisor-ingress.
   - Expect: The code agent has no egress at all.
3. **Terminal (repo root):** Call the agents route as two different agents.
   - What this step does: Proves the policy from the caller's side: the right agent gets in, the wrong one is refused.
   - Input:

     ```bash
     Run the 'gateway enforcement' step from labs/day08-security/uc26-agent-access-control/README.md
     ```

   - Expect: research 200, code 403, no token 401; UC4's API-key route still 401/200.

<!-- ui-walkthrough:end -->

## Checkpoint
- [ ] RBAC policies restrict agent tool access, data access, and API calls.
- [ ] You can explain the containment -> identity -> governance stack.
