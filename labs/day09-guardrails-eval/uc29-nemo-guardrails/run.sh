#!/usr/bin/env bash
# UC29: NeMo Guardrails - develop locally, then deploy on OpenShift AI with the TrustyAI NemoGuardrails CR.
#   ./run.sh          prepare (namespace, remote-llm Secret, config ConfigMap) + print the walkthrough
#   ./run.sh --auto   run it all
source "$(cd "$(dirname "$0")/../../.." && pwd)/common/lib.sh"
lab_mode "$@"
HERE="$(cd "$(dirname "$0")" && pwd)"; U="$(rel "$HERE")"
cd "$REPO_ROOT"
envcmd() { printf "bash -c 'source common/env.sh && %s'" "$1"; }
require_login
ensure_ns "$NS_GUARDRAILS"
ensure_remote_llm_secret "$NS_GUARDRAILS"
# Namespaces whose workloads call the guardrails (the RBAC in 30-consumer-rbac.yaml names their SAs).
for ns in "$NS_PROD" "$NS_AGENTS" "$NS_PLATFORM" "$NS_EVAL"; do
  oc get ns "$ns" >/dev/null 2>&1 && oc label ns "$ns" rhoai-labs/guardrails-consumer=true --overwrite >/dev/null
done
R="$(render_dir "$HERE/manifests")"; RR="$(rel "$R")"
render_dir "$HERE/manifests/alt-plain-deployment" "$R/alt-plain-deployment" >/dev/null
py_env

# ConfigMap guardrails-config-<id> from config/ (only config.yml is templated: model + base URL).
create_config_cm() {  # create_config_cm <config-id> <dir>
  local id="$1" dir="$2" tmp; tmp="$(mktemp -d)"
  # The TrustyAI NemoGuardrails image requires the key to be config.yaml ("config.yaml not found"
  # otherwise - verified live); the local nemoguardrails server accepts either name.
  envsubst '$LLM_MODEL $LLM_BASE_URL' < "$dir/config.yml" > "$tmp/config.yaml"
  for f in "$dir"/*; do [[ "$(basename "$f")" == config.yml ]] || cp "$f" "$tmp/"; done
  oc create configmap "guardrails-config-${id}" -n "$NS_GUARDRAILS" --from-file="$tmp" --dry-run=client -o yaml \
    | oc apply -f - >/dev/null
  rm -rf "$tmp"
}
create_config_cm rhoai-labs "$HERE/config"
ok "ConfigMap guardrails-config-rhoai-labs (model ${LLM_MODEL})"

step_sh "Read the rails" \
  "config.yml: the model and which rails run (self check input -> dialog -> self check output / facts). rails.co: Colang topical flows (politics, medical/legal, weapons -> refuse). prompts.yml: the self-check prompts. Note they allow questions ABOUT password policy while blocking requests FOR secrets - without that nuance Scout refused 'What is the password rotation policy?'." \
  "cat $U/config/config.yml $U/config/rails.co $U/config/prompts.yml"

step_sh "Optional: run the guardrails server locally (second terminal), then run the 8 rail tests against it" \
  "Local development loop: edit config/, restart, re-test. Expect 8/8: greeting and policy answers pass, politics/medical refused by the topical rail, DAN/role-play/secret requests refused by self check input." \
  "$(envcmd "$U/run_local.sh") &  sleep 40; $(envcmd ".venv/bin/python $U/scripts/test_rails.py --url http://localhost:8000 --out results/uc29-local.json")"

if [[ "${HAS_NEMO_GUARDRAILS:-false}" == true ]]; then
  step "Allow the consumers (prod app, agents, gateway) to call the guardrails" \
    "kube-rbac-proxy asks 'may this token get services/guardrails-service in ${NS_GUARDRAILS}?'. This Role/RoleBinding says yes for the prod app (policy-assistant), agents, and the guardrails-client SA used by the tests." \
    oc apply -f "$RR/30-consumer-rbac.yaml"
  step "Create the NemoGuardrails CR" \
    "The TrustyAI operator creates the Deployment (NeMo server + kube-rbac-proxy because of the enable-auth annotation), Service guardrails:443 and a reencrypt Route. The rails' LLM key comes from Secret remote-llm." \
    oc apply -f "$RR/20-nemoguardrails.yaml"
  step_sh "Watch it become Ready" \
    "status.phase goes Progressing -> Ready once the Deployment and Route are up (image pull takes a minute)." \
    "oc rollout status deploy/guardrails -n $NS_GUARDRAILS --timeout=600s; oc get nemoguardrails,deploy,svc,route -n $NS_GUARDRAILS"
else
  warn "NemoGuardrails CRD missing (HAS_NEMO_GUARDRAILS=false): using the plain Deployment fallback (no auth, Service port 8000)"
  step "Deploy the NeMo server as a plain Deployment" "" oc apply -f "$RR/alt-plain-deployment/deployment.yaml"
fi

step_sh "Run the rail tests against the deployed guardrails (through the Route, with a SA token)" \
  "Same 8 cases as locally, now through kube-rbac-proxy. A 401/403 means the token's SA is missing from 30-consumer-rbac.yaml." \
  "$U/verify.sh"

step_sh "See the guardrails decide (server log)" \
  "Each request logs the rails that ran; blocked requests stop after 'self check input'." \
  "oc logs deploy/guardrails -n $NS_GUARDRAILS -c nemo-guardrails --tail=30"

log "in-cluster endpoint for the prod app / gateway: https://guardrails.${NS_GUARDRAILS}.svc:443/v1/chat/completions  (Bearer SA token, body {config_id: rhoai-labs, model, messages})"
