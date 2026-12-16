#!/usr/bin/env bash
# Shared lab configuration. Every script sources this via common/lib.sh.
# Load order: repo .env (secrets, remote endpoint) -> this file (defaults) -> common/env.local.sh
# (cluster facts written by common/detect-cluster.sh, plus your overrides). Both .env and
# env.local.sh are git-ignored.
# Works when sourced from bash scripts and from an interactive zsh (macOS default shell).
if [[ -n "${BASH_SOURCE[0]:-}" ]]; then _ENV_SRC="${BASH_SOURCE[0]}"
elif [[ -n "${ZSH_VERSION:-}" ]]; then _ENV_SRC="$(eval 'echo ${(%):-%x}')"
else _ENV_SRC="./common/env.sh"; fi
_ENV_DIR="$(cd "$(dirname "$_ENV_SRC")" && pwd)"
if [[ -f "${_ENV_DIR}/../.env" ]]; then
  set -a
  # shellcheck disable=SC1091
  source "${_ENV_DIR}/../.env"
  set +a
fi

# ---- Namespaces -------------------------------------------------------------
export NS_PLATFORM="${NS_PLATFORM:-ai-platform}"      # gateway, MaaS, cost/obs
export NS_MODELS="${NS_MODELS:-ai-models}"            # vLLM / llm-d model serving
export NS_DATA="${NS_DATA:-ai-data}"                  # vector DB, RAG, registry, graph DB
export NS_AGENTS="${NS_AGENTS:-ai-agents}"            # supervisor + sub-agents, MCP servers
export NS_GUARDRAILS="${NS_GUARDRAILS:-ai-guardrails}"
export NS_EVAL="${NS_EVAL:-ai-eval}"                  # LMEvalJob, red teaming, gates
export NS_TRAINING="${NS_TRAINING:-ai-training}"      # Ray, Kubeflow Trainer
export NS_PROD="${NS_PROD:-ai-prod}"                  # production sample app

# ---- Models -----------------------------------------------------------------
# Main model (UC4+). Modelcar (OCI) images avoid needing S3 for weights.
export MODEL_NAME="${MODEL_NAME:-granite-3-1-8b-instruct}"
export MODEL_URI="${MODEL_URI:-oci://quay.io/redhat-ai-services/modelcar-catalog:granite-3.1-8b-instruct}"   # verified to exist
export MODEL_HF_ID="${MODEL_HF_ID:-ibm-granite/granite-3.1-8b-instruct}"
# Small model for GPU-constrained clusters (plan tip: use ~2-3B on Day 3 / Day 10).
export SMALL_MODEL_NAME="${SMALL_MODEL_NAME:-granite-3-1-2b-instruct}"
export SMALL_MODEL_HF_ID="${SMALL_MODEL_HF_ID:-ibm-granite/granite-3.1-2b-instruct}"
export EMBEDDING_MODEL="${EMBEDDING_MODEL:-ibm-granite/granite-embedding-125m-english}"

# vLLM runtime image: the digest RHOAI ships in its vllm-cuda-runtime-template (read live if logged in).
if [[ -z "${VLLM_IMAGE:-}" ]] && command -v oc >/dev/null 2>&1; then
  VLLM_IMAGE="$(oc get template vllm-cuda-runtime-template -n redhat-ods-applications \
    -o jsonpath='{.objects[0].spec.containers[0].image}' 2>/dev/null || true)"
fi
export VLLM_IMAGE="${VLLM_IMAGE:-registry.redhat.io/rhaii/vllm-cuda-rhel9@sha256:b75cab2631623dc37534b4255bf3af1d35e9b5c2dfddb7cbf5ef254d00e66d37}"

# ---- LLM endpoints ------------------------------------------------------------
# Two kinds of model endpoint are used across the labs:
#  * REMOTE (from .env: VLLM_URL / VLLM_API_TOKEN): an external Models-as-a-Service vLLM.
#    Default for every lab that only *consumes* an LLM (RAG, agents, guardrails, eval, prod app),
#    so those labs don't need a GPU.
#  * LOCAL: models you deploy on this cluster's GPUs (UC4 vLLM, UC6 W8A8, UC7/9 llm-d, UC33 LoRA).
#    Labs about serving, gateways, GPU metrics and cost use these.
export REMOTE_LLM_BASE_URL="${REMOTE_LLM_BASE_URL:-${VLLM_URL:-}}"
export REMOTE_LLM_API_KEY="${REMOTE_LLM_API_KEY:-${VLLM_API_TOKEN:-}}"
# Tool-calling + JSON-mode capable, fast. (Verified: tool_calls and response_format work.)
export REMOTE_TOOL_MODEL="${REMOTE_TOOL_MODEL:-llama-scout-17b}"
# Reasoning model: returns reasoning_content first, content only after thinking; no tool calls.
# Use only for reasoning comparisons (UC14, UC32) with max_tokens >= 2048.
export REMOTE_REASONING_MODEL="${REMOTE_REASONING_MODEL:-${INFERENCE_MODEL:-deepseek-r1-distill-qwen-14b}}"
export REMOTE_CPU_MODEL="${REMOTE_CPU_MODEL:-llama-31-70b-cpu}"   # very slow; matrix comparisons only

export LOCAL_LLM_BASE_URL="${LOCAL_LLM_BASE_URL:-http://${MODEL_NAME}-predictor.${NS_MODELS}.svc.cluster.local:8080/v1}"
export LOCAL_LLM_MODEL="${LOCAL_LLM_MODEL:-${MODEL_NAME}}"

# What scripts use by default (OpenAI-compatible). Remote if configured, else local.
if [[ -n "${REMOTE_LLM_BASE_URL}" ]]; then
  export LLM_BASE_URL="${LLM_BASE_URL:-${REMOTE_LLM_BASE_URL}}"
  export LLM_API_KEY="${LLM_API_KEY:-${REMOTE_LLM_API_KEY}}"
  export LLM_MODEL="${LLM_MODEL:-${REMOTE_TOOL_MODEL}}"
else
  export LLM_BASE_URL="${LLM_BASE_URL:-${LOCAL_LLM_BASE_URL}}"
  export LLM_API_KEY="${LLM_API_KEY:-not-needed}"
  export LLM_MODEL="${LLM_MODEL:-${LOCAL_LLM_MODEL}}"
fi
# The remote endpoint has a publicly trusted certificate (checked); keep verification on.
# Set SSL_VERIFY=false only for self-signed in-cluster gateways (UC4 before a real cert).
export SSL_VERIFY="${SSL_VERIFY:-true}"

# Embeddings: the remote key cannot use embedding models, so RAG labs deploy one locally
# (UC15 deploys granite-embedding-125m on vLLM; ~1 GB, can share a GPU via time-slicing, UC2).
export EMBED_BASE_URL="${EMBED_BASE_URL:-http://granite-embedding-predictor.${NS_MODELS}.svc.cluster.local:8080/v1}"
export EMBED_API_KEY="${EMBED_API_KEY:-not-needed}"
export EMBED_MODEL_NAME="${EMBED_MODEL_NAME:-granite-embedding-125m-english}"

# ---- AI Gateway (UC4) ----------------------------------------------------------
# OpenShift's Gateway API controller only publishes DNS for Gateways in openshift-ingress
# (where RHOAI's own gateways live), so the lab Gateway + its TLS Secret go there.
export AI_GATEWAY_NAMESPACE="${AI_GATEWAY_NAMESPACE:-openshift-ingress}"
export AI_GATEWAY_NAME="${AI_GATEWAY_NAME:-ai-gateway}"

# ---- GPU / cost -------------------------------------------------------------
export GPU_NODE_LABEL="${GPU_NODE_LABEL:-nvidia.com/gpu.present=true}"
export GPU_HOURLY_COST_USD="${GPU_HOURLY_COST_USD:-2.50}"   # used by UC12 cost rules

# ---- GitOps -----------------------------------------------------------------
export GIT_REPO_URL="${GIT_REPO_URL:-https://github.com/CHANGE-ME/rhoai-prod-app.git}"
export GIT_REVISION="${GIT_REVISION:-main}"

# ---- Cluster facts (overwritten by common/detect-cluster.sh into env.local.sh) ----
export CLUSTER_PROFILE="${CLUSTER_PROFILE:-multi-node}"   # sno | multi-node
export APPS_DOMAIN="${APPS_DOMAIN:-}"
export GPU_COUNT="${GPU_COUNT:-1}"
export GPU_PRODUCT="${GPU_PRODUCT:-unknown}"
export GPU_MEMORY_MB="${GPU_MEMORY_MB:-24000}"
export STORAGE_CLASS="${STORAGE_CLASS:-}"

# Local overrides
# shellcheck disable=SC1091
[[ -f "${_ENV_DIR}/env.local.sh" ]] && source "${_ENV_DIR}/env.local.sh"
