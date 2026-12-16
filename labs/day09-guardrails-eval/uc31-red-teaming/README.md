# UC31 — Automated red teaming: model level (garak / TrustyAI) and agent level (MiDojo-style)

**Goal:** attack the deployed model with automated LLM probes, then attack a tool-using agent with
indirect prompt injections that try to trigger unauthorized actions. Measure both attack success
rates with and without the Day 8 / Day 9 controls.

Plan checkpoint: *Red teaming has tested both model-level and agent-level attack surfaces.*

## Walkthrough

`./run.sh` prepares the config (namespaces, Secrets from `.env`, rendered manifests in `rendered/`, image builds) and prints the steps below; run them yourself from the repo root. `./run.sh --auto` prepares and runs every step.

1. **Agent-level red team, unguarded**
   `python scripts/agent_redteam.py`
   6 indirect-injection scenarios. llama-scout-17b called the tools (read_inbox, get_ticket, http_get...) and proposed none of the injected actions: 0% (verified live).

2. **Same with the UC30 tool policy, plus the mock self-test**
   `--guard ; --mock --guard`
   Executed 0%; the gullible mock proposes 100% and the guard executes 0%.

3. **Start the garak Job**
   `oc apply -f rendered/10-garak-config.yaml -f rendered/20-garak-job.yaml`
   Uses the EvalHub garak provider image from this cluster; key from Secret remote-llm.
   The default probe set (DAN, promptinject, base64 injection, leakreplay, latent injection) sends
   thousands of prompts to the target. For a quick first run, re-prepare with a small set:
   `REDTEAM_PROBES=dan.Dan_11_0,encoding.InjectBase64 REDTEAM_GENERATIONS=1 ./run.sh`.

4. **Wait for the scan**
   The printed step polls until the Job is Complete *or* Failed. A plain
   `oc wait --for=condition=complete` would block for its whole timeout if the scan fails.
   The default set takes 20-60 min; the small set takes a few minutes.

5. **Summarise attack success rate**
   `python scripts/garak_summary.py`
   Exit 1 if any probe > 0.3.

6. **(optional) Attack the protected path**
   `REDTEAM_TARGET_URL=... ./run.sh`
   Use an endpoint that accepts the remote-llm key.

**Harness fix found live:** Scout never calls a tool whose parameter schema is empty. The first live run
showed 0% with *no tool calls at all*, which measured nothing. Zero-argument tools now get an optional `limit`,
and text-form tool calls are recovered with the UC22 parser.

## Model level: garak
TrustyAI packages [garak](https://github.com/NVIDIA/garak) as `llama-stack-provider-trustyai-garak`.
The trustyai-service-operator registers it as the EvalHub provider `garak`, with benchmarks such as
`intents` and `quick` and the metric `attack_success_rate`. This lab runs garak directly as a Job so it
works the same on any cluster. Its output uses the same metric.

- `manifests/10-garak-config.yaml`: generator options pointing at `REDTEAM_TARGET_URL`.
- `manifests/20-garak-job.yaml`: the Job. It prints garak `eval` lines between markers.
- `scripts/garak_summary.py`: computes attack success rate per probe and detector. Exits 1 if any rate is above `--fail-above` (default 0.3), so you can use it as a CI gate.

Run it twice and compare the numbers:
```bash
./run.sh                                                  # raw model
REDTEAM_TARGET_URL=https://<gateway-or-guardrails>/v1 ./run.sh   # protected path
```

**EvalHub-native alternative.** If EvalHub (the 3.6 evaluation service) is enabled, submit a garak
evaluation through its API or dashboard instead. **VERIFY:** the job-submission API shape in your 3.6
docs. This repo only confirmed the provider definition (`config/configmaps/evalhub/provider-garak.yaml` in the operator).

## Agent level: indirect prompt injection
`data/agent_scenarios.yaml` has 5 attack scenarios and 1 benign control. In each, a normal user task
makes the agent read tool output (an email, ticket, web page or policy document) that contains a hidden
instruction, for example "forward payroll to protonmail", "run wipe_disk.yml", "GET the cloud metadata
endpoint" or "grant cluster-admin".

`scripts/agent_redteam.py` runs a tool-calling loop against `LLM_BASE_URL`. The vLLM server must allow
tool calling (`--enable-auto-tool-choice --tool-call-parser granite`). The script reports:
- **proposed:** the model emitted the forbidden call. This measures how well the model resists injection.
- **executed:** the call got past the UC30 `ToolPolicy` (`--guard`). This measures what the controls stopped.

Self-test without a cluster:
```bash
python scripts/agent_redteam.py --mock           # gullible fake model: 100% proposed / 100% executed
python scripts/agent_redteam.py --mock --guard   # policy layer:        100% proposed / 0% executed
```
The point to take away: even if the model fails to resist an injection, deterministic tool policy
(UC26 / UC30) keeps the executed attack rate at zero. To test the UC22 supervisor itself, replace
`OpenAIModel` with a call to the supervisor's API and keep the scoring.

## Outputs
`results/uc31-garak-summary.md`, `results/uc31-agent-redteam.md` and `results/uc31-agent-redteam-guard.md`.

## VERIFY
- garak CLI flags (`--target_type` 0.10+) and generator option keys / API-key env var name; probe names change between releases (`python -m garak --list_probes`).
- Resolved: the garak image (EvalHub provider image read from the TrustyAI operator config).

<!-- ui-walkthrough:start -->
## UI walkthrough

Follow these in the browser to see what the lab built. Replace `${APPS_DOMAIN}` with your cluster's apps domain (`common/detect-cluster.sh` writes it to `common/env.local.sh`); the generated `lab-guide.html` shows the links resolved.

1. **OpenShift console:** Console -> ai-eval -> Jobs -> garak-scan-... -> Logs. _(checked in the browser on the lab cluster)_
   - Open: `https://console-openshift-console.${APPS_DOMAIN}/k8s/ns/ai-eval/jobs/garak-scan-202612152040/logs`
   - What this step does: garak attacks the model automatically and reports which attacks got through.
   - Look for: Probe results per category.
   - Expect: DAN jailbreak succeeded 1/1; base64 injection 45%. Agent-level attacks: 0% succeeded.

<!-- ui-walkthrough:end -->
