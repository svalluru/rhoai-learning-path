# Day 8 - Agent security, governance and access control

The stack, inside out:

```
 containment (UC25)  -> what an agent CAN do at all       (kernel, filesystem, network, credentials)
 identity + policy (UC26) -> what each agent MAY do        (tools, data, APIs, approvals, audit)
 trust (UC27)        -> which tools/servers are trusted    (MCP badges -> allowlist)
 governance (UC28)   -> is it acceptable, with evidence    (policy -> risks -> tests -> controls)
```

| UC | Directory | What you build |
|---|---|---|
| 25 | [uc25-openshell-containment](uc25-openshell-containment/) | OpenShift baseline sandbox (SCC, SPO seccomp, deny-all egress) + OpenShell policies; breakout test suite |
| 26 | [uc26-agent-access-control](uc26-agent-access-control/) | Per-agent SAs/RBAC/NetworkPolicy, Kuadrant AuthPolicy, in-process policy engine wired into UC22 |
| 27 | [uc27-mcp-trust-badges](uc27-mcp-trust-badges/) | Evidence-based MCP trust badges, environment rules, allowlist + agent guard |
| 28 | [uc28-asago-governance](uc28-asago-governance/) | asago-style pipeline: policy mapping, scenarios, live evaluation, control recommendations, model/agent cards |

Prerequisites: Day 7 deployed (UC22, UC24). cluster-admin for the UC25 SCC; Security Profiles Operator;
Kuadrant / Connectivity Link from Day 2 for the UC26 gateway policy; `cosign` for UC27 signing;
OpenShift 4.19+ for OpenShell.

Offline checks (no cluster): unit tests in UC26 (16), UC27 (10, includes a live local MCP server), UC28 (5).

## Running Day 8 on this cluster
Every `run.sh` prepares the configuration and prints the steps; run them from the repo root (`./run.sh --auto` runs everything). Printed Python commands are wrapped as `bash -c 'source common/env.sh && ...'` so they work from zsh too. Run `common/detect-cluster.sh` first (and again after installing operators).

| Order | UC | Needs | Missing on this cluster -> effect |
|---|---|---|---|
| 1 | UC26 | UC22 deployed (for enforcement steps) | Kuadrant AuthPolicy (Connectivity Link) -> gateway layer skipped; RBAC, NetworkPolicy, tool policy still apply |
| 2 | UC25 | cluster-admin | Security Profiles Operator -> RuntimeDefault seccomp (some syscall checks not blocked) |
| 3 | UC27 | - | (catalog source upload is a manual dashboard step) |
| 4 | UC28 | UC22/UC24 for live targets | - |

No GPUs. Install Connectivity Link and SPO with the Day 1 UC1 add-ons to get the full picture, then re-run
`common/detect-cluster.sh`.

## Checkpoint
- [ ] OpenShell prevents agents from escaping container boundaries (UC25 breakout suite all PASS)
- [ ] RBAC policies restrict agent tool access, data access, and API calls (UC26 `verify.sh`)
- [ ] MCP Server Trust Badges are configured and enforced (UC27 allowlist ConfigMap + guard)
- [ ] ASAGO governance workflows are running for model risk management (UC28 reports + weekly CronJob)
- [ ] You can explain the containment -> identity -> governance stack (diagram above)
