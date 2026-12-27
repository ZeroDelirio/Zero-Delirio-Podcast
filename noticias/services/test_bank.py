"""Banco local de ejecución guiada con artefactos aislados por sesión."""
from copy import deepcopy
from dataclasses import asdict, is_dataclass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import shutil
import threading
from urllib.parse import parse_qs, urlsplit
import uuid
import webbrowser

from noticias.adapters.ming_worker import atomic_json
from noticias.models import utc_now
from noticias.pipeline import run
from noticias.services.progress import STAGES
from noticias.services.storage import Store


def serializable(value):
    if is_dataclass(value):
        return asdict(value)
    raise TypeError(type(value).__name__)


def isolated_config(config, root):
    local = deepcopy(config)
    root = Path(root).resolve()
    local["app"]["database"] = str(root / "noticias.sqlite3")
    local["ui"]["auto_open"] = False
    local["podcast"]["output"] = str(root / "podcast.json")
    local["podcast"]["history_database"] = config["app"]["database"]
    if local.get("audio", {}).get("enabled"):
        source = Path(local["audio"]["voices"])
        voices = root / "voices"
        if source.exists():
            shutil.copytree(source, voices, dirs_exist_ok=True)
        local["audio"]["voices"] = str(voices)
        local["audio"]["output"] = str(root / "episodes")
        local["audio"]["work"] = str(root / "work")
    publishing = local["publishing"]
    publishing["directory"] = str(root / "public" / "principal")
    publishing.update(preserve_remote_feed=True, allow_new_feed=False, guid_namespace="prueba-" + root.name,
                      test_suffix=root.name)
    for target in publishing.get("targets", []):
        target["directory"] = str(root / "public" / target["name"])
        target.update(preserve_remote_feed=True, allow_new_feed=False, guid_namespace="prueba-" + root.name,
                      test_suffix=root.name)
    return local


def target_list(config):
    publishing = config["publishing"]
    return [{"name": t["name"], "provider": t.get("provider", publishing["provider"])}
            for t in publishing.get("targets", [])] or [
                {"name": "principal", "provider": publishing["provider"]}]


class BankController:
    def __init__(self, root, targets):
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)
        self.allowed_targets = {t["name"] for t in targets}
        self.targets = []
        self.condition = threading.Condition()
        self.decision = None
        self.automatic = False
        self.cancelled = False
        self.state = {"id": self.root.name, "status": "running", "run_id": None,
                      "created_at": utc_now().isoformat(), "waiting": None,
                      "stages": {}, "error": None}
        self.save()

    def save(self):
        atomic_json(self.root / "state.json", self.state)

    def set_run(self, run_id):
        with self.condition:
            self.state["run_id"] = run_id
            self.save()

    def before(self, key):
        with self.condition:
            if self.cancelled:
                raise RuntimeError("Sesión cancelada")
            self.state.update(status="waiting", waiting=key)
            self.state["stages"][key] = {"status": "waiting"}
            self.save()
            while self.decision is None and not (self.automatic and key != "publish"):
                self.condition.wait()
                if self.cancelled:
                    raise RuntimeError("Sesión cancelada")
            decision = self.decision or "run"
            self.decision = None
            self.state.update(status="running", waiting=None)
            self.state["stages"][key] = {"status": "running" if decision == "run" else "skipped",
                                         "started_at": utc_now().isoformat()}
            self.save()
            return decision == "run"

    def decide(self, action, targets):
        with self.condition:
            if action == "stop":
                self.cancelled = True
                self.condition.notify_all()
                return
            if self.state["status"] != "waiting":
                raise ValueError("No hay una etapa esperando decisión")
            if action not in ("run", "skip", "auto"):
                raise ValueError("Decisión desconocida")
            if set(targets) - self.allowed_targets:
                raise ValueError("Destino desconocido")
            if self.state["waiting"] == "publish":
                self.targets = list(targets)
            if action == "auto":
                self.automatic = True
                action = "run"
            self.decision = action
            self.condition.notify_all()

    def after(self, key, value):
        path = self.root / "artifacts" / (key + ".json")
        path.parent.mkdir(parents=True, exist_ok=True)
        data = json.dumps(value, default=serializable, ensure_ascii=False, indent=2)
        path.write_text(data + "\n", encoding="utf-8")
        with self.condition:
            stage = self.state["stages"].setdefault(key, {})
            stage.update(status="ok", finished_at=utc_now().isoformat())
            self.save()

    def finish(self, error=None, stopped=False):
        with self.condition:
            self.state.update(status="cancelled" if self.cancelled or stopped else "failed" if error else "finished",
                              waiting=None, error=error)
            self.save()


def run_session(config, controller):
    store = None
    try:
        local = isolated_config(config, controller.root)
        store = Store(local["app"]["database"])
        run_id = run(local, store, controller=controller)
        row = store.db.execute("SELECT status,error FROM runs WHERE id=?", (run_id,)).fetchone()
        controller.finish(row["error"], stopped=row["status"] == "failed")
    except Exception as exc:
        controller.finish(str(exc))
    finally:
        if store:
            store.close()


PAGE = Path(__file__).with_suffix(".html").read_text(encoding="utf-8")


def serve(config, port=8766, open_browser=True):
    root = Path(config["_path"]).parent / "data" / "test-bank"
    root.mkdir(parents=True, exist_ok=True)
    manager = {"controller": None}
    manager_lock = threading.Lock()
    labels = dict(STAGES)
    targets = target_list(config)

    def session_path(identifier):
        if not identifier or len(identifier) != 32 or any(c not in "0123456789abcdef" for c in identifier):
            raise ValueError("Sesión inválida")
        path = root / identifier
        if not path.is_dir():
            raise ValueError("Sesión inexistente")
        return path

    class Handler(BaseHTTPRequestHandler):
        def send_json(self, value, status=200):
            data = json.dumps(value, ensure_ascii=False).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self):
            url = urlsplit(self.path)
            query = parse_qs(url.query)
            try:
                if url.path == "/":
                    data = PAGE.replace("LABELS_PLACEHOLDER", json.dumps(labels, ensure_ascii=False)).encode()
                    self.send_response(200)
                    self.send_header("Content-Type", "text/html; charset=utf-8")
                    self.end_headers()
                    self.wfile.write(data)
                elif url.path == "/sessions":
                    controller = manager["controller"]
                    active = (controller.root.name if controller and controller.state["status"] in
                              ("running", "waiting") else None)
                    ids = [p.name for p in sorted(root.iterdir(), key=lambda p: p.stat().st_mtime, reverse=True)
                           if p.is_dir() and (p / "state.json").exists()]
                    self.send_json({"sessions": ids, "active": active, "targets": targets})
                elif url.path in ("/state", "/artifact", "/file"):
                    path = session_path(query.get("session", [""])[0])
                    if url.path == "/state":
                        self.send_json(json.loads((path / "state.json").read_text(encoding="utf-8")))
                    elif url.path == "/artifact":
                        stage = query.get("stage", [""])[0]
                        if stage not in labels:
                            raise ValueError("Etapa inválida")
                        self.send_json(json.loads((path / "artifacts" / (stage + ".json")).read_text(encoding="utf-8")))
                    else:
                        kind = query.get("kind", [""])[0]
                        if kind not in ("mp3", "notes"):
                            raise ValueError("Archivo inválido")
                        audio = json.loads((path / "artifacts" / "audio.json").read_text(encoding="utf-8"))
                        file = Path(audio[kind]).resolve()
                        if not file.is_relative_to(path.resolve()):
                            raise ValueError("Archivo fuera de la sesión")
                        data = file.read_bytes()
                        self.send_response(200)
                        self.send_header("Content-Type", "audio/mpeg" if kind == "mp3" else "text/plain; charset=utf-8")
                        self.send_header("Content-Length", str(len(data)))
                        self.end_headers()
                        self.wfile.write(data)
                else:
                    self.send_error(404)
            except (ValueError, KeyError, OSError) as exc:
                self.send_json({"error": str(exc)}, 400)

        def do_POST(self):
            try:
                size = int(self.headers.get("Content-Length", "0"))
                if size > 10000:
                    raise ValueError("Petición demasiado grande")
                body = json.loads(self.rfile.read(size) or b"{}")
                if self.path == "/start":
                    with manager_lock:
                        old = manager["controller"]
                        if old and old.state["status"] in ("running", "waiting"):
                            raise ValueError("Ya existe una sesión activa")
                        identifier = uuid.uuid4().hex
                        controller = BankController(root / identifier, targets)
                        manager["controller"] = controller
                        threading.Thread(target=run_session, args=(config, controller), daemon=True).start()
                    self.send_json({"id": identifier})
                elif self.path == "/decision":
                    controller = manager["controller"]
                    if not controller:
                        raise ValueError("No hay sesión activa")
                    controller.decide(body.get("action"), body.get("targets", []))
                    self.send_json({"ok": True})
                else:
                    self.send_error(404)
            except (ValueError, KeyError, OSError) as exc:
                self.send_json({"error": str(exc)}, 400)

        def log_message(self, format, *args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    url = f"http://127.0.0.1:{port}/"
    print(f"Banco de pruebas Zero Delirio {url}", flush=True)
    if open_browser:
        webbrowser.open(url)
    try:
        server.serve_forever()
    finally:
        controller = manager["controller"]
        if controller:
            controller.decide("stop", [])
        server.server_close()
