# LogQL queries for agent audit trails (LokiStack, application tenant)

With the `parse-json` filter, fields arrive under `structured.*`. Without it, use `| json` on the raw line.

```logql
# All audit events from AI namespaces
{kubernetes_namespace_name=~"ai-agents|ai-prod"} |= `agent.audit` | json

# 1. WHAT did agent "research" do in the last hour?
{kubernetes_namespace_name="ai-agents"} |= `agent.audit` | json | actor_agent="research"
  | line_format "{{.what_action_type}} {{.what_name}} -> {{.outcome_status}}"

# 2. WHY: reasons behind every denied or blocked action
{kubernetes_namespace_name=~"ai-.*"} |= `agent.audit` | json | outcome_status=~"denied|blocked"
  | line_format "{{.actor_agent}} {{.what_name}}: {{.why_reason}} ({{.outcome_summary}})"

# 3. DATA: every access to confidential or restricted data
{kubernetes_namespace_name=~"ai-.*"} |= `agent.audit` |~ `"classification": "(confidential|restricted)"`

# 4. OUTCOME: a full session replay
{kubernetes_namespace_name=~"ai-.*"} |= `agent.audit` | json | correlation_session_id="sess-1234abcd"

# Metrics: denied actions per agent (alert if they spike, which suggests a prompt-injection campaign)
sum by (actor_agent) (count_over_time({kubernetes_namespace_name=~"ai-.*"} |= `agent.audit` | json
  | outcome_status="denied" [15m]))

# Jump from an audit event to its trace (UC36): copy correlation_trace_id into Jaeger/Tempo
{kubernetes_namespace_name="ai-agents"} |= `agent.audit` | json | correlation_trace_id!=""
```

To query from a script, use `scripts/audit_report.py --loki https://<gateway-route>/api/logs/v1/application --token $(oc whoami -t)`.
