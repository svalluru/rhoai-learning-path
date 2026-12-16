#!/usr/bin/env bash
# UC19 - Agentic GraphRAG over financial disclosures: LLM graph extraction -> Neo4j -> graph agent.
#   ./run.sh          prepare and print the walkthrough      ./run.sh --auto   run it unattended
# The remote model (Scout: tool calling + JSON mode) extracts the graph and drives the agent. No GPU.
source "$(cd "$(dirname "$0")/../../.." && pwd)/common/lib.sh"
UC="$(cd "$(dirname "$0")" && pwd)"
source "$UC/../lib/steps.sh"
lab_mode "$@"
require_login
cd "$REPO_ROOT"
ensure_ns "$NS_DATA"
py_env
R="$(rel "$(render_dir "$UC/manifests")")"
S="$(rel "$UC/scripts")"
export NEO4J_URI=bolt://localhost:17687 NEO4J_USER=neo4j NEO4J_PASSWORD=change-me-neo4j-pw   # matches 01-neo4j.yaml

step_sh "Load the lab environment in your shell" "Venv + LLM_* + the Neo4j connection used through the port-forward." \
  "source .venv/bin/activate; set -a; source .env; source common/env.sh; set +a; export NEO4J_URI=bolt://localhost:17687 NEO4J_USER=neo4j NEO4J_PASSWORD=change-me-neo4j-pw"
step "Deploy Neo4j Community" "Single instance with a PVC, plus a Route to the Neo4j Browser." oc apply -f "$R/01-neo4j.yaml"
watch_step "Wait for Neo4j" \
  "1/1 Running in ~1 min. If it fails on file permissions under the restricted-v2 SCC, see the note at the top of 01-neo4j.yaml." \
  "oc get pods -n $NS_DATA -l app=neo4j -w" "oc rollout status deploy/neo4j -n $NS_DATA --timeout=10s" 300
pf_step "Port-forward Bolt" "Scripts talk Bolt to localhost:17687." "$NS_DATA" neo4j 17687:7687
step "Extract a knowledge graph from the disclosures with the LLM" \
  "Reads data/financial/*.md and asks the remote model for entities (companies, people) and relations (OWNS, DIRECTOR_OF, PAYS, LENDS_TO) as JSON; scores the result against the hand-built seed graph (precision/recall of triples)." \
  python "$S/extract_graph.py"
step "Load the graph into Neo4j" \
  "Loads the curated seed graph (swap in results/graph_extracted.json to use the LLM's version)." \
  python "$S/load_neo4j.py" --graph data/financial/graph_seed.json --reset
step_sh "Explore it in the Neo4j Browser" "Login neo4j / change-me-neo4j-pw. Try: MATCH p=(:Person)-[:DIRECTOR_OF]->(:Company)<-[:OWNS*1..3]-(:Company) RETURN p LIMIT 50" \
  "echo https://\$(oc get route neo4j-browser -n $NS_DATA -o jsonpath='{.spec.host}')"
step "Ask the graph agent a multi-hop question" \
  "The agent calls graph tools (neighbours, paths, effective ownership) and read-only Cypher; watch it chain 2-3 tool calls." \
  python "$S/graph_agent.py" --backend neo4j "Which directors of Halcyon Group Holdings are connected to companies that receive payments from group entities?"
step "Flat RAG vs GraphRAG on the graph QA set" \
  "Same questions, both approaches, judged by the remote model and grouped by hop count: Look at coverage (share of the gold entities the method surfaced) vs judged correctness per hop count. Live test (remote llama-scout-17b, 12 questions): at 3 hops GraphRAG surfaced far more of the needed entities (coverage 0.58 vs 0.17) but neither method produced a fully correct 3-hop answer; on this small corpus flat RAG was as good or better at 1-2 hops (judged correct 0.58 vs 0.50 overall). The graph helps retrieval; turning paths into complete answers is the hard part." \
  python "$S/compare_flat_vs_graph.py" --backend neo4j --judge
