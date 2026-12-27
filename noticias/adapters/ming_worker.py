"""Proceso aislado de síntesis Ming. Se ejecuta con el Python del motor."""
import argparse
import hashlib
import json
import os
import re
from pathlib import Path
import sys


class QualityRejected(RuntimeError):
    """Un turno no alcanzó la calidad requerida tras los reintentos."""


def atomic_json(path, value):
    path = Path(path)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, path)


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--job", required=True)
    args = parser.parse_args()
    job = json.loads(Path(args.job).read_text(encoding="utf-8"))
    os.environ["HF_HUB_OFFLINE"] = "1"
    os.environ["TRANSFORMERS_OFFLINE"] = "1"
    sys.path.insert(0, job["source"])
    import numpy as np
    import soundfile as sf
    import torch
    from ming_tts import MingTTS

    model = MingTTS(job["model"], device=job["device"], text_normalization=False)
    voices = Path(job["voices"])
    out = Path(job["output"])
    voices.mkdir(parents=True, exist_ok=True)
    out.mkdir(parents=True, exist_ok=True)
    checkpoint = out / "checkpoint.json"
    state = json.loads(checkpoint.read_text()) if checkpoint.exists() else {"lines": {}}
    progress = out / "progress.json"

    def save_audio(path, audio, rate):
        if isinstance(audio, torch.Tensor):
            audio = audio.detach().float().cpu().numpy()
        audio = np.asarray(audio, dtype=np.float32).squeeze()
        if audio.ndim != 1 or not audio.size or not np.isfinite(audio).all():
            raise ValueError("Ming devolvió audio inválido")
        peak = float(np.max(np.abs(audio)))
        if peak == 0:
            raise ValueError("Ming devolvió silencio")
        audio *= min(1.0, 0.98 / peak)
        tmp = path.with_suffix(".tmp.wav")
        sf.write(tmp, audio, rate, subtype="PCM_24")
        os.replace(tmp, path)

    from contextlib import ExitStack
    from noticias.adapters.quality_client import QualityClient

    limits = job.get("quality", {"enabled": False})
    quality_key = digest(limits)
    with ExitStack() as stack:
        qa = None
        if limits.get("enabled"):
            qa = QualityClient(limits, os.getcwd())
            stack.callback(qa.close)

        def evaluate(path, text):
            return qa.evaluate(path, text, limits) if qa else {"accepted": True}

        def generate_checked(path, text, attempts, generate):
            candidate = path.with_suffix(".candidate.wav")
            last = None
            try:
                for attempt in range(attempts):
                    torch.manual_seed(1234 + attempt * 101)
                    torch.cuda.manual_seed_all(1234 + attempt * 101)
                    with torch.inference_mode():
                        audio = generate(0.0 if attempt == 0 else min(0.9, 0.4 + attempt * 0.15))
                    try:
                        save_audio(candidate, audio, model.sample_rate)
                    except ValueError as exc:
                        last = {"accepted": False, "reason": str(exc)}
                        continue
                    last = evaluate(candidate, text)
                    if last["accepted"]:
                        os.replace(candidate, path)
                        return last
                raise QualityRejected(f"No se alcanzó la calidad para {path.name}: {last}")
            finally:
                candidate.unlink(missing_ok=True)

        refs = {}
        for index, (speaker, profile) in enumerate(job["speakers"].items()):
            # Una referencia breve reduce las terminaciones prematuras de Ming.
            reference = re.split(r"(?<=[.!?])\s+", profile["voice_reference_text"].strip())[0]
            key = digest([job["model"], profile["voice_description"], reference])
            wav = voices / (speaker + ".wav")
            meta = voices / (speaker + ".json")
            old = json.loads(meta.read_text()) if meta.exists() else {}
            valid = wav.exists() and old.get("key") == key
            score = old.get("quality", {})
            if valid and old.get("quality_key") != quality_key:
                score = evaluate(wav, reference)
            if not valid or not score.get("accepted"):
                score = generate_checked(wav, reference,
                    limits.get("voice_attempts", 1),
                    lambda temperature: model.synthesize(task="FREEFORM", temperature=temperature, instruction=profile["voice_description"],
                        text=reference, language_id="Spanish",
                        use_zero_spk_emb=True, raw_text=True))
            atomic_json(meta, {"key": key, "text": reference,
                               "quality_key": quality_key, "quality": score})
            refs[speaker] = (wav, reference, key)
        total = len(job["lines"])
        failures = []
        (out / "rendered.json").unlink(missing_ok=True)
        for i, line in enumerate(job["lines"]):
            speaker = line["speaker"]
            wav, reference_text, voice_key = refs[speaker]
            key = digest([line["text"], line.get("delivery", ""), line.get("emotion", ""), voice_key, hashlib.sha256(wav.read_bytes()).hexdigest(),
                          job["model"], job["device"]])
            path = out / f"turn-{i:04d}.wav"
            previous = state["lines"].get(str(i), {})
            valid = path.exists() and previous.get("key") == key
            score = previous.get("quality", {})
            if valid and previous.get("quality_key") != quality_key:
                score = evaluate(path, line["text"])
            if not valid or not score.get("accepted"):
                try:
                    score = generate_checked(path, line["text"], limits.get("turn_attempts", 1),
                        lambda temperature: model.synthesize(task="EMOTION" if line.get("emotion") else "MULTILINGUAL",
                            controls={"emotion": line["emotion"]} if line.get("emotion") else None,
                            temperature=temperature, language_id="Spanish",
                            text=(line.get("delivery", "") + " " + line["text"]).strip(),
                            prompt_wav_path=str(wav), prompt_text=reference_text,
                            use_spk_emb=temperature == 0.0, raw_text=temperature == 0.0))
                except QualityRejected as exc:
                    failures.append({"turn": i, "speaker": speaker, "error": str(exc)})
                    atomic_json(out / "failed.json", failures)
                    continue
            state["lines"][str(i)] = {"key": key, "file": path.name, "quality_key": quality_key,
                                      "quality": score, "speaker": speaker}
            atomic_json(checkpoint, state)
            atomic_json(progress, {"done": i + 1, "total": total})
        if failures:
            raise QualityRejected(f"Quedan {len(failures)} turnos pendientes. Consulta {out / 'failed.json'}")
        (out / "failed.json").unlink(missing_ok=True)
        atomic_json(out / "rendered.json", {"files": [f"turn-{i:04d}.wav" for i in range(total)]})


if __name__ == "__main__":
    main()
