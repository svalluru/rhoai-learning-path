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

## Checkpoint

- [ ] A model is deployed and serving via vLLM
- [ ] The AI Gateway routes requests with auth and rate limits
