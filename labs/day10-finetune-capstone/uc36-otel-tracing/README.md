# UC36 — Distributed tracing for agentic workflows with OpenTelemetry

**Goal:** trace one user request through the supervisor, the sub-agents, tool calls, LLM inference and
the response, then use the trace to find bottlenecks and failures.

Plan checkpoint: *Distributed tracing shows full request flow through the agentic stack.*

## Architecture
```
agent-supervisor (UC22, OTLP/HTTP :4318) ─┐
vLLM (--otlp-traces-endpoint, gRPC :4317) ─┼─> OpenTelemetryCollector "otel" ──> TempoMonolithic "traces" ──> Jaeger UI
prod app (OTLP)                           ─┘          └─ spanmetrics ─> Prometheus (:8889) ─> Day 4 dashboards
```
- `manifests/10-tempo.yaml`: `TempoMonolithic` with PV storage and the Jaeger UI route.
- `manifests/20-otel-collector.yaml`: OTLP receivers, memory limiter, batching, export to Tempo, and the **spanmetrics**
  connector. The connector turns spans into RED metrics broken down by `agent.name`, `tool.name` and `gen_ai.request.model`.
- `manifests/30-monitoring.yaml`: a ServiceMonitor for span metrics, and a NetworkPolicy that accepts OTLP from any namespace.

The UC22 supervisor is already instrumented (`supervisor/tracing.py`). Its spans are `supervisor.run`,
`supervisor.decide`, `agent.<name>`, `tool.<name>` and `llm.chat`. This lab only sets
`OTEL_EXPORTER_OTLP_ENDPOINT` in the `agent-supervisor-config` ConfigMap and restarts the pod. Nothing
in UC22 is rewritten.

## Prerequisites
**Not installed yet:** Red Hat build of OpenTelemetry and Tempo Operator (`HAS_OTEL=false`, `HAS_TEMPO=false`). Install them with the Day 1 UC1 platform add-ons, then re-run `common/detect-cluster.sh`. Span metrics in Prometheus need user-workload monitoring (UC13).

## Walkthrough

`./run.sh` prepares the config (namespaces, Secrets from `.env`, rendered manifests in `rendered/`, image builds) and prints the steps below; run them yourself from the repo root. `./run.sh --auto` prepares and runs every step.

1. **Deploy Tempo**
   `oc apply -f rendered/10-tempo.yaml`
   Needs the Tempo Operator (not installed yet: Day 1 UC1 add-ons).

2. **Deploy the OpenTelemetry Collector**
   `oc apply -f rendered/20-otel-collector.yaml`
   Needs the Red Hat build of OpenTelemetry. Service otel-collector:4317/4318.

3. **Span metrics + OTLP network policy**
   `oc apply -f rendered/30-monitoring.yaml`
   

4. **Point the UC22 supervisor at the collector**
   `oc patch cm agent-supervisor-config ...`
   

5. **Send one traced task**
   `curl .../v1/tasks`
   

6. **Read the trace**
   `python scripts/trace_summary.py --tempo http://127.0.0.1:13200`
   Most time in llm.chat spans (remote model); the remote side itself is not traced.

## What to look for
- Usually `llm.chat` dominates self time (about 70% in the sample). The fixes are a smaller or faster model
  (UC14), speculative decoding (UC10), or fewer supervisor turns.
- When a tool span (for example `tool.search_policies`) is slow, the trace tells retrieval latency apart from model latency.
- Errored spans such as `tool.run_python` [ERROR] show where an agent quietly recovered from a failure.
- PromQL over span metrics:
  `histogram_quantile(0.95, sum by (le, agent_name) (rate(duration_milliseconds_bucket[5m])))`.
  **VERIFY:** the metric name prefix (`traces_spanmetrics_` or none) depends on the collector version.

## VERIFY
- Tempo Service name (`tempo-traces`) and labels for your operator version (operators not installed yet, so not checked).
- Whether the vLLM image includes OpenTelemetry for `--otlp-traces-endpoint`.


## Seen on the lab cluster

- The Tempo operator warns that a TempoMonolithic without multi-tenancy "is not supported on OpenShift"
  (no authn/authz on ingest or query). Fine for this lab; for anything real use the RHOAI-managed Tempo
  that UC13's DSCI patch creates in `redhat-ods-monitoring`, or a multi-tenant TempoStack.
- `trace_summary.py` defaults to `--root "POST /v1/tasks"` so it skips the supervisor's /readyz probe
  traces (the newest trace is usually a probe).
- Measured trace: 23 spans, 17.3 s end-to-end, ~100% of self time in 9 `llm.chat` spans (remote Scout).

<!-- ui-walkthrough:start -->
## UI walkthrough

Follow these in the browser to see what the lab built. Replace `${APPS_DOMAIN}` with your cluster's apps domain (`common/detect-cluster.sh` writes it to `common/env.local.sh`); the generated `lab-guide.html` shows the links resolved.

1. **OpenShift console:** Console -> ai-platform -> TempoMonolithic traces. _(checked in the browser on the lab cluster)_
   - Open: `https://console-openshift-console.${APPS_DOMAIN}/k8s/ns/ai-platform/tempo.grafana.com~v1alpha1~TempoMonolithic/traces`
   - What this step does: Tempo stores the traces the agents send; this confirms the trace backend is up.
   - Look for: Ready; Jaeger UI enabled.
   - Expect: Ready. (The operator warns it is unsupported without multi-tenancy; fine for the lab.)
2. **Jaeger UI (Tempo):** Jaeger UI -> service agent-supervisor, operation POST /v1/tasks -> Find Traces -> open one. _(checked in the browser on the lab cluster)_
   - Open: `https://tempo-traces-jaegerui-ai-platform.${APPS_DOMAIN}/search?service=agent-supervisor&operation=POST%20%2Fv1%2Ftasks`
   - What this step does: The trace view shows one request across supervisor, agents, model calls and tools, with timings.
   - Look for: The span tree: supervisor.run -> agent.research / agent.code -> llm.chat (with gen_ai.* attributes) and tool.* spans.
   - Expect: 23 spans, 17.3 s; ~100% of self time in 9 llm.chat spans.

<!-- ui-walkthrough:end -->
