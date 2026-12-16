# Day 6 — Advanced RAG, Data Registry and Document Intelligence

| UC | Directory | What you build |
|---|---|---|
| 19 | `uc19-graphrag/` | LLM graph extraction (scored against ground truth), Neo4j, a tool-calling graph agent, and flat-vs-graph comparison by hop count |
| 20 | `uc20-data-registry/` | Register 8 UC15–19 assets with purpose, schema, type, format, license, maturity and custom metadata; human search and agent discovery |
| 21 | `uc21-doc-intelligence/` | Tesseract and template baselines vs docling+LLM structured extraction vs (optional) GroundX on generated invoices |

Day 6 reuses `labs/day05-rag/lib/ragkit.py` (flat retrieval, LLM client, judge).

## Running Day 6 on this cluster
- No GPU is needed. The remote `llama-scout-17b` extracts graphs and invoice fields (JSON mode and `json_schema` both verified) and drives the tool-calling agents.
- In-cluster pieces in `ai-data`:

  | Component | Requests |
  |---|---|
  | Neo4j | 0.25 CPU / 1 Gi |
  | docling-serve CPU | 1 CPU / 4 Gi |

- UC20 uses the local registry backend: RHOAI 3.5.6 has no Data Registry component.
- **Workflow:** each `run.sh` prepares the lab and prints a numbered walkthrough; `--auto` runs it unattended.

Order: UC19 -> UC20 (registers the assets from Days 5-6) -> UC21. UC21 is independent; install `tesseract` and `poppler` locally to include the OCR baseline.

Data: `data/financial/` (disclosures, `graph_seed.json`, `graph_qa.jsonl`) and `data/invoices/` (generator plus ground truth).

## Standard RAG vs GraphRAG vs document extraction
| Question shape | Use | Why |
|---|---|---|
| "What does policy X say about Y?" One fact, one passage | Standard (hybrid) RAG | The answer sits in a single chunk; cheapest and fastest |
| "Who is connected to whom, through what?" Multi-hop, aggregation over entities | GraphRAG | Relationships span documents; chunks lose the joins, while graph traversal keeps them |
| "Give me the fields of this document as data" | Document extraction | The output is a record, not prose; you need layout fidelity and a schema, and retrieval is not the bottleneck |
Combine them: extracted records and graph facts can be registered (UC20) and become tools for the agents on Day 7.

What the live run on this cluster showed (UC19 step 9, 12 questions, remote llama-scout-17b): graph traversal
surfaced far more of the entities a 3-hop answer needs (coverage 0.58 vs 0.17 for flat RAG), but the model still
didn't compose complete 3-hop answers, and on this small corpus flat RAG matched or beat GraphRAG at 1-2 hops. Treat
the checkpoint "GraphRAG answers relationship questions that flat RAG cannot" as something to measure, not assume:
the graph fixes retrieval; answer composition needs a stronger model or explicit path-to-answer prompting.

## Day 6 Checkpoint
- [ ] GraphRAG answers relationship questions that flat RAG cannot (UC19)
- [ ] Data Registry is cataloguing assets and enabling discovery for both humans and agents (UC20)
- [ ] Document intelligence pipeline extracts structured data from complex layouts (UC21)
- [ ] You understand when to use standard RAG vs. GraphRAG vs. document extraction (table above)
