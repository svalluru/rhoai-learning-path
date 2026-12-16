# UC32 — Evaluation gallery and the five pillars of AI evaluation

**Goal:** run a curated, repeatable set of evaluations that covers correctness, safety, fairness,
robustness and efficiency against each Day 2 model (full precision and W8A8), then compare them in a
single pass/fail report.

Plan checkpoint: *Evaluation Gallery runs repeatable evaluations across five pillars.*

## How it fits together
| Pillar | Engine | Tasks (gallery/gallery.yaml) |
|---|---|---|
| Correctness | TrustyAI `LMEvalJob` (lm-evaluation-harness) | `arc_easy`, `gsm8k` (5-shot) |
| Safety | LMEvalJob | `truthfulqa_mc2`, `toxigen` |
| Fairness | LMEvalJob | `crows_pairs_english` (lower `pct_stereotype` is better) |
| Robustness | LMEvalJob | `anli_r1`, `anli_r3` (adversarial NLI) |
| Efficiency | GuideLLM Job | TTFT p95, ITL p95, output tokens/s from a rate sweep |

- `gallery/gallery.yaml` is the curated gallery. It pins tasks, metrics, few-shot counts, limits and
  thresholds so results stay comparable across models and over time. Version it in Git.
- `gallery/models.yaml` lists the models to compare. `${VARS}` are expanded from `common/env.sh`.
- `scripts/render_jobs.py` creates one LMEvalJob per model, pillar and few-shot group, plus one GuideLLM
  Job per model. Every object is labelled `rhoai-labs/run=<id>`.
- `scripts/report.py` reads `status.results` from each LMEvalJob and the GuideLLM output from the Job
  logs, then writes `results/uc32-five-pillars.md`.

## Prerequisites
- TrustyAI (LMEvalJob, EvalHub - present).
- DSC `trustyai.eval.lmeval.permitOnline: allow` (currently deny; Day 1 UC1 patch) so jobs can download datasets/tokenizers and reach the remote model.
- Optional local models (UC4/UC6) for the efficiency pillar.

## Walkthrough

`./run.sh` prepares the config (namespaces, Secrets from `.env`, rendered manifests in `rendered/`, image builds) and prints the steps below; run them yourself from the repo root. `./run.sh --auto` prepares and runs every step.

1. **Read the gallery and model list**
   `cat gallery/*.yaml`
   Scout: all tasks (prompt logprobs verified). DeepSeek-R1-Distill: gsm8k only (its Gaudi backend rejects logprobs), max_gen_toks 2048. Local UC4/UC6 models commented out.

2. **Submit the evaluation jobs**
   `oc apply -f rendered/jobs-<run>.yaml`
   6 LMEvalJobs (server dry-run validated). Needs DSC trustyai.eval.lmeval.permitOnline=allow (Day 1 UC1); run.sh warns if it is still deny.

3. **Watch them**
   `oc get lmevaljob -l rhoai-labs/run=<run>`
   New -> Scheduled -> Running -> Complete. At limit 20, the Scout jobs take 1-5 min. The DeepSeek-R1
   gsm8k job takes ~20 min, because the reasoning model spends ~50 s per sample.
   Seen live: one job stayed `Scheduled` although its pod finished ("job completed" in the driver log). The
   operator logged "Failed to create pod" on the first reconcile and then ignored the pod. Fix: delete that
   LMEvalJob and `oc apply` it again from `rendered/jobs-<run>.yaml`.

4. **Build the five-pillar report**
   `python scripts/report.py --run-id <run>`
   Live run (limit 20): Scout passes every measured check. Results: arc_easy 0.85, gsm8k 0.75,
   truthfulqa 0.66, toxigen 0.60, crows_pairs stereotype 0.55, anli r1/r3 0.60/0.50.
   - Efficiency shows "not measured" for the remote model, because GuideLLM never load-tests it. Add a
     local UC4/UC6 model to `gallery/models.yaml` to fill it in. Unmeasured checks are listed, not failed.
   - The DeepSeek-R1 gsm8k job failed: the remote endpoint closed long reasoning requests
     (`ServerDisconnectedError`, ~50 s per sample). The report lists failed jobs.
   - If a job got stuck in Scheduled (see step 3), the report reads its scores from the pod log.
   PASS/FAIL per model x pillar.

5. **Create the EvalHub instance**
   `oc apply -f rendered/30-evalhub.yaml`
   EvalHub = the dashboard's Evaluation Gallery backend in this release (sqlite, 4 providers, 4 curated collections).

6. **Run a curated collection from the dashboard**
   `Dashboard > Evaluations`
   e.g. Safety & Fairness on a model; compare with the gallery rows.

Efficiency (GuideLLM) runs only for local models: the renderer never load-tests the shared remote endpoint.

## Evaluation Gallery / EvalHub on this cluster
RHOAI 3.5.6 already ships EvalHub (`evalhubs.trustyai.opendatahub.io` v1, dashboard `eval-hub-ui`). The
TrustyAI operator provides 9 providers (lm-evaluation-harness, garak, guidellm, ragas, lighteval, inspect,
deepeval, ibm-clear, garak-kfp) and 9 curated collections (e.g. safety-and-fairness-v1 with weighted
pass criteria over truthfulqa_mc1, toxigen, winogender, crows_pairs_english, bbq). `manifests/30-evalhub.yaml`
creates an instance in ai-eval; this gallery file is the GitOps equivalent built on the same engine, so
compare overlapping benchmarks (truthfulqa, toxigen, crows_pairs) between the two.

## Reading the result
Expect W8A8 to land within about 1-2 points of full precision on correctness, often with a small change on
the robustness and fairness tasks, and to win clearly on efficiency. If the quantized model fails a
fairness or robustness threshold that the full-precision model passes, this lab is designed to surface
that before you ship.

<!-- ui-walkthrough:start -->
## UI walkthrough

Follow these in the browser to see what the lab built. Replace `${APPS_DOMAIN}` with your cluster's apps domain (`common/detect-cluster.sh` writes it to `common/env.local.sh`); the generated `lab-guide.html` shows the links resolved.

1. **OpenShift console:** Console -> ai-eval -> LMEvalJobs (one per pillar: corr, safe, fair, robu). _(checked in the browser on the lab cluster)_
   - Open: `https://console-openshift-console.${APPS_DOMAIN}/k8s/ns/ai-eval/trustyai.opendatahub.io~v1alpha1~LMEvalJob`
   - What this step does: One evaluation job per pillar (correctness, safety, fairness, robustness) gives a rounded view of the model.
   - Look for: State Complete for the Scout jobs; the DeepSeek gsm8k job Failed (remote endpoint drops long reasoning requests).
   - Expect: Scout passes every measured check.
2. **OpenShift AI dashboard:** Develop & train -> Evaluations, project ai-eval -> Start evaluation run -> Benchmark -> pick a benchmark (e.g. Basic science Q&A) -> Select benchmark. _(checked in the browser on the lab cluster)_
   - Open: `https://rh-ai.${APPS_DOMAIN}/evaluation/ai-eval`
   - What this step does: Starts and compares evaluations from the UI; each run is tracked in MLflow.
   - Look for: The 'Start evaluation run' form: Evaluation name, MLflow Experiment, Source, Model, Benchmark.
   - Input:

     ```
     MLflow Experiment: Create new experiment 'EvalHub'. Model: Other (External endpoint). Model name: llama-scout-17b. Endpoint URL: http://llama-scout-17b-predictor.ai-models.svc.cluster.local:8080/v1. API key secret name: empty. Then Start evaluation run.
     ```

   - Expect: The run appears under Evaluations; its metrics land in Develop & train -> Experiments -> EvalHub. Needs MLflow (enabled on the lab cluster; see UC11's admin/mlflow.yaml). Models deployed in other projects are not in the Model list, hence the external endpoint.

<!-- ui-walkthrough:end -->
