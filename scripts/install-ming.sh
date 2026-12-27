#!/usr/bin/env bash
# Instalación local para Linux y GPU NVIDIA compatible con CUDA 12.8.
set -euo pipefail
cd "$(dirname "$0")/.."
root="$PWD/.local/ming"
mkdir -p "$root" .local/bin
if [[ ! -x "$root/venv/bin/python" ]]; then
  uv venv --python 3.11 "$root/venv"
fi
uv pip install --python "$root/venv/bin/python" --no-deps \
  --index-url https://download.pytorch.org/whl/cu128 \
  'torch==2.8.0+cu128' 'torchaudio==2.8.0+cu128'
uv pip install --python "$root/venv/bin/python" --no-deps -r runtime/ming-requirements.txt
if [[ ! -d "$root/src/.git" ]]; then
  git init -q "$root/src"
  git -C "$root/src" remote add origin https://github.com/inclusionAI/Ming-3.0-tts.git
  git -C "$root/src" fetch -q --depth 1 origin c88c023ea6ccc08fd1e7a1d289cb6246c21deff1
  git -C "$root/src" checkout -q --detach FETCH_HEAD
elif [[ "$(git -C "$root/src" rev-parse HEAD)" != c88c023ea6ccc08fd1e7a1d289cb6246c21deff1 ]]; then
  echo "La revisión de Ming instalada es diferente" >&2
  exit 1
fi
"$root/venv/bin/python" - <<'PY'
from huggingface_hub import snapshot_download
snapshot_download("inclusionAI/Ming-3.0-tts-0.5B",
    revision="ffd36ab5764c39c7e5565dfed66a3aeeced58ab9", local_dir=".local/ming/model")
PY
"$root/venv/bin/python" - <<'PY'
import imageio_ffmpeg, shutil
from pathlib import Path
target = Path(".local/bin/ffmpeg")
if not target.exists():
    shutil.copy2(imageio_ffmpeg.get_ffmpeg_exe(), target)
    target.chmod(0o755)
PY
echo "Ming preparado"
