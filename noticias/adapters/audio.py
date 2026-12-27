"""Adaptador de audio local y montaje reproducible."""
import hashlib
import json
import math
import os
from pathlib import Path
import subprocess
import time
import wave

from noticias.adapters.ming_worker import atomic_json
from noticias.services.speech_text import spoken_text
from noticias.services.delivery import EMOTIONS, extract_delivery


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def build_job(episode, speakers, config, directory):
    lines = []
    def append(line, story_id):
        text, delivery = extract_delivery(line["text"], line.get("delivery", ""))
        entry = {"speaker": line["speaker"], "text": spoken_text(text), "story_id": story_id}
        if delivery:
            entry["delivery"] = delivery
        if line.get("emotion") in EMOTIONS:
            entry["emotion"] = line["emotion"]
        lines.append(entry)
    if episode.get("presentation"):
        append(episode["presentation"], "__presentation__")
    for segment in episode["segments"]:
        if segment.get("transition"):
            append(segment["transition"], segment["story_id"])
        for line in segment["lines"]:
            append(line, segment["story_id"])
    if episode.get("farewell"):
        append(episode["farewell"], "__farewell__")
    if not lines:
        raise ValueError("El guion no contiene intervenciones")
    profiles = {s["id"]: s for s in speakers}
    used = {line["speaker"] for line in lines}
    if used - profiles.keys():
        raise ValueError("El guion contiene interlocutores desconocidos")
    for speaker in used:
        if not all(profiles[speaker].get(k) for k in ("voice_description", "voice_reference_text")):
            raise ValueError(f"Falta la voz de {speaker}")
    return {"source": config["source"], "model": config["model"], "device": config["device"],
            "voices": config["voices"], "output": str(directory / "turns"),
            "quality": config.get("quality", {"enabled": False}),
            "speakers": {s: {k: profiles[s][k] for k in ("voice_description", "voice_reference_text")}
                         for s in sorted(used)}, "lines": lines}


def run_worker(config, job, directory, progress=None):
    directory.mkdir(parents=True, exist_ok=True)
    job_file = directory / "job.json"
    atomic_json(job_file, job)
    log_path = directory / "ming.log"
    progress_file = Path(job["output"]) / "progress.json"
    if progress_file.exists():
        progress_file.unlink()
    start = time.monotonic()
    with log_path.open("a", encoding="utf-8") as log:
        proc = subprocess.Popen([config["python"], "-m", "noticias.adapters.ming_worker",
                                 "--job", str(job_file)], stdout=log, stderr=subprocess.STDOUT,
                                cwd=config["project_root"])
        try:
            while proc.poll() is None:
                if time.monotonic() - start > config["timeout"]:
                    raise TimeoutError("La síntesis superó el tiempo máximo")
                if progress and progress_file.exists():
                    progress(json.loads(progress_file.read_text(encoding="utf-8")))
                time.sleep(2)
        except BaseException:
            proc.terminate()
            try:
                proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()
            raise
    if proc.returncode:
        tail = log_path.read_text(encoding="utf-8", errors="replace")[-3000:]
        if "Traceback (most recent call last):" in tail:
            tail = "Traceback (most recent call last):" + tail.rsplit("Traceback (most recent call last):", 1)[1]
        raise RuntimeError(f"Ming terminó con código {proc.returncode}. Registro {log_path}\n{tail}")
    rendered = Path(job["output"]) / "rendered.json"
    files = json.loads(rendered.read_text(encoding="utf-8"))["files"]
    if len(files) != len(job["lines"]):
        raise RuntimeError("La síntesis está incompleta")
    return [rendered.parent / file for file in files]


def silence(path, milliseconds, rate=48000):
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(3)
        w.setframerate(rate)
        w.writeframes(b"\0" * (int(rate * milliseconds / 1000) * 3))


def mix(config, files, lines, directory, levels=None):
    """Normaliza formato por turno y monta un máster y un MP3."""
    directory.mkdir(parents=True, exist_ok=True)
    ffmpeg = config["ffmpeg"]
    def execute(args):
        subprocess.run([ffmpeg, "-v", "error", "-y", *map(str, args)], check=True,
                       stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    pause_turn = directory / "pause-turn.wav"
    pause_news = directory / "pause-news.wav"
    silence(pause_turn, config["pause_turn_ms"])
    silence(pause_news, config["pause_news_ms"])
    entries = []
    adjustments = []
    for i, file in enumerate(files):
        if i:
            pause = pause_news if lines[i]["story_id"] != lines[i-1]["story_id"] else pause_turn
            entries.append(pause.name)
        normalized = directory / f"part-{i:04d}.wav"
        gain = 0.0
        if levels and i < len(levels):
            rms, peak = levels[i].get("rms", 0), levels[i].get("peak", 0)
            if rms > 0 and peak > 0:
                limit = config.get("max_gain_db", 6)
                gain = max(-limit, min(limit, config.get("target_rms_db", -22) - 20 * math.log10(rms)))
                gain = min(gain, -0.5 - 20 * math.log10(peak))
        adjustments.append(round(gain, 2))
        execute(["-i", file, "-af", f"volume={gain:.2f}dB", "-ac", "1", "-ar", "48000",
                 "-c:a", "pcm_s24le", normalized])
        entries.append(normalized.name)
    atomic_json(directory / "levels.json", {"gain_db": adjustments})
    listing = directory / "concat.txt"
    listing.write_text("".join(f"file '{name}'\n" for name in entries), encoding="utf-8")
    master = directory / "episode.wav"
    temp = directory / "episode.tmp.wav"
    execute(["-f", "concat", "-safe", "1", "-i", listing,
             "-af", f"loudnorm=I={config.get('loudness_lufs', -19)}:TP=-1.5:LRA=11", "-ar", "48000",
             "-ac", "1", "-c:a", "pcm_s24le", temp])
    os.replace(temp, master)
    temp_mp3 = directory / "episode.tmp.mp3"
    execute(["-i", master, "-c:a", "libmp3lame", "-b:a", config.get("mp3_bitrate", "320k"), temp_mp3])
    os.replace(temp_mp3, directory / "episode.mp3")
    return master, directory / "episode.mp3"


def render_ming(episode, speakers, config, directory, progress=None):
    from noticias.scheduler import scheduler_lock
    directory = Path(directory).resolve()
    job = build_job(episode, speakers, config, directory)
    with scheduler_lock(config["voices"] + ".audio"):
        files = run_worker(config, job, directory, progress)
    checkpoint = Path(job["output"]) / "checkpoint.json"
    levels = None
    if checkpoint.exists():
        turns = json.loads(checkpoint.read_text(encoding="utf-8")).get("lines", {})
        levels = [turns.get(str(i), {}).get("quality", {}) for i in range(len(files))]
    master, mp3 = mix(config, files, job["lines"], directory / "mix", levels)
    manifest = {"schema_version": 1, "episode_id": episode["episode_id"],
                "run_id": episode["run_id"], "job_sha256": digest(job),
                "master": str(master), "mp3": str(mp3), "lines": job["lines"]}
    atomic_json(directory / "audio.json", manifest)
    return manifest


def render_episode(episode, speakers, config, directory, progress=None):
    providers = {"ming": render_ming}
    try:
        renderer = providers[config.get("provider", "ming")]
    except KeyError as exc:
        raise ValueError("Proveedor de audio desconocido") from exc
    return renderer(episode, speakers, config, directory, progress)
