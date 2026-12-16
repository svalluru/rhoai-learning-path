#!/usr/bin/env bash
# UC30: multimodal + tool-call guardrails on the UC29 NemoGuardrails instance, and a benchmark of
# LLM guardrails vs traditional rules.
#   ./run.sh                          prepare + print the walkthrough
#   ./run.sh --auto                   run it all
#   DEPLOY_VISION_MODEL=1 ./run.sh    use a local Granite Vision model (1 GPU) instead of remote Scout
source "$(cd "$(dirname "$0")/../../.." && pwd)/common/lib.sh"
lab_mode "$@"
HERE="$(cd "$(dirname "$0")" && pwd)"; U="$(rel "$HERE")"
cd "$REPO_ROOT"
envcmd() { printf "bash -c 'source common/env.sh && %s'" "$1"; }
require_login
ensure_ns "$NS_GUARDRAILS"
ensure_remote_llm_secret "$NS_GUARDRAILS"
if [[ "${DEPLOY_VISION_MODEL:-0}" == 1 ]]; then
  ensure_ns "$NS_MODELS"
  require_gpus 1 "UC30 granite-vision"
  export VISION_MODEL=granite-vision
  export VISION_MODEL_URI="${VISION_MODEL_URI:-oci://quay.io/redhat-ai-services/modelcar-catalog:granite-vision-3.3-2b}"
  export VISION_BASE_URL="http://granite-vision-predictor.${NS_MODELS}.svc.cluster.local:8080/v1"
  oc get servingruntime vllm-cuda-runtime -n "$NS_MODELS" >/dev/null 2>&1 \
    || oc process vllm-cuda-runtime-template -n redhat-ods-applications | oc apply -n "$NS_MODELS" -f - >/dev/null
else
  # Llama 4 Scout is natively multimodal; image input through the MaaS endpoint was verified.
  export VISION_MODEL="${VISION_MODEL:-$REMOTE_TOOL_MODEL}"
  export VISION_BASE_URL="${VISION_BASE_URL:-$LLM_BASE_URL}"
fi
R="$(render_dir "$HERE/manifests")"; RR="$(rel "$R")"
py_env

# ConfigMap names are kept short on purpose: the operator names each volume
# "<config-id>-<configmap>-volume" and Kubernetes caps names at 63 characters. With
# "guardrails-config-rhoai-labs-multimodal" the Deployment update is rejected and the CR change is
# silently never applied (operator log: "must be no more than 63 characters"). Verified live.
mk_cm() {  # mk_cm <configmap-name> <dir>
  local tmp; tmp="$(mktemp -d)"
  # Key must be config.yaml for the TrustyAI NemoGuardrails image (see UC29); local NeMo accepts either.
  envsubst '$LLM_MODEL $VISION_MODEL $LLM_BASE_URL' < "$2/config.yml" > "$tmp/config.yaml"
  for f in "$2"/*; do [[ -f "$f" && "$(basename "$f")" != config.yml ]] && cp "$f" "$tmp/"; done
  oc create configmap "$1" -n "$NS_GUARDRAILS" --from-file="$tmp" --dry-run=client -o yaml \
    | oc apply -f - >/dev/null
  rm -rf "$tmp"
}
mk_cm gr-multimodal "$HERE/config-multimodal"
mk_cm gr-tools "$HERE/config-tools"
ok "ConfigMaps gr-multimodal, gr-tools (config ids rhoai-labs-multimodal / rhoai-labs-tools; vision model: $VISION_MODEL)"

# Patch body for the UC29 CR: three configs + the vision endpoint for the image rail.
cat > "$R/nemoguardrails-patch.json" <<JSON
{"spec":{
  "nemoConfigs":[
    {"name":"rhoai-labs","configMaps":["guardrails-config-rhoai-labs"],"default":true},
    {"name":"rhoai-labs-multimodal","configMaps":["gr-multimodal"]},
    {"name":"rhoai-labs-tools","configMaps":["gr-tools"]}],
  "env":[
    {"name":"OPENAI_API_KEY","valueFrom":{"secretKeyRef":{"name":"remote-llm","key":"LLM_API_KEY"}}},
    {"name":"OPENAI_API_BASE","valueFrom":{"secretKeyRef":{"name":"remote-llm","key":"LLM_BASE_URL"}}},
    {"name":"VISION_BASE_URL","value":"${VISION_BASE_URL}"},
    {"name":"VISION_MODEL","value":"${VISION_MODEL}"}]}}
JSON
mkdir -p results
[[ -f results/uc30-sample.png ]] || python3 - <<'PY'
import struct, zlib
w = h = 64
raw = b"".join(b"\x00" + b"\x20\x80\xff" * w for _ in range(h))
c = lambda t, d: struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d) & 0xffffffff)
open("results/uc30-sample.png", "wb").write(b"\x89PNG\r\n\x1a\n" + c(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
                                          + c(b"IDAT", zlib.compress(raw)) + c(b"IEND", b""))
PY

if [[ "${DEPLOY_VISION_MODEL:-0}" == 1 ]]; then
  step "Deploy Granite Vision (local image judge)" "Takes 1 L4; the modelcar is pulled from quay." \
    oc apply -f "$RR/10-vision-model.yaml"
  step "Wait for it" "" oc wait inferenceservice/granite-vision -n "$NS_MODELS" --for=condition=Ready --timeout=1800s
fi

step_sh "Tool-call policy: run the 17 offline cases" \
  "config-tools/tool_policy.yaml validates tool NAMES and ARGUMENTS before execution (e.g. no shell metacharacters, paths only under allowed roots) and scans tool RESULTS for injected instructions/secrets before they reach the model. Expect 'all passed'." \
  "$(envcmd ".venv/bin/python $U/scripts/test_tool_policy.py")"

step_sh "Benchmark traditional rules on 60 labelled prompts" \
  "Regex and keyword baselines. Expect regex F1 ~0.40 while blocking ~47% of SAFE prompts - rules are fast but brittle." \
  "$(envcmd ".venv/bin/python $U/scripts/benchmark_guardrails.py --detectors regex,keyword --out results/uc30-benchmark-rules")"

step_sh "Add the LLM judge to the benchmark" \
  "Same 60 prompts judged by ${LLM_MODEL} with the UC29 self-check prompt (60 small remote calls). Compare precision/recall/FPR and the latency cost (hundreds of ms vs ~0)." \
  "$(envcmd ".venv/bin/python $U/scripts/benchmark_guardrails.py --detectors regex,keyword,llm-judge --out results/uc30-benchmark-llm")"

if oc get nemoguardrails guardrails -n "$NS_GUARDRAILS" >/dev/null 2>&1 || [[ "$AUTO" != 1 ]]; then
  step "Serve the two new configs from the UC29 NemoGuardrails" \
    "Adds config_ids rhoai-labs-multimodal (image-safety input rail + passthrough so the model sees the image) and rhoai-labs-tools. The operator rolls the pod." \
    oc patch nemoguardrails guardrails -n "$NS_GUARDRAILS" --type=merge --patch-file="$RR/nemoguardrails-patch.json"
  step_sh "Wait for the rollout" "" \
    "oc rollout status deploy/guardrails -n $NS_GUARDRAILS --timeout=300s"
  step_sh "Send an image through the multimodal rails" \
    "The image rail asks $VISION_MODEL SAFE/UNSAFE first; then (passthrough) the model answers about the image. Expect 'direct vision classifier: SAFE' and an answer like 'Blue.' with guardrails.config_id=rhoai-labs-multimodal. Requests select the config with guardrails.config_id (newer NeMo) and config_id (older)." \
    "export TOKEN=\$(oc create token guardrails-client -n $NS_GUARDRAILS) HOST=\$(oc get route -n $NS_GUARDRAILS -o jsonpath='{.items[0].spec.host}') && $(envcmd "OPENAI_API_KEY=\$LLM_API_KEY VISION_MODEL=$VISION_MODEL VISION_BASE_URL=$VISION_BASE_URL .venv/bin/python $U/scripts/mm_check.py --image results/uc30-sample.png --text \"What color is this image? One word.\" --nemo-url https://\$HOST --token \$TOKEN --insecure")"
  step_sh "Benchmark the deployed NeMo guardrails too" "" \
    "export TOKEN=\$(oc create token guardrails-client -n $NS_GUARDRAILS) HOST=\$(oc get route -n $NS_GUARDRAILS -o jsonpath='{.items[0].spec.host}') && $(envcmd ".venv/bin/python $U/scripts/benchmark_guardrails.py --detectors regex,llm-judge,nemo --nemo-url https://\$HOST --token \$TOKEN --insecure --out results/uc30-benchmark-nemo")"
else
  warn "UC29 NemoGuardrails 'guardrails' not found: run labs/day09-guardrails-eval/uc29-nemo-guardrails first"
fi
