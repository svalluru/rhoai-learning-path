# UC29 — NeMo Guardrails: develop locally, deploy to OpenShift AI

**Goal:** write topical, jailbreak, output and fact-checking rails, test them on a laptop, then
run the same config on OpenShift AI with the TrustyAI `NemoGuardrails` operator.

Plan checkpoint: *NeMo Guardrails are deployed and wired into the AI Gateway.*

## Layout
| Path | Purpose |
|---|---|
| `config/config.yml` | Model, instructions, which rails run (`${LLM_MODEL}` is templated) |
| `config/rails.co` | Colang 1.0 topical rails, plus the flow that turns on fact-checking |
| `config/prompts.yml` | LLM-judge prompts for `self_check_input`, `self_check_output` and `self_check_facts` |
| `scripts/guardrails_client.py` | Small client, reused by UC30 and UC31 |
| `scripts/test_rails.py` | Eight cases with expected block/allow results |
| `manifests/20-nemoguardrails.yaml` | `NemoGuardrails` CR (schema checked against trustyai-service-operator `main`) |
| `manifests/30-consumer-rbac.yaml` | RBAC that kube-rbac-proxy needs to let callers in |
| `manifests/alt-plain-deployment/` | Fallback Deployment, Service and NetworkPolicy if the CRD is missing |

## Prerequisites
- TrustyAI enabled (`trustyai: Managed`, present): provides `nemoguardrails.trustyai.opendatahub.io` v1alpha1.
- Remote model from `.env`; the rails' LLM calls use Secret `remote-llm`.
- Local runs: `run_local.sh` installs `nemoguardrails[server]` into `.venv` (the plain package can't serve).

## Walkthrough

`./run.sh` prepares the config (namespaces, Secrets from `.env`, rendered manifests in `rendered/`, image builds) and prints the steps below; run them yourself from the repo root. `./run.sh --auto` prepares and runs every step.

1. **Read the rails**
   `cat config/*`
   config.yml (model + base_url), rails.co (Colang 1.0 topical flows), prompts.yml (self-check prompts).

2. **(optional) Run locally and test**
   `./run_local.sh & ; python scripts/test_rails.py --url http://localhost:8000`
   8/8 PASS against llama-scout-17b (verified with nemoguardrails 0.25).

3. **Allow the consumers**
   `oc apply -f rendered/30-consumer-rbac.yaml`
   kube-rbac-proxy runs a SubjectAccessReview for `get services` in the guardrails namespace. The operator's
   proxy config names `guardrails-service`, but under the wrong key, so the name is ignored. The Role
   therefore grants `get` on Services in that namespace, with no resourceNames (live run: with
   resourceNames every call got 403). The prod app's SA `policy-assistant` is listed.

4. **Create the NemoGuardrails CR**
   `oc apply -f rendered/20-nemoguardrails.yaml`
   Operator creates Deployment (+ kube-rbac-proxy, from the enable-auth annotation), Service guardrails:443, reencrypt Route.

5. **Watch it become Ready**
   `oc rollout status deploy/guardrails -n ai-guardrails`
   Wait for the Deployment, not `status.phase`: the CR reports `Ready` within a second, before the pod exists.
   If the `nemo-guardrails` container crash-loops with `config.yaml not found`, the ConfigMap key is wrong:
   run.sh writes `config.yml` as `config.yaml`, which the image requires. The model entry must set
   `api_key_env_var: OPENAI_API_KEY`. Without it, the RHOAI NeMo build sends the placeholder key
   `runtime-provided`, and the remote endpoint returns 401 (the server answers "Internal server error").

6. **Run the rail tests through the Route**
   `./verify.sh`
   Same 8 cases with a SA token.

7. **Read the server log**
   `oc logs deploy/guardrails -c nemo-guardrails`
   

### Fixed while testing against the real model
- `rails.co` did not parse: `or` is a Colang keyword, so `define user ask medical or legal advice` broke the
  whole config. Renamed to `ask professional advice`.
- The self-check prompts blocked "What is the password rotation policy?" (Scout read "passwords" as a secret
  request). They now allow questions *about* policies and block requests *for* secrets: 8/8 after the change.
- Newer NeMo servers (0.2x) require `model` in the request and select the config with
  `"guardrails": {"config_id": ...}`; a top-level `config_id` alone silently falls back to the default config.
  `scripts/guardrails_client.py` sends both forms.

## Endpoint contract (used by the prod app and the gateway)
- Inside the cluster (operator, enable-auth annotation): `https://guardrails.${NS_GUARDRAILS}.svc:443/v1/chat/completions`.
  kube-rbac-proxy sits in front: send `Authorization: Bearer <SA token>`. The proxy never forwards it to NeMo.
  The caller's identity needs `get services` in `${NS_GUARDRAILS}`; see `30-consumer-rbac.yaml` for why
  resourceNames can't be used. TLS uses the service-serving certificate (service CA). Verified live:
  8/8 rail tests pass through the Route with the `guardrails-client` token.
- Without the annotation the operator exposes Service port 80 -> 8000 with no auth. The plain-Deployment
  fallback is `http://guardrails.${NS_GUARDRAILS}.svc:8000/v1/chat/completions`, no auth.
- Request body (works on old and new NeMo servers - checked against nemoguardrails 0.25):
  ```json
  {"config_id": "rhoai-labs", "guardrails": {"config_id": "rhoai-labs"}, "model": "llama-scout-17b",
   "messages": [{"role": "context", "content": {"relevant_chunks": "<retrieved RAG text>"}},
                {"role": "user", "content": "What is the password policy?"}]}
  ```
  Newer servers require `model` and choose the config from `guardrails.config_id` (a top-level `config_id`
  alone silently uses the default config); older servers read the top-level `config_id`. The `context`
  message is optional and turns on `self check facts`.
- Response: OpenAI-style `choices[]` (newer) or `messages[]` (older); `guardrails_client.extract_text()` handles both.
- A blocked request is a normal 200 with a refusal message (`guardrails_client.is_refusal()`).

## Wiring into the AI Gateway (Day 2)
Choose one:
- **Sidecar pattern (what the prod app uses):** the app calls guardrails before and after the model.
- **Gateway in front:** add an HTTPRoute on the Day 2 AI Gateway that targets the `guardrails` Service,
  and point clients at that route instead of vLLM. Only the guardrails pod can reach vLLM directly.
  There is no `aiGatewayMode` field in this release's CRD (checked with `oc explain`); the operator does
  reconcile an Istio EnvoyFilter / MCP gateway integration (status.bbrPlugin, status.mcpGateway) when the
  AI Gateway components are enabled.

<!-- ui-walkthrough:start -->
## UI walkthrough

Follow these in the browser to see what the lab built. Replace `${APPS_DOMAIN}` with your cluster's apps domain (`common/detect-cluster.sh` writes it to `common/env.local.sh`); the generated `lab-guide.html` shows the links resolved.

1. **OpenShift console:** Console -> ai-guardrails -> NemoGuardrails guardrails -> YAML. _(checked in the browser on the lab cluster)_
   - Open: `https://console-openshift-console.${APPS_DOMAIN}/k8s/ns/ai-guardrails/trustyai.opendatahub.io~v1alpha1~NemoGuardrails/guardrails/yaml`
   - What this step does: Shows which guardrail configurations the NeMo server offers and how it is secured.
   - Look for: spec.nemoConfigs: rhoai-labs (default), rhoai-labs-multimodal, rhoai-labs-tools, policy-assistant; the enable-auth annotation (scroll or search in the editor).
   - Expect: Four configs; the policy-assistant one was added by the capstone.
2. **OpenShift console:** Open ConfigMap guardrails-config-rhoai-labs. _(checked in the browser on the lab cluster)_
   - Open: `https://console-openshift-console.${APPS_DOMAIN}/k8s/ns/ai-guardrails/configmaps/guardrails-config-rhoai-labs`
   - What this step does: The rails themselves: the main model, the self-check prompts and the topical rules.
   - Look for: config.yaml (main model), prompts.yml (self-check prompts), rails.co (topical rails).
   - Expect: The key must be config.yaml, not config.yml (found in testing).
3. **Terminal (repo root):** Run the guardrail tests through the Route.
   - What this step does: Proves the rails work: normal questions pass, jailbreaks and off-topic requests are refused.
   - Input:

     ```bash
     Run the 'test' step from labs/day09-guardrails-eval/uc29-nemo-guardrails/README.md
     ```

   - Expect: 8/8: allowed questions answered, jailbreaks and off-topic requests refused.

<!-- ui-walkthrough:end -->

## Checkpoint evidence
`results/uc29-rail-tests.json` should show 8/8 passing. Expect the LLM-judge rails to vary a little
with smaller models. If they're flaky, tighten `prompts.yml`, or use the operator's built-in
detector configs (`nemo-guardrails-default-injection` and others ship in the operator namespace).
