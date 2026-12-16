# UC19 — Agentic GraphRAG for Financial Disclosures

**Goal:** answer relationship questions that flat chunk retrieval cannot, such as "which directors are connected, through family or other boards, to suppliers paid by group subsidiaries?". You extract a knowledge graph from disclosures and let an agent traverse it with tools.

Corpus: `data/financial/` holds four disclosure excerpts for the fictional Halcyon Group. The facts are spread across documents on purpose: ownership is in the annual report, board roles in the governance report, payments in the related-party note, and a supplier contract in a subsidiary filing. `graph_seed.json` is the ground-truth graph (24 entities, 36 relations) and `graph_qa.jsonl` has 12 questions tagged with hop count.

## Agent reliability notes (seen with the remote Scout)
Running on the remote `llama-scout-17b`, the first version of the agent gave up early, for three reasons. Each fix is a pattern you will reuse on Day 7:
- The model queried a company's `DIRECTOR_OF` edges with `direction: out`, but directors point Person -> Company. The tool description now explains direction, and an empty directional result returns a hint plus the edges in both directions.
- The model wrote tool calls as text (`[search_entities(...)]`) or announced a next step without calling anything. The agent now nudges it back to the tool channel, at most twice.
- A 3-hop question needs about 10-15 tool calls, so the step limit is now 14.

After these fixes, it answers the walkthrough question correctly (Priya Raman -> Corvid Data Systems, paid $2.3m by Halcyon Bank) in about 15 tool calls.

## Pipeline
1. **Extract** (`extract_graph.py`): the LLM extracts entities and typed relations (OWNS with pct, DIRECTOR_OF, OFFICER_OF, FAMILY_OF, PAYS with amount, LENDS_TO, AUDITS...) per document, reusing ids across documents. Scored against the seed graph (triple precision, recall, F1).
2. **Store** (`load_neo4j.py`): MERGE into Neo4j (`manifests/01-neo4j.yaml`). The in-memory backend needs no database.
3. **Reason** (`graph_agent.py`): a tool-calling agent with `search_entities`, `get_relationships`, `find_paths`, `effective_ownership`, `search_text` (flat fallback), plus read-only `cypher` on Neo4j.
4. **Compare** (`compare_flat_vs_graph.py`): flat RAG versus the graph agent, by hop count, on entity coverage, figure recall and LLM-judged correctness.

## Walkthrough
`./run.sh` does the plumbing (namespace `ai-data`, rendered manifests, venv) and prints these steps for you to run; `./run.sh --auto` runs them unattended. Run the commands from the repo root, in one shell.

1. **Load the lab environment in your shell**
   Venv + LLM_* + the Neo4j connection used through the port-forward.
   ```bash
   source .venv/bin/activate; set -a; source .env; source common/env.sh; set +a; export NEO4J_URI=bolt://localhost:17687 NEO4J_USER=neo4j NEO4J_PASSWORD=change-me-neo4j-pw
   ```
2. **Deploy Neo4j Community**
   Single instance with a PVC, plus a Route to the Neo4j Browser.
   ```bash
   oc apply -f labs/day06-advanced-data/uc19-graphrag/rendered/01-neo4j.yaml
   ```
3. **Wait for Neo4j**
   1/1 Running in ~1 min. If it fails on file permissions under the restricted-v2 SCC, see the note at the top of 01-neo4j.yaml.
   ```bash
   oc get pods -n ai-data -l app=neo4j -w
   ```
4. **Port-forward Bolt (separate terminal, leave running)**
   Scripts talk Bolt to localhost:17687.
   ```bash
   oc port-forward -n ai-data svc/neo4j 17687:7687
   ```
5. **Extract a knowledge graph from the disclosures with the LLM**
   Reads data/financial/*.md and asks the remote model for entities (companies, people) and relations (OWNS, DIRECTOR_OF, PAYS, LENDS_TO) as JSON; scores the result against the hand-built seed graph (precision/recall of triples).
   ```bash
   python labs/day06-advanced-data/uc19-graphrag/scripts/extract_graph.py
   ```
6. **Load the graph into Neo4j**
   Loads the curated seed graph (swap in results/graph_extracted.json to use the LLM's version).
   ```bash
   python labs/day06-advanced-data/uc19-graphrag/scripts/load_neo4j.py --graph data/financial/graph_seed.json --reset
   ```
7. **Explore it in the Neo4j Browser**
   Login neo4j / change-me-neo4j-pw. Try: MATCH p=(:Person)-[:DIRECTOR_OF]->(:Company)<-[:OWNS*1..3]-(:Company) RETURN p LIMIT 50
   ```bash
   echo https://$(oc get route neo4j-browser -n ai-data -o jsonpath='{.spec.host}')
   ```
8. **Ask the graph agent a multi-hop question**
   The agent calls graph tools (neighbours, paths, effective ownership) and read-only Cypher; watch it chain 2-3 tool calls.
   ```bash
   python labs/day06-advanced-data/uc19-graphrag/scripts/graph_agent.py --backend neo4j Which\ directors\ of\ Halcyon\ Group\ Holdings\ are\ connected\ to\ companies\ that\ receive\ payments\ from\ group\ entities\?
   ```
9. **Flat RAG vs GraphRAG on the graph QA set**
   Same questions, both approaches, judged by the remote model and grouped by hop count: Look at coverage (share of the gold entities the method surfaced) vs judged correctness per hop count. Live test (remote llama-scout-17b, 12 questions): at 3 hops GraphRAG surfaced far more of the needed entities (coverage 0.58 vs 0.17) but neither method produced a fully correct 3-hop answer; on this small corpus flat RAG was as good or better at 1-2 hops (judged correct 0.58 vs 0.50 overall). The graph helps retrieval; turning paths into complete answers is the hard part.
   ```bash
   python labs/day06-advanced-data/uc19-graphrag/scripts/compare_flat_vs_graph.py --backend neo4j --judge
   ```

## Verify
- Extraction F1 against the seed is reported; inspect `missed_examples` to see what the LLM drops.
- In the Neo4j browser, `MATCH p=(:Person)-[*..3]-(:Company {name:'Reyes Property Group Ltd'}) RETURN p` shows the CFO -> brother -> landlord chain.
- In `results/flat_vs_graph.json`, the graph agent's advantage should grow with `hops`; for 1-hop questions flat RAG is usually as good.

<!-- ui-walkthrough:start -->
## UI walkthrough

Follow these in the browser to see what the lab built. Replace `${APPS_DOMAIN}` with your cluster's apps domain (`common/detect-cluster.sh` writes it to `common/env.local.sh`); the generated `lab-guide.html` shows the links resolved.

1. **Neo4j browser:** Open the Neo4j browser. Connect with user neo4j and the password from Secret neo4j in ai-data (oc extract secret/neo4j -n ai-data --to=-). _(checked in the browser on the lab cluster)_
   - Open: `https://neo4j-browser-ai-data.${APPS_DOMAIN}/`
   - What this step does: The graph database holds entities and relationships extracted from the filings; querying it shows the structure GraphRAG uses.
   - Look for: The connect form, then the database view.
   - Try: MATCH (c:Company)-[r]->(x) RETURN c, r, x LIMIT 50
   - Expect: A graph of the fictional companies, officers and related-party links.
2. **Terminal (repo root):** Ask the graph agent a multi-hop question.
   - What this step does: Shows a question that needs several hops through the graph, where plain RAG struggles.
   - Input:

     ```bash
     Run the 'agent' step from labs/day06-advanced-data/uc19-graphrag/README.md
     ```

   - Expect: A sourced answer (effective ownership of Lumen: 60%). At 3 hops GraphRAG found far more needed entities than flat RAG (0.58 vs 0.17).

<!-- ui-walkthrough:end -->

## Checkpoint
- [x] GraphRAG answers relationship questions that flat RAG cannot
