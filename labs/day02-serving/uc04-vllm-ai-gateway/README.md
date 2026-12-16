# UC4: Deploy an LLM with vLLM and expose it through the AI Gateway

**Goal:** serve Granite 3.1 8B with vLLM on OpenShift AI, then put it behind a gateway that
handles authentication, per-user rate limits and routing. The full path to verify is:
client -> AI Gateway -> vLLM -> response.

## Prerequisites

- **GPU:** 1 free L4. `run.sh` checks with `require_gpus`. Your `my-first-model` deployment
  already uses one of the four.
- **For the gateway steps:** Connectivity Link and the Kuadrant CR from UC1 (steps 1-4), then
  `common/detect-cluster.sh`. Without them, the script prints only the serving steps.
  `SHOW_ALL_STEPS=1 ./run.sh` previews the rest.

## What runs where

| Piece | Details |
|---|---|
| Model | `oci://quay.io/redhat-ai-services/modelcar-catalog:granite-3.1-8b-instruct` (modelcar; the image exists, checked with `oc image info`) |
| Runtime | ServingRuntime `vllm-cuda`: the cluster template's spec and image digest (vLLM runtime v0.24.0) |
| Sizing on L4 24 GB | fp16 weights ~16.3 GB; `--gpu-memory-utilization 0.92` leaves ~4 GB of KV cache; `--max-model-len 8192` |
| Gateway | GatewayClass `openshift-default` on OpenShift's built-in controller; Gateway `ai-gateway` in `ai-platform`; host `ai-gateway.apps.<cluster domain>` |
| TLS | cert-manager Certificate from ClusterIssuer `zerossl-production-aws`, the same issuer as the router's `*.apps` cert, so it's publicly trusted. Self-signed only if no issuer exists. |
| Policies | AuthPolicy (API keys = Secrets labelled `app=ai-gateway` in `kuadrant-system`), RateLimitPolicy (30 req/min per user) |

## Walkthrough

`./run.sh` creates the namespaces, renders `manifests/` into `rendered/`, and checks GPU
capacity. It then prints these steps. `./run.sh --auto` runs them all.

| # | Command | What to look for |
|---|---|---|
| 1 | `oc apply -f labs/day02-serving/uc04-vllm-ai-gateway/rendered/01-servingruntime.yaml` | Runtime `vllm-cuda` (also visible in the dashboard) |
| 2 | `oc apply -f .../rendered/02-inferenceservice.yaml` | InferenceService created |
| 3 | `oc get isvc granite-3-1-8b-instruct -n ai-models -w` | READY=True after the modelcar pull and weight load (5-10 min) |
| 4 | port-forward `deploy/<model>-predictor 18080:8080` and run `curl /v1/models` | vLLM answers with **no auth**: that's the gap the gateway closes |
| 5 | `oc apply -f .../rendered/03a-certificate.yaml` | Certificate `ai-gateway-tls` READY=True (DNS-01, 1-2 min) |
| 6 | `oc apply -f .../rendered/03-gateway.yaml` | Gateway created; an ELB is provisioned |
| 7 | `oc wait gateway/ai-gateway -n ai-platform --for=condition=Programmed` | PROGRAMMED=True; ADDRESS is an ELB hostname |
| 8 | `oc apply -f .../rendered/04-httproute.yaml` | `/granite-3-1-8b-instruct/v1/...` is rewritten to `/v1/...` on the headless predictor Service (port 80) |
| 9 | `oc apply -f .../rendered/05-authpolicy.yaml` | |
| 10 | `oc apply -f .../rendered/06-ratelimitpolicy.yaml` | |
| 11 | `oc get authpolicy,ratelimitpolicy -n ai-models -o jsonpath=...` | Both `Enforced=True` |
| 12 | `scripts/create-api-key.sh lab-user premium`, saved to `results/gateway.env` | Secret `apikey-lab-user`. `gateway.env` (git-ignored) holds `AI_GATEWAY_BASE_URL`, `AI_GATEWAY_API_KEY` and `AI_GATEWAY_MODEL` for later labs. |
| 13 | `python3 .../scripts/test_gateway.py` with the gateway env | **401** without a key, **200** with one, **429** after the limit |

If you enabled MaaS in UC1 (`DSC_MAAS=Managed`), a final step shows what Models-as-a-Service
created. MaaS uses the same building blocks (Gateway + Kuadrant AuthPolicy /
TokenRateLimitPolicy) behind a self-service UI.

**After this lab, LLM traffic goes to** `https://ai-gateway.apps.<domain>/granite-3-1-8b-instruct/v1`
with `Authorization: Bearer <key>`. In-cluster callers can still use
`http://granite-3-1-8b-instruct-predictor.ai-models.svc.cluster.local:8080/v1`
(`LOCAL_LLM_BASE_URL`).

## Notes

- **Checked on the lab cluster:** every manifest except the two Kuadrant policies passes
  `--dry-run=server`. The policies need the Kuadrant CRDs from UC1.
- **There's no Authorino-only fallback.** Authorino is installed, but attaching it to the
  OpenShift-managed gateway's Envoy (ext_authz) is exactly what Kuadrant does.
- **VERIFY:** the `response.success.filters` identity fields in the AuthPolicy, and how the
  OCP gateway handles the headless backend. Check with `oc explain` and a 200 in step 13.

## Cleanup

Delete the model to free its GPU before UC6 / Day 3 if you are short of GPUs:
`oc delete isvc granite-3-1-8b-instruct -n ai-models`. Keep the gateway objects; UC5 builds on them.

<!-- ui-walkthrough:start -->
## UI walkthrough

Follow these in the browser to see what the lab built. Replace `${APPS_DOMAIN}` with your cluster's apps domain (`common/detect-cluster.sh` writes it to `common/env.local.sh`); the generated `lab-guide.html` shows the links resolved.

1. **OpenShift AI dashboard:** Projects -> ai-models -> Deployments tab (close the 'Welcome to OpenShift AI 3.5' tour if it pops up). _(checked in the browser on the lab cluster)_
   - Open: `https://rh-ai.${APPS_DOMAIN}/projects/ai-models?section=model-server`
   - What this step does: Shows the model you deployed as a data scientist sees it: runtime, endpoint and health, straight from OpenShift AI.
   - Look for: Row granite-3-1-8b-instruct: runtime 'vLLM NVIDIA GPU ServingRuntime for KServe' v0.24.0, 'Internal endpoint', status Ready.
   - Try: Click 'Internal endpoint' on the granite row.
   - Expect: Status Ready. The endpoint popup shows http://granite-3-1-8b-instruct-predictor.ai-models.svc.cluster.local:8080; it has no auth, which is the gap the gateway closes. (Before the lab fix this column said 'Unknown Serving Runtime'.)
2. **OpenShift console:** project openshift-ingress -> Gateway ai-gateway (Home -> Search -> Gateway). _(checked in the browser on the lab cluster)_
   - Open: `https://console-openshift-console.${APPS_DOMAIN}/k8s/ns/openshift-ingress/gateway.networking.k8s.io~v1~Gateway/ai-gateway`
   - What this step does: The Gateway is the single public entry point for model traffic; this confirms it has a load balancer and a DNS name.
   - Look for: Listener 'https' for ai-gateway.<apps domain>, condition Programmed, an ELB address.
   - Expect: Programmed=True. It lives in openshift-ingress because OpenShift only publishes DNS for Gateways there.
3. **OpenShift console:** project ai-models -> AuthPolicy granite-3-1-8b-instruct-auth -> YAML tab. _(checked in the browser on the lab cluster)_
   - Open: `https://console-openshift-console.${APPS_DOMAIN}/k8s/ns/ai-models/kuadrant.io~v1~AuthPolicy/granite-3-1-8b-instruct-auth/yaml`
   - What this step does: The AuthPolicy is what turns the open model endpoint into an authenticated API: no key, no access.
   - Look for: targetRef: the HTTPRoute granite-3-1-8b-instruct; apiKey auth reading Secrets labelled app=ai-gateway; a response filter exposing userid and tier.
   - Expect: Every request needs 'Authorization: Bearer <key>'. Keys are Secrets in kuadrant-system (don't open their data).
4. **OpenShift console:** project ai-models -> RateLimitPolicy granite-3-1-8b-instruct-requests -> YAML tab. _(checked in the browser on the lab cluster)_
   - Open: `https://console-openshift-console.${APPS_DOMAIN}/k8s/ns/ai-models/kuadrant.io~v1~RateLimitPolicy/granite-3-1-8b-instruct-requests/yaml`
   - What this step does: The RateLimitPolicy protects the GPU from floods: normal users get 30 requests/min, application keys more.
   - Look for: limits.per-user (30/min, tier != service) and limits.per-service (600/min, tier == service).
   - Expect: Status Enforced=True. Your lab-user key is a normal tier, so it gets 30 requests per minute.
5. **Terminal (repo root):** Call the model through the gateway: once without a key, once with your key, then a burst of 40.
   - What this step does: Exercises the whole path client -> gateway -> vLLM, and shows authentication and rate limiting from the caller's side.
   - Input:

     ```bash
     source labs/day02-serving/uc04-vllm-ai-gateway/results/gateway.env
     curl -s -o /dev/null -w 'no key: %{http_code}\n' $AI_GATEWAY_BASE_URL/models
     curl -s $AI_GATEWAY_BASE_URL/chat/completions -H "Authorization: Bearer $AI_GATEWAY_API_KEY" -H 'Content-Type: application/json' -d '{"model":"granite-3-1-8b-instruct","messages":[{"role":"user","content":"Say hello in five words"}],"max_tokens":30}' | jq -r '.choices[0].message.content'
     for i in $(seq 40); do curl -s -o /dev/null -w '%{http_code}\n' $AI_GATEWAY_BASE_URL/models -H "Authorization: Bearer $AI_GATEWAY_API_KEY" & done | sort | uniq -c
     ```

   - Expect: no key: 401; a five-word greeting; then about 30x 200 and the rest 429 (the per-user limit). On the lab cluster: 401, a greeting, 30x200 / 15x429 for 45 calls.
6. **OpenShift console:** Observe -> Metrics with this query: Granite chat requests completed in the last 10 minutes. _(checked in the browser on the lab cluster)_
   - Open: `https://console-openshift-console.${APPS_DOMAIN}/monitoring/query-browser?query0=sum(increase(vllm%3Arequest_success_total%7Bnamespace%3D%22ai-models%22%2Cmodel_name%3D%22granite-3-1-8b-instruct%22%7D%5B10m%5D))`
   - What this step does: Proves from the model's own metrics which requests reached the GPU: only authorised, in-limit chat calls are counted.
   - Look for: One number (the table's Value column). Wait ~30 s after your calls: Prometheus scrapes the model every 30 seconds.
   - Expect: It rises by 1 for each successful chat completion. GET /models calls, 401s and 429s never reach vLLM's generation, so they don't count. Don't watch the lifetime total (vllm:request_success_total alone): the table rounds it (e.g. 5.57k), so +1 is invisible.

<!-- ui-walkthrough:end -->

## Checkpoint

- [ ] A model is deployed and serving via vLLM
- [ ] The AI Gateway routes requests with auth and rate limits
