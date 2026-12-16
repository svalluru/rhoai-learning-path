# Synthetic financial disclosures (GraphRAG corpus, UC19)

Fictional company: Halcyon Group Holdings plc. Any resemblance to real entities is coincidental.
The facts are spread across four documents on purpose, so relationship questions need multi-hop reasoning (e.g. director -> family member -> supplier -> subsidiary).

- `*.md` — disclosure excerpts (annual report, governance report, related-party note, subsidiary filing)
- `graph_seed.json` — ground-truth entities and relations, used to evaluate LLM extraction and to run the graph lab without an extraction step
- `graph_qa.jsonl` — `{question, answer, hops, entities}` relationship questions
