# UC14 — Model Selection Matrix for Agentic Workloads

**Goal:** choose the model for the Day 7 agents with data. Compare 3–4 candidates on tool-calling accuracy, reasoning, latency, cost per 1K tokens and context window, then apply hard requirements and weights.

## Inputs
- `models.yaml`: four candidates. Three are remote MaaS models from `.env`: `llama-scout-17b` (tool calling), `deepseek-r1-distill-qwen-14b` (reasoning) and `llama-31-70b-cpu` (slow, sampled). The fourth is UC4's local Granite, included when port-forwarded and skipped with a hint otherwise. The evaluator reads each model's served context window from `GET /v1/models` (`max_model_len`); Scout reports 131072 and DeepSeek 32768. Remote prices are placeholders: edit them.
- Smoke run on the remote models (3 cases): Scout 100% tool selection and arguments, p50 1.3 s. DeepSeek-R1 made 0 tool calls (this endpoint does not return tool calls for it) and has a p50 of 17.6 s, because it reasons before answering.
- `data/eval/tools.json` + `tool_calling.jsonl`: 6 banking tools and 20 cases, including two that must not call any tool.
- `data/eval/reasoning.jsonl`: 12 short arithmetic and logic questions.

The vLLM serving runtime must have tool calling enabled (`--enable-auto-tool-choice --tool-call-parser granite`, or `llama3_json` for Llama), otherwise tool selection scores 0.

## Walkthrough
`./run.sh` does the plumbing (venv only; no cluster objects) and prints these steps for you to run; `./run.sh --auto` runs them unattended. Run the commands from the repo root, in one shell.

1. **Load the lab environment in your shell**
   Exports REMOTE_* (from .env) and LOCAL_* used by models.yaml.
   ```bash
   source .venv/bin/activate; set -a; source .env; source common/env.sh; set +a
   ```
2. **Port-forward the local Granite to include it (separate terminal, leave running)**
   Without it the local candidate is skipped with a hint.
   ```bash
   oc port-forward -n ai-models deploy/granite-3-1-8b-instruct-predictor 18080:8080
   ```
3. **Smoke run: 3 cases per model**
   Proves every endpoint answers before the full run. Expect Scout to call tools, DeepSeek-R1 to return none (reasoning model; ~20 s per answer), the CPU 70B to be slow.
   ```bash
   python labs/day04-eval-cost-obs/uc14-model-selection/scripts/evaluate_models.py --limit 3
   ```
4. **Full evaluation (tool selection, arguments, JSON validity, reasoning, latency)**
   About 20 tool-calling + reasoning cases per model; the CPU model samples 4 (max_cases). Writes results/model_eval.json with per-case detail.
   ```bash
   python labs/day04-eval-cost-obs/uc14-model-selection/scripts/evaluate_models.py
   ```
5. **Build the weighted decision matrix**
   Applies weights and hard requirements from models.yaml; writes results/model_matrix.md with the ranking and a failure analysis. Edit the cost placeholders for the remote models first.
   ```bash
   python labs/day04-eval-cost-obs/uc14-model-selection/scripts/build_matrix.py
   ```
6. **Read it**
   Pick the model for the Day 7 agents; Scout is the default in common/env.sh (LLM_MODEL).
   ```bash
   cat labs/day04-eval-cost-obs/uc14-model-selection/results/model_matrix.md
   ```

## Output
`results/model_matrix.md` contains the ranked table (tool selection, tool args, valid JSON, reasoning, p50/p95 latency, cost, context, weighted score), any disqualification reasons, a recommendation, and the failing tool-call cases per model. Keep it as the documented decision record for Day 7.

Reading the matrix:
- Tool selection and argument accuracy dominate agent reliability; this is the "last-mile" problem from the Day 7 pre-reading.
- A quantised or smaller model that clears the hard requirements is often the right choice for sub-agents. Keep the strongest model for the supervisor.

## Checkpoint
- [x] You have a documented model selection matrix for agentic work
