# Day 9 — Guardrails, Red Teaming & AI Evaluation

| UC | Directory | What you build |
|---|---|---|
| 29 | [uc29-nemo-guardrails](uc29-nemo-guardrails/) | NeMo Guardrails config (topical, jailbreak, output and fact-check rails), run locally, then on OpenShift AI via the TrustyAI `NemoGuardrails` CR |
| 30 | [uc30-multimodal-toolcall-rails](uc30-multimodal-toolcall-rails/) | Image-safety rail, tool-call argument and result rails, AI vs rule-based guardrail benchmark |
| 31 | [uc31-red-teaming](uc31-red-teaming/) | garak model scan (Job) and agent-level indirect-prompt-injection harness |
| 32 | [uc32-five-pillar-eval](uc32-five-pillar-eval/) | Curated five-pillar gallery (LMEvalJob and GuideLLM) with a comparison report |

Order: 29, then 30 (which patches the UC29 CR), then 31, then 32. You can start 32 at the same time as 31, since it only needs the models.

## Running Day 9 on this cluster
Every `run.sh` prepares the configuration and prints the steps; run them from the repo root (`./run.sh --auto` runs everything). Printed Python commands are wrapped as `bash -c 'source common/env.sh && ...'` so they work from zsh too. Run `common/detect-cluster.sh` first (and again after installing operators).

| Order | UC | Model / engine | GPU | Prerequisites |
|---|---|---|---|---|
| 1 | UC29 | TrustyAI NemoGuardrails CR (v1alpha1, checked) + remote Scout | none | - |
| 2 | UC30 | Scout for the image rail (vision verified) | none (optional Granite Vision: 1) | UC29 |
| 3 | UC31 | agent harness + garak (EvalHub provider image) vs remote Scout | none | - |
| 4 | UC32 | LMEvalJob + EvalHub vs remote Scout / DeepSeek-R1-Distill | none | DSC `trustyai.eval.lmeval.permitOnline: allow` (Day 1 UC1 patch; currently deny) |

Local models (UC4/UC6) can be added to UC32's `gallery/models.yaml` for the efficiency pillar; the remote
endpoint is never load-tested.

## Checkpoint
- [ ] NeMo Guardrails are deployed and wired into the AI Gateway: UC29 `verify.sh` passes 8/8, and the gateway or app calls `guardrails`
- [ ] Guardrails cover text, multimodal and agent tool calls: three `config_id`s are served (UC30)
- [ ] Red teaming has tested both model-level and agent-level attack surfaces: `results/uc31-*.md`
- [ ] Evaluation Gallery runs repeatable evaluations across five pillars: `results/uc32-five-pillars.md`
- [ ] You understand where guardrails beat traditional rules and where they don't: `results/uc30-benchmark.md`

Prerequisites: `trustyai: Managed` in the DataScienceCluster, and the UC4 model (plus UC6 W8A8 for the comparisons).
