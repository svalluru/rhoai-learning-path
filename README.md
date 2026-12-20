# Red Hat AI 3.6: 10-day hands-on labs and a production sample app

## Learning pages: start here

Visual study pages for 11 AI-platform areas (serving, gateways, RAG and agents, evaluation, safety,
observability, ...). Each page has plain-words concepts, flow diagrams for every lab, an industry
landscape (open source and cloud alternatives), an RHOAI 3.6 reading list and 10 senior interview Q&As.
The pages are plain HTML files that open offline in any browser, with no server or install needed.

```bash
git clone https://github.com/svalluru/rhoai-learning-path.git
cd rhoai-learning-path
open learning/index.html          # macOS   (Linux: xdg-open learning/index.html, Windows: start learning\index.html)
```

`learning/index.html` lists the areas in suggested study order; each area page links back to it.
Lab screenshots on the pages come from `docs/walkthrough-shots/`, so open the files from inside the clone.

To rebuild the pages after editing their sources (`docs/flows.yaml` and `docs/flows/aNN.yaml`):

```bash
python3 -m pip install pyyaml                     # once
python3 tools/build_usecases_page.py              # all areas + index -> learning/
python3 tools/build_usecases_page.py a03          # one area
python3 tools/build_usecases_page.py --check      # validate (reading-list check also needs pypdf + the RHOAI PDFs)
```

## The labs

Scripts, manifests, and data for every use case in [RHOAI3.6_plan](RHOAI3.6_plan)
(38 use cases over 10 days), plus a production-grade sample app,
[`prod-app/`](prod-app/), that the Day 10 capstone runs end to end. Everything is set up
for the cluster you are logged in to; see "Your cluster" below.

**Start with the run sheet:** `python3 tools/build_lab_guide.py && open lab-guide.html` shows what was
done on the cluster, in order: every lab with its status, what was observed, what was fixed, and the exact
commands to run it yourself.

**Browse it:**

```bash
python3 tools/build_navigator.py --refresh-steps && open navigator.html
```

This builds a step-by-step page. Each lab shows **the exact commands its `run.sh` prints
for your cluster**, each with Copy and Done buttons, and your progress is remembered.
`--refresh-steps` runs every `run.sh` in prepare mode through the dry-run shims, so the
cluster isn't changed; it takes about 30 seconds. Rerun it after finishing a prerequisite
lab: gated labs show what they're waiting for.

```
.env           remote model endpoint + token (yours, git-ignored)
common/        env.sh (config), lib.sh (helpers), detect-cluster.sh, testing/ (dry-run shims)
data/          shared datasets: policies, regulations, financial disclosures, invoices, eval sets
labs/dayNN-*/  one folder per use case: README (Walkthrough), run.sh, manifests/, scripts/
prod-app/      Acme Policy Assistant: FastAPI + Helm + Argo CD + Tekton
tools/         build_navigator.py
```

## How the labs work

You run the important steps yourself; the scripts only do the configuration plumbing.

- `./run.sh` (**prepare**, the default) creates namespaces, creates Secrets from `.env`,
  renders manifests into `rendered/` with all values filled in, checks prerequisites and
  free GPUs, then prints numbered steps. Each step has the command, what it does, and what
  to watch.
- `./run.sh --auto` runs the same steps unattended, which is useful for re-runs.
- Run printed commands from the **repo root**. Each lab's README has the same steps in its
  Walkthrough section.
- To try any script without changing the cluster, put the dry-run shims first on your
  PATH: `PATH="$PWD/common/testing:$PATH" labs/.../run.sh`. Read-only `oc` calls go through;
  anything that would change the cluster is only printed.
- In your terminal, `source common/env.sh` (works in zsh and bash) to get the same
  variables the scripts use. Don't source `common/lib.sh` interactively: it turns on
  `set -e`, so a failing command would close your shell.

## One-time setup

```bash
oc login --server=https://api.<cluster>:6443
common/detect-cluster.sh            # writes common/env.local.sh: GPUs, RHOAI version, operators present
python3 -m venv .venv && .venv/bin/pip install -r requirements-labs.txt
```

`.env` must contain `VLLM_URL`, `VLLM_API_TOKEN` and `INFERENCE_MODEL`. Re-run
`detect-cluster.sh` whenever you install operators. Labs read its `HAS_*` flags and stop
with guidance if something is missing.

## Your cluster

The values below are from `common/env.local.sh`. `navigator.html` shows the live version.

| | |
|---|---|
| Topology | Single-node OpenShift 4.20 on AWS (g6.12xlarge, not bare metal) |
| GPUs | 4× NVIDIA L4 24 GB. 1 is used by your `my-first-model/llama-32-3b-instruct`, so **3 are free for labs** |
| RHOAI | 3.5.6, DSC `default-dsc` (v2). The 3.6-era components (`aigateway` with MaaS + Batch Gateway, `mcplifecycleoperator`) exist but are off until the UC1 DSC patch |
| Pre-installed | NFD, NVIDIA GPU operator, cert-manager, Authorino, OpenShift Pipelines, Serverless, JobSet, Keycloak |
| Added during testing (UC1) | Connectivity Link 1.4.5 (channel `stable-1.4`), Tempo, OpenTelemetry, Cluster Observability, Security Profiles, Grafana (UC12/13). Not installed: Kueue, LWS, OADP |
| Not possible here | Cluster Autoscaler (single node; UC2 does GPU time-slicing instead) and VMs (non-metal; UC3 backs up an AI namespace instead) |
| RHOAI gotchas (fixed by lab steps) | `openshift-ai-inference` gateway shipped without its TLS Secret (UC7 step 1). RHOAI forces TLS to Authorino, so UC1 turns on Authorino TLS (without it every Kuadrant-protected request returns 500). Lab Gateways must live in `openshift-ingress` to get DNS (`AI_GATEWAY_NAMESPACE`) |
| Pod limit | The single node allows 250 pods. With all Day 4-10 labs running it reached 250 and new pods stayed Pending ("Too many pods"); scale down or clean up finished labs before starting new ones |

### Which model each lab uses

| Endpoint | Used by | Notes |
|---|---|---|
| Remote `llama-scout-17b` (`.env`) | default for RAG, agents, guardrails, eval, the prod-app `lab` profile | Tool calling, JSON mode and image input verified. Sometimes writes tool calls as text; UC22 recovers them |
| Remote `deepseek-r1-distill-qwen-14b` | comparisons only (UC14, UC32) | Reasoning model: `reasoning_content` first, no tool calls, needs `max_tokens` >= 2048 |
| Local Granite 3.1 8B (UC4) | serving, gateway, quantization, cost, observability labs | The remote endpoint exposes no Prometheus metrics, so GPU and latency labs need a local model |
| Local `granite-embedding` on **CPU** (UC15) | all RAG and pgvector labs, prod app | The remote key cannot use embedding models |

## Run order

| Day | Order on this cluster | GPUs (of 3 free) |
|---|---|---|
| 1 | **UC1** steps 1–5 (add-on operators, Kuadrant, Authorino TLS), then the opt-in DSC patch, then re-run `common/detect-cluster.sh`. UC2 and UC3 are optional | 0 (UC2 briefly all) |
| 2 | UC4 → UC5 → UC6 | UC4: 1; UC6: +1 |
| 3 | delete UC6's model, then UC7 → UC8 → UC9 → UC10 | llm-d: 1; UC10: 1 (2 with `PREBUILT=1`) |
| 4 | admin steps (user-workload monitoring, observability operators), `grafana/install.sh`, then UC11 → UC14 | uses UC4's model |
| 5 | UC15 (embeddings, pgvector) → UC16 → UC17 → UC18 | 0 |
| 6 | UC19 → UC20 → UC21 | 0 |
| 7 | UC22 → UC23 → UC24 (AAP not installed, so dry-run) | 0 |
| 8 | UC25 → UC26 → UC27 → UC28 | 0 |
| 9 | UC29 → UC30 → UC31 → UC32 | 0 (Scout handles vision) |
| 10 | free GPUs, then UC33 → UC34 → UC35 (walkthrough) → UC36 → UC37 → **UC38 capstone** | UC33: 1 training + 1 serving |

The DSC patch, from `labs/day01-platform/uc01-helm-gitops/` (UC1 prints it as a step):

```bash
oc patch datasciencecluster default-dsc --type merge \
  -p "$(cat labs/day01-platform/uc01-helm-gitops/dsc-patch/dsc-components.json)"
```

It enables:
- `aigateway`, with MaaS and Batch Gateway
- `kueue: Unmanaged`
- LMEval `permitOnline: allow`, which UC11 and UC32 need for in-cluster evals against the remote model
- `mcplifecycleoperator`

Each day's README has a "Running Day N on this cluster" section, and each use case's
README has the full Walkthrough.

**GPU budget:** to see what's free, run
`bash -c 'source common/lib.sh; gpus_free'`. Labs that need GPUs check this first and
tell you which earlier lab to clean up.

## The production app

```bash
prod-app/scripts/deploy.sh lab                      # remote Scout, no GPU: prints build/install/test steps
labs/day10-finetune-capstone/uc38-capstone/run.sh   # every layer on, verified end to end
```

The app has:
- **Request handling:** guardrails, supervisor routing with fallback, a retrying LLM client with a circuit breaker, and reasoning-output stripping.
- **Observability:** metrics, OTel tracing and an audit log.
- **Deployment:** a Helm chart (HPA, PDB, NetworkPolicy, restricted SCC, TLS Route, SLO alerts), an Argo CD Application and a Tekton pipeline.

See [prod-app/README.md](prod-app/README.md).

## What has been tested

Days 4-10 and the capstone were run on this cluster; full results, evidence and every fix are in
[docs/test-report-days4-10.md](docs/test-report-days4-10.md) (Days 5-6 and 7-9 detail in
`docs/test-report-parts/`).

| Check | Result |
|---|---|
| Static | Every shell script `bash -n`, every Python file compiles, every YAML/JSON parses, both Helm charts lint, prod-app 24 unit tests |
| Live on the cluster | UC11-UC32 and UC36-UC37 run as documented after fixes (UC16 AutoRAG wizard and UC18 ZenML login need a person); UC33-UC35 validated by server dry-run (training skipped by decision); UC38 capstone: all 8 layers PASS |
| Prerequisites exercised | UC1 add-on operators + Authorino TLS, user-workload monitoring, DSC `permitOnline`, UC4 model + gateway, UC7 llm-d, UC9 flow control |

Examples of what the live runs caught (all fixed in the repo): Connectivity Link channel conflict with
RHOAI's Authorino; RHOAI's TLS-to-Authorino EnvoyFilter; Gateways outside `openshift-ingress` get no
DNS; headless predictor Services break `svc:80` port-forwards; GuideLLM `:latest` CLI change; a
TrustyAI LMEvalJob race; an llm-d EPP config rejected by strict parsing; the kube-rbac-proxy 30 s
timeout in front of NeMo; a Helm `--wait` deadlock and default-deny NetworkPolicy in the prod chart.

## `# VERIFY:` markers

Lines whose API field, CLI flag or image tag could not be confirmed on this cluster still
carry a `# VERIFY:` comment; the navigator shows the count per lab. Most of the 3.6-feature
markers were resolved against this cluster's CRDs. The remaining ones are mainly:
- for operators that aren't installed yet (Kuadrant, Kueue, Tempo)
- tool CLI flags (guidellm, garak, speculators)
- 3.6-only APIs that RHOAI 3.5.6 doesn't have (Data Registry REST)

Grep a lab before you run it:

```bash
grep -rn "VERIFY" labs/day03-inference/uc08-batch-gateway/
```

## Cluster-scoped changes

Day 1 is platform work and needs cluster-admin: operators, the DSC patch, GPU
time-slicing. From Day 2 on, labs stay in their own `ai-*` namespaces. Later cluster-wide
changes are kept in separate admin folders and printed as their own steps. In prepare
mode nothing applies them. With `--auto`:
- UC3 applies its OADP steps.
- UC12/UC13 skip theirs unless you set `ALLOW_ADMIN=1`.
- UC37 only points at its folder.

| Folder | Contents |
|---|---|
| UC3 `manifests/admin/` | OADP |
| UC12/UC13 `admin/` | user-workload monitoring, observability operators, DSCI patch |
| UC37 `manifests/platform-admin/` | LokiStack, ClusterLogForwarder |
| `labs/day04-eval-cost-obs/grafana/` | creates one ClusterRoleBinding (`cluster-monitoring-view` for Grafana) |
