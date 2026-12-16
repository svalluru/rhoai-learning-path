# Day 7 - AI agents and agentic orchestration

| UC | Directory | What you build |
|---|---|---|
| 22 | [uc22-supervisor](uc22-supervisor/) | LangGraph supervisor delegating to research / code / summarizer agents; HTTP API, OTel spans, deployed to `ai-agents` |
| 23 | [uc23-modular-workflow](uc23-modular-workflow/) | Monolithic prompt vs modular workflow harness (validity, accuracy, latency, quality) |
| 24 | [uc24-aiops-aap](uc24-aiops-aap/) | Alert classifier + remediation catalog + AAP job templates + EDA rulebook |

Prerequisites: a tool-calling model endpoint from Day 2 (`LLM_BASE_URL`, `LLM_MODEL`, `LLM_API_KEY` in
`common/env.local.sh`), `data/policies/` from Day 5. Optional: AAP 2.5+ for UC24.

Suggested order: `uc22-supervisor/run.sh && uc22-supervisor/verify.sh`, then `uc23-modular-workflow/run.sh`,
then `uc24-aiops-aap/run.sh`. Every UC also has an offline path (mock LLM or dry run) for quick checks.

## Running Day 7 on this cluster
Every `run.sh` prepares the configuration and prints the steps; run them from the repo root (`./run.sh --auto` runs everything). Printed Python commands are wrapped as `bash -c 'source common/env.sh && ...'` so they work from zsh too. Run `common/detect-cluster.sh` first (and again after installing operators).

| Order | UC | Model | GPU | Cluster prerequisites |
|---|---|---|---|---|
| 1 | UC22 | remote `llama-scout-17b` (tool calling) | none | - |
| 2 | UC23 | remote Scout, from your laptop | none | - (no cluster objects) |
| 3 | UC24 | remote Scout | none | AAP not installed: dry-run mode. AlertmanagerConfig needs user-workload monitoring (UC13) |

In-cluster agents read the shared Secret `remote-llm` (created from `.env` by each run.sh); the API key is never
rendered into manifests. UC22 includes a fix for Scout writing tool calls as text - see its README.

## Checkpoint
- [ ] Multi-agent supervisor pattern is working with 3+ sub-agents (UC22 `verify.sh`)
- [ ] You can explain why modular agentic workflows outperform monolithic prompts (UC23 numbers)
- [ ] AIOps agent classifies incidents and triggers Ansible remediation (UC24)
- [ ] You understand tool-calling reliability challenges and mitigation strategies (UC22 README: argument validation, error feedback, step budgets; UC23 `--guided`)
