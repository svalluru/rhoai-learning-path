# UC37 — Agent audit trails: four questions for Fullsend observability

**Goal:** make every agent action answer four questions: *what did it do, why, what data did it
touch, and what was the outcome.* Then profile a secured pipeline end to end to see what the
security layers cost.

Plan checkpoint: *Agent audit trails answer the four Fullsend questions.*

## The event contract (`audit/schema.json`, v1.0)
| Question | Field | Example |
|---|---|---|
| 1. What | `what.action_type`, `what.name`, `what.parameters` (redacted) | `tool_call` / `get_ticket` / `{"ticket_id": "INC004211"}` |
| 2. Why | `why.reason`, `why.plan_step`, `why.policy_refs` | "fetch ticket referenced by user", `TOOL-POLICY:get_ticket` |
| 3. Data accessed | `data_accessed[]`: `resource`, `classification`, `record_count`, `access` | `servicenow://incident/INC004211` [confidential] |
| 4. Outcome | `outcome.status` (success, denied, blocked or error), `summary`, `latency_ms`, `side_effects` | `denied`: "url not in allowlist" |
| Who / correlation | `actor.{agent, service_account, on_behalf_of, model}`, `correlation.{session_id, request_id, trace_id, span_id}` | `trace_id` links to the UC36 Tempo trace |
| Integrity | `chain.{id, seq, prev_hash, hash}` | A SHA-256 hash chain per process. Edits and deletions are detected |

`action_type` takes one of `request`, `llm_call`, `tool_call`, `retrieval`, `guardrail_check`,
`policy_decision`, `delegation` or `response`.

## Library usage (prod app, UC22 agents)
```python
from audit import AuditLogger
audit = AuditLogger(agent="research", model="granite-3-1-8b-instruct")   # JSON lines to stdout
with audit.action("retrieval", "vector_search:policies", reason="ground answer in policy",
                  session_id=sid, on_behalf_of=user, parameters={"top_k": 5}) as ev:
    chunks = search(...)
    ev.accessed("pgvector://ai-data/policies", classification="internal", record_count=len(chunks))
    ev.success(f"{len(chunks)} chunks")
# On an exception: status=error, the error is recorded, and the exception is re-raised. Latency is always measured.
```
Secrets, bearer tokens, AWS and GitHub keys, SSNs and card numbers are redacted from parameters and
summaries before they're written. Keys named like `password`, `token` or `api_key` are masked outright.

## Walkthrough

`./run.sh` prepares the config (namespaces, Secrets from `.env`, rendered manifests in `rendered/`, image builds) and prints the steps below; run them yourself from the repo root. `./run.sh --auto` prepares and runs every step.

1. **Read the schema and logger**
   `jq '.properties|keys' audit/schema.json`
   

2. **Run the demo pipeline locally and report**
   `python scripts/demo_pipeline.py; python scripts/audit_report.py --file ...`
   Four questions per session; hash chain 'intact' (verified).

3. **Tamper with one event**
   `sed '5s/success/denied/' ...`
   'TAMPERED/INCOMPLETE: seq 5: content hash mismatch' (verified).

4. **Run it in-cluster**
   `oc apply -f rendered/20-audit-demo-job.yaml`
   Audit events go to the pod log.

5. **Report from pod logs**
   `python scripts/audit_report.py --oc-logs ai-agents/job/audit-demo`
   Works without Loki.

6. **(with UC26) Real agent policy decisions**
   `oc exec deploy/agent-supervisor -- tail /tmp/agent-audit.jsonl`

## Shipping and querying (LokiStack)
Agents only need to write to stdout. A cluster admin sets up collection once: see
`manifests/platform-admin/` (LokiStack with 365-day retention, and a ClusterLogForwarder with an
audit-only pipeline you can point at a SIEM). Query examples are in `logql.md`. Run the report
straight from Loki with `--loki`.

## Design notes
- Audit is not tracing. Traces (UC36) are sampled, short-lived and built for performance work. Audit
  events are complete, kept long and tamper-evident. `trace_id` connects the two.
- Hash chains detect tampering but can't prevent it. For stronger guarantees, ship to WORM or
  object-locked storage, or a SIEM, and anchor the chain heads periodically.

<!-- ui-walkthrough:start -->
## UI walkthrough

Follow these in the browser to see what the lab built. Replace `${APPS_DOMAIN}` with your cluster's apps domain (`common/detect-cluster.sh` writes it to `common/env.local.sh`); the generated `lab-guide.html` shows the links resolved.

1. **OpenShift console:** Console -> ai-agents -> Jobs -> audit-demo -> Logs. _(checked in the browser on the lab cluster)_
   - Open: `https://console-openshift-console.${APPS_DOMAIN}/k8s/ns/ai-agents/jobs`
   - What this step does: Audit events answer what the agent did, why, which data it touched and what happened.
   - Look for: One JSON audit event per line: what, why, data_accessed, outcome, plus a hash chain.
   - Expect: Outcomes success 17 / denied 1 / blocked 2; the report says the chain is intact.
2. **Terminal (repo root):** Tamper with one event and verify again.
   - What this step does: Shows that the audit trail is tamper-evident: changing one event breaks the hash chain.
   - Input:

     ```bash
     Run the 'tamper' step from labs/day10-finetune-capstone/uc37-audit-trails/README.md
     ```

   - Expect: seq 5: content hash mismatch (event modified).

<!-- ui-walkthrough:end -->
