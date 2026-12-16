#!/usr/bin/env bash
# Run stub LLM + app on this machine (no cluster, no GPU), then smoke-test it.
set -euo pipefail
APP_DIR="$(cd "$(dirname "$0")/.." && pwd)"; ROOT="$(cd "$APP_DIR/.." && pwd)"
VENV="${VENV:-$APP_DIR/.venv}"
[[ -d "$VENV" ]] || { python3 -m venv "$VENV"; "$VENV/bin/pip" install -q -r "$APP_DIR/requirements-dev.txt"; }
cd "$APP_DIR"
"$VENV/bin/uvicorn" stub_llm.server:app --port 8001 --log-level warning & STUB=$!
APP_DOCS_DIR="$ROOT/data/policies" APP_LLM_BASE_URL=http://localhost:8001/v1 APP_LLM_MODEL=stub \
  "$VENV/bin/uvicorn" app.main:app --port 8080 --log-level warning & APP=$!
trap 'kill $STUB $APP 2>/dev/null' EXIT
for _ in $(seq 30); do curl -s localhost:8080/healthz >/dev/null && break; sleep 0.5; done
BASE_URL=http://localhost:8080 "$APP_DIR/scripts/smoke-test.sh"
if [[ "${1:-}" == "--serve" ]]; then echo "UI: http://localhost:8080  (Ctrl-C to stop)"; wait; fi
