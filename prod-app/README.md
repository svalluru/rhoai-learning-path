# Acme Policy Assistant: production sample app

A RAG assistant that answers employee questions about Acme Financial's policies
(`data/policies/*.md`). It runs on the platform built in the 10-day labs and adds what a
real production service needs on top of the lab demos.

```
client -> Route (TLS, HAProxy rate limit)
       -> policy-assistant (FastAPI, 3-12 pods, HPA)
            1. input rails (prompt injection, topic, size)      app/guardrails.py
            2. router: smalltalk | policy RAG | agent              app/pipeline.py
               (multi-step -> UC22 supervisor, falls back to RAG if it is down)
            3. retrieve: BM25 (local) or pgvector                 app/retrieval.py
            4. generate: AI Gateway -> [NeMo Guardrails] -> vLLM   app/llm.py
            5. output rails (PII redaction, prompt-leak block)
            6. audit record + metrics + trace                     app/observability.py
       POST /v1/feedback -> feedback log for the UC18 retrieval-tuning loop
```

## Which lab provides what

| Concern | Provided by |
|---|---|
| Model serving (vLLM, Granite) | Day 2 UC4 |
| AI Gateway: auth and token rate limits | Day 2 UC4/UC5 (`config.llmBaseUrl` in values-prod.yaml) |
| Policy corpus and QA set | `data/policies/` (Day 5 UC15) |
| Pre-deploy accuracy gate | Day 4 UC11, plus `scripts/quality_gate.py` |
| Inference dashboards / GPU metrics | Day 4 UC13 (the app adds `pa_*` metrics and SLO alerts) |
| NeMo Guardrails server | Day 9 UC29 (`config.guardrailsMode=nemo`) |
| OTel Collector / Tempo | Day 10 UC36 (`config.otelEndpoint`) |
| Audit trail (what / why / data / outcome) | Day 10 UC37 (the app emits `logger=audit` JSON lines) |
| Supervisor agent for multi-step questions | Day 7 UC22 (`config.agentUrl`); tool calls policy-checked by UC26 |
| Guardrails auth (kube-rbac-proxy) | Projected SA token + service CA; SA `policy-assistant` is bound in UC29 `30-consumer-rbac.yaml` |

## Run it

All commands run from the **repo root**. `deploy.sh` handles the plumbing:
- the namespace baseline
- the Secret, with the LLM key taken from `.env`
- the Helm values

It then prints numbered steps for you to run: build, preview, install, watch, smoke test,
audit, quality and load tests. Add `--auto` to run them unattended.

| Profile | LLM | Retriever | Needs |
|---|---|---|---|
| `lab` (start here) | remote MaaS `llama-scout-17b` from `.env` | BM25 over baked-in policies | nothing else; no GPU |
| `dev` | in-cluster stub | BM25 | nothing; no GPU, no internet |
| `prod` | AI Gateway (UC4) + NeMo (UC29) | pgvector + UC15 embeddings | Days 2-10; see the UC38 capstone |

```bash
prod-app/scripts/deploy.sh lab            # prepare + print steps
prod-app/scripts/deploy.sh lab --auto     # or run them all
```

**Locally (no cluster):**

```bash
prod-app/scripts/local-run.sh             # stub LLM + app + smoke test
prod-app/scripts/local-run.sh --serve     # keep the UI on http://localhost:8080
```

To use the real remote model locally, set `APP_LLM_BASE_URL`, `APP_LLM_API_KEY` and
`APP_LLM_MODEL` from `.env` and run `uvicorn app.main:app` from `prod-app/`.

**GitOps (production path):**

```bash
oc apply -f prod-app/gitops/namespace.yaml        # namespace, default-deny, quota, limits
oc apply -f prod-app/gitops/application.yaml      # needs OpenShift GitOps (UC1) and your repoURL
oc apply -f prod-app/pipeline/pipeline.yaml       # Tekton CI + promoter RBAC (Pipelines is installed)
oc create -f prod-app/pipeline/pipelinerun.yaml   # test -> build -> [ACS scan] -> bump image.tag
```

## Verify

```bash
prod-app/scripts/smoke-test.sh                                    # health, readiness, RAG, injection block, metrics
python prod-app/scripts/quality_gate.py --url https://<route>     # retrieval hit rate + answer overlap
python prod-app/scripts/load_test.py --url https://<route> --concurrency 10 --duration 60
oc logs deploy/policy-assistant -n ai-prod | jq -c 'select(.logger=="audit") | .audit'
```

Measured results:

| Run | Retrieval hit rate | Answer overlap | Notes |
|---|---|---|---|
| **On the cluster, capstone config** (NeMo `policy-assistant` -> AI Gateway -> local Granite, pgvector) | **1.00** (32 questions) | 0.72 | gate **passes**, 0 errors; p50 8.8 s, p95 19.7 s |
| Remote `llama-scout-17b`, local app | 0.97 (32 questions) | 0.77 | gate **passes**; answers correct, with citations |
| Stub LLM, local app | 0.97 | not meaningful | 236 req/s at concurrency 20, p95 0.25 s (app overhead only) |

On this cluster, the capstone deployment is running (Helm release `policy-assistant` in `ai-prod`).
Settings that matter there:
- `guardrailsFactCheck: false` goes with a NeMo config that uses `passthrough: true`.
- `llmMaxTokens`/`llmMaxRetries` keep each guarded answer under the ~30 s kube-rbac-proxy timeout in front of NeMo.
- The app calls the gateway with its own `tier: service` key.

See `labs/day10-finetune-capstone/uc38-capstone/README.md` for why.

## Production-readiness checklist

| Area | Implementation |
|---|---|
| Availability | 3+ replicas, zone/host topology spread, PDB, HPA (CPU), surge-only rolling updates, preStop drain |
| Health | `/healthz` liveness (process only), `/readyz` readiness (retriever + LLM + circuit breaker), startup probe |
| Resilience | LLM retries with jittered backoff on 429/5xx, timeouts, circuit breaker, 503 + `Retry-After` when the model is down |
| Security | restricted-v2 SCC compatible (non-root, no caps, seccomp, read-only root FS), no SA token, default-deny ingress, egress allowlist, edge TLS + HSTS, API keys stored only as sha256 digests, secrets via `existingSecret` |
| Guardrails | Local rails always on; NeMo Guardrails wraps generation in prod; PII redaction on output; reasoning-model `<think>` output never returned |
| Observability | Prometheus `pa_*` metrics + ServiceMonitor, SLO recording rules and alerts, OTel traces propagated to gateway/vLLM, JSON logs |
| Audit | One record per request: actor, what, why, data accessed, outcome, trace_id |
| Supply chain | UBI9 base, pinned current deps (FastAPI 0.168 / Starlette 1.10; older Starlette had CVE-2025-54121), Tekton build, optional ACS `roxctl image check` gate |
| Delivery | Helm chart, Argo CD automated sync with self-heal, image promotion via Application parameter, ingest as PostSync hook |
| Capacity | ResourceQuota + LimitRange on the namespace, resource requests/limits on every container |

## Configuration

Every setting is an `APP_*` env var (see [app/config.py](app/config.py)), set through
the chart's ConfigMap and Secret. The main ones are `APP_LLM_BASE_URL`, `APP_RETRIEVER`,
`APP_GUARDRAILS_MODE`, `APP_OTEL_ENDPOINT` and `APP_API_KEYS`.

## Known limits

- The `lab` profile sends policy text to the remote MaaS endpoint. That's fine for this
  synthetic corpus, but not for real confidential data. Use the gateway or a local model for that.
- The in-cluster Postgres (`postgres.enabled`) is for labs. In production, use an
  operator-managed database such as Crunchy Postgres or EDB.
- The router is a deterministic keyword heuristic (`_MULTI_STEP` in `app/pipeline.py`).
  Replace it with a classifier if your traffic is more varied.
- The `pipeline/pipeline.yaml` cluster-resolver task names and parameters are marked
  VERIFY. Check them against your OpenShift Pipelines version.
