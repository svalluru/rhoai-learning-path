#!/usr/bin/env bash
# Run the guardrails server locally against any OpenAI-compatible endpoint.
#   ./run_local.sh            uses LLM_* from .env (remote ${REMOTE_TOOL_MODEL}); serves on :8000
source "$(cd "$(dirname "$0")/../../.." && pwd)/common/lib.sh"
HERE="$(cd "$(dirname "$0")" && pwd)"
CONFIG_ID="${CONFIG_ID:-rhoai-labs}"
OUT="${REPO_ROOT}/results/guardrails-config/${CONFIG_ID}"
mkdir -p "$OUT"
envsubst '$LLM_MODEL $LLM_BASE_URL' < "$HERE/config/config.yml" > "$OUT/config.yml"
cp "$HERE/config/rails.co" "$HERE/config/prompts.yml" "$OUT/"
ok "rendered config -> $OUT"
py_env
# The server needs the [server] extra (FastAPI/uvicorn); the plain package exits with
# "Server dependencies are missing".
python -c "import nemoguardrails.server.api" 2>/dev/null || pip install -q "nemoguardrails[server]>=0.10"
export OPENAI_API_BASE="$LLM_BASE_URL" OPENAI_API_KEY="$LLM_API_KEY"
log "starting nemoguardrails server on :8000 (config_id=${CONFIG_ID})"
exec nemoguardrails server --config "$(dirname "$OUT")" --port 8000 --default-config-id "$CONFIG_ID"
