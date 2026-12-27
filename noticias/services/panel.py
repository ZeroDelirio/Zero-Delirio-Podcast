"""Abre el panel en una terminal gráfica cuando existe una sesión disponible."""
import logging
import os
import shutil
import subprocess
import sys
from pathlib import Path

log = logging.getLogger(__name__)


def open_panel(config: dict, run_id: int, episode_id: int | None = None) -> bool:
    if not config.get("ui", {}).get("auto_open", False):
        return False
    command = [sys.executable, "-m", "noticias", "--config", config["_path"]]
    if episode_id is None:
        command += ["status", "--run-id", str(run_id)]
        unit = f"noticias-panel-{run_id}"
    else:
        command += ["podcast-status", "--episode-id", str(episode_id)]
        unit = f"noticias-podcast-panel-{episode_id}"
    command += ["--watch", "--until-done", "--hold"]
    cwd = str(Path(config["_path"]).parent)
    try:
        if os.name == "nt":
            subprocess.Popen(command, cwd=cwd, creationflags=subprocess.CREATE_NEW_CONSOLE)
            return True
        env = os.environ.copy()
        # Los servicios de usuario pueden recibir las variables gráficas del gestor systemd.
        if not (env.get("DISPLAY") or env.get("WAYLAND_DISPLAY")) and shutil.which("systemctl"):
            result = subprocess.run(["systemctl", "--user", "show-environment"], capture_output=True,
                                    text=True, timeout=3, check=False)
            allowed = {"DISPLAY", "WAYLAND_DISPLAY", "XAUTHORITY", "DBUS_SESSION_BUS_ADDRESS"}
            for line in result.stdout.splitlines():
                key, sep, value = line.partition("=")
                if sep and key in allowed:
                    env.setdefault(key, value)
        if not (env.get("DISPLAY") or env.get("WAYLAND_DISPLAY")):
            log.info("Panel gráfico no disponible. Consultar con noticias status --watch")
            return False
        terminal = next((name for name in ("x-terminal-emulator", "gnome-terminal", "konsole", "xterm")
                         if shutil.which(name)), None)
        if not terminal:
            log.info("No hay terminal gráfica disponible para el panel")
            return False
        terminal_command = [terminal, "--" if terminal == "gnome-terminal" else "-e", *command]
        if env.get("INVOCATION_ID") and shutil.which("systemd-run"):
            # Una unidad independiente mantiene la ventana al terminar el servicio principal.
            keys = ("DISPLAY", "WAYLAND_DISPLAY", "XAUTHORITY", "DBUS_SESSION_BUS_ADDRESS")
            launch = ["systemd-run", "--user", "--collect", f"--unit={unit}",
                      f"--working-directory={cwd}"]
            launch += [f"--setenv={key}={env[key]}" for key in keys if env.get(key)]
            subprocess.run([*launch, "--", *terminal_command], env=env, capture_output=True,
                           timeout=5, check=True)
        else:
            subprocess.Popen(terminal_command, cwd=cwd, env=env, start_new_session=True,
                             stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return True
    except (OSError, subprocess.SubprocessError) as exc:
        log.warning("No se pudo abrir el panel gráfico: %s", exc)
        return False
