"""Verificador local de inteligibilidad y señal. Protocolo JSON por líneas."""
import argparse
import json
import re
import sys
import unicodedata


def tokens(text):
    from noticias.services.speech_text import spoken_text
    text = unicodedata.normalize("NFKD", spoken_text(text).casefold())
    text = "".join(c for c in text if not unicodedata.combining(c))
    # Variantes ortográficas equivalentes frecuentes en las transcripciones.
    text = re.sub(r"\bmedio\s+ambiente\b", "medioambiente", text)
    return re.findall(r"[a-zñ]+", text)


def word_error(expected, actual):
    if not expected:
        return 1.0
    row = list(range(len(actual) + 1))
    for i, word in enumerate(expected, 1):
        next_row = [i]
        for j, other in enumerate(actual, 1):
            next_row.append(min(next_row[-1] + 1, row[j] + 1, row[j-1] + (word != other)))
        row = next_row
    return row[-1] / len(expected)


def evaluate(model, path, text, limits):
    import numpy as np
    import soundfile as sf
    audio, rate = sf.read(path, dtype="float32")
    if audio.ndim != 1 or not audio.size or not np.isfinite(audio).all():
        return {"accepted": False, "reason": "señal inválida"}
    duration = len(audio) / rate
    peak = float(np.max(np.abs(audio)))
    rms = float(np.sqrt(np.mean(audio.astype("float64") ** 2)))
    frame = max(1, int(rate * 0.02))
    frames = audio[:len(audio) // frame * frame].reshape(-1, frame)
    activity = np.sqrt(np.mean(frames ** 2, axis=1)) > 0.008 if len(frames) else np.array([])
    active = float(np.mean(activity)) if len(activity) else 0
    boundaries = np.diff(np.r_[False, ~activity.astype(bool), False].astype(int))
    starts, ends = np.flatnonzero(boundaries == 1), np.flatnonzero(boundaries == -1)
    silence = float(max(ends - starts, default=0) * frame / rate)
    segments, _ = model.transcribe(str(path), language="es", beam_size=3, temperature=0,
                                   condition_on_previous_text=False)
    transcript = " ".join(s.text.strip() for s in segments)
    expected = tokens(text)
    error = word_error(expected, tokens(transcript))
    speed = len(expected) / max(duration, 0.01)
    accepted = (bool(expected) and error <= limits["max_wer"] and
                rms >= limits["min_rms"] and active >= limits["min_active"] and
                peak <= limits.get("max_peak", 0.99) and silence <= limits.get("max_silence_sec", 2.5) and
                limits["min_words_sec"] <= speed <= limits["max_words_sec"])
    return {"accepted": accepted, "wer": round(error, 4), "seconds": round(duration, 3),
            "rms": round(rms, 5), "active": round(active, 3), "peak": round(peak, 4),
            "max_silence_sec": round(silence, 3),
            "words_sec": round(speed, 2), "transcript": transcript}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--model", required=True)
    args = parser.parse_args()
    from faster_whisper import WhisperModel
    model = WhisperModel(args.model, device="cpu", compute_type="int8", cpu_threads=6)
    print(json.dumps({"ready": True}), flush=True)
    for line in sys.stdin:
        try:
            job = json.loads(line)
            result = evaluate(model, job["path"], job["text"], job["limits"])
        except Exception as exc:
            result = {"accepted": False, "error": str(exc)}
        print(json.dumps(result, ensure_ascii=False), flush=True)


if __name__ == "__main__":
    main()
