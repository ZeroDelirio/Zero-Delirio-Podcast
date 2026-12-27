"""Compara la locución cruda y normalizada de millares con Ming y Whisper."""
import json
from pathlib import Path
import shutil
import sys
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from noticias.adapters.audio import run_worker
from noticias.adapters.quality_client import QualityClient
from noticias.config import load_config
from noticias.services.podcast import load_speakers
from noticias.services.speech_text import spoken_text
from noticias.scheduler import scheduler_lock


def main():
    config = load_config(str(ROOT / "config.toml"))
    audio = config["audio"]
    speaker = load_speakers(config["podcast"]["speakers_file"])[0]
    with TemporaryDirectory(prefix="zero-delirio-numeros-") as temporary:
        root = Path(temporary)
        voices = root / "voices"
        voices.mkdir()
        for suffix in (".wav", ".json"):
            original = Path(audio["voices"]) / (speaker["id"] + suffix)
            if original.exists():
                shutil.copyfile(original, voices / original.name)
        texts = ["Se registraron 7,000 casos.", "Se registraron 7.000 casos.",
                 "Se registraron siete mil casos.", spoken_text("Se registraron 7,000 casos."),
                 "Se registraron siete coma cero cero cero casos."]
        job = {"source": audio["source"], "model": audio["model"], "device": audio["device"],
               "voices": str(voices), "output": str(root / "turns"), "quality": {"enabled": False},
               "speakers": {speaker["id"]: {k: speaker[k] for k in
                             ("voice_description", "voice_reference_text")}},
               "lines": [{"speaker": speaker["id"], "text": text} for text in texts]}
        with scheduler_lock(audio["voices"] + ".audio"):
            files = run_worker(audio, job, root)
        qa = QualityClient(audio["quality"], str(ROOT))
        try:
            for text, file in zip(texts, files):
                result = qa.evaluate(file, "Se registraron siete mil casos.", audio["quality"])
                print(json.dumps({"input": text, "transcript": result.get("transcript"),
                                  "wer": result.get("wer"), "accepted": result.get("accepted")},
                                 ensure_ascii=False), flush=True)
        finally:
            qa.close()


if __name__ == "__main__":
    main()
