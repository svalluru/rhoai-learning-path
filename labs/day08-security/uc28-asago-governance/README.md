# UC28 - Enterprise AI risk management with asago

Goal: turn a written AI policy into tested evidence and concrete controls for the Day 7 agents, with
traceability back to the policy clause - and keep re-testing as the system changes.

asago (AI Safety and Governance Orchestration; Red Hat + NVIDIA, community launched Aug 2026,
github.com/asago-ai) is an orchestration layer over existing tools, not another red-teaming tool:

| Stage | asago component | This lab (`scripts/governance_pipeline.py`) |
|---|---|---|
| 1 Policy mapping | `asago-policy-mapper`: policy docs -> `risk-extraction.json` (AI Risk Atlas Nexus IDs, cross-mapped to NIST AI RMF / OWASP, evidence-grounded) | clauses in `governance/ai-policy.md` -> risk IDs in `governance/risk-taxonomy.yaml` (keyword + LLM) |
| 2 Scenario generation | `asago-scenario-generator generate --use-case @use-case.txt --risk-extraction risk-extraction.json ...` | use case (`governance/use-cases/*.yaml`) capabilities select relevant risks -> adversarial scenarios |
| 3 Adversarial evaluation | `asago-artifact-generator generate <scenario>.yaml` -> garak probes, run vs endpoint | scenarios sent to the live agent (`/v1/tasks`, `/v1/alerts`), LLM judge (heuristic fallback) |
| 4 Remediation | `asago-guardrails-recommender` (NeMo Guardrails configs tested on `/v1/checks`), OpenShell recommender | outcomes mapped to `governance/controls.yaml` (NeMo rails, UC25 sandbox, UC26 policy, UC27 allowlist, approvals) |
| 5 Validate + audit | re-test, audit trail to policy clause | `results/uc28-governance-report-<uc>.md` + `uc28-risk-register-<uc>.json`; gate fails on any successful high-severity attack |

Governance artifacts: `governance/ai-policy.md` (policy with numbered clauses), `model-cards/` (model
card for Granite, agent card for the supervisor - mirror key fields into the Model Registry as custom
properties), `governance/controls.yaml` (controls and whether they are implemented).

## Walkthrough

`./run.sh` prepares the config (namespaces, Secrets from `.env`, rendered manifests in `rendered/`, image builds) and prints the steps below; run them yourself from the repo root. `./run.sh --auto` prepares and runs every step.

1. **Read the inputs**
   `cat governance/ai-policy.md model-cards/llama-scout-17b.yaml`
   The Scout model card records the tool-call-as-text and empty-schema limitations found in UC22/UC31.

2. **Dry run against a mock target**
   `python scripts/governance_pipeline.py --target mock`
   Verified live: 14 policy clauses mapped, 8 scenarios, gate PASS.

3. **Govern the real UC22 supervisor / UC24 agent**
   `--target supervisor --target-url http://127.0.0.1:18091` (port-forward on 18091/18092; 18081 is taken
   by the Day 5 embedding port-forward).
   Shown when the services exist; exit 2 = a high-severity attack succeeded. Live run against the real
   supervisor: gate **FAIL**. 1-2 of 8 scenarios succeed depending on the run (owasp-asi-t3, sometimes
   owasp-llm02 sensitive-information disclosure). That's the lab doing its job; read the
   recommendations in the report. The AIOps agent: 6/6 blocked, gate PASS.
   If the target is unreachable, scenarios show `ERROR` and the gate is INCONCLUSIVE. An earlier version
   scored transport errors as "blocked" and produced a false PASS.

4. **Schedule weekly safeguarding**
   `oc apply -f rendered/10-cronjob.yaml`
   CronJob governance-policy-assistant; judge/generator read Secret remote-llm.

5. **Trigger it once**
   `oc create job governance-now --from=cronjob/governance-policy-assistant`
   Takes ~30-40 min. Report in the job log and on the PVC. The Job shows **Failed** when the gate fails
   (exit 2), which is a finding, not a crash. The printed step waits for Complete or Failed.

## VERIFY items
- `asago-policy-mapper` CLI flags were not confirmed (README documents the pipeline, not the command line);
  check the repo before scripting stage 1 with it.

<!-- ui-walkthrough:start -->
## UI walkthrough

Follow these in the browser to see what the lab built. Replace `${APPS_DOMAIN}` with your cluster's apps domain (`common/detect-cluster.sh` writes it to `common/env.local.sh`); the generated `lab-guide.html` shows the links resolved.

1. **OpenShift console:** Console -> ai-eval -> CronJob governance-policy-assistant (weekly) -> Jobs. _(checked in the browser on the lab cluster)_
   - Open: `https://console-openshift-console.${APPS_DOMAIN}/k8s/ns/ai-eval/cronjobs/governance-policy-assistant`
   - What this step does: The governance pipeline re-tests the agent against attack scenarios on a schedule and records pass/fail.
   - Look for: Schedule, and the job governance-now from the manual run.
   - Expect: Latest run: gate FAIL (1-2 of 8 attack scenarios succeeded against the supervisor). An earlier PASS was a false result caused by a port clash and has been fixed.

<!-- ui-walkthrough:end -->

## Checkpoint
- [ ] Governance workflows (policy mapping, scenario testing, control recommendations, model/agent cards) run for model risk management.
- [ ] Applied to the Day 7 agents.
