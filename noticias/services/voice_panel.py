"""Panel local para editar perfiles y escuchar una muestra de Ming."""
from html import escape
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import sqlite3
import tempfile
import threading
import tomllib
from urllib.parse import parse_qs, urlparse
import uuid
import webbrowser

from noticias.adapters.audio import render_episode
from noticias.services.podcast import load_speakers


def latest_dialogue(config, speaker_id):
    """Lee el último guion guardado aunque la exportación adicional esté desactivada."""
    database = Path(config["app"]["database"])
    if database.is_file():
        try:
            with sqlite3.connect(database.resolve().as_uri() + "?mode=ro", uri=True) as db:
                row = db.execute("SELECT data FROM podcast_runs WHERE status='ok' "
                                 "ORDER BY id DESC LIMIT 1").fetchone()
            if row:
                return json.loads(row[0])["segments"]
        except (sqlite3.Error, ValueError, KeyError, TypeError):
            pass
    try:
        return json.loads(Path(config["podcast"]["output"]).read_text(encoding="utf-8"))["segments"]
    except (OSError, ValueError, KeyError):
        return [{"story_id": "preview", "lines": [{"speaker": speaker_id, "text": "Hoy repasamos las noticias."}]}]

PAGE = """<!doctype html><html lang="es"><meta charset="utf-8">
<title>Voces de Zero Delirio</title><style>
body{font:16px system-ui;max-width:900px;margin:2rem auto;padding:0 1rem;color:#17212b}
textarea,select,button{font:inherit;padding:.6rem}textarea{width:98%;min-height:12rem}
button{cursor:pointer}pre{white-space:pre-wrap}section{margin:2rem 0}
</style><h1>Voces de Zero Delirio</h1>{message}
<section><h2>Personalidad y voz</h2><p>Modifica la descripción sonora de cada personaje. La personalidad editorial se edita en la biblia de personajes. Cambiar la descripción o el texto de referencia genera una nueva voz al probarla.</p>{profiles}</section>
<section><details><summary>Editar documento TOML completo</summary><form method="post" action="/save">
<textarea name="document" style="min-height:25rem">{document}</textarea>
<p><button>Guardar perfiles</button></p></form></details></section>
<section><h2>Escuchar una voz guardada</h2><form method="post" action="/preview">
<select name="speaker">{options}</select>
<textarea name="text" maxlength="500">Hoy repasamos las noticias más importantes del día.</textarea>
<p><button>Generar muestra</button></p></form>{preview}</section>
<section><h2>Probar un diálogo</h2><p>Edita el JSON para escuchar una prueba local.
Los cambios aquí no modifican el guion publicado.</p><form method="post" action="/dialogue">
<textarea name="dialogue" style="min-height:16rem">{dialogue}</textarea>
<p><button>Generar diálogo de prueba</button></p></form></section></html>"""


def serve(config, port=8765, open_browser=True):
    path = Path(config["podcast"]["speakers_file"])
    preview_root = Path(config["audio"]["output"]) / "preview"
    state = {"busy": False, "message": "", "file": None}
    lock = threading.Lock()

    def preview(segments):
        try:
            speakers = load_speakers(str(path))
            known = {s["id"] for s in speakers}
            lines = [line for segment in segments for line in segment["lines"]]
            if not 1 <= len(lines) <= 100 or any(
                line.get("speaker") not in known or not isinstance(line.get("text"), str)
                or not 1 <= len(line["text"].strip()) <= 2000 for line in lines
            ):
                raise ValueError("Diálogo inválido o interlocutor desconocido")
            segments = [{"story_id": segment.get("story_id", str(i)),
                         "lines": [{"speaker": line["speaker"], "text": line["text"]}
                                   for line in segment["lines"]]}
                        for i, segment in enumerate(segments)]
            out = preview_root / uuid.uuid4().hex
            episode = {"run_id": 0, "episode_id": 0, "segments": segments}
            audio = render_episode(episode, speakers, config["audio"], out)
            with lock:
                state.update(file=audio["mp3"], message="Muestra generada")
        except Exception as exc:
            with lock:
                state["message"] = f"No se pudo generar la muestra. {exc}"
        finally:
            with lock:
                state["busy"] = False

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            if urlparse(self.path).path == "/audio":
                with lock:
                    file = state["file"]
                if not file:
                    self.send_error(404)
                    return
                data = Path(file).read_bytes()
                self.send_response(200)
                self.send_header("Content-Type", "audio/mpeg")
                self.end_headers()
                self.wfile.write(data)
                return
            if urlparse(self.path).path != "/":
                self.send_error(404)
                return
            document = path.read_text(encoding="utf-8")
            speakers = tomllib.loads(document)["speakers"]
            options = "".join(f'<option value="{escape(s["id"])}">{escape(s["name"])}</option>'
                              for s in speakers)
            profiles = ""
            for speaker in speakers:
                profiles += (f'<details><summary>{escape(speaker["name"])} · {escape(speaker["id"])}</summary>'
                             f'<form method="post" action="/profiles"><input type="hidden" name="id" value="{escape(speaker["id"])}">')
                for key, label in (("name", "Nombre"),
                                   ("voice_description", "Descripción de voz para Ming"),
                                   ("voice_reference_text", "Texto de referencia")):
                    profiles += (f'<p><label>{label}<textarea name="{key}" style="min-height:4rem">'
                                 f'{escape(speaker.get(key, ""))}</textarea></label></p>')
                profiles += '<button>Guardar personaje</button></form></details>'
            with lock:
                message = "Generando muestra. Recarga la página para consultar el resultado." if state["busy"] else state["message"]
                player = '<audio controls src="/audio"></audio>' if state["file"] else ""
            dialogue = latest_dialogue(config, speakers[0]["id"])
            body = PAGE.replace("{document}", escape(document)).replace("{options}", options).replace(
                "{message}", f"<p>{escape(message)}</p>").replace("{preview}", player).replace(
                "{dialogue}", escape(json.dumps(dialogue, ensure_ascii=False, indent=2))).replace(
                "{profiles}", profiles).encode()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.end_headers()
            self.wfile.write(body)

        def do_POST(self):
            size = int(self.headers.get("Content-Length", "0"))
            if size > 100000:
                self.send_error(413)
                return
            fields = parse_qs(self.rfile.read(size).decode())
            try:
                if self.path in ("/save", "/profiles"):
                    if self.path == "/profiles":
                        profiles = tomllib.loads(path.read_text(encoding="utf-8"))["speakers"]
                        speaker = next((s for s in profiles if s["id"] == fields["id"][0]), None)
                        if speaker is None:
                            raise ValueError("Personaje desconocido")
                        for key in ("name", "voice_description", "voice_reference_text"):
                            speaker[key] = fields[key][0].strip()
                        document = "\n\n".join(
                            "[[speakers]]\n" + "\n".join(f"{key} = {json.dumps(value, ensure_ascii=False)}"
                                                           for key, value in profile.items())
                            for profile in profiles) + "\n"
                    else:
                        document = fields["document"][0]
                    profiles = tomllib.loads(document)["speakers"]
                    if not profiles or len({s["id"] for s in profiles}) != len(profiles):
                        raise ValueError("Identificadores repetidos o perfiles vacíos")
                    import re
                    for s in profiles:
                        if not re.fullmatch(r"[A-Za-z0-9_-]+", s["id"]) or not all(
                            isinstance(s.get(k), str) and s[k].strip() for k in
                            ("name", "voice_description", "voice_reference_text")):
                            raise ValueError("Perfil incompleto")
                    with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=path.parent,
                                                     delete=False) as temp:
                        temp.write(document)
                    os.replace(temp.name, path)
                    with lock:
                        state["message"] = "Perfiles guardados"
                elif self.path in ("/preview", "/dialogue"):
                    if self.path == "/dialogue":
                        segments = json.loads(fields["dialogue"][0])
                        if not isinstance(segments, list) or not segments:
                            raise ValueError("Se esperaba una lista de segmentos")
                    else:
                        speaker, text = fields["speaker"][0], fields["text"][0].strip()
                        if not text or len(text) > 500:
                            raise ValueError("Texto vacío o demasiado largo")
                        segments = [{"story_id": "preview", "lines": [{"speaker": speaker, "text": text}]}]
                    with lock:
                        if state["busy"]:
                            raise ValueError("Ya hay una muestra en proceso")
                        state.update(busy=True, file=None)
                    threading.Thread(target=preview, args=(segments,), daemon=True).start()
                else:
                    self.send_error(404)
                    return
            except (ValueError, KeyError) as exc:
                with lock:
                    state["message"] = str(exc)
            self.send_response(303)
            self.send_header("Location", "/")
            self.end_headers()

    server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    url = f"http://127.0.0.1:{port}/"
    print(f"Panel local de voces {url}", flush=True)
    if open_browser:
        webbrowser.open(url)
    try:
        server.serve_forever()
    finally:
        server.server_close()
