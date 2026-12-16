# Shared Grafana for Day 4

Installs the Grafana Operator (community, v5), a `grafana-ai` instance with an edge Route, and a Thanos Querier datasource authenticated by a ServiceAccount token with `cluster-monitoring-view`. UC12 and UC13 add `GrafanaDashboard` CRs that select `dashboards: grafana-ai`.

```bash
./install.sh
```
Note: `${token}` in `02-grafana.yaml` is a Grafana Operator `valuesFrom` placeholder, not an envsubst variable. `install.sh` leaves it alone, because `apply_tpl` only substitutes exported variables and no `token` variable is exported.

## Walkthrough
`./run.sh` does the plumbing (namespace `ai-platform`, rendered manifests) and prints these steps for you to run; `./run.sh --auto` runs them unattended. Run the commands from the repo root, in one shell.

1. **Subscribe to the Grafana operator (community-operators, channel v5)**
   OLM installs the operator into ai-platform only (OperatorGroup targets this namespace). Watch the CSV reach Succeeded.
   ```bash
   oc apply -f labs/day04-eval-cost-obs/grafana/rendered/01-operator.yaml
   ```
2. **Wait for the operator**
   Ctrl-C once PHASE is Succeeded (1-3 min).
   ```bash
   oc get csv -n ai-platform -w | grep grafana-operator
   ```
3. **Create Grafana + the Thanos datasource**
   A ServiceAccount with cluster-monitoring-view gives Grafana read access to Thanos Querier (platform + user-workload metrics).
   ```bash
   oc apply -f labs/day04-eval-cost-obs/grafana/rendered/02-grafana.yaml
   ```
4. **Open Grafana**
   Login admin / the password in 02-grafana.yaml; Dashboards appear as UC12/UC13 create them.
   ```bash
   echo https://$(oc get route -n ai-platform grafana-ai-route -o jsonpath='{.spec.host}')
   ```
