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

<!-- ui-walkthrough:start -->
## UI walkthrough

Follow these in the browser to see what the lab built. Replace `${APPS_DOMAIN}` with your cluster's apps domain (`common/detect-cluster.sh` writes it to `common/env.local.sh`); the generated `lab-guide.html` shows the links resolved.

1. **OpenShift console:** Console -> ai-models -> LLMInferenceService granite-llmd. Read Status -> Conditions and the URL. _(checked in the browser on the lab cluster)_
   - Open: `https://console-openshift-console.${APPS_DOMAIN}/k8s/ns/ai-models/serving.kserve.io~v1alpha2~LLMInferenceService/granite-llmd`
   - What this step does: The LLMInferenceService is llm-d's one resource for a distributed model: its status says whether everything behind it is up.
   - Look for: Ready=True and URL https://inference-gateway.<apps domain>/ai-models/granite-llmd. In the YAML, status.addresses lists six entries: that is ONE Gateway (openshift-ai-inference) publishing the same model in 2 networks x 3 URL styles: external (public hostname) and internal (cluster Service), each by path (/ai-models/granite-llmd), by model name at / (gateway-*-model-routing, the request's "model" field picks the pool) and by publisher path (/publishers/ai-models/models/<model>).
   - Expect: Ready after ~3.5 minutes (2B model from Hugging Face).
2. **OpenShift console:** Workloads -> Pods filtered by granite-llmd. _(checked in the browser on the lab cluster)_
   - Open: `https://console-openshift-console.${APPS_DOMAIN}/k8s/ns/ai-models/pods?name=granite-llmd`
   - What this step does: Shows llm-d's two moving parts: the vLLM engine and the scheduler (EPP) that picks a vLLM pod for each request.
   - Look for: One vLLM pod (granite-llmd-kserve-...) and one scheduler pod (granite-llmd-kserve-router-scheduler-...).
   - Expect: Both Running: the scheduler (EPP) picks the vLLM pod per request.
3. **OpenShift console:** Open RHOAI's gateway openshift-ai-inference. _(checked in the browser on the lab cluster)_
   - Open: `https://console-openshift-console.${APPS_DOMAIN}/k8s/ns/openshift-ingress/gateway.networking.k8s.io~v1~Gateway/openshift-ai-inference`
   - What this step does: llm-d serves through RHOAI's inference gateway; this confirms the lab's TLS fix made it serve.
   - Look for: Listener Programmed=True (it was False until UC7 created the missing TLS Secret default-gateway-tls).
   - Expect: Programmed=True; allowed route namespaces include ai-models.
4. **Terminal (repo root):** Send one chat request through the inference gateway.
   - What this step does: Sends a real request through the inference gateway to the llm-d pool.
   - Input:

     ```bash
     curl -s https://inference-gateway.${APPS_DOMAIN}/ai-models/granite-llmd/v1/chat/completions -H 'Content-Type: application/json' -d '{"model":"ibm-granite/granite-3.1-2b-instruct","messages":[{"role":"user","content":"Say hi"}],"max_tokens":20}' | jq -r '.choices[0].message.content'
     ```

   - Expect: A short greeting from the 2B model.

<!-- ui-walkthrough:end -->

## Checkpoint
- [ ] Batch inference pipeline is running with llm-d
