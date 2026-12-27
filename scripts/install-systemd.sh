#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
project_dir="$(pwd)"
python_path="$project_dir/.venv/bin/python"
if [[ ! -x "$python_path" ]]; then
  echo "Crea primero .venv e instala el proyecto." >&2
  exit 1
fi
unit_dir="${XDG_CONFIG_HOME:-$HOME/.config}/systemd/user"
mkdir -p "$unit_dir"
# systemd expande los signos % de las rutas.
escaped_dir="${project_dir//%/%%}"
escaped_python="${python_path//%/%%}"
cat > "$unit_dir/noticias-diarias.service" <<UNIT
[Unit]
Description=Recopilación diaria de noticias

[Service]
Type=oneshot
Restart=on-failure
RestartSec=15min
WorkingDirectory=$escaped_dir
ExecStart="$escaped_python" -m noticias --config "$escaped_dir/config.toml" daily
Environment=PYTHONUNBUFFERED=1
UNIT
cat > "$unit_dir/noticias-diarias.timer" <<'UNIT'
[Unit]
Description=Noticias a las 06:00 de Madrid

[Timer]
OnCalendar=*-*-* 06:00:00 Europe/Madrid
Persistent=true
Unit=noticias-diarias.service

[Install]
WantedBy=timers.target
UNIT
systemctl --user daemon-reload
systemctl --user enable --now noticias-diarias.timer
systemctl --user list-timers noticias-diarias.timer
