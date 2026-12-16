#!/usr/bin/env bash
# Layer-by-layer verification of the capstone path. Writes results/capstone-report.md.
source "$(cd "$(dirname "$0")/../../.." && pwd)/common/lib.sh"
require_login
UC_DIR="$(cd "$(dirname "$0")" && pwd)"
export ADAPTER_NAME="${ADAPTER_NAME:-acme-it}"
py_env
python "$UC_DIR/scripts/capstone.py" --out "$UC_DIR/results/capstone-report.md" "$@"
