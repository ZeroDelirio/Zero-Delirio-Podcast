"""Panel web local de edición y escucha de voces Ming."""
import json
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import threading
import tomllib
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from noticias.config import load_config
from noticias.services.delivery import EMOTIONS, TAGS
from noticias.services.speech_text import spoken_text

PAGE = """<!doctype html><meta charset=utf-8><title>Zero Delirio · Ming</title>
<style>body{max-width:850px;margin:32px auto;font:16px system-ui;padding:12px}
textarea,select{width:100%;padding:8px;box-sizing:border-box}button{padding:10px;margin:8px}
label{display:block;margin-top:12px}</style>
<h1>Laboratorio Ming</h1><label>Voz<select id="voice"></select></label>
<label>Descripción acústica<textarea id="desc" rows=6></textarea></label>
<label>Texto de referencia<textarea id="ref" rows=3></textarea></label>
<label>Texto de prueba<textarea id="text" rows=3>¡Buenos días! Hoy contamos con cuarenta y tres noticias.</textarea></label>
<label>Emoción<select id="emotion"></select></label>
<label>Etiqueta<select id="tag"></select></label>
<button onclick="action('preview')">Generar prueba</button>
<button onclick="action('save')">Guardar voz</button><p id="status"></p><audio id="player" controls></audio>
<script>
let voices={}, token=TOKEN;
const el=id=>document.getElementById(id);
function fill(){let v=voices[el('voice').value];el('desc').value=v.voice_description;el('ref').value=v.voice_reference_text}
fetch('/data').then(r=>r.json()).then(d=>{voices=Object.fromEntries(d.voices.map(v=>[v.id,v]));
for(let v of d.voices) el('voice').add(new Option(v.name,v.id));
for(let [id,values] of [['emotion',d.emotions],['tag',d.tags]]) for(let v of values) el(id).add(new Option(v||'Sin control',v));
el('voice').onchange=fill;fill()});
async function action(op){el('status').textContent='Procesando…';
try{let r=await fetch('/'+op,{method:'POST',headers:{'Content-Type':'application/json','X-Panel-Token':token},
body:JSON.stringify({id:el('voice').value,voice_description:el('desc').value,voice_reference_text:el('ref').value,
text:el('text').value,emotion:el('emotion').value,delivery:el('tag').value})});
if(!r.ok)throw Error(await r.text());
if(op==='preview'){el('player').src='/audio?t='+Date.now();el('player').play()}
el('status').textContent=op==='save'?'Guardado':'Prueba lista';
}catch(e){el('status').textContent=e.message}}
</script>"""


def main():
    import secrets
    config = load_config(str(ROOT / "config.toml"))
    audio = config["audio"]
    voice_file = ROOT / config["podcast"]["speakers_file"]
    token = secrets.token_urlsafe(32)
    lock = threading.Lock()
    with tempfile.TemporaryDirectory(prefix="zero-delirio-ming-") as temp:
        folder = Path(temp)

        class Handler(BaseHTTPRequestHandler):
            def reply(self, body, kind="application/json", status=200):
                if not isinstance(body, bytes):
                    body = body.encode()
                self.send_response(status)
                self.send_header("Content-Type", kind)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def do_GET(self):
                if self.path == "/":
                    self.reply(PAGE.replace("TOKEN", json.dumps(token)), "text/html; charset=utf-8")
                elif self.path == "/data":
                    voices = tomllib.loads(voice_file.read_text())["speakers"]
                    self.reply(json.dumps({"voices": voices, "emotions": ["", *EMOTIONS], "tags": ["", *TAGS]}))
                elif self.path.startswith("/audio?") and (folder / "turns/turn-0000.wav").exists():
                    self.reply((folder / "turns/turn-0000.wav").read_bytes(), "audio/wav")
                else:
                    self.reply("No encontrado", status=404)

            def do_POST(self):
                if self.headers.get("X-Panel-Token") != token:
                    self.reply("Acceso denegado", status=403)
                    return
                if self.path not in ("/save", "/preview"):
                    self.reply("No encontrado", status=404)
                    return
                try:
                    size = int(self.headers.get("Content-Length", "0"))
                    if not 0 < size < 30000:
                        raise ValueError("Solicitud inválida")
                    data = json.loads(self.rfile.read(size))
                    with lock:
                        text = voice_file.read_text()
                        voices = tomllib.loads(text)["speakers"]
                        if data["id"] not in {v["id"] for v in voices}:
                            raise ValueError("Voz desconocida")
                        values = {k: data[k].strip() for k in ("voice_description", "voice_reference_text")}
                        if not all(values.values()):
                            raise ValueError("Completa la descripción y referencia")
                        if self.path == "/save":
                            chunks = text.split("[[speakers]]")
                            for i in range(1, len(chunks)):
                                if tomllib.loads("[[speakers]]" + chunks[i])["speakers"][0]["id"] == data["id"]:
                                    for key, value in values.items():
                                        chunks[i] = re.sub(r"(?m)^" + key + r"\s*=.*$",
                                            lambda m: key + " = " + json.dumps(value, ensure_ascii=False), chunks[i], count=1)
                            updated = "[[speakers]]".join(chunks)
                            tomllib.loads(updated)
                            voice_file.write_text(updated)
                        else:
                            if data.get("emotion", "") not in ("", *EMOTIONS) or data.get("delivery", "") not in ("", *TAGS):
                                raise ValueError("Control inválido")
                            job = {"source": audio["source"], "model": audio["model"], "device": audio["device"],
                                   "voices": str(folder / "voices"), "output": str(folder / "turns"),
                                   "quality": {"enabled": False}, "speakers": {data["id"]: values},
                                   "lines": [{"speaker": data["id"], "text": spoken_text(data["text"]),
                                              "emotion": data.get("emotion", ""), "delivery": data.get("delivery", "")}]}
                            (folder / "job.json").write_text(json.dumps(job, ensure_ascii=False))
                            with (folder / "preview.log").open("w") as log:
                                subprocess.run([audio["python"], "-m", "noticias.adapters.ming_worker",
                                                "--job", str(folder / "job.json")], cwd=ROOT, stdout=log,
                                               stderr=subprocess.STDOUT, check=True, timeout=audio["timeout"])
                    self.reply("{}")
                except Exception as exc:
                    self.reply(str(exc) + " · Registro: " + str(folder / "preview.log"), status=400)

        server = ThreadingHTTPServer(("127.0.0.1", 8765), Handler)
        url = "http://127.0.0.1:8765"
        print("Panel disponible en", url, flush=True)
        webbrowser.open(url)
        try:
            server.serve_forever()
        finally:
            server.server_close()


if __name__ == "__main__":
    main()
