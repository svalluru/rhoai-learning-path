# UC5 - From token consumer to token provider: your organisation's AI API

**Goal:** turn the UC4 endpoint into an internal product: OpenAI-compatible API, API keys per team,
token quotas per tier, usage reporting, and a developer portal.

## Pieces
| File | Purpose |
|------|---------|
| `manifests/01-tokenratelimitpolicy.yaml` | `TokenRateLimitPolicy` on the Gateway: free / premium / enterprise token budgets keyed on `auth.identity.tier` (set by UC4's AuthPolicy from the key Secret annotation) |
| `manifests/02-limitador-monitoring.yaml` | PodMonitor for Limitador counters |
| `manifests/03-developer-portal.yaml` + `portal/` | static docs site with tiers, examples and OpenAPI spec |
| `scripts/quota_test.py` | proves free hits 429 well before premium |
| `scripts/usage_report.py` | per-limit usage from Thanos |
| `../uc04-vllm-ai-gateway/scripts/create-api-key.sh <team> <tier>` | issue keys |

## Prerequisites
- UC1 (Connectivity Link + Kuadrant) and UC4 (gateway, `results/gateway.env`)
- For the usage report and Limitador metrics: user-workload monitoring (Day 4 UC13 admin step;
  it is off on the lab cluster today)
- GPU: none beyond UC4's model

## Walkthrough
`./run.sh` checks the prerequisites, renders `manifests/` and the portal into `rendered/` and prints
the steps; `./run.sh --auto` runs them. `SHOW_ALL_STEPS=1` previews them before UC1/UC4 are done.

| # | Command | What to look for |
|---|---|---|
| 1 | `oc apply -f labs/day02-serving/uc05-token-provider/rendered/01-tokenratelimitpolicy.yaml` | policy on the Gateway with three tiers |
| 2 | `oc get tokenratelimitpolicy ai-gateway-token-tiers -n ai-platform -o jsonpath=...` | `True` (Enforced) |
| 3 | `oc apply -f .../rendered/02-limitador-monitoring.yaml` | PodMonitor in `kuadrant-system` |
| 4 | create `team-free` / `team-premium` keys -> `results/keys.env` | Secrets with `kuadrant.io/tier` annotations |
| 5-7 | portal ConfigMap + Deployment/Route, print the URL | portal shows your gateway host and tier limits; `openapi.yaml` downloads |
| 8 | `quota_test.py --free-key ... --premium-key ...` (uses UC4's `gateway.env`) | `results/quota-test.json`: free hits **429** near `TIER_FREE_TOKENS_PER_MIN`; premium keeps going |
| 9 | `usage_report.py --window 1h` | tokens per limit/tier from Limitador counters in Thanos |

## Notes
- TokenRateLimitPolicy `kuadrant.io/v1alpha1` and its shape match the rhcl-operator v1.4.3 example
  (the version UC1 installs). Remaining VERIFY: Limitador pod label/port and metric labels.
- RHOAI Models-as-a-Service (enabled by UC1's DSC patch, `aigateway.modelsAsAService`) automates tiers and
  key issuance on top of the same Kuadrant policies; treat this lab as "how it works underneath" and
  compare with the dashboard's MaaS page.
- Keys are Secrets in `kuadrant-system`; rotate by deleting/recreating. Revocation is immediate.

## Checkpoint
- [ ] You have an internal AI API running (token provider pattern)
