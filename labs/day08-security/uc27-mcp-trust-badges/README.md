# UC27 - MCP Server Trust Badges

Goal: agents only connect to MCP servers whose trust has been established, with a rule that is
stricter for production than for dev/staging.

## Badges (OpenShift AI MCP catalog, article #47)
| Badge | Meaning | How this lab proves it for our own server |
|---|---|---|
| Verified source | Publisher and code origin checked | `cosign sign/verify` of the image digest; runtime enforcement via `ImagePolicy` |
| Secure endpoint | Connection agent <-> server is secured | HTTPS with an OpenShift service-serving certificate; TLS handshake validated against the service CA |
| SAST | Static analysis run on the code | `bandit` report with zero HIGH findings |
| Read only tools | Tools only list/get/inspect | live `tools/list`: every tool has `readOnlyHint: true` |

The catalog shows these on each card (3.5: Developer Preview; GA expected in 3.6, with the MCP lifecycle
operator handling deploys from the catalog). Red Hat tier (openshift, aap) carry all 4; the Lightspeed /
Insights server carries 3 (no read-only); partner and community servers carry 2.
`mcp/registry.yaml` records those catalog badges for comparison; for our own server badges are computed
from evidence only - a registry entry cannot grant itself a badge.

## Rule (`policy/trust-policy.yaml`)
- production: all 4 badges.
- staging / development: at least 2 badges and a human-reviewed tool list (read-only servers exempt).

`scripts/verify_mcp_trust.py` turns badges + rule into `mcp-allowlist` (per environment, with the
verified URL and tool names). `scripts/mcp_guard.py` is what agents use: it refuses unknown servers,
URL swaps, and tools that were not verified/reviewed.

## Walkthrough

`./run.sh` prepares the config (namespaces, Secrets from `.env`, rendered manifests in `rendered/`, image builds) and prints the steps below; run them yourself from the repo root. `./run.sh --auto` prepares and runs every step.

1. **SAST evidence (bandit)**
   `bandit -r mcp-server ...`
   0 HIGH findings -> sast badge.

2. **Deploy the read-only MCP server**
   `oc apply -f rendered/10-mcp-server.yaml`
   3 read-only tools, TLS via service-serving cert -> secure_endpoint.

3. **Wait for it**
   `oc rollout status deploy/policy-docs-mcp`
   

4. **(optional) Sign and verify the image**
   `cosign sign/verify`
   verified_source badge; without COSIGN_KEY the server misses it - part of the lesson.

5. **Publish evidence and run the in-cluster verifier**
   `oc apply -f rendered/20-verifier-job.yaml; oc logs job/mcp-trust-verifier`
   Badges per server and ALLOW/deny per environment (production needs all 4).

6. **Publish the allowlist**
   `oc create configmap mcp-allowlist ...`
   Agents enforce it with scripts/mcp_guard.py.

7. **Turn the badges into a catalog source**
   `python scripts/catalog_entry.py`
   results/uc27-mcp-catalog.yaml with `securityIndicators` = the badges. Format matches the RHOAI 3.5 model catalog (`mcp_servers`, verifiedSource/secureEndpoint/sast/readOnlyTools).

8. **Show it in the dashboard**
   `Settings > MCP resources > MCP catalog sources > Add a source`
   The catalog card shows the same badges. (Admin alternative: ConfigMap mcp-catalog-sources in rhoai-model-registries.)

9. **Experiment: add a write tool**
   `oc set env deploy/policy-docs-mcp -n ai-agents ENABLE_WRITE_TOOLS=true`, then re-run step 5 (verifier).
   Live result: `read_only_tools` fails (`mutating tools: ['update_policy']`). Unsigned, the server had
   development access only, and now it's denied everywhere.
10. **Undo it:** `oc set env deploy/policy-docs-mcp -n ai-agents ENABLE_WRITE_TOOLS-`, then re-run step 5.

## VERIFY items
- `manifests/30-image-policy.yaml.tpl`: ImagePolicy API version for your OpenShift release.
- Resolved: the catalog format (model-registry `mcp_servers` with `securityIndicators`, RHOAI 3.5 source) and the user MCP source ConfigMap (`mcp-catalog-sources` in rhoai-model-registries). The DSC `mcplifecycleoperator` component (Removed here) deploys catalog servers; this lab doesn't need it.

<!-- ui-walkthrough:start -->
## UI walkthrough

Follow these in the browser to see what the lab built. Replace `${APPS_DOMAIN}` with your cluster's apps domain (`common/detect-cluster.sh` writes it to `common/env.local.sh`); the generated `lab-guide.html` shows the links resolved.

1. **OpenShift console:** Console -> ai-agents -> Deployment policy-docs-mcp (the sample MCP server). _(checked in the browser on the lab cluster)_
   - Open: `https://console-openshift-console.${APPS_DOMAIN}/k8s/ns/ai-agents/deployments/policy-docs-mcp`
   - What this step does: The sample MCP server is the tool provider whose trustworthiness the lab evaluates.
   - Look for: Running, TLS, read-only tools.
   - Expect: Running.
2. **OpenShift AI dashboard:** Dashboard -> Gen AI studio -> AI asset endpoints, project ai-agents -> MCP servers tab. _(checked in the browser on the lab cluster)_
   - Open: `https://rh-ai.${APPS_DOMAIN}/gen-ai-studio/assets/ai-agents`
   - What this step does: The dashboard is where approved MCP servers (with their trust badges) are offered to agent builders.
   - Look for: Tabs Models and MCP servers. Catalog sources with trust badges are added by uploading results/uc27-mcp-catalog.yaml (manual).
   - Try: Open the MCP servers tab.
   - Expect: Lists MCP servers registered as AI assets; the lab's trust-badge catalog entry is uploaded by hand.

<!-- ui-walkthrough:end -->

## Checkpoint
- [ ] MCP Server Trust Badges are configured and enforced.
