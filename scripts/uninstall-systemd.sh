#!/usr/bin/env bash
set -euo pipefail
unit_dir="${XDG_CONFIG_HOME:-$HOME/.config}/systemd/user"
systemctl --user disable --now noticias-diarias.timer
rm -f "$unit_dir/noticias-diarias.timer" "$unit_dir/noticias-diarias.service"
systemctl --user daemon-reload
