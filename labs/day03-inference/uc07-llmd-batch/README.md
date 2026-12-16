# UC7 - Batch inference with llm-d

**Goal:** serve a model with llm-d (`LLMInferenceService`) and summarise a 500-document corpus with
controlled concurrency, timeouts and retries.

## Pieces
| File | Purpose |
|------|---------|
| `manifests/00a-inference-gateway-cert.yaml` | repairs RHOAI's `openshift-ai-inference` gateway on the lab cluster (its TLS Secret is missing) |
| `manifests/01-inference-gateway.yaml` | only for clusters without the RHOAI llm-d gateway |
| `manifests/02-llminferenceservice.yaml` | `serving.kserve.io/v1alpha2` (storage version on 3.5.6): vLLM replica(s) + Endpoint Picker + HTTPRoute (`router.{gateway,route,scheduler}`) |
| `manifests/03-batch-job.yaml` | Job: generates the corpus, runs `batch_summarize.py` |
| `scripts/batch_summarize.py` | async client: `--concurrency`, `--timeout`, `--retries` (exponential backoff + jitter on timeout/429/5xx), resumable |
| `../../../data/batch-corpus/generate_corpus.py` | deterministic synthetic corpus |

## GPU budget
1 L4 per replica. Default `LLMD_REPLICAS=1` on SNO; with UC6 cleaned up and UC4 still running you have
2 free, so `LLMD_REPLICAS=2` works and shows the EPP spreading load across replicas.

## Walkthrough
`./run.sh` renders `manifests/` (batch Job without the Kueue label until UC8 creates the queue), checks GPU
capacity and prints the steps; `./run.sh --auto` runs them.

| # | Command | What to look for |
|---|---|---|
| 1 | *(if missing)* `oc apply -f labs/day03-inference/uc07-llmd-batch/rendered/00a-inference-gateway-cert.yaml` | Certificate `default-gateway-tls` READY in `openshift-ingress` |
| 2 | *(if needed)* `oc patch gateway openshift-ai-inference -n openshift-ingress --type json ...` | `ai-models` added to the listener's allowed namespaces |
| 3 | listener conditions | `Programmed=True`, `ResolvedRefs=True` (they are `False / InvalidCertificateRef` on the fresh lab cluster) |
| 4 | `oc apply -f .../rendered/02-llminferenceservice.yaml` | |
| 5 | `oc get llminferenceservice,inferencepool,httproute,pods -n ai-models ...` | vLLM pod(s), `-epp` scheduler pod, InferencePool, HTTPRoute; Ready; `status.url` = `https://inference-gateway.apps.<domain>/ai-models/granite-llmd` |
| 6 | `curl $LLMD_URL/v1/chat/completions ...` | a reply through the gateway |
| 7-9 | ConfigMap + `oc apply -f .../rendered/03-batch-job.yaml` + `oc logs -f job/batch-summarize` | `summary.json`: docs ok/failed, `docs_per_min`, p50/p95, retries |
| 10 | optional laptop run | same client through the public URL |

## Verify
`summary.json`: `ok == docs`, `errors == 0` (or retried successfully), plus your throughput numbers.
`oc get llminferenceservice,inferencepool,httproute -n ai-models` shows the llm-d objects.

## Checkpoint
- [ ] Batch inference pipeline is running with llm-d
