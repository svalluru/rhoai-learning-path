#!/usr/bin/env bash
# UC22 verification: run a task that needs all three sub-agents through the deployed API.
source "$(cd "$(dirname "$0")/../../.." && pwd)/common/lib.sh"
HERE="$(cd "$(dirname "$0")" && pwd)"
require_login
py_env
PORT="${PORT:-18080}"
oc port-forward -n "$NS_AGENTS" svc/agent-supervisor "$PORT:8080" >/dev/null 2>&1 &
PF=$!; trap 'kill $PF 2>/dev/null' EXIT
wait_for "supervisor port-forward" 30 curl -sf "http://127.0.0.1:$PORT/readyz"
cd "$HERE"
mkdir -p "$REPO_ROOT/results"
python -m supervisor.cli --api "http://127.0.0.1:$PORT" --out "$REPO_ROOT/results/uc22-verify.json"
python - "$REPO_ROOT/results/uc22-verify.json" <<'PY'
import json, sys
r = json.load(open(sys.argv[1]))
agents = {s["agent"] for s in r["steps"]}
missing = {"research", "code", "summarizer"} - agents
print("PASS: all 3 sub-agents used" if not missing else f"WARN: sub-agents not used: {missing}")
sys.exit(0 if r["answer"] else 1)
PY
