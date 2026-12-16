# UC22 - Multi-agent supervisor pattern

Goal: a supervisor agent that plans, delegates to specialised sub-agents, resolves their results,
and returns one answer. Built with LangGraph against any OpenAI-compatible endpoint (vLLM on
OpenShift AI, or the AI Gateway from Day 2).

```
           +-------------+  transfer_to_research(instruction)
 task ---> | supervisor  | ------------------------------> research   (search_knowledge_base, read_document)
           |  (LLM with  | ------------------------------> code       (run_python, sandboxed subprocess)
           |  route tools)| -----------------------------> summarizer (count_words)
           +------+------+  <-- each result returns as the tool result of the transfer call
                  | finish(answer)
                  v
               answer + per-step trace (agent, instruction, tool calls, latency)
```

Reliability features (article #26): tool arguments are schema-validated and errors are fed back to
the model; unknown tools are rejected; the supervisor has a hard step budget and always terminates
with a summarizer answer.

## Prerequisites
- `.env` with `VLLM_URL`/`VLLM_API_TOKEN` (remote MaaS). Default model `llama-scout-17b` (tool calling verified). Override `LLM_*` in `common/env.local.sh` to use a local model.
- `data/policies/*.md` - the research agent's knowledge base (baked into the image).

## Walkthrough

`./run.sh` prepares the config (namespaces, Secrets from `.env`, rendered manifests in `rendered/`, image builds) and prints the steps below; run them yourself from the repo root. `./run.sh --auto` prepares and runs every step.

1. **Run the supervisor locally against the remote model**
   `python -m supervisor.cli (wrapped with env.sh)`
   Trace shows research (search_knowledge_base, read_document) -> code -> summarizer. Expected answer: Tier C hotel cap 180, meals 75/day, total 3060, cited [travel-policy.md]. Verified live on 2026-12-15 with llama-scout-17b.

2. **Deploy the supervisor**
   `oc apply -f rendered/10-config.yaml -f rendered/20-deployment.yaml -f rendered/30-service.yaml`
   Pods read LLM_* from Secret `remote-llm`; ConfigMap keys override it (UC38 points the agents at the LoRA model that way).

3. **Watch the rollout**
   `oc rollout status deploy/agent-supervisor -n ai-agents`
   2 replicas, both on the single node.

4. **Run a task through the API**
   `./verify.sh`
   Prints `PASS: all 3 sub-agents used`.

5. **Read logs and metrics**
   `oc logs ...; /metrics`
   supervisor_tasks_total, supervisor_agent_steps_total{agent}.

### Tool-calling reliability, seen live
Llama 4 Scout behind the MaaS endpoint sometimes writes tool calls as **text**
(`[read_document(name="travel-policy.md")`, sometimes without the closing bracket) instead of structured
`tool_calls`. Before the fix the research agent skipped reading and invented $100/$50 limits. `supervisor/llm.py`
`recover_text_tool_calls()` now parses such text safely (known tool names, literal arguments only, `ast.literal_eval`)
and marks the span `tool_calls.recovered_from_text`. Argument validation also caught a string `top_k` and the model
corrected itself. This is the article #26 "last mile" problem in practice.

## API (used by the prod app and the UC38 capstone)
`POST http://agent-supervisor.<NS_AGENTS>.svc:8080/v1/tasks` with `{"task": "...", "task_id": "optional"}`
returns `{"task_id","task","answer","steps":[{"agent","instruction","output","tool_calls":[{"tool","arguments","result_preview"}],"latency_ms"}],"supervisor_turns","routing_errors","latency_ms","model"}`.
`GET /healthz`, `/readyz`, `/metrics` (Prometheus: `supervisor_tasks_total`, `supervisor_task_seconds`,
`supervisor_agent_steps_total`). An `x-request-id` header is used as the task id if none is given.

## Tracing (feeds UC36)
Set `OTEL_EXPORTER_OTLP_ENDPOINT` (ConfigMap `agent-supervisor-config`) to an OTLP/HTTP collector.
Spans: `supervisor.run` > `supervisor.decide` / `agent.<name>` > `llm.chat` (gen_ai.* attributes,
token usage) and `tool.<name>`.

## Access control (feeds UC26)
Set `AGENT_POLICY_FILE=/opt/app/vendor/agent-policy.yaml` and every tool call is checked by the UC26
policy engine before execution; denials are returned to the agent as `DENIED by policy: ...`.

<!-- ui-walkthrough:start -->
## UI walkthrough

Follow these in the browser to see what the lab built. Replace `${APPS_DOMAIN}` with your cluster's apps domain (`common/detect-cluster.sh` writes it to `common/env.local.sh`); the generated `lab-guide.html` shows the links resolved.

1. **OpenShift console:** Console -> ai-agents -> Deployment agent-supervisor -> Environment tab. _(checked in the browser on the lab cluster)_
   - Open: `https://console-openshift-console.${APPS_DOMAIN}/k8s/ns/ai-agents/deployments/agent-supervisor`
   - What this step does: Shows how the supervisor is configured: which model it uses and that every tool call is checked by policy.
   - Look for: AGENT_POLICY_FILE and AGENT_AUDIT_LOG set (UC26), LLM settings from Secret remote-llm.
   - Expect: 1 replica (scaled down from 2 to fit the 250-pod node limit).
2. **Terminal (repo root):** Send a multi-step task to the supervisor.
   - What this step does: Sends a task that needs several agents, so you can see the supervisor delegate.
   - Input:

     ```bash
     oc port-forward -n ai-agents svc/agent-supervisor 18090:8080 & sleep 6; curl -s -X POST http://127.0.0.1:18090/v1/tasks -H 'Content-Type: application/json' -d '{"task":"Find the travel hotel limit and compute the max reimbursement for 2 people, 3 nights."}' | jq '{answer, agents: [.steps[].agent]}'; kill %1
     ```

   - Expect: Agents research + code; a cited answer (observed USD 3060 in testing).
3. **Jaeger UI (Tempo):** Jaeger UI -> Service agent-supervisor, Operation POST /v1/tasks -> Find Traces -> open the newest trace (the link pre-selects both). _(checked in the browser on the lab cluster)_
   - Open: `https://tempo-traces-jaegerui-ai-platform.${APPS_DOMAIN}/search?service=agent-supervisor&operation=POST%20%2Fv1%2Ftasks`
   - What this step does: The trace shows exactly how the supervisor split the work and where the time went.
   - Look for: supervisor.run -> agent.research / agent.code -> llm.chat and tool.* spans. (With Operation 'all' you mostly see GET /readyz health-check traces. The banner says Jaeger UI is deprecated in favour of the console's tracing plugin from the Cluster Observability Operator.)
   - Expect: ~23 spans; nearly all time in llm.chat.

<!-- ui-walkthrough:end -->

## Checkpoint
- [ ] Multi-agent supervisor pattern is working with 3+ sub-agents (verify.sh prints `PASS: all 3 sub-agents used`).
- [ ] Tool-calling reliability mitigations in place (argument validation, retries, step budget).
