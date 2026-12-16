# UC23 - Refactor a monolithic prompt into a modular agentic workflow

Goal: measure, not assume, the benefit of splitting one do-everything prompt into specialised modules
with typed handoffs (article #37).

Task: IT-ticket triage producing one JSON contract
(`category`, `priority`, `escalate`, `summary`, `reply`) for 12 labelled tickets in `data/tickets.jsonl`.

| Variant | Design |
|---|---|
| monolithic | One system prompt asks for classification, prioritisation, summary and reply in one JSON object. |
| modular | `classify` (few-shot, small JSON) -> deterministic schema validator (retries only the failed module once) -> `summarize` -> `draft_reply` (gets classification + summary as typed input). |

Metrics: schema-valid rate, per-field accuracy, task success (valid and category/priority/escalate all
correct), latency mean/p95, LLM calls per ticket, and optional LLM-judge reply quality (`--judge`).
`--guided` turns on vLLM `guided_json` structured outputs for the JSON parts - run with and without
to see how much of the reliability gap structured decoding closes on its own.

## Walkthrough

`./run.sh` prepares the config (namespaces, Secrets from `.env`, rendered manifests in `rendered/`, image builds) and prints the steps below; run them yourself from the repo root. `./run.sh --auto` prepares and runs every step.

1. **Compare both designs (12 tickets x 2 runs)**
   `python scripts/compare.py --runs 2`
   Table of schema_valid_rate, category/priority/escalate accuracy, task_success_rate, latency, calls per ticket.
   Live run with llama-scout-17b (12 tickets x 2): both 100% schema-valid; task success 0.67 vs 0.67;
   modular better on escalation (1.00 vs 0.92), slightly worse on category (0.92 vs 1.00); modular costs
   3.1 calls/ticket and +0.8 s mean latency (2.43 s vs 1.66 s).

2. **Repeat with guided decoding**
   `python scripts/compare.py --guided`
   vLLM guided_json passes through the MaaS gateway (checked live). Schema validity stays at 100% for
   both (Scout was already valid); accuracy does not improve - in the live run modular task success was
   0.58 vs 0.67 monolithic. Guided decoding fixes *format*, not *judgement*.

3. **Optional LLM judge**
   `python scripts/compare.py --judge`
   Adds reply_quality_1to5.

## What to look for
- With a strong tool-calling model (Scout) the monolithic prompt is already schema-valid, so modular's
  advantage shrinks to specific fields (escalation) while it always costs 3-4x the calls and more latency.
  Modular's reliability gain shows up more with smaller/weaker models: point `LLM_MODEL` at the local
  UC4 Granite (`LOCAL_LLM_*`) and compare. Decide per use case whether the gain is worth the calls;
  parallelising `summarize` with `classify` recovers some latency.
- Run-to-run variance (`--runs 3`) is often larger for the monolithic prompt.

<!-- ui-walkthrough:start -->
## UI walkthrough

Follow these in the browser to see what the lab built. Replace `${APPS_DOMAIN}` with your cluster's apps domain (`common/detect-cluster.sh` writes it to `common/env.local.sh`); the generated `lab-guide.html` shows the links resolved.

1. **Terminal (repo root):** Compare one big prompt with the modular workflow.
   - What this step does: Measures whether splitting one big prompt into specialised steps really improves reliability, on your own tasks.
   - Input:

     ```bash
     Run the steps from labs/day07-agents/uc23-modular-workflow/README.md
     ```

   - Expect: Both modes 100% schema-valid; task success 0.67 for both (the README reports the measured result, not 'modular always wins').

<!-- ui-walkthrough:end -->

## Checkpoint
- [ ] You can explain when modular agentic workflows outperform monolithic prompts (and when they don't), with your own numbers.
