#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
root="$PWD/.local/quality"
mkdir -p "$root"
if [[ ! -x "$root/venv/bin/python" ]]; then uv venv --python 3.11 "$root/venv"; fi
uv pip install --python "$root/venv/bin/python" \
  'faster-whisper==1.2.1' 'num2words==0.5.14' 'soundfile==0.13.1'
HF_HOME="$root/cache" "$root/venv/bin/python" - <<'PY'
from huggingface_hub import snapshot_download
snapshot_download("Systran/faster-whisper-small",
    revision="536b0662742c02347bc0e980a01041f333bce120", local_dir=".local/quality/model")
PY
