#!/usr/bin/env bash
# Train an EAGLE-3 speculator for the target model with the vLLM "speculators" project.
# Runs inside the training Job (GPU). Two stages:
#   1. data generation - run the target model over a chat dataset and save hidden states
#   2. training        - fit the small draft head on those hidden states
# VERIFY: script paths and flags change between speculators releases. This script prints --help for both
# entrypoints first, so a mismatch shows up in the Job log immediately.
set -euo pipefail
TARGET="${TARGET_MODEL:?}"
OUT="${OUTPUT_DIR:-/work/speculator}"
SAMPLES="${NUM_SAMPLES:-2000}"
EPOCHS="${EPOCHS:-3}"
SEQ="${MAX_SEQ_LEN:-1024}"

# vLLM and torch come from the image; only the speculators library is added (user site, non-root).
pip install --quiet --user speculators
export PATH="$HOME/.local/bin:$PATH"
# The training/data-generation entrypoints live in the repo's scripts/ dir (no git in the image).
python - <<'PY'
import io, urllib.request, zipfile
data = urllib.request.urlopen("https://github.com/vllm-project/speculators/archive/refs/heads/main.zip").read()
zipfile.ZipFile(io.BytesIO(data)).extractall("/tmp")
PY
cd /tmp/speculators-main
python scripts/data_generation_offline.py --help | head -40 || true
python scripts/train.py --help | head -40 || true

python scripts/data_generation_offline.py \
  --target-model-path "$TARGET" \
  --train-data-path sharegpt \
  --output-dir /work/hidden-states \
  --max-samples "$SAMPLES" \
  --seq-length "$SEQ"

python scripts/train.py \
  --verifier-name-or-path "$TARGET" \
  --data-path /work/hidden-states \
  --save-path "$OUT" \
  --epochs "$EPOCHS" \
  --speculator-type eagle3

ls -la "$OUT"
echo "speculator saved to $OUT"
