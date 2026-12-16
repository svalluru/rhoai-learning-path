# UC18 — Self-Improving RAG with ZenML

**Goal:** close the loop. User feedback on answers drives automatic re-tuning of retrieval, and a new pattern is promoted only when it measurably beats the current one on held-out questions.

## The loop
```
app feedback log (query, shown sources, clicked source, thumbs) ──> load_feedback
        ▲                                                             │
        │                                                     tune_retrieval
 promoted_pattern.json  <── promote (only if gain >= min_gain) <── evaluate_patterns
                                                       (baseline vs candidate on held-out QA)
```
`tune_retrieval` learns two things: hybrid weighting and top_k (grid search on the feedback queries), and per-document boosts from click-through. Documents users click while they rank low get a boost; documents shown first but rejected get a small penalty. The QA set is split so that feedback comes only from even-indexed questions and evaluation uses only odd-indexed ones, which keeps the gain honest.

## Starting point
`current_pattern.json` is the deliberately naive "v1" pattern (dense only, top_k=2) that the loop starts from, so you can watch it get promoted. Set `BASELINE=../uc16-autorag/results/pattern.json` to start from the AutoRAG winner instead; the gate will often, correctly, refuse to promote. Set `embedding_model` in the pattern to your real embedder (`hash` is the offline fallback).

## Walkthrough
`./run.sh` does the plumbing (namespace `ai-data`, rendered manifests, zenml in the venv) and prints these steps for you to run; `./run.sh --auto` runs them unattended. Run the commands from the repo root, in one shell.

1. **Load the lab environment in your shell**
   Venv (now with zenml) + LLM_*.
   ```bash
   source .venv/bin/activate; set -a; source .env; source common/env.sh; set +a
   ```
2. **Install the ZenML server in ai-data (Helm)**
   Tracks every pipeline run, its artifacts and the promotion decision. Values null the chart's fixed UID 1000 for the restricted-v2 SCC.
   ```bash
   helm upgrade --install zenml oci://public.ecr.aws/zenml/zenml -n ai-data -f labs/day05-rag/uc18-self-improving-zenml/manifests/01-zenml-values.yaml --wait --timeout 10m
   ```
3. **Expose the ZenML UI**
   Edge-TLS Route to the chart's Service.
   ```bash
   oc apply -f labs/day05-rag/uc18-self-improving-zenml/rendered/02-route.yaml
   ```
4. **Log in to ZenML**
   Open the UI, create the admin user, then connect this laptop (device login in the browser).
   ```bash
   zenml login https://$(oc get route zenml -n ai-data -o jsonpath='{.spec.host}')
   ```
5. **Simulate a week of user feedback on the current pattern**
   Each QA question is asked in 3 phrasings; a 'click' is recorded when the right policy is retrieved. Same schema as the prod app's POST /v1/feedback. Add --llm-paraphrase to have the remote model write the phrasings.
   ```bash
   python labs/day05-rag/uc18-self-improving-zenml/scripts/simulate_feedback.py --pattern labs/day05-rag/uc18-self-improving-zenml/current_pattern.json
   ```
6. **Run the self-improvement pipeline**
   Steps: load feedback -> mine failures -> tune retrieval (boosts, hybrid weight, top_k) -> evaluate on held-out QA -> promote only if the gain >= --min-gain. Each step appears in the ZenML UI DAG.
   ```bash
   python labs/day05-rag/uc18-self-improving-zenml/pipeline/self_improving_pipeline.py --baseline labs/day05-rag/uc18-self-improving-zenml/current_pattern.json
   ```
7. **Read the decision**
   promoted_pattern.json only exists if the gate passed. Re-run with the AutoRAG winner as BASELINE: it should refuse to promote (already near the ceiling).
   ```bash
   ls labs/day05-rag/uc18-self-improving-zenml/results/ && cat labs/day05-rag/uc18-self-improving-zenml/results/promoted_pattern.json 2>/dev/null || echo 'not promoted'
   ```

## Verify
- `zenml pipeline runs list` shows `self_improving_rag` runs, and each step's artifacts (feedback, candidate, evaluation, decision) are browsable in the UI.
- The decision JSON shows baseline and candidate holdout recall and MRR. `results/promoted_pattern.json` is written only when the candidate wins.
- Rerun `simulate_feedback.py --pattern results/promoted_pattern.json`: the thumbs-down rate should drop.

## Checkpoint
- [x] You understand the feedback loop for self-improving retrieval
