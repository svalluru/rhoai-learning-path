#!/usr/bin/env bash
# UC38 capstone: wire the 10 days into one request path, then verify every layer.
#   ./run.sh           # PREPARE: check prerequisites, render values, print the steps
#   ./run.sh --auto    # run the steps
#   ./run.sh --verify  # only the layer-by-layer verification
source "$(cd "$(dirname "$0")/../../.." && pwd)/common/lib.sh"
require_login
require_cmd helm jq
UC_DIR="$(cd "$(dirname "$0")" && pwd)"
[[ "${1:-}" == "--verify" ]] && exec "$UC_DIR/verify.sh"
lab_mode "$@"
cd "$REPO_ROOT"
export ADAPTER_NAME="${ADAPTER_NAME:-acme-it}"

# ---- plumbing: decide endpoints from what earlier labs produced ------------------------
GW_ENV="labs/day02-serving/uc04-vllm-ai-gateway/results/gateway.env"
if [[ -f "$GW_ENV" ]]; then
  # shellcheck disable=SC1090
  source "$GW_ENV"
  # The app gets its own gateway identity with tier "service" (UC4's RateLimitPolicy gives service keys a
  # higher limit): every user question costs ~3 gateway calls (NeMo self-checks + generation), which
  # exceeded the 30/min per-user limit of the shared lab-user key (NeMo saw 429s).
  SVC_ENV="$UC_DIR/results/service-key.env"
  if [[ ! -f "$SVC_ENV" ]]; then
    mkdir -p "$UC_DIR/results"
    printf 'export CAPSTONE_SERVICE_KEY=%s\n' "$(labs/day02-serving/uc04-vllm-ai-gateway/scripts/create-api-key.sh policy-assistant service)" > "$SVC_ENV"
    ok "created gateway key 'policy-assistant' (tier service) -> $(rel "$SVC_ENV")"
  fi
  # shellcheck disable=SC1090
  source "$SVC_ENV"
  export CAPSTONE_LLM_BASE_URL="$AI_GATEWAY_BASE_URL" CAPSTONE_LLM_MODEL="$AI_GATEWAY_MODEL" CAPSTONE_LLM_KEY="$CAPSTONE_SERVICE_KEY"
  ok "LLM path: AI Gateway (UC4) -> local $AI_GATEWAY_MODEL, as service identity 'policy-assistant'"
else
  export CAPSTONE_LLM_BASE_URL="$REMOTE_LLM_BASE_URL" CAPSTONE_LLM_MODEL="$REMOTE_TOOL_MODEL" CAPSTONE_LLM_KEY="$REMOTE_LLM_API_KEY"
  warn "no $GW_ENV - using the remote MaaS model; capstone step 1 (gateway) will SKIP. Run UC4 to include it."
fi
PATTERN="labs/day05-rag/uc16-autorag/results/pattern.json"
pat() { [[ -f "$PATTERN" ]] && jq -r ".config.$1 // empty" "$PATTERN" || true; }
export CAPSTONE_TOP_K="$(pat top_k)";                 CAPSTONE_TOP_K="${CAPSTONE_TOP_K:-4}"
# UC16 sizes are in words; the prod app chunks by characters (~6 chars/word incl. the space).
words() { local w; w="$(pat "$1")"; [[ -n "$w" ]] && echo $(( w * 6 )) || echo "$2"; }
export CAPSTONE_CHUNK_SIZE="$(words chunk_size 800)"
export CAPSTONE_CHUNK_OVERLAP="$(words chunk_overlap 120)"
ok "retrieval: top_k=$CAPSTONE_TOP_K chunk=$CAPSTONE_CHUNK_SIZE/$CAPSTONE_CHUNK_OVERLAP chars ($([[ -f $PATTERN ]] && echo 'UC16 AutoRAG winner' || echo 'defaults - run UC16 to tune'))"
if [[ "${HAS_OTEL:-false}" == true && "${HAS_TEMPO:-false}" == true ]]; then
  export CAPSTONE_OTEL_ENDPOINT="http://otel-collector.${NS_PLATFORM}.svc.cluster.local:4318"
else
  export CAPSTONE_OTEL_ENDPOINT=""; warn "Tempo/OTel not installed - tracing layer will SKIP (Day 1 UC1 installs them, then UC36)"
fi
if oc get svc guardrails-service -n "$NS_GUARDRAILS" >/dev/null 2>&1 || oc get svc guardrails -n "$NS_GUARDRAILS" >/dev/null 2>&1; then
  export CAPSTONE_GUARDRAILS_MODE=nemo
else
  export CAPSTONE_GUARDRAILS_MODE=local; warn "NeMo Guardrails (UC29) not deployed - built-in rails only"
fi

log "prerequisites from earlier days"
need() { if eval "$2" >/dev/null 2>&1; then ok "$1"; else warn "missing: $1  -> $3"; fi; }
need "UC15 embedding model" "oc get inferenceservice granite-embedding -n $NS_MODELS" "labs/day05-rag/uc15-production-rag/run.sh"
need "UC9 InferenceObjective interactive" "oc get inferenceobjective interactive -n $NS_MODELS" "labs/day03-inference/uc09-flow-control/run.sh"
need "UC22 supervisor" "oc get deploy agent-supervisor -n $NS_AGENTS" "labs/day07-agents/uc22-supervisor/run.sh"
need "UC26 agent policy" "oc set env deploy/agent-supervisor -n $NS_AGENTS --list | grep -q AGENT_POLICY_FILE" "labs/day08-security/uc26-agent-access-control/run.sh"
need "UC33 LoRA model" "oc get inferenceservice ${SMALL_MODEL_NAME}-lora -n $NS_MODELS" "labs/day10-finetune-capstone/uc33-lora-ray/run.sh"
need "UC20 registry index" "test -f labs/day06-advanced-data/uc20-data-registry/results/registry.json" "labs/day06-advanced-data/uc20-data-registry/run.sh"

# Prod secret (plumbing): LLM key for whichever path was chosen above.
ensure_ns "$NS_PROD"
oc apply -f prod-app/gitops/namespace.yaml >/dev/null
if ! oc get secret policy-assistant-secrets -n "$NS_PROD" >/dev/null 2>&1; then
  LLM_API_KEY="$CAPSTONE_LLM_KEY" EMBED_API_KEY=not-needed prod-app/scripts/create-secret.sh | tail -2
  warn "export CLIENT_KEY=<the key above> in your shell: the app now requires it (step 5 and verify.sh send it)"
else
  oc patch secret policy-assistant-secrets -n "$NS_PROD" --type merge \
    -p "{\"stringData\":{\"APP_LLM_API_KEY\":\"$CAPSTONE_LLM_KEY\"}}" >/dev/null
fi
VALUES="$(render_dir "$UC_DIR/manifests")/values-capstone.yaml"
chart=prod-app/chart/policy-assistant

# ---- the steps that matter ----------------------------------------------------------------
if oc get inferenceservice "${SMALL_MODEL_NAME}-lora" -n "$NS_MODELS" >/dev/null 2>&1; then
  step_sh "Point the supervisor's agents at the fine-tuned LoRA adapter, with tracing" \
    "(5)(6) ConfigMap entries override the remote-llm Secret, so the research/code/summarizer agents now run on UC33's adapter '$ADAPTER_NAME'. Watch the rollout; then oc logs deploy/agent-supervisor -n $NS_AGENTS." \
    "oc patch configmap agent-supervisor-config -n $NS_AGENTS --type merge -p '{\"data\":{\"LLM_BASE_URL\":\"http://${SMALL_MODEL_NAME}-lora-predictor.${NS_MODELS}.svc.cluster.local:8080/v1\",\"LLM_MODEL\":\"${ADAPTER_NAME}\",\"OTEL_EXPORTER_OTLP_ENDPOINT\":\"${CAPSTONE_OTEL_ENDPOINT}\"}}' && oc rollout restart deploy/agent-supervisor -n $NS_AGENTS && oc rollout status deploy/agent-supervisor -n $NS_AGENTS"
else
  warn "UC33 LoRA InferenceService not found: the supervisor keeps the remote model; capstone step 5's fine-tuned-model check will SKIP"
  step_sh "Send the supervisor's traces to the collector" \
    "(6) No UC33 adapter on this cluster, so only tracing is wired; the agents keep using the remote model from the remote-llm Secret." \
    "oc patch configmap agent-supervisor-config -n $NS_AGENTS --type merge -p '{\"data\":{\"OTEL_EXPORTER_OTLP_ENDPOINT\":\"${CAPSTONE_OTEL_ENDPOINT}\"}}' && oc rollout restart deploy/agent-supervisor -n $NS_AGENTS && oc rollout status deploy/agent-supervisor -n $NS_AGENTS"
fi

if [[ "$CAPSTONE_GUARDRAILS_MODE" == nemo && -f "$GW_ENV" ]]; then
  GR_TMP="$UC_DIR/rendered/guardrails"; mkdir -p "$GR_TMP"
  AI_GATEWAY_BASE_URL="$AI_GATEWAY_BASE_URL" AI_GATEWAY_MODEL="$AI_GATEWAY_MODEL" \
    envsubst '${AI_GATEWAY_BASE_URL} ${AI_GATEWAY_MODEL}' < "$UC_DIR/guardrails/config.yml" > "$GR_TMP/config.yaml"
  cp "$UC_DIR/guardrails/prompts.yml" labs/day09-guardrails-eval/uc29-nemo-guardrails/config/rails.co "$GR_TMP/"
  step_sh "Give the prod app its own NeMo rails config (main model = AI Gateway -> Granite)" \
    "(1)(2)(7) UC29's rhoai-labs config generates with the remote model, which would bypass the gateway. Config 'policy-assistant' reuses UC29's prompts/rails but its main model is the UC4 gateway, keyed by a Secret. The CR patch is skipped if the config is already there. The pod is deleted to load new config/Secret values: the TrustyAI operator reverts 'oc rollout restart' on its Deployment (seen live), so a restart never happens." \
    "oc create secret generic ai-gateway-key -n $NS_GUARDRAILS --from-literal=GATEWAY_API_KEY=\"\$(. $(rel "$SVC_ENV"); echo \$CAPSTONE_SERVICE_KEY)\" --dry-run=client -o yaml | oc apply --server-side --force-conflicts --field-manager=lab-secrets -f - && oc create configmap gr-policy-assistant -n $NS_GUARDRAILS --from-file=$(rel "$GR_TMP") --dry-run=client -o yaml | oc apply -f - && { oc get nemoguardrails guardrails -n $NS_GUARDRAILS -o jsonpath='{.spec.nemoConfigs[*].name}' | grep -qw policy-assistant || oc patch nemoguardrails guardrails -n $NS_GUARDRAILS --type json -p '[{\"op\":\"add\",\"path\":\"/spec/nemoConfigs/-\",\"value\":{\"name\":\"policy-assistant\",\"configMaps\":[\"gr-policy-assistant\"]}},{\"op\":\"add\",\"path\":\"/spec/env/-\",\"value\":{\"name\":\"GATEWAY_API_KEY\",\"valueFrom\":{\"secretKeyRef\":{\"name\":\"ai-gateway-key\",\"key\":\"GATEWAY_API_KEY\"}}}}]'; } && oc delete pod -n $NS_GUARDRAILS -l app=guardrails --wait=false && sleep 10 && oc rollout status deploy/guardrails -n $NS_GUARDRAILS --timeout=300s"
fi

step "Build the prod app image" \
  "Same image as prod-app/scripts/deploy.sh; skip if you already built it." \
  prod-app/scripts/build-images.sh

step "Review the capstone values" \
  "Every layer of the plan's 8-step path maps to one line in this file." \
  cat "$(rel "$VALUES")"

step "Install the prod app with every layer switched on" \
  "Includes in-cluster pgvector; the ingest Job (post-install hook) embeds data/policies with the UC15 model. Watch: oc get pods -n $NS_PROD -w" \
  helm upgrade --install policy-assistant "$chart" -n "$NS_PROD" -f "$chart/values.yaml" -f "$chart/values-prod.yaml" -f "$(rel "$VALUES")" --wait --timeout 15m

step_sh "Send the two capstone questions yourself" \
  "A single-step policy question (RAG) and a multi-step one (supervisor). Compare route, citations, usage.agents and trace_id." \
  "H=\$(oc get route policy-assistant -n $NS_PROD -o jsonpath='{.spec.host}'); for q in 'How many PTO days can be carried over?' 'Compare the PTO carry-over limit with the expense report deadline.'; do curl -sk https://\$H/v1/ask -H \"Authorization: Bearer \$CLIENT_KEY\" -H 'Content-Type: application/json' -d \"{\\\"question\\\": \\\"\$q\\\"}\" | jq '{route, answer, citations, usage, trace_id}'; done"

step "Verify all 8 layers" \
  "Writes results/capstone-report.md; PASS / FAIL / SKIP per layer with evidence. SKIP = a prerequisite lab or operator isn't there." \
  "$(rel "$UC_DIR/verify.sh")"
