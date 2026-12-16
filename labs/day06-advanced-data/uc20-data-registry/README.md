# UC20 — Data Registry: Discover and Register Data Assets

**Goal:** catalogue the data built in UC15–UC19 (corpora, vector store, AutoRAG pattern, feedback log, knowledge graph, eval sets) with structured metadata, so both humans and agents can find the right asset and know whether and how to use it.

## On this cluster (RHOAI 3.5.6)
There is no Data Registry yet. Checked read-only: it is not in the DataScienceCluster v2 component schema, there is no CRD, UI or API deployment, and the `model-registry-ui` has no `ModelRegistry` instance. So the walkthrough uses the `local` backend. When you move to 3.6, `run.sh` warns if it detects a Data Registry CRD; then switch with `REGISTRY_BACKEND=rest`.

## About the 3.6 Data Registry (Technical Preview)
Red Hat describes it as a lightweight, built-in, searchable index of Red Hat AI data artifacts, with a UI and an API. Admins enable the capability, and users register, search and browse their team's artifacts. Captured metadata includes purpose, schema, type, format, license, maturity level, and custom key/value pairs. The same API is meant for agents, and a planned integration with the data connect hub will add governed access.

VERIFY items (not publicly documented when this lab was written):
- How to enable it. Look for a Data Registry entry in the DataScienceCluster or dashboard config: `oc explain datasciencecluster.spec.components | grep -i -A3 registry` and `oc get odhdashboardconfig -n redhat-ods-applications -o yaml | grep -i registry`. No CR is created here on purpose, so that nothing guessed gets applied.
- REST paths and payload field names: see `scripts/registry_client.py`. Locate the service with `oc get routes,svc -A | grep -i registry`, read its OpenAPI document, then set `DATA_REGISTRY_URL`, `DATA_REGISTRY_ASSETS_PATH` and `DATA_REGISTRY_SEARCH_PATH`.

Until then, the `local` backend implements the same metadata model in `results/registry.json`, so the registration, discovery and agent flows are fully runnable.

## Files
- `assets.yaml`: 8 assets with purpose, schema, type, format, license, maturity, location, owner and custom properties (classification, produced_by, access).
- `scripts/register_assets.py`: validates the required metadata, then registers through the `local` or `rest` backend (`--dry-run` prints payloads).
- `scripts/discover.py`: search by keyword, type and minimum maturity, or `--show <name>`.
- `scripts/agent_discover.py`: a tool-calling agent that searches the registry and checks fit, maturity and classification before recommending data.

## Walkthrough
`./run.sh` does the plumbing (venv; picks the `local` registry backend unless REGISTRY_BACKEND=rest) and prints these steps for you to run; `./run.sh --auto` runs them unattended. Run the commands from the repo root, in one shell.

1. **Load the lab environment in your shell**
   Venv + LLM_* (the discovery agent uses the remote tool-calling model).
   ```bash
   source .venv/bin/activate; set -a; source .env; source common/env.sh; set +a
   ```
2. **Read the asset definitions**
   8 assets from Days 5-6 with purpose, schema, type, format, license, maturity, owner, classification.
   ```bash
   sed -n 1,40p labs/day06-advanced-data/uc20-data-registry/assets.yaml
   ```
3. **Register them (local backend)**
   Validates required metadata first; --dry-run shows the payloads a REST registry would receive.
   ```bash
   python labs/day06-advanced-data/uc20-data-registry/scripts/register_assets.py --backend local
   ```
4. **Human discovery: production-ready policy data**
   Should return the policy corpus and the pgvector index, not the experimental feedback log.
   ```bash
   python labs/day06-advanced-data/uc20-data-registry/scripts/discover.py policy\ retrieval --min-maturity production --backend local
   ```
5. **Agent discovery**
   A tool-calling agent searches the registry, checks maturity and classification, and recommends assets with access instructions. It usually filters out rag-feedback-log (Confidential, experimental) up front with `min_maturity=production`, so it may not mention it.
   ```bash
   python labs/day06-advanced-data/uc20-data-registry/scripts/agent_discover.py --backend local I\'m\ building\ a\ customer-facing\ chatbot\ that\ answers\ expense\ and\ travel\ policy\ questions.\ Which\ data\ assets\ should\ it\ use\,\ and\ how\ do\ I\ access\ them\?
   ```

## Verify
- Search "policy retrieval" with `--min-maturity production` returns the corpus and the pgvector index, not the experimental feedback log.
- For a customer-facing use case, the agent recommends `acme-policies-corpus` (and sometimes `policies-pgvector-index`); `rag-feedback-log` is excluded by the maturity filter. In the live test (remote llama-scout-17b) it also called the Internal-classified corpus fine for customer-facing use: check the agent's classification reasoning rather than trusting it.

<!-- ui-walkthrough:start -->
## UI walkthrough

Follow these in the browser to see what the lab built. Replace `${APPS_DOMAIN}` with your cluster's apps domain (`common/detect-cluster.sh` writes it to `common/env.local.sh`); the generated `lab-guide.html` shows the links resolved.

1. **Terminal (repo root):** Search the data registry (local backend: RHOAI 3.5.6 has no Data Registry component).
   - What this step does: Shows how a person or an agent finds the right data asset, with owner and access instructions.
   - Input:

     ```bash
     source .venv/bin/activate; python labs/day06-advanced-data/uc20-data-registry/scripts/discover.py policies
     ```

   - Expect: acme-policies-corpus and policies-pgvector-index with owner, classification and access steps.

<!-- ui-walkthrough:end -->

## Checkpoint
- [x] Data Registry is cataloguing assets and enabling discovery for both humans and agents
