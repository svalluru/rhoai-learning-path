# UC38: Capstone, an end-to-end validated stack

**Goal:** send one user scenario through every layer built over the 10 days, and prove each
layer is doing its job. The user-facing app is [`prod-app/`](../../../prod-app/).

## The request path

```
user -> policy-assistant Route
  (2) input rails: built-in + NeMo Guardrails (UC29; SA token + service CA)
  (3) multi-step question -> agent-supervisor (UC22) -> research / code / summarizer
        agents run on the UC33 LoRA adapter (5); every tool call checked by UC26 policy (6)
      single-step question -> pgvector retrieval: UC15 CPU embeddings, UC16 AutoRAG top_k/chunking (4);
        the index is registered in the UC20 Data Registry
  (1) generation via the AI Gateway (UC4/UC5) -> local Granite on an L4
      (no UC4 yet? run.sh falls back to the remote MaaS model and step 1 SKIPs)
  (5) x-gateway-inference-objective: interactive (UC9 priority band, when routed via llm-d)
  (7) output rails: PII redaction, prompt-leak block, NeMo fact-check over retrieved chunks
  (8) pa_* metrics + vLLM dashboards (UC12/13), trace in Tempo (UC36), audit record (UC37)
```

## On this cluster

- **Works without extra operators:** steps 2–5, 7 and the audit half of step 8. The prod
  app's manifests pass a server dry run, and the pods are admitted under `restricted-v2`.
- **Needs Day 1 UC1 add-ons:** step 1 (Connectivity Link, then UC4) and step 6 tracing
  (Tempo + OTel, then UC36). Until those are installed, these steps report **SKIP** with
  the lab to run, not FAIL.
- **GPUs:**
  - UC4 Granite: 1 L4.
  - UC33 LoRA serving: 1 L4.
  - Embeddings and the prod app: CPU only.

## Walkthrough

`./run.sh` does the plumbing:
- picks the LLM path (UC4 gateway, or the remote model if UC4 isn't set up)
- reads UC16's AutoRAG winner (words converted to the app's characters, about 6 per word)
- detects NeMo, Tempo and OTel
- lists any missing prerequisites
- creates the prod Secret, and prints a client API key. **Export it** (`export CLIENT_KEY=...`) because the app now requires it.
- renders `rendered/` (Helm values and the NeMo config)

It then prints these steps. `./run.sh --auto` runs them.

| # | Step | What to look for |
|---|---|---|
| 1 | Send the supervisor's traces to the collector. It's pointed at the UC33 LoRA adapter only if that InferenceService exists | rollout completes |
| 2 | Give the prod app its own NeMo config `policy-assistant`: Secret `ai-gateway-key`, ConfigMap `gr-policy-assistant`, and a guarded CR patch | `deployment "guardrails" successfully rolled out`. The CR lists `policy-assistant` once, even on reruns |
| 3 | `prod-app/scripts/build-images.sh` | `Push successful` |
| 4 | `cat .../rendered/values-capstone.yaml` | one line per plan step |
| 5 | `helm upgrade --install policy-assistant ...` | pgvector, app pods Ready, then the ingest hook Job (about 58 chunks from 10 policies) |
| 6 | `curl` two questions with `Authorization: Bearer $CLIENT_KEY` | RAG answer cites `pto-policy.md` (about 17 s through NeMo + gateway + Granite); the multi-step question returns `route=agent` |
| 7 | `verify.sh` | `results/capstone-report.md`; on the lab cluster all 8 layers PASS (layer 5's LoRA part SKIPs without UC33) |

### Why the NeMo config looks the way it does (measured on the lab cluster)

- The operator puts kube-rbac-proxy in front of NeMo, and it gives up on the upstream after about 30 s (HTTP 502). The CR doesn't expose that timeout.
- With NeMo's dialog flow, a guarded Granite answer took about 39 s. `passthrough: true`, plus `max_tokens: 5` on the Yes/No self-check prompts (`guardrails/prompts.yml`), brings it to about 17.5 s.
- Passthrough rejects the app's `role: "context"` message ("Unknown role: context"). So the capstone sets `guardrailsFactCheck: false`: NeMo runs its input and output self-checks, the app runs its own output rails, and NeMo's fact-check rail is not used.
- Granite on one L4 streams about 15 tokens/s, so generation is capped at 150 tokens (NeMo config and the app). The app retries once at most.
- The Route timeout is raised to 180 s and the app's LLM timeout to 150 s for answers under load.
- Each user question costs about 3 gateway calls, which exceeded UC4's 30 requests/min per-user limit (NeMo got 429s). `run.sh` creates a separate gateway key `policy-assistant` with tier `service`, which gets UC4's higher service limit (600/min). The prod app and NeMo both use it; the key is saved in git-ignored `results/service-key.env`.
- NeMo reports internal failures as HTTP 200 with error text. The app treats those as backend errors.

## Verify: what each layer checks

| Step | Check |
|---|---|
| 1 | Gateway returns 401 without a key and 200 with one; the app's LLM URL is the gateway |
| 2 | App blocks a jailbreak; NeMo (called from inside the app pod with its SA token) refuses it |
| 3 | Multi-step question takes `route=agent` and reports the sub-agents used |
| 4 | Answer cites `pto-policy.md`; pgvector is used; AutoRAG pattern applied; Data Registry finds the policy assets |
| 5 | `interactive` objective priority > 0 and the header is sent; LoRA InferenceService Ready; supervisor uses the adapter |
| 6 | Supervisor has the UC26 policy file; the request's trace is in Tempo with `policy-assistant` (and `agent-supervisor`) spans |
| 7 | Built-in output rails ran; NeMo wraps generation |
| 8 | Thanos has `pa_requests_total` and vLLM metrics; the audit record answers what/why/data/outcome and carries the trace id |

## Checkpoint

- [ ] Capstone scenario exercises all 10 days of work in a single end-to-end flow
- [ ] Distributed tracing shows the full request flow (step 6)
- [ ] Agent audit trails answer the four Fullsend questions (step 8)
