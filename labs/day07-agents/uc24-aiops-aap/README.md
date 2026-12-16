# UC24 - AI-driven AIOps workflow with Ansible Automation Platform

Goal: an agent that receives infrastructure alerts, classifies the incident, recommends a remediation,
and triggers an Ansible job template - with guardrails on what it is allowed to run.

```
Alertmanager --webhook--> aiops-agent (/v1/alerts) --LLM--> category, severity, cause, confidence
     |                                   |
     |                       remediation/catalog.yaml  (fixed list: category -> job template,
     |                                   |              extra_vars from labels, risk, approval)
     |                     launch | await_approval
     |                                   v
     +--> EDA rulebook (alt path)   AAP controller API  POST /api/controller/v2/job_templates/<id>/launch/
```

Safety design
- The LLM chooses only a catalog category; unknown output becomes `unknown` (read-only diagnostics).
- `risk: high` entries (GPU node drain, security incidents) and low-confidence classifications are
  returned as `await_approval` instead of launched.
- Dry run by default (`AIOPS_EXECUTE=false`): the agent logs the exact AAP call it would make.

## Contents
| Path | Purpose |
|---|---|
| `data/alerts/*.json` | 6 simulated alerts: OOM crashloop, node disk, cert expiry, LLM TTFT saturation, GPU Xid 79, auth-failure burst |
| `scripts/aiops_agent.py` | classifier + decision policy + AAP client; CLI or webhook server |
| `scripts/setup_aap.py` | creates project, inventory, job templates in AAP (idempotent; dry run by default) |
| `playbooks/` | remediation playbooks (`kubernetes.core`), plus `ai-triage.yml` used by EDA |
| `rulebooks/aiops-rulebook.yml` | EDA: deterministic rule for known alerts, LLM triage for the rest |
| `manifests/` | agent build/deploy, AAP secret, remediator SA + RBAC, AlertmanagerConfig |

## Prerequisites
- Remote model from `.env` (JSON mode verified).
- AAP is **not installed** on this cluster (`HAS_AAP=false`): the lab runs in dry-run mode. With AAP 2.5+: `AAP_URL`, `AAP_TOKEN` (AAP 2.4: `AAP_API_PREFIX=/api/v2`), `AIOPS_EXECUTE=true`.
- Alertmanager routing needs user-workload monitoring (UC13).

## Walkthrough

`./run.sh` prepares the config (namespaces, Secrets from `.env`, rendered manifests in `rendered/`, image builds) and prints the steps below; run them yourself from the repo root. `./run.sh --auto` prepares and runs every step.

1. **Triage the 6 sample alerts locally**
   `python scripts/aiops_agent.py --alerts data/alerts`
   e.g. KubePodCrashLooping -> pod_crashloop_oom (conf 0.9) -> 'AIOps - Restart crashlooping workload'. AAP is not installed here, so every launch is a dry run that records the exact AAP API call (verified live).

2. **Inspect the decision log**
   `jq ... results/uc24-decisions.jsonl`
   classification, job template, extra_vars, aap.dry_run=true.

3. **Show the AAP objects the agent expects**
   `python scripts/setup_aap.py`
   Dry run; add --execute with AAP_URL/AAP_TOKEN.

4. **Deploy the webhook service**
   `oc apply -f rendered/20-deployment.yaml`
   Reads LLM_* from Secret remote-llm.

5. **Wait for it**
   `oc rollout status deploy/aiops-agent`
   

6. **Send a simulated Alertmanager webhook**
   `jq ... | oc exec -i deploy/aiops-agent -- python ...`
   Same decision as the local run. The AlertmanagerConfig step appears once user-workload monitoring is enabled (UC13).

## Checkpoint
- [ ] AIOps agent classifies incidents and triggers Ansible remediation (dry run, then live).
